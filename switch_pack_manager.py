#!/usr/bin/env python3
"""
Switch Pack Manager - Linux/macOS GUI (based on HATSKit Pro 2.0.2)
A unified tool for building and managing homebrew packs
"""

import ttkbootstrap as ttk
from ttkbootstrap.constants import *
from tkinter import messagebox
import json
import os
import sys
import queue
import tkinter as tk
from pathlib import Path
from src.runtime import prepare_data, load_token, save_token, preview_catalog_update, apply_catalog_update, merge_builtin_presets
from src.i18n import tr, set_language
from src.downloads import cache_stats, clear_cache, check_app_update
from src.operations import OperationHistory
import threading
import webbrowser
from src.safety import write_json, load_json, SafetyError, CardBackup, mount_root

# Import our modules
from src.builder import PackBuilder
from src.editor import ComponentEditor
from src.manager import PackManager
from src.extra import PostProcessor

VERSION = "0.2.2"
APP_NAME = "Switch Pack Manager"
UPSTREAM_VERSION = "2.0.2"
CONFIG_FILE = 'config.json'
COMPONENTS_FILE = 'components.json'
MANIFEST_FILE = 'manifest.json'
PRESETS_FILE = 'presets.json'


from src.catalog import ordered_catalog, validate_ids, CATEGORIES, category_key

def load_json_file(filepath):
    """Load JSON file with error handling"""
    if not os.path.exists(filepath):
        return None
    try:
        with open(filepath, 'r', encoding='utf-8') as f:
            return json.load(f)
    except (json.JSONDecodeError, IOError) as e:
        messagebox.showerror(tr("Error"), tr(f"Failed to load {filepath}:\n{e}"))
        return None


class SwitchPackManagerGUI:
    def __init__(self, root):
        self.root = root
        self.ui_queue = queue.Queue()
        self.root.after(25, self._drain_ui_queue)
        self.root.title(tr(f"{APP_NAME} v{VERSION}"))
        self.root.protocol("WM_DELETE_WINDOW", self.request_exit)
        screen_w, screen_h = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        self.root.geometry(f"{min(1180, max(760, screen_w-90))}x{min(850, max(600, screen_h-110))}")
        self.root.minsize(760, 580)
        self.root.resizable(True, True)

        # Variables
        self.github_pat = ttk.StringVar()
        self.github_token = ""
        self.sd_path = ttk.StringVar()
        self.component_vars = {}
        self.components_data = {}
        self.config_data = {}
        self.last_build_data = {}
        self.presets_data = {}
        self.current_editor_preset = None
        self.editor_preset_components = set()
        self.manual_versions = {}  # Store manual version inputs {comp_id: version_string}
        self.MANIFEST_FILE = MANIFEST_FILE # Make it an instance attribute
        self.PRESETS_FILE = PRESETS_FILE # Make it an instance attribute
        self.VERSION = VERSION # Make it an instance attribute

        # Load data files before creating UI
        self.load_components_file()
        self.load_last_build_file()
        self.load_presets_file()
        self.load_config()
        set_language(self.config_data.get("language", "en"))
        self.create_menu()
        self.editor_preset_components = set(self.components_data.keys())

        self.create_main_ui()

        # Initialize modules AFTER UI is created
        self.builder = PackBuilder(self)
        self.editor = ComponentEditor(self)
        self.manager = PackManager(self)
        self.post_processor = PostProcessor(self) # This module is now named extra.py
        self.refresh_preset_controls()

        # Populate initial data
        self.builder.populate_builder_list()
        self.editor.populate_editor_list()

        # Initialize System Config SD status display
        self.update_system_config_sd_status()

    def request_exit(self):
        if getattr(getattr(self, "manager", None), "_card_busy", False) or getattr(getattr(self, "builder", None), "_build_busy", False) or getattr(getattr(self, "manager", None), "download_active", False):
            self.show_custom_info("Please wait", "A card operation or pack build is in progress.")
            return
        if not self.editor.confirm_leave():
            return
        self.root.destroy()

    def post_ui(self, delay, callback, *args):
        """Worker threads enqueue UI work; only the Tk thread touches widgets."""
        self.ui_queue.put((delay, callback, args))

    def _drain_ui_queue(self):
        for _ in range(200):
            try:
                delay, callback, args = self.ui_queue.get_nowait()
            except queue.Empty:
                break
            self.root.after(delay, callback, *args)
        try:
            self.root.after(25, self._drain_ui_queue)
        except tk.TclError:
            pass

    def load_config(self):
        """Never save the PAT in JSON; native credential vault or current session."""
        data = load_json_file(CONFIG_FILE)
        self.config_data = data if isinstance(data, dict) else {}
        legacy = self.config_data.pop("github_pat", None)
        self.github_token = load_token()
        if not self.github_token and isinstance(legacy, str):
            self.github_token = legacy
            messagebox.showinfo(tr("GitHub PAT"), tr("A plaintext token was loaded for this session. It will not be saved in JSON again. Use Settings to save it in a native credential vault if desired."))
            self.save_config()
        self.github_pat.set(self.github_token)

    def save_config(self):
        self.config_data.pop("github_pat", None)
        try:
            write_json(CONFIG_FILE, self.config_data)
        except (OSError, ValueError) as e:
            self.show_custom_info("Error", f"Failed to save settings:\n{e}", width=450)

    def load_components_file(self):
        data = load_json_file(COMPONENTS_FILE)
        if not isinstance(data, dict):
            raise SafetyError("Component catalog is missing or invalid. Restore components.json from the original source.")
        self.components_data = ordered_catalog(data)
        print(f"Loaded {len(data)} components from {COMPONENTS_FILE}")

    def load_last_build_file(self):
        """Load manifest.json (last build reference)"""
        data = load_json_file(MANIFEST_FILE)
        if data:
            self.last_build_data = data
            print(f"Loaded last build info: {data.get('pack_name', 'N/A')}")
        else:
            self.last_build_data = {}
            print("No manifest.json found")

    def save_components_file(self, candidate=None):
        """Commit only after an atomic write succeeds; called on the Tk thread."""
        try:
            data = ordered_catalog(self.components_data if candidate is None else candidate)
            validate_ids(data)
            write_json(COMPONENTS_FILE, data)
        except (OSError, ValueError) as e:
            self.show_custom_info("Error", f"Failed to save {COMPONENTS_FILE}:\n{e}", width=450)
            return False
        self.components_data = data
        return True

    def load_presets_file(self):
        """Load presets.json for named component selections"""
        data = load_json_file(PRESETS_FILE)
        self.presets_data = merge_builtin_presets(self.components_data, data if isinstance(data, dict) else {})
        print(f"Loaded {len(self.presets_data)} presets from {PRESETS_FILE}")

    def save_presets_file(self):
        """Save named component presets to presets.json"""
        try:
            write_json(PRESETS_FILE, self.presets_data)
        except IOError as e:
            self.show_custom_info("Error", f"Failed to save {PRESETS_FILE}:\n{e}", width=450)

    def refresh_preset_controls(self):
        """Refresh preset dropdowns across tabs."""
        preset_names = sorted(self.presets_data.keys())
        for attr in ('editor_preset_dropdown', 'builder_preset_dropdown'):
            widget = getattr(self, attr, None)
            if widget:
                widget['values'] = preset_names

    def create_menu(self):
        """Create top menu bar"""
        menubar = ttk.Menu(self.root)
        self.root.config(menu=menubar)

        # File menu
        file_menu = ttk.Menu(menubar, tearoff=0)
        menubar.add_cascade(label=tr("File"), menu=file_menu)
        file_menu.add_command(label=tr("Reload Components"), command=self.reload_components)
        file_menu.add_command(label=tr("Review Catalog Updates"), command=self.show_catalog_update)
        file_menu.add_separator()
        file_menu.add_command(label=tr("Exit"), command=self.request_exit)

        # Settings menu
        settings_menu = ttk.Menu(menubar, tearoff=0)
        menubar.add_cascade(label=tr("Settings"), menu=settings_menu)
        settings_menu.add_command(label=tr("GitHub PAT"), command=self.show_pat_settings)
        settings_menu.add_command(label=tr("Download Settings"), command=self.show_download_settings)
        settings_menu.add_command(label=tr("Download Cache"), command=self.show_cache)
        language_menu = ttk.Menu(settings_menu, tearoff=0)
        settings_menu.add_cascade(label=tr("Language"), menu=language_menu)
        language_menu.add_command(label=tr("English"), command=lambda: self.change_language("en"))
        language_menu.add_command(label=tr("Türkçe"), command=lambda: self.change_language("tr"))

        # Help menu
        help_menu = ttk.Menu(menubar, tearoff=0)
        menubar.add_cascade(label=tr("Help"), menu=help_menu)
        help_menu.add_command(label=tr("Check for App Updates"), command=self.show_update_check)
        help_menu.add_command(label=tr("About"), command=self.show_about)

    def reload_components(self, show_info=True):
        """Reload components.json and refresh UI"""
        if show_info and not self.editor.confirm_leave():
            return
        self.load_components_file()
        self.load_last_build_file()
        self.presets_data = merge_builtin_presets(self.components_data, self.presets_data)
        self.editor_preset_components = {
            comp_id for comp_id in self.editor_preset_components
            if comp_id in self.components_data
        }
        self.builder.populate_builder_list()
        self.editor.populate_editor_list()
        self.refresh_preset_controls()
        if show_info:
            self.editor.reset_form()
            self.show_custom_info("Reloaded", f"Loaded {len(self.components_data)} components")

    def prepare_for_install(self, pack_path):
        """Prepares the Manager tab for installation after a successful build."""
        # Set the pack path in the manager
        self.pack_path.set(pack_path)

        # Enable install button if SD path is also set
        self.manager.update_install_button_state()

        # Switch to the manager tab
        self.notebook.select(self.manager_tab)

    def create_main_ui(self):
        """Create main tabbed interface"""
        # Header
        header_frame = ttk.Frame(self.root, padding="10")
        header_frame.pack(fill=X)

        ttk.Label(header_frame, text=APP_NAME,
                  font=('TkDefaultFont', 18, 'bold')).pack()
        ttk.Label(header_frame, text=tr("Build, Edit, and Manage Homebrew Packs"),
                  font=('TkDefaultFont', 10)).pack()

        # Create notebook (tabs)
        self.notebook = ttk.Notebook(self.root, bootstyle="primary")
        self.notebook.pack(fill=BOTH, expand=True, padx=10, pady=10)

        # Tab 1: Pack Builder
        self.builder_tab = ttk.Frame(self.notebook)
        self.notebook.add(self.builder_tab, text=tr("Pack Builder"))
        self.create_builder_tab_ui()

        # Tab 2: Component Editor
        self.editor_tab = ttk.Frame(self.notebook)
        self.notebook.add(self.editor_tab, text=tr("Component Editor"))
        self.create_editor_tab_ui()

        # Tab 3: Manager
        self.manager_tab = ttk.Frame(self.notebook)
        self.notebook.add(self.manager_tab, text=tr("Manager"))
        self.create_manager_tab_ui()

        # Tab 4: Post-Processing
        self.postproc_tab = ttk.Frame(self.notebook)
        self.notebook.add(self.postproc_tab, text=tr("Extra Config"))
        self.create_postproc_tab_ui()

        # Status bar
        status_text = f"Loaded {len(self.components_data)} components"
        if self.last_build_data:
            pack_name = self.last_build_data.get('pack_name', 'N/A')
            # Extract the build info from pack name (e.g., "SwitchPack-20251010-fad2d63.zip" -> "SwitchPack-20251010-fad2d63")
            if pack_name != 'N/A' and pack_name.endswith('.zip'):
                pack_name = pack_name[:-4]  # Remove .zip extension
            status_text += f" | Last build: {pack_name}"
        self.status_bar = ttk.Label(self.root, text=status_text, relief=SUNKEN, anchor=W)
        self.status_bar.pack(side=BOTTOM, fill=X)

    def show_about(self):
        """Show about dialog"""
        about_dialog = ttk.Toplevel(self.root)
        about_dialog.title(tr(f"About {APP_NAME}"))
        about_dialog.geometry("400x480")
        about_dialog.transient(self.root)
        about_dialog.grab_set()

        info_frame = ttk.Frame(about_dialog, padding=30)
        info_frame.pack(fill=BOTH, expand=True)

        ttk.Label(info_frame, text=APP_NAME,
                  font=('TkDefaultFont', 16, 'bold')).pack(pady=(0, 5))
        ttk.Label(info_frame, text=tr(f"Version {VERSION} | Based on HATSKit Pro {UPSTREAM_VERSION} by sthetix"),
                  font=('TkDefaultFont', 10)).pack(pady=(0, 20))

        ttk.Label(info_frame, text=tr("A unified tool for building and managing\n"
                                   "homebrew packs for Nintendo Switch CFW"),
                  justify=CENTER, wraplength=350).pack(pady=(0, 20))

        ttk.Label(info_frame, text=tr("Features:"),
                  font=('TkDefaultFont', 10, 'bold')).pack(anchor=W, pady=(10, 5))

        features = [
            "• Build custom homebrew packs",
            "• Edit component definitions",
            "• Manage installed components",
            "• Trash bin with restore capability"
        ]
        for feature in features:
            ttk.Label(info_frame, text=tr(feature)).pack(anchor=W, padx=10)

        ttk.Button(info_frame, text=tr("Close"), command=about_dialog.destroy,
                   bootstyle="primary").pack(pady=(20, 0))

        self.center_window(about_dialog)

    def create_builder_tab_ui(self):
        """Create Pack Builder tab UI only (logic in builder.py)"""
        # Info panel
        info_frame = ttk.Labelframe(self.builder_tab, text=tr("Information"), padding="10")
        info_frame.pack(fill=X, padx=10, pady=5)

        ttk.Label(info_frame, text=tr("Select components to include in your pack. Use Ctrl+Click or Shift+Click to select multiple.\n"
                                   "💡 Double-click any component to set a specific version manually."),
                font=('TkDefaultFont', 9)).pack()

        # Main content area
        content_frame = ttk.Frame(self.builder_tab)
        content_frame.pack(fill=BOTH, expand=True, padx=10, pady=5)

        # LEFT PANEL
        left_frame = ttk.Labelframe(content_frame, text=tr("Available Components"), padding="10")
        left_frame.pack(side=LEFT, fill=BOTH, expand=True, padx=(0, 5))

        # Search box
        search_frame = ttk.Frame(left_frame)
        search_frame.pack(fill=X, pady=(0, 5))
        ttk.Label(search_frame, text=tr("Search:")).pack(side=LEFT, padx=(0, 5))
        self.builder_search = ttk.Entry(search_frame)
        self.builder_search.pack(side=LEFT, fill=X, expand=True)

        # Category filter
        filter_frame = ttk.Frame(left_frame)
        filter_frame.pack(fill=X, pady=(0, 5))
        ttk.Label(filter_frame, text=tr("Category:")).pack(side=LEFT, padx=(0, 5))
        self.builder_category_filter = ttk.Combobox(filter_frame, state="readonly", width=15)
        self.builder_category_filter.pack(side=LEFT)

        # Status filter is independent of search/category and reads only the selected card.
        from src.smart_filters import STATUS_FILTERS
        status_frame = ttk.Frame(left_frame)
        status_frame.pack(fill=X, pady=(0, 5))
        ttk.Label(status_frame, text=tr("Status:")).pack(side=LEFT, padx=(0, 5))
        self.builder_status_filter = ttk.Combobox(status_frame, state="readonly",
            values=[tr(value) for value in STATUS_FILTERS], width=26)
        self.builder_status_filter.current(0)
        self.builder_status_filter.pack(side=LEFT, fill=X, expand=True)
        self.builder_sd_status = ttk.Label(left_frame,
            text=tr("No SD card selected; installed status unknown."),
            wraplength=380, bootstyle="secondary")
        self.builder_sd_status.pack(fill=X, pady=(0, 5))

        # Component list
        list_frame = ttk.Frame(left_frame)
        list_frame.pack(fill=BOTH, expand=True)

        list_scroll = ttk.Scrollbar(list_frame, bootstyle="primary-round")
        list_scroll.pack(side=RIGHT, fill=Y)

        self.builder_list = ttk.Treeview(
            list_frame,
            columns=('name', 'category', 'version'),
            show='headings',
            yscrollcommand=list_scroll.set,
            selectmode='extended',
            bootstyle="primary"
        )

        self.builder_list.heading('name', text=tr('Component Name'))
        self.builder_list.heading('category', text=tr('Category'))
        self.builder_list.heading('version', text=tr('Manual Version'))

        self.builder_list.column('name', width=180, minwidth=120)
        self.builder_list.column('category', width=120, minwidth=80)
        self.builder_list.column('version', width=150, minwidth=100)

        list_scroll.config(command=self.builder_list.yview)
        self.builder_list.pack(fill=BOTH, expand=True)

        # Buttons under list
        left_buttons = ttk.Frame(left_frame)
        left_buttons.pack(fill=X, pady=(5, 0))
        self.builder_select_all_button = ttk.Button(left_buttons, text=tr("Select Visible"), bootstyle="secondary")
        self.builder_select_all_button.pack(side=LEFT, padx=2)
        self.builder_clear_selection_button = ttk.Button(left_buttons, text=tr("Clear All"), bootstyle="secondary")
        self.builder_clear_selection_button.pack(side=LEFT, padx=2)
        self.builder_fetch_versions_button = ttk.Button(left_buttons, text=tr("Fetch Versions"), bootstyle="info")
        self.builder_fetch_versions_button.pack(side=LEFT, padx=2)

        # RIGHT PANEL
        right_frame = ttk.Labelframe(content_frame, text=tr("Selected Components"), padding="10")
        right_frame.pack(side=RIGHT, fill=BOTH, expand=True, padx=(5, 0))

        self.selection_label = ttk.Label(right_frame, text=tr("Selected: 0 components"),
                                        font=('TkDefaultFont', 9, 'bold'), bootstyle="info")
        self.selection_label.pack(fill=X, pady=(0, 10))

        preview_frame = ttk.Frame(right_frame)
        preview_frame.pack(fill=BOTH, expand=True)

        preview_scroll = ttk.Scrollbar(preview_frame, bootstyle="primary-round")
        preview_scroll.pack(side=RIGHT, fill=Y)

        self.builder_preview = ttk.Treeview(
            preview_frame,
            columns=('name', 'version', 'category'),
            show='headings',
            yscrollcommand=preview_scroll.set,
            selectmode='browse',
            bootstyle="success"
        )

        self.builder_preview.heading('name', text=tr('Component'))
        self.builder_preview.heading('version', text=tr('Version'))
        self.builder_preview.heading('category', text=tr('Category'))

        self.builder_preview.column('name', width=180)
        self.builder_preview.column('version', width=80)
        self.builder_preview.column('category', width=100)

        # Configure tag for updated components (orange/warning color)
        self.builder_preview.tag_configure('updated', foreground='#FFA500')

        preview_scroll.config(command=self.builder_preview.yview)
        self.builder_preview.pack(fill=BOTH, expand=True)

        # Comment input section
        comment_frame = ttk.Frame(self.builder_tab, padding="10")
        comment_frame.pack(fill=X, padx=10, pady=(5, 0))

        ttk.Label(comment_frame, text=tr("Build Comment (optional):"),
                font=('TkDefaultFont', 9)).pack(side=LEFT, padx=(0, 5))
        self.build_comment = ttk.Entry(comment_frame)
        self.build_comment.pack(side=LEFT, fill=X, expand=True)

        # Preset controls
        preset_frame = ttk.Frame(self.builder_tab, padding=(10, 0, 10, 5))
        preset_frame.pack(fill=X, padx=10)
        ttk.Label(preset_frame, text=tr("Preset:")).pack(side=LEFT, padx=(0, 5))
        self.builder_preset_dropdown = ttk.Combobox(preset_frame, state="readonly", width=30)
        self.builder_preset_dropdown.pack(side=LEFT, fill=X, expand=True, padx=(0, 5))
        self.builder_load_preset_button = ttk.Button(preset_frame, text=tr("Load Preset"), bootstyle="info-outline")
        self.builder_load_preset_button.pack(side=LEFT, padx=5)

        lock_frame = ttk.Frame(self.builder_tab, padding="5")
        lock_frame.pack(fill=X, padx=10)
        self.builder_load_lock_button = ttk.Button(lock_frame, text=tr("Load Package Lock"), bootstyle="info-outline")
        self.builder_load_lock_button.pack(side=LEFT, padx=5)
        self.builder_clear_lock_button = ttk.Button(lock_frame, text=tr("Clear Package Lock"), bootstyle="secondary-outline")
        self.builder_clear_lock_button.pack(side=LEFT, padx=5)
        self.builder_lock_status = ttk.Label(lock_frame, text=tr("No package lock loaded"))
        self.builder_lock_status.pack(side=LEFT, padx=10)

        # Action buttons at bottom
        action_frame = ttk.Frame(self.builder_tab, padding="10")
        action_frame.pack(fill=X, padx=10, pady=5)

        button_container = ttk.Frame(action_frame)
        button_container.pack(side=RIGHT)

        self.builder_view_details_button = ttk.Button(button_container, text=tr("View Details"), bootstyle="info-outline")
        self.builder_view_details_button.pack(side=LEFT, padx=5)
        self.builder_preflight_button = ttk.Button(button_container, text=tr("Preflight Check"), bootstyle="warning-outline")
        self.builder_preflight_button.pack(side=LEFT, padx=5)
        self.builder_build_pack_button = ttk.Button(button_container, text=tr("Build Pack"), bootstyle="success", width=15)
        self.builder_build_pack_button.pack(side=LEFT, padx=5)

    def create_editor_tab_ui(self):
        """Create Component Editor tab UI only (logic in editor.py)"""
        left_frame = ttk.Labelframe(self.editor_tab, text=tr("Components"), padding=10)
        left_frame.pack(side=LEFT, fill=BOTH, expand=True, padx=(10, 5), pady=10)

        # Search box
        search_frame = ttk.Frame(left_frame)
        search_frame.pack(fill=X, pady=(0, 5))
        ttk.Label(search_frame, text=tr("Search:")).pack(side=LEFT, padx=(0, 5))
        self.editor_search = ttk.Entry(search_frame)
        self.editor_search.pack(side=LEFT, fill=X, expand=True)

        # Component listbox
        list_frame = ttk.Frame(left_frame)
        list_frame.pack(fill=BOTH, expand=True)

        list_scroll = ttk.Scrollbar(list_frame, bootstyle="primary-round")
        list_scroll.pack(side=RIGHT, fill=Y)

        self.editor_listbox = ttk.Treeview(
            list_frame,
            columns=('include', 'name'),
            show='headings',
            yscrollcommand=list_scroll.set,
            selectmode='browse',
            bootstyle="primary"
        )
        self.editor_listbox.heading('include', text=tr('Preset'))
        self.editor_listbox.heading('name', text=tr('Component'))
        self.editor_listbox.column('include', width=70, minwidth=60, anchor=CENTER, stretch=False)
        self.editor_listbox.column('name', width=220, minwidth=120)
        list_scroll.config(command=self.editor_listbox.yview)
        self.editor_listbox.pack(fill=BOTH, expand=True)

        # Buttons under list
        list_button_frame = ttk.Frame(left_frame)
        list_button_frame.pack(fill=X, pady=(5, 0))
        self.editor_add_new_button = ttk.Button(list_button_frame, text=tr("Add New"), bootstyle="success")
        self.editor_add_new_button.pack(side=LEFT, padx=2)
        self.editor_delete_button = ttk.Button(list_button_frame, text=tr("Delete"), bootstyle="danger")
        self.editor_delete_button.pack(side=LEFT, padx=2)

        preset_save_frame = ttk.Frame(left_frame)
        preset_save_frame.pack(fill=X, pady=(5, 0))
        ttk.Label(preset_save_frame, text=tr("Preset name:")).pack(side=LEFT, padx=(0, 5))
        self.editor_preset_name = ttk.Entry(preset_save_frame, width=18)
        self.editor_preset_name.pack(side=LEFT, fill=X, expand=True, padx=(0, 5))
        self.editor_save_preset_button = ttk.Button(preset_save_frame, text=tr("Save Preset"), bootstyle="primary")
        self.editor_save_preset_button.pack(side=LEFT, padx=2)

        preset_load_frame = ttk.Frame(left_frame)
        preset_load_frame.pack(fill=X, pady=(3, 0))
        ttk.Label(preset_load_frame, text=tr("Load preset:")).pack(side=LEFT, padx=(0, 5))
        self.editor_preset_dropdown = ttk.Combobox(preset_load_frame, state="readonly", width=18)
        self.editor_preset_dropdown.pack(side=LEFT, fill=X, expand=True, padx=(0, 5))
        self.editor_load_preset_button = ttk.Button(preset_load_frame, text=tr("Load Preset"), bootstyle="info-outline")
        self.editor_load_preset_button.pack(side=LEFT, padx=2)
        self.editor_delete_preset_button = ttk.Button(preset_load_frame, text=tr("Delete Preset"), bootstyle="danger-outline")
        self.editor_delete_preset_button.pack(side=LEFT, padx=2)

        # RIGHT PANEL
        right_frame = ttk.Labelframe(self.editor_tab, text=tr("Component Details"), padding=10)
        right_frame.pack(side=RIGHT, fill=BOTH, expand=True, padx=(5, 10), pady=10)

        # Save button at bottom
        save_frame = ttk.Frame(right_frame)
        save_frame.pack(side=BOTTOM, fill=X, pady=(10, 0))
        self.editor_save_changes_button = ttk.Button(save_frame, text=tr("Save Changes"), bootstyle="primary")
        self.editor_save_changes_button.pack(side=RIGHT)

        # Scrollable form
        form_canvas = ttk.Canvas(right_frame, highlightthickness=0)
        form_scroll = ttk.Scrollbar(right_frame, orient=VERTICAL, command=form_canvas.yview, bootstyle="primary-round")
        self.editor_form = ttk.Frame(form_canvas, padding=(0,0,15,0))

        # Configure canvas window to fill width
        def on_frame_configure(event):
            form_canvas.configure(scrollregion=form_canvas.bbox("all"))

        def on_canvas_configure(event):
            # Make the frame fill the canvas width
            canvas_width = event.width
            form_canvas.itemconfig(canvas_window, width=canvas_width)

        self.editor_form.bind("<Configure>", on_frame_configure)

        canvas_window = form_canvas.create_window((0, 0), window=self.editor_form, anchor="nw")
        form_canvas.bind("<Configure>", on_canvas_configure)
        form_canvas.configure(yscrollcommand=form_scroll.set)

        form_canvas.pack(side=LEFT, fill=BOTH, expand=True)
        form_scroll.pack(side=RIGHT, fill=Y)

        self.create_editor_form()

    def create_editor_form(self):
        """Create the component editor form fields"""
        form = self.editor_form

        # Basic info
        ttk.Label(form, text=tr("Component ID:"), font=('TkDefaultFont', 9, 'bold')).grid(row=0, column=0, sticky=W, pady=5, padx=(0, 10))
        self.editor_id = ttk.Entry(form, width=40)
        self.editor_id.grid(row=0, column=1, sticky=EW, pady=5, padx=(0, 10))

        ttk.Label(form, text=tr("Name:"), font=('TkDefaultFont', 9, 'bold')).grid(row=1, column=0, sticky=W, pady=5, padx=(0, 10))
        self.editor_name = ttk.Entry(form, width=40)
        self.editor_name.grid(row=1, column=1, sticky=EW, pady=5, padx=(0, 10))

        ttk.Label(form, text=tr("Category:"), font=('TkDefaultFont', 9, 'bold')).grid(row=2, column=0, sticky=W, pady=5, padx=(0, 10))
        self.editor_category = ttk.Combobox(form, values=CATEGORIES, state="normal")
        self.editor_category.grid(row=2, column=1, sticky=EW, pady=5, padx=(0, 10))

        ttk.Label(form, text=tr("Description:"), font=('TkDefaultFont', 9, 'bold')).grid(row=3, column=0, sticky=NW, pady=5, padx=(0, 10))
        self.editor_description = ttk.Text(form, height=3, width=40, wrap='word')
        self.editor_description.grid(row=3, column=1, sticky=EW, pady=5, padx=(0, 10))

        # Source info
        ttk.Separator(form, orient=HORIZONTAL).grid(row=4, column=0, columnspan=2, sticky=EW, pady=10)
        ttk.Label(form, text=tr("Source Information"), font=('TkDefaultFont', 10, 'bold')).grid(row=5, column=0, columnspan=2, sticky=W, pady=5)

        ttk.Label(form, text=tr("Source Type:"), font=('TkDefaultFont', 9, 'bold')).grid(row=6, column=0, sticky=W, pady=5, padx=(0, 10))
        self.editor_source_type = ttk.Combobox(form, values=["github_release", "direct_url"], state="readonly")
        self.editor_source_type.grid(row=6, column=1, sticky=EW, pady=5, padx=(0, 10))

        # --- Dynamic Source Fields ---
        self.editor_repo_label = ttk.Label(form, text=tr("GitHub URL:"), font=('TkDefaultFont', 9, 'bold'))
        self.editor_repo_label.grid(row=7, column=0, sticky=W, pady=5, padx=(0, 10))
        self.editor_repo_frame = ttk.Frame(form)
        self.editor_repo_frame.grid(row=7, column=1, sticky=EW, pady=5, padx=(0, 10))
        self.editor_repo_frame.columnconfigure(0, weight=1)
        self.editor_repo = ttk.Entry(self.editor_repo_frame, width=40)
        self.editor_repo.grid(row=0, column=0, sticky=EW)
        self.editor_scan_repo_button = ttk.Button(self.editor_repo_frame, text=tr("Scan Repo"), bootstyle="info-outline")
        self.editor_scan_repo_button.grid(row=0, column=1, padx=(5, 0))

        # --- Single Asset Pattern (backward compatible) ---
        self.editor_pattern_label = ttk.Label(form, text=tr("Asset Pattern:"), font=('TkDefaultFont', 9, 'bold'))
        self.editor_pattern_label.grid(row=8, column=0, sticky=W, pady=5, padx=(0, 10))
        self.editor_pattern = ttk.Entry(form, width=40)
        self.editor_pattern.grid(row=8, column=1, sticky=EW, pady=5, padx=(0, 10))

        # --- Multi-Asset Patterns Section ---
        self.editor_assets_label = ttk.Label(form, text=tr("Asset Patterns:"), font=('TkDefaultFont', 9, 'bold'))
        self.editor_assets_frame = ttk.Frame(form)

        # Container with list on left and buttons on right
        assets_container = ttk.Frame(self.editor_assets_frame)
        assets_container.pack(fill=BOTH, expand=True)

        # Assets list (shows pattern names) - left side
        assets_list_frame = ttk.Frame(assets_container)
        assets_list_frame.pack(side=LEFT, fill=BOTH, expand=True)

        self.editor_assets_list = ttk.Treeview(assets_list_frame, height=4, columns=('pattern',), show='headings', bootstyle="primary")
        self.editor_assets_list.heading('pattern', text=tr('Asset Pattern'), anchor=W)
        self.editor_assets_list.column('pattern', anchor=W)
        self.editor_assets_list.pack(side=LEFT, fill=BOTH, expand=True)

        assets_scroll = ttk.Scrollbar(assets_list_frame, orient=VERTICAL, command=self.editor_assets_list.yview, bootstyle="primary-round")
        self.editor_assets_list.configure(yscrollcommand=assets_scroll.set)
        assets_scroll.pack(side=RIGHT, fill=Y)

        # Asset management buttons - right side, stacked vertically
        self.editor_asset_buttons_frame = ttk.Frame(assets_container)
        self.editor_asset_buttons_frame.pack(side=RIGHT, fill=Y, padx=(5, 0))

        self.editor_url_label = ttk.Label(form, text=tr("Direct URL:"), font=('TkDefaultFont', 9, 'bold'))
        self.editor_url = ttk.Entry(form, width=40)

        def update_source_fields(*args):
            source_type = self.editor_source_type.get()
            if source_type == 'github_release':
                self.editor_repo_label.grid()
                self.editor_repo_frame.grid()
                # Show multi-asset UI by default for github_release
                self.editor_pattern_label.grid_remove()
                self.editor_pattern.grid_remove()
                self.editor_assets_label.grid(row=8, column=0, sticky=NW, pady=5, padx=(0, 10))
                self.editor_assets_frame.grid(row=8, column=1, sticky=EW, pady=5, padx=(0, 10))
                self.editor_url_label.grid_remove()
                self.editor_url.grid_remove()
                # Reset steps info for github_release
                self.editor_steps_info.config(text=tr("(no asset selected)"))
            elif source_type == 'direct_url':
                self.editor_repo_label.grid_remove()
                self.editor_repo_frame.grid_remove()
                self.editor_pattern_label.grid_remove()
                self.editor_pattern.grid_remove()
                self.editor_assets_label.grid_remove()
                self.editor_assets_frame.grid_remove()
                self.editor_url_label.grid(row=7, column=0, sticky=W, pady=5, padx=(0, 10))
                self.editor_url.grid(row=7, column=1, sticky=EW, pady=5, padx=(0, 10))
                # Update steps info to indicate direct URL mode
                self.editor_steps_info.config(text=tr("(direct URL)"))

        self.editor_source_type.bind('<<ComboboxSelected>>', update_source_fields)

        # Processing steps for selected asset pattern
        ttk.Separator(form, orient=HORIZONTAL).grid(row=9, column=0, columnspan=2, sticky=EW, pady=10)
        steps_header = ttk.Frame(form)
        steps_header.grid(row=10, column=0, columnspan=2, sticky=EW, pady=5)
        ttk.Label(steps_header, text=tr("Processing Steps for Selected Asset"), font=('TkDefaultFont', 10, 'bold')).pack(side=LEFT)
        self.editor_steps_info = ttk.Label(steps_header, text=tr("(no asset selected)"), font=('TkDefaultFont', 9), foreground='gray')
        self.editor_steps_info.pack(side=LEFT, padx=(10, 0))

        # Steps list
        self.editor_steps_list = ttk.Treeview(form, height=5, columns=('action',), show='headings', bootstyle="primary")
        self.editor_steps_list.heading('action', text=tr('Action'), anchor=CENTER)
        self.editor_steps_list.column('action', anchor=W)
        self.editor_steps_list.grid(row=11, column=0, columnspan=2, sticky=EW, pady=5, padx=(0, 10))

        # Step management buttons
        add_step_frame = ttk.Frame(form)
        add_step_frame.grid(row=12, column=0, columnspan=2, pady=(5, 0), sticky=W)
        self.editor_add_step_button = ttk.Button(add_step_frame, text=tr("Add Step"), bootstyle="success-outline", command=lambda: None)
        self.editor_add_step_button.pack(side=LEFT, padx=2)
        self.editor_edit_step_button = ttk.Button(add_step_frame, text=tr("Edit Step"), bootstyle="info-outline", command=lambda: None)
        self.editor_edit_step_button.pack(side=LEFT, padx=2)
        self.editor_remove_step_button = ttk.Button(add_step_frame, text=tr("Remove Step"), bootstyle="danger-outline", command=lambda: None)
        self.editor_remove_step_button.pack(side=LEFT, padx=2)

        # Component-owned extras
        ttk.Separator(form, orient=HORIZONTAL).grid(row=13, column=0, columnspan=2, sticky=EW, pady=10)
        extras_frame = ttk.Frame(form)
        extras_frame.grid(row=14, column=0, columnspan=2, sticky=EW, pady=5)
        ttk.Label(extras_frame, text=tr("Component Extras"), font=('TkDefaultFont', 10, 'bold')).pack(side=LEFT)
        self.editor_extras_info = ttk.Label(extras_frame, text=tr("0 extras"), font=('TkDefaultFont', 9), foreground='gray')
        self.editor_extras_info.pack(side=LEFT, padx=(10, 0))
        self.editor_edit_extras_button = ttk.Button(extras_frame, text=tr("Edit Extras"), bootstyle="warning-outline", command=lambda: None)
        self.editor_edit_extras_button.pack(side=RIGHT)

        ttk.Separator(form, orient=HORIZONTAL).grid(row=15, column=0, columnspan=2, sticky=EW, pady=10)
        ttk.Label(form, text=tr("Component Dependencies"), font=('TkDefaultFont', 10, 'bold')).grid(row=16, column=0, columnspan=2, sticky=W)
        ttk.Label(form, text=tr("Requires (IDs):")).grid(row=17, column=0, sticky=W, pady=5)
        self.editor_requires = ttk.Entry(form)
        self.editor_requires.grid(row=17, column=1, sticky=EW, pady=5, padx=(0, 10))
        ttk.Label(form, text=tr("Conflicts (IDs):")).grid(row=18, column=0, sticky=W, pady=5)
        self.editor_conflicts = ttk.Entry(form)
        self.editor_conflicts.grid(row=18, column=1, sticky=EW, pady=5, padx=(0, 10))
        ttk.Label(form, text=tr("Compatible versions (JSON):")).grid(row=19, column=0, sticky=NW, pady=5)
        self.editor_compatible_versions = ttk.Text(form, height=3, width=40, wrap="word")
        self.editor_compatible_versions.grid(row=19, column=1, sticky=EW, pady=5, padx=(0, 10))
        ttk.Label(form, text=tr("Use comma-separated exact component IDs. Version rules use JSON, e.g. {\"dependency\": [\"v1.0\"]}; list that ID in Requires. Leave blank for no rule."), wraplength=480).grid(row=20, column=0, columnspan=2, sticky=W)

        form.columnconfigure(1, weight=1)

    def create_manager_tab_ui(self):
        """Create Manager tab UI only (logic in manager.py)"""
        # SD Card selection
        sd_frame = ttk.Labelframe(self.manager_tab, text=tr("SD Card Location"), padding="10")
        sd_frame.pack(fill=X, padx=10, pady=5)

        ttk.Entry(sd_frame, textvariable=self.sd_path, width=45, state="readonly").pack(side=LEFT, padx=5, fill=X, expand=True)
        ttk.Button(sd_frame, text=tr("Browse..."), bootstyle="primary",
                   command=self.browse_sd_card_manager).pack(side=LEFT, padx=5)

        # Download Official Pack Section
        download_frame = ttk.Labelframe(self.manager_tab, text=tr("Download Official HATS Pack"), padding="10")
        download_frame.pack(fill=X, padx=10, pady=(10, 5))

        # Top row: Release info
        info_row = ttk.Frame(download_frame)
        info_row.pack(fill=X, pady=(0, 10))

        ttk.Label(info_row, text=tr("Latest Release:"), font=('TkDefaultFont', 9, 'bold')).pack(side=LEFT, padx=(0, 5))
        self.latest_release_label = ttk.Label(info_row, text=tr("Select Refresh to check"), font=('TkDefaultFont', 9))
        self.latest_release_label.pack(side=LEFT, padx=(0, 10))

        self.manager_refresh_release_btn = ttk.Button(info_row, text=tr("Refresh"), bootstyle="info-outline", width=10)
        self.manager_refresh_release_btn.pack(side=LEFT, padx=5)
        self.manager_release_page_btn = ttk.Button(info_row, text=tr("View on GitHub"), bootstyle="secondary-outline", width=15)
        self.manager_release_page_btn.pack(side=LEFT, padx=5)

        # Bottom row: Download button and progress
        download_row = ttk.Frame(download_frame)
        download_row.pack(fill=X)

        self.download_btn = ttk.Button(download_row, text=tr("Download Latest"), bootstyle="success", width=20, state=DISABLED)
        self.download_btn.pack(side=LEFT, padx=5)

        self.cancel_download_btn = ttk.Button(download_row, text=tr("Cancel"), bootstyle="secondary", state=DISABLED)
        self.cancel_download_btn.pack(side=LEFT, padx=5)

        # Progress bar (hidden by default)
        self.download_progress_frame = ttk.Frame(download_row)
        self.download_progress_frame.pack(side=LEFT, fill=X, expand=True, padx=10)

        self.download_progress = ttk.Progressbar(self.download_progress_frame, mode='determinate', bootstyle="success-striped")
        self.download_progress.pack(fill=X, side=TOP)

        self.download_status_label = ttk.Label(self.download_progress_frame, text="", font=('TkDefaultFont', 8))
        self.download_status_label.pack(side=TOP, anchor=W)

        # Hide progress initially
        self.download_progress_frame.pack_forget()

        # Firmware section uses the shared progress/cancel controls, never installs to SD.
        firmware_frame = ttk.Labelframe(self.manager_tab, text=tr("Firmware Pack"), padding="8")
        firmware_frame.pack(fill=X,padx=10,pady=5)
        self.latest_firmware_label = ttk.Label(firmware_frame,text=tr("Select Refresh to check"))
        self.latest_firmware_label.pack(side=LEFT,padx=5,fill=X,expand=True)
        self.firmware_refresh_btn = ttk.Button(firmware_frame,text=tr("Refresh"),bootstyle="info-outline")
        self.firmware_refresh_btn.pack(side=LEFT,padx=4)
        self.firmware_page_btn = ttk.Button(firmware_frame,text=tr("View on GitHub"),bootstyle="secondary-outline")
        self.firmware_page_btn.pack(side=LEFT,padx=4)
        self.firmware_download_btn = ttk.Button(firmware_frame,text=tr("Download Latest"),bootstyle="success",state=DISABLED)
        self.firmware_download_btn.pack(side=LEFT,padx=4)

        # Pack Installer
        installer_frame = ttk.Labelframe(self.manager_tab, text=tr("Pack Installer"), padding="10")
        installer_frame.pack(fill=X, padx=10, pady=(10, 5))

        # Separate path and actions so translated buttons fit smaller screens.
        pack_row = ttk.Frame(installer_frame)
        pack_row.pack(fill=X, pady=(0, 5))
        action_row = ttk.Frame(installer_frame)
        action_row.pack(fill=X)
        self.pack_path = ttk.StringVar()
        pack_entry = ttk.Entry(pack_row, textvariable=self.pack_path, state="readonly")
        pack_entry.pack(side=LEFT, padx=5, fill=X, expand=True)

        self.manager_select_pack_btn = ttk.Button(pack_row, text=tr("Select Pack (.zip)..."), bootstyle="info")
        self.manager_select_pack_btn.pack(side=LEFT, padx=5)
        self.verify_package_btn = ttk.Button(action_row, text=tr("Verify Package"), state=DISABLED, bootstyle="info-outline")
        self.verify_package_btn.pack(side=LEFT, padx=5)
        self.preview_install_btn = ttk.Button(action_row, text=tr("Compare / Preview"), state=DISABLED, bootstyle="info-outline")
        self.preview_install_btn.pack(side=LEFT, padx=5)
        self.install_btn = ttk.Button(action_row, text=tr("Install to SD Card"), state=DISABLED)
        self.install_btn.pack(side=LEFT, padx=5)
        backup_tools = ttk.Frame(self.manager_tab, padding=(10, 2))
        backup_tools.pack(fill=X)
        self.manager_backup_btn = ttk.Button(backup_tools, text=tr("Backup Pack Files"), bootstyle="secondary")
        self.manager_backup_btn.pack(side=LEFT, padx=5)
        self.manager_restore_btn = ttk.Button(backup_tools, text=tr("Restore Backup"), bootstyle="warning")
        self.manager_restore_btn.pack(side=LEFT, padx=5)
        self.history_btn = ttk.Button(backup_tools, text=tr("Operation History"), bootstyle="secondary-outline", command=self.show_history)
        self.history_btn.pack(side=LEFT, padx=5)


        # View selector
        view_frame = ttk.Frame(self.manager_tab, padding="5")
        view_frame.pack(fill=X, padx=10)

        self.manager_installed_btn = ttk.Button(view_frame, text=tr("Installed Components"), bootstyle="primary")
        self.manager_installed_btn.pack(side=LEFT, padx=5)

        self.manager_trash_btn = ttk.Button(view_frame, text=tr("Trash Bin"), bootstyle="secondary")
        self.manager_trash_btn.pack(side=LEFT, padx=5)

        self.manager_trash_info = ttk.Label(view_frame, text="", font=('TkDefaultFont', 8))
        self.manager_trash_info.pack(side=LEFT, padx=10)

        # Components frame
        self.manager_components_frame = ttk.Labelframe(self.manager_tab, text=tr("Installed Components"), padding="10")
        self.manager_components_frame.pack(fill=BOTH, expand=True, padx=10, pady=5)

        # Treeview
        tree_container = ttk.Frame(self.manager_components_frame)
        tree_container.pack(fill=BOTH, expand=True)

        tree_scroll = ttk.Scrollbar(tree_container, bootstyle="secondary-round")
        tree_scroll.pack(side=RIGHT, fill=Y)

        self.manager_tree = ttk.Treeview(
            tree_container,
            columns=('Name', 'Version', 'Category', 'Files'),
            show='headings',
            yscrollcommand=tree_scroll.set,
            selectmode='extended',
            bootstyle="primary"
        )
        tree_scroll.config(command=self.manager_tree.yview)

        self.manager_tree.heading('Name', text=tr('Component Name'))
        self.manager_tree.heading('Version', text=tr('Version'))
        self.manager_tree.heading('Category', text=tr('Category'))
        self.manager_tree.heading('Files', text=tr('Files'))

        self.manager_tree.column('Name', width=250)
        self.manager_tree.column('Version', width=100)
        self.manager_tree.column('Category', width=150)
        self.manager_tree.column('Files', width=80, anchor=CENTER)

        self.manager_tree.pack(fill=BOTH, expand=True)

        # Action buttons
        action_frame = ttk.Frame(self.manager_tab, padding="10")
        action_frame.pack(fill=X, padx=10, pady=5)

        self.manager_selection_label = ttk.Label(action_frame, text=tr("Selected: 0 components"),
                                                 font=('TkDefaultFont', 9, 'bold'))
        self.manager_selection_label.pack(side=LEFT)

        button_container = ttk.Frame(action_frame)
        button_container.pack(side=RIGHT)

        self.manager_remove_btn = ttk.Button(button_container, text=tr("Move to Trash"),
                                             state=DISABLED, bootstyle="danger")
        self.manager_remove_btn.pack(side=LEFT, padx=5)

        self.manager_select_all_btn = ttk.Button(button_container, text=tr("Select All"), bootstyle="secondary")
        self.manager_select_all_btn.pack(side=LEFT, padx=5)
        self.manager_clear_selection_btn = ttk.Button(button_container, text=tr("Clear Selection"), bootstyle="secondary")
        self.manager_clear_selection_btn.pack(side=LEFT, padx=5)

    def create_postproc_tab_ui(self):
        """Create System Config tab UI for network configuration and system settings"""
        # Info panel
        info_frame = ttk.Labelframe(self.postproc_tab, text=tr("Information"), padding="10")
        info_frame.pack(fill=X, padx=10, pady=5)

        ttk.Label(info_frame,
                  text=tr("Configure critical system settings for your SD card. Settings are auto-detected when you select an SD card.\n"
                       "Adjust sysMMC network blocking, Hekate boot menu options, and USB 3.0 settings, then click 'Save All Settings' to apply."),
                  font=('TkDefaultFont', 9)).pack()

        # SD Card path selection - Smart status display
        sd_frame = ttk.Labelframe(self.postproc_tab, text=tr("SD Card Location"), padding="10")
        sd_frame.pack(fill=X, padx=10, pady=10)

        # Status display that shows current path or prompts user to select
        self.system_config_sd_status = ttk.Label(sd_frame, text="", font=('TkDefaultFont', 9), anchor=W)
        self.system_config_sd_status.pack(side=LEFT, padx=5, fill=X, expand=True)

        # Browse button for selecting SD card
        ttk.Button(sd_frame, text=tr("Select SD Card..."), bootstyle="primary",
                   command=self.browse_sd_card_system_config).pack(side=LEFT, padx=5)

        # Main configuration container - 2 columns
        config_container = ttk.Frame(self.postproc_tab, padding="0")
        # AFTER
        config_container.pack(fill=BOTH, expand=True, padx=10, pady=5)

        # Configure grid weights for equal distribution
        config_container.grid_rowconfigure(0, weight=1)  # Don't expand vertically
        config_container.grid_columnconfigure(0, weight=3)  # Left column takes 60% width
        config_container.grid_columnconfigure(1, weight=2)  # Right column takes 40% width

        # LEFT COLUMN: sysMMC Network
        left_column = ttk.Labelframe(config_container, text=tr("sysMMC Network"), padding="15")
        left_column.grid(row=0, column=0, sticky="nsew", padx=(0, 5))

        # Network mode radio buttons
        self.network_mode_var = ttk.StringVar(value='default')

        # Mode 1: Default sysMMC blocked
        self.mode1_frame = ttk.Labelframe(left_column, text=tr("Default Mode"), padding="10", bootstyle="secondary")
        self.mode1_frame.pack(fill=X, pady=5)

        self.network_radio_default = ttk.Radiobutton(self.mode1_frame,
                                                     text=tr("Block sysMMC Nintendo connectivity"),
                                                     variable=self.network_mode_var,
                                                     value='default',
                                                     bootstyle="success",
                                                     state=DISABLED)
        self.network_radio_default.pack(anchor=W)
        self.mode1_label = ttk.Label(self.mode1_frame,
                                     text=tr("• Blocks Nintendo hosts for sysMMC\n• Blanks sysMMC PRODINFO\n• Enables sys-patch firmware update blocking"),
                                     font=('TkDefaultFont', 9),
                                     bootstyle="secondary")
        self.mode1_label.pack(anchor=W, padx=(20, 0))

        # Mode 2: sysMMC Online
        self.mode2_frame = ttk.Labelframe(left_column, text=tr("sysMMC CFW Online"), padding="10", bootstyle="secondary")
        self.mode2_frame.pack(fill=X, pady=5)

        self.network_radio_sysmmc = ttk.Radiobutton(self.mode2_frame,
                                                    text=tr("Allow sysMMC Nintendo connectivity"),
                                                    variable=self.network_mode_var,
                                                    value='sysmmc_online',
                                                    bootstyle="warning",
                                                    state=DISABLED)
        self.network_radio_sysmmc.pack(anchor=W)
        self.mode2_label = ttk.Label(self.mode2_frame,
                                     text=tr("• Opens sysMMC Nintendo hosts\n• Disables sysMMC PRODINFO blanking\n• Keeps sys-patch network patches on, updates allowed"),
                                     font=('TkDefaultFont', 9),
                                     bootstyle="secondary")
        self.mode2_label.pack(anchor=W, padx=(20, 0))

        # RIGHT COLUMN: Hekate Boot Config + USB 3.0
        right_column = ttk.Frame(config_container)
        right_column.grid(row=0, column=1, sticky="nsew", padx=(5, 0))

        # Configure right column grid for equal split
        right_column.grid_rowconfigure(0, weight=1)  # Top half
        right_column.grid_rowconfigure(1, weight=1)  # Bottom half
        right_column.grid_columnconfigure(0, weight=1)

        # TOP RIGHT: Hekate Boot Menu Configuration
        hekate_frame = ttk.Labelframe(right_column, text=tr("Hekate Boot Menu"), padding="15")
        hekate_frame.grid(row=0, column=0, sticky="nsew", pady=(0, 5))

        self.hekate_info_label = ttk.Label(hekate_frame,
                                           text=tr("Select boot options to show in menu:"),
                                           font=('TkDefaultFont', 9),
                                           bootstyle="secondary")
        self.hekate_info_label.pack(anchor=W, pady=(0, 5))

        # Create variables for each boot option
        self.hekate_ofw_var = ttk.BooleanVar(value=True)
        self.hekate_semistock_var = ttk.BooleanVar(value=True)
        self.hekate_sysmmc_var = ttk.BooleanVar(value=True)
        self.hekate_emummc_var = ttk.BooleanVar(value=True)

        # Stock OFW option
        self.hekate_ofw_toggle = ttk.Checkbutton(hekate_frame,
                                                 text=tr("100% Stock OFW"),
                                                 variable=self.hekate_ofw_var,
                                                 bootstyle="secondary-round-toggle",
                                                 state=DISABLED)
        self.hekate_ofw_toggle.pack(anchor=W, pady=2)

        # Semi-Stock option
        self.hekate_semistock_toggle = ttk.Checkbutton(hekate_frame,
                                                       text=tr("Semi-Stock (SYSMMC)"),
                                                       variable=self.hekate_semistock_var,
                                                       bootstyle="secondary-round-toggle",
                                                       state=DISABLED)
        self.hekate_semistock_toggle.pack(anchor=W, pady=2)

        # CFW SysMMC option
        self.hekate_sysmmc_toggle = ttk.Checkbutton(hekate_frame,
                                                    text=tr("CFW (SYSMMC)"),
                                                    variable=self.hekate_sysmmc_var,
                                                    bootstyle="secondary-round-toggle",
                                                    state=DISABLED)
        self.hekate_sysmmc_toggle.pack(anchor=W, pady=2)

        # CFW EmuMMC option
        self.hekate_emummc_toggle = ttk.Checkbutton(hekate_frame,
                                                    text=tr("CFW (EMUMMC)"),
                                                    variable=self.hekate_emummc_var,
                                                    bootstyle="secondary-round-toggle",
                                                    state=DISABLED)
        self.hekate_emummc_toggle.pack(anchor=W, pady=2)

        self.hekate_warning_label = ttk.Label(hekate_frame,
                                              text=tr("⚠ At least one option must be enabled"),
                                              font=('TkDefaultFont', 7),
                                              bootstyle="secondary")
        self.hekate_warning_label.pack(anchor=W, pady=(5, 0))

        # BOTTOM RIGHT: USB 3.0 Settings
        usb_frame = ttk.Labelframe(right_column, text=tr("USB 3.0 Settings"), padding="15")
        usb_frame.grid(row=1, column=0, sticky="nsew", pady=(5, 0))

        self.usb_info_label = ttk.Label(usb_frame,
                                        text=tr("Enable USB 3.0 superspeed for homebrew:"),
                                        font=('TkDefaultFont', 9),
                                        bootstyle="secondary")
        self.usb_info_label.pack(anchor=W, pady=(0, 5))

        # USB 3.0 toggle
        self.usb30_var = ttk.BooleanVar(value=False)
        self.usb30_toggle = ttk.Checkbutton(usb_frame,
                                            text=tr("Enable USB 3.0 Superspeed"),
                                            variable=self.usb30_var,
                                            bootstyle="secondary-round-toggle",
                                            state=DISABLED)
        self.usb30_toggle.pack(anchor=W, pady=2)

        self.usb_warning_label = ttk.Label(usb_frame,
                                           text=tr("Enables faster USB transfer speeds\nfor homebrew applications"),
                                           font=('TkDefaultFont', 8),
                                           bootstyle="secondary")
        self.usb_warning_label.pack(anchor=W, padx=(20, 0), pady=(5, 0))

        # Bottom action bar
        action_frame = ttk.Frame(self.postproc_tab, padding="10")
        action_frame.pack(fill=X, padx=10, pady=(5, 10))

        # Save button (primary action)
        ttk.Button(action_frame,
                   text=tr("Save All Settings"),
                   bootstyle="success",
                   width=20,
                   command=self.save_all_system_settings).pack(side=RIGHT, padx=5)

        # Show current config button
        ttk.Button(action_frame,
                   text=tr("Show Current Configuration"),
                   bootstyle="info-outline",
                   command=self.show_current_sd_config
                   ).pack(side=RIGHT, padx=5)

        ttk.Label(action_frame,
                  text=tr("💡 Settings are auto-detected when you select an SD card"),
                  font=('TkDefaultFont', 8),
                  bootstyle="warning").pack(side=LEFT, padx=5)

    # ===== HELPER METHODS =====

    def browse_sd_card_manager(self):
        return self.manager.manager_browse_sd()

    def browse_sd_card_system_config(self):
        return self.manager.manager_browse_sd()

    def auto_detect_system_settings_silent(self):
        """Auto-detect all system settings from the current SD card (silent, no popups)"""
        sd_path = self.sd_path.get()
        if not sd_path:
            return

        # Detect all settings
        settings = self.post_processor.detect_all_settings(sd_path)

        if settings is None:
            # Files not found, set defaults but don't show popup
            self.hekate_semistock_toggle.config(state=NORMAL, bootstyle="success-round-toggle")
            self.hekate_sysmmc_toggle.config(state=NORMAL, bootstyle="success-round-toggle")
            self.hekate_emummc_toggle.config(state=NORMAL, bootstyle="success-round-toggle")
            self.hekate_semistock_var.set(True)
            self.hekate_sysmmc_var.set(True)
            self.hekate_emummc_var.set(True)
            self.hekate_semistock_toggle.config(state=DISABLED)
            self.hekate_sysmmc_toggle.config(state=DISABLED)
            self.hekate_emummc_toggle.config(state=DISABLED)
            return

        # Enable all controls now that we have settings
        self.network_radio_default.config(state=NORMAL)
        self.network_radio_sysmmc.config(state=NORMAL)

        # Update network mode frame styles
        self.mode1_frame.config(bootstyle="success")
        self.mode1_label.config(bootstyle="success")

        self.mode2_frame.config(bootstyle="warning")
        self.mode2_label.config(bootstyle="warning")

        # Update Network Mode
        if settings['network_mode'] in ('default', 'sysmmc_online'):
            self.network_mode_var.set(settings['network_mode'])
        else:
            self.network_mode_var.set('default')

        # Update Hekate Config
        if settings['hekate_config']:
            self.hekate_ofw_var.set(settings['hekate_config']['ofw'])
            self.hekate_semistock_var.set(settings['hekate_config']['semistock'])
            self.hekate_sysmmc_var.set(settings['hekate_config']['sysmmc'])
            self.hekate_emummc_var.set(settings['hekate_config']['emummc'])

        # Enable Hekate toggles and set their active style
        self.hekate_ofw_toggle.config(state=NORMAL, bootstyle="success-round-toggle")
        self.hekate_semistock_toggle.config(state=NORMAL, bootstyle="success-round-toggle")
        self.hekate_sysmmc_toggle.config(state=NORMAL, bootstyle="success-round-toggle")
        self.hekate_emummc_toggle.config(state=NORMAL, bootstyle="success-round-toggle")
        self.hekate_info_label.config(bootstyle="default")
        self.hekate_warning_label.config(bootstyle="warning")

        # Enable USB 3.0 labels and set their active style
        self.usb_info_label.config(bootstyle="default")
        self.usb_warning_label.config(bootstyle="warning")

        # Update USB 3.0
        if settings['usb30_enabled'] is not None:
            self.usb30_var.set(settings['usb30_enabled'])

        # Enable the toggle and set its active style
        self.usb30_toggle.config(state=NORMAL, bootstyle="success-round-toggle")

        # No popup shown in silent mode

    def auto_detect_system_settings(self):
        """Auto-detect all system settings from the current SD card"""
        sd_path = self.sd_path.get()
        if not sd_path:
            return

        # Detect all settings
        settings = self.post_processor.detect_all_settings(sd_path)

        if settings is None:
            # Files not found, show warning in status
            self.show_custom_info(
                "No Configuration Found",
                "Could not find configuration files on the selected SD card.\n\n"
                "Please ensure you've extracted a homebrew pack to this SD card first.\n\n"
                "You can still configure settings, they will be applied when you save.",
                width=500,
                height=280
            )
            # Keep Hekate toggles disabled but set to a default state
            self.hekate_semistock_toggle.config(state=NORMAL, bootstyle="success-round-toggle")
            self.hekate_sysmmc_toggle.config(state=NORMAL, bootstyle="success-round-toggle")
            self.hekate_emummc_toggle.config(state=NORMAL, bootstyle="success-round-toggle")
            self.hekate_semistock_var.set(True)
            self.hekate_sysmmc_var.set(True)
            self.hekate_emummc_var.set(True)
            self.hekate_semistock_toggle.config(state=DISABLED)
            self.hekate_sysmmc_toggle.config(state=DISABLED)
            self.hekate_emummc_toggle.config(state=DISABLED)
            return

        # Enable all controls now that we have settings
        self.network_radio_default.config(state=NORMAL)
        self.network_radio_sysmmc.config(state=NORMAL)

        # Update network mode frame styles
        self.mode1_frame.config(bootstyle="success")
        self.mode1_label.config(bootstyle="success")

        self.mode2_frame.config(bootstyle="warning")
        self.mode2_label.config(bootstyle="warning")

        # Update Network Mode
        if settings['network_mode'] in ('default', 'sysmmc_online'):
            self.network_mode_var.set(settings['network_mode'])
        else:
            self.network_mode_var.set('default')

        # Update Hekate Config
        if settings['hekate_config']:
            self.hekate_ofw_var.set(settings['hekate_config']['ofw'])
            self.hekate_semistock_var.set(settings['hekate_config']['semistock'])
            self.hekate_sysmmc_var.set(settings['hekate_config']['sysmmc'])
            self.hekate_emummc_var.set(settings['hekate_config']['emummc'])

        # Enable Hekate toggles and set their active style
        self.hekate_ofw_toggle.config(state=NORMAL, bootstyle="success-round-toggle")
        self.hekate_semistock_toggle.config(state=NORMAL, bootstyle="success-round-toggle")
        self.hekate_sysmmc_toggle.config(state=NORMAL, bootstyle="success-round-toggle")
        self.hekate_emummc_toggle.config(state=NORMAL, bootstyle="success-round-toggle")
        self.hekate_info_label.config(bootstyle="default")
        self.hekate_warning_label.config(bootstyle="warning")

        # Enable USB 3.0 labels and set their active style
        self.usb_info_label.config(bootstyle="default")
        self.usb_warning_label.config(bootstyle="warning")

        # Update USB 3.0
        if settings['usb30_enabled'] is not None:
            self.usb30_var.set(settings['usb30_enabled'])

        # Enable the toggle and set its active style
        self.usb30_toggle.config(state=NORMAL, bootstyle="success-round-toggle")

        # Show success message
        network_names = {
            'default': 'sysMMC Blocked',
            'sysmmc_online': 'sysMMC Online'
        }
        network_desc = network_names.get(settings['network_mode'], 'Unknown')
        usb_status = "Enabled" if settings['usb30_enabled'] else "Disabled"

        boot_options = []
        if settings['hekate_config']:
            if settings['hekate_config']['ofw']:
                boot_options.append("100% Stock OFW")
            if settings['hekate_config']['semistock']:
                boot_options.append("Semi-Stock")
            if settings['hekate_config']['sysmmc']:
                boot_options.append("CFW (SYSMMC)")
            if settings['hekate_config']['emummc']:
                boot_options.append("CFW (EMUMMC)")
        boot_desc = ", ".join(boot_options) if boot_options else "None"

        self.show_custom_info(
            "Settings Detected",
            f"Current configuration detected from SD card:\n\n"
            f"Network Mode: {network_desc}\n"
            f"Hekate Boot Options: {boot_desc}\n"
            f"USB 3.0: {usb_status}\n\n"
            f"You can modify these settings and click 'Save All Settings' to apply changes.",
            width=550,
            height=400
        )

    def save_all_system_settings(self):
        """Save all system settings at once"""
        sd_path = self.sd_path.get()
        if not sd_path:
            self.show_custom_info("Error", "Please select an SD card first", width=400, height=180)
            return

        # Get current UI values
        network_mode = self.network_mode_var.get()
        enable_ofw = self.hekate_ofw_var.get()
        enable_semistock = self.hekate_semistock_var.get()
        enable_sysmmc = self.hekate_sysmmc_var.get()
        enable_emummc = self.hekate_emummc_var.get()
        enable_usb30 = self.usb30_var.get()

        # Show warning for risky network mode
        if network_mode == 'sysmmc_online':
            confirm = self.show_custom_confirm(
                "⚠ WARNING - Ban Risk",
                "sysMMC CFW will be able to connect to Nintendo.\n"
                "Your console may be banned if detected.\n\n"
                "Are you sure you want to continue?",
                yes_text=tr("Yes, Apply Settings"),
                no_text=tr("Cancel"),
                style="danger",
                width=500,
                height=280
            )

            if not confirm:
                return

        # Call the unified save method
        self.post_processor.save_all_settings(
            sd_path,
            network_mode,
            enable_ofw,
            enable_semistock,
            enable_sysmmc,
            enable_emummc,
            enable_usb30
        )

    def show_current_sd_config(self):
        try:
            path = mount_root(self.sd_path.get())
            self.post_processor.show_current_config(path)
        except (OSError, ValueError) as exc:
            self.show_custom_info("SD card", str(exc))

    def update_system_config_sd_status(self):
        """Update the SD card status display in System Config tab"""
        current_path = self.sd_path.get()
        try:
            current_path = str(mount_root(current_path)) if current_path else ""
        except (OSError, ValueError):
            current_path = ""
        if current_path and current_path.strip():
            # Show path with checkmark
            self.system_config_sd_status.config(
                text=tr(f"✓ {current_path}"),
                bootstyle="success"
            )
        else:
            # Show prompt to select
            self.system_config_sd_status.config(
                text=tr("⚠ No SD card selected - Click 'Select SD Card...' to choose"),
                bootstyle="warning"
            )

    def center_window(self, window):
        """Center a popup window on the main window"""
        # This function is now a wrapper to call the actual centering logic
        # after a small delay, preventing the "flicker" effect.
        window.after(10, lambda: self._do_center(window))

    def _do_center(self, window):
        # Update both parent and child window to get accurate current positions
        self.root.update_idletasks()
        window.update_idletasks()

        parent_x = self.root.winfo_x()
        parent_y = self.root.winfo_y()
        parent_w = self.root.winfo_width()
        parent_h = self.root.winfo_height()

        window_w = window.winfo_width()
        window_h = window.winfo_height()

        x = parent_x + (parent_w // 2) - (window_w // 2)
        y = parent_y + (parent_h // 2) - (window_h // 2)

        window.geometry(f"+{max(0,x)}+{max(0,y)}")

    def show_custom_info(self, title, message, parent=None, blocking=True, width=400, height=200):
        """Show a custom centered info dialog"""
        parent_window = parent if parent else self.root
        dialog = ttk.Toplevel(parent_window)
        dialog.title(tr(title))
        dialog.geometry(f"{width}x{height}")
        dialog.transient(parent_window)
        dialog.grab_set()

        info_frame = ttk.Frame(dialog, padding=20)
        info_frame.pack(fill=BOTH, expand=True)

        ttk.Label(info_frame, text=tr(message), wraplength=max(300,width-60), justify=CENTER).pack(pady=20)

        ttk.Button(info_frame, text=tr("OK"), command=dialog.destroy, bootstyle="primary").pack()

        dialog.update_idletasks()
        self._do_center(dialog) # Center immediately without flicker

        # Force window to front and gain focus (essential for popups from background threads)
        dialog.lift()
        dialog.attributes('-topmost', True)
        dialog.after(100, lambda: dialog.attributes('-topmost', False))
        dialog.focus_force()

        # Re-center after lifting to ensure proper positioning
        dialog.after(10, lambda: self._do_center(dialog))

        if blocking:
            self.root.wait_window(dialog)

    def show_custom_confirm(self, title, message, yes_text="Yes", no_text="No", style="primary", width=450, height=250):
        """Show a custom centered confirmation dialog that returns True or False."""
        dialog = ttk.Toplevel(self.root)
        dialog.title(tr(title))
        dialog.geometry(f"{width}x{height}")
        dialog.transient(self.root)
        dialog.grab_set()

        result = [False] # Use a list to allow modification from inner function

        def on_yes():
            result[0] = True
            dialog.destroy()

        def on_no():
            result[0] = False
            dialog.destroy()

        info_frame = ttk.Frame(dialog, padding=20)
        info_frame.pack(fill=BOTH, expand=True)
        ttk.Label(info_frame, text=tr(message), wraplength=max(300,width-60), justify=CENTER).pack(pady=20)

        button_frame = ttk.Frame(info_frame)
        button_frame.pack(pady=20)
        ttk.Button(button_frame, text=tr(yes_text), command=on_yes, bootstyle=style).pack(side=LEFT, padx=10)
        ttk.Button(button_frame, text=tr(no_text), command=on_no, bootstyle="secondary").pack(side=LEFT, padx=10)

        self.center_window(dialog)
        self.root.wait_window(dialog)
        return result[0]

    def change_language(self, language):
        if language == self.config_data.get("language", "en"):
            return
        self.config_data["language"] = language
        self.save_config()
        self.show_custom_info("Language", "Saved. Restart the app to apply the language.")

    def show_catalog_update(self):
        """Explicitly review the local and bundled definitions without overwriting silently."""
        if self.builder._build_busy or getattr(self.manager, "_card_busy", False):
            self.show_custom_info("Please wait", "A card operation or pack build is in progress.")
            return
        if not self.editor.confirm_leave():
            return
        from src.runtime import normalize_catalog
        source = Path(__file__).resolve().parent
        try:
            preview = preview_catalog_update(source, Path.cwd())
            incoming = normalize_catalog(load_json(source / COMPONENTS_FILE))
            current = normalize_catalog(load_json(Path.cwd() / COMPONENTS_FILE))
        except (OSError, ValueError) as exc:
            self.show_custom_info("Catalog update", str(exc))
            return
        ids = list(preview["added"]) + list(preview["changed"])
        if not ids:
            self.show_custom_info("Catalog update", "No new or changed bundled definitions.")
            return
        window = ttk.Toplevel(self.root)
        window.title(tr("Review Catalog Updates"))
        window.geometry("850x540")
        window.transient(self.root)
        window.grab_set()
        ttk.Label(window, text=tr("Select definitions to update. Unselected local definitions are preserved."), wraplength=780).pack(padx=12,pady=10)
        tree = ttk.Treeview(window, columns=("id", "status"), show="headings", selectmode="extended",height=6)
        tree.heading("id", text=tr("Component")); tree.heading("status", text=tr("Status"))
        for cid in ids:
            tree.insert("", "end", iid=cid, values=(cid, tr("Added" if cid in preview["added"] else "Changed")))
        tree.pack(fill=X,padx=12,pady=6)
        from tkinter.scrolledtext import ScrolledText
        detail=ScrolledText(window,height=12,wrap="word",state=DISABLED)
        detail.pack(fill=BOTH,expand=True,padx=12,pady=6)
        def show_detail(event=None):
            import difflib
            detail.configure(state=NORMAL);detail.delete("1.0",END)
            for cid in tree.selection():
                old=json.dumps(current.get(cid,{}),indent=2,ensure_ascii=False,sort_keys=True).splitlines()
                new=json.dumps(incoming[cid],indent=2,ensure_ascii=False,sort_keys=True).splitlines()
                detail.insert(END,cid+"\n"+"\n".join(difflib.unified_diff(old,new,fromfile="Local",tofile="Bundled",lineterm=""))+"\n\n")
            detail.configure(state=DISABLED)
        tree.bind("<<TreeviewSelect>>",show_detail)
        def apply():
            selected = list(tree.selection())
            if not selected:
                return
            if not self.show_custom_confirm("Catalog update", tr("Replace selected definitions with bundled versions?"),yes_text=tr("Apply Selected"),no_text=tr("Cancel")):
                return
            try:
                apply_catalog_update(source, preview, selected, Path.cwd())
            except (OSError, ValueError) as exc:
                self.show_custom_info("Catalog update", str(exc), parent=window)
                return
            window.destroy()
            self.editor.reset_form()
            self.reload_components(show_info=False)
        ttk.Button(window, text=tr("Apply Selected"), command=apply, bootstyle="primary").pack(side=LEFT,padx=12,pady=12)
        ttk.Button(window, text=tr("Cancel"), command=window.destroy).pack(side=RIGHT,padx=12,pady=12)
        self.center_window(window)

    def show_cache(self):
        directory = Path.cwd() / "cache"
        if self.manager.download_active or self.builder._build_busy:
            self.show_custom_info("Please wait", "A download or build is in progress."); return
        try:
            info = cache_stats(directory)
        except (OSError, ValueError) as exc:
            self.show_custom_info("Download Cache", str(exc)); return
        text = f"{tr('Files')}: {info['files']}\n{tr('Size')}: {self.manager.format_size(info['bytes'])}\n\n{tr('Clear cached downloads? Saved packs will remain.')}"
        if self.show_custom_confirm("Download Cache", text, yes_text=tr("Clear Cache"), no_text=tr("Close"), style="warning"):
            try:
                clear_cache(directory, confirmed=True)
                self.show_custom_info("Download Cache", "Cache cleared.")
            except (OSError, ValueError) as exc:
                self.show_custom_info("Download Cache", str(exc))

    def show_update_check(self):
        if getattr(self, "_update_busy", False):
            return
        self._update_busy = True
        def worker():
            try:
                result = check_app_update(VERSION)
            except Exception as exc:
                self.post_ui(0, finish, None, str(exc))
            else:
                self.post_ui(0, finish, result, None)
        def finish(result, error):
            self._update_busy = False
            if error:
                self.show_custom_info("Check for App Updates", error)
            elif result["update_available"]:
                msg=f"{tr('Current version')}: {VERSION}\n{tr('Available version')}: {result['latest_version']}\n{tr('Open release page? No update is installed automatically.')}"
                if self.show_custom_confirm("App Update Available", msg, yes_text=tr("Open Release"), no_text=tr("Close")):
                    webbrowser.open(result["url"])
            else:
                self.show_custom_info("Check for App Updates", "No newer release found.")
        threading.Thread(target=worker, daemon=True).start()

    def show_history(self):
        try:
            entries = OperationHistory(Path.cwd()).entries()
        except (OSError, ValueError) as exc:
            self.show_custom_info("Operation History", str(exc)); return
        window = ttk.Toplevel(self.root)
        window.title(tr("Operation History")); window.geometry("720x380")
        window.transient(self.root)
        tree = ttk.Treeview(window, columns=("time","operation","status","count"),show="headings")
        for key, label in (("time","Time"),("operation","Operation"),("status","Status"),("count","Files")):
            tree.heading(key,text=tr(label)); tree.column(key,width=150)
        for entry in entries:
            tree.insert("","end",values=(entry.get("time",entry.get("timestamp","")),tr(entry.get("operation","")),tr(entry.get("status","")),entry.get("count","")))
        tree.pack(fill=BOTH,expand=True,padx=12,pady=12)
        ttk.Button(window,text=tr("Close"),command=window.destroy).pack(pady=8)
        self.center_window(window)

    def show_pat_settings(self):
        """Show GitHub PAT settings dialog"""
        pat_dialog = ttk.Toplevel(self.root)
        pat_dialog.title(tr("GitHub Personal Access Token"))
        pat_dialog.geometry("500x350")
        pat_dialog.transient(self.root)
        pat_dialog.grab_set()

        info_frame = ttk.Frame(pat_dialog, padding=20)
        info_frame.pack(fill=BOTH, expand=True)

        ttk.Label(info_frame, text=tr("GitHub Personal Access Token"),
                  font=('TkDefaultFont', 11, 'bold')).pack(pady=(0, 10))

        ttk.Label(info_frame, text=tr("Enter your GitHub PAT to increase API rate limits.\n"
                                   "This is optional but recommended for building packs."),
                  wraplength=450).pack(pady=(0, 15))

        ttk.Label(info_frame, text=tr("Token:")).pack(anchor=W)
        pat_entry = ttk.Entry(info_frame, textvariable=self.github_pat, show="*", width=50)
        pat_entry.pack(fill=X, pady=5)

        save_var = ttk.BooleanVar(value=False)
        ttk.Checkbutton(info_frame, text=tr("Save token in native credential vault (optional)"),
                        variable=save_var, bootstyle="primary-round-toggle").pack(pady=10)

        button_frame = ttk.Frame(info_frame)
        button_frame.pack(pady=(15, 0))

        def save_pat():
            token = self.github_pat.get().strip()
            self.github_token = token
            self.config_data.pop("github_pat", None)
            self.save_config()
            try:
                save_token(token, save_var.get())
            except Exception:
                self.show_custom_info("Session only", "Native credential storage is unavailable. The token is retained only for this session.", parent=pat_dialog)
            pat_dialog.destroy()

        ttk.Button(button_frame, text=tr("Save"), command=save_pat,
                   bootstyle="primary").pack(side=LEFT, padx=5)
        ttk.Button(button_frame, text=tr("Cancel"), command=lambda: (self.github_pat.set(self.github_token), pat_dialog.destroy()),
                   bootstyle="secondary").pack(side=LEFT, padx=5)

        pat_dialog.update_idletasks()
        self.center_window(pat_dialog)

    def show_download_settings(self):
        """Show download settings dialog"""
        download_dialog = ttk.Toplevel(self.root)
        download_dialog.title(tr("Download Settings"))
        download_dialog.geometry("550x550")
        download_dialog.transient(self.root)
        download_dialog.grab_set()

        info_frame = ttk.Frame(download_dialog, padding=20)
        info_frame.pack(fill=BOTH, expand=True)

        ttk.Label(info_frame, text=tr("Download Settings"),
                  font=('TkDefaultFont', 11, 'bold')).pack(pady=(0, 10))

        ttk.Label(info_frame, text=tr("Configure how official HATS packs are downloaded from GitHub."),
                  wraplength=500).pack(pady=(0, 20))

        # Chunk size setting
        chunk_frame = ttk.Labelframe(info_frame, text=tr("Download Chunk Size"), padding=15)
        chunk_frame.pack(fill=X, pady=(0, 15))

        ttk.Label(chunk_frame, text=tr("Larger chunks = faster downloads but less frequent progress updates.\n"
                                   "Smaller chunks = more frequent updates but slightly slower."),
                  wraplength=480, font=('TkDefaultFont', 8)).pack(pady=(0, 10))

        # Chunk size options
        chunk_size_var = ttk.IntVar(value=self.config_data.get('download_chunk_size', 2097152))

        options_frame = ttk.Frame(chunk_frame)
        options_frame.pack(fill=X)

        ttk.Radiobutton(options_frame, text=tr("512 KB (Slower, more updates)"),
                        variable=chunk_size_var, value=524288,
                        bootstyle="primary").pack(anchor=W, pady=2)

        ttk.Radiobutton(options_frame, text=tr("1 MB (Balanced)"),
                        variable=chunk_size_var, value=1048576,
                        bootstyle="primary").pack(anchor=W, pady=2)

        ttk.Radiobutton(options_frame, text=tr("2 MB (Recommended)"),
                        variable=chunk_size_var, value=2097152,
                        bootstyle="primary").pack(anchor=W, pady=2)

        ttk.Radiobutton(options_frame, text=tr("5 MB (Faster, fewer updates)"),
                        variable=chunk_size_var, value=5242880,
                        bootstyle="primary").pack(anchor=W, pady=2)

        # Current size display
        current_size = self.config_data.get('download_chunk_size', 2097152)
        current_mb = current_size / (1024 * 1024)
        current_label = ttk.Label(info_frame, text=tr(f"Current: {current_mb:.1f} MB"),
                                  font=('TkDefaultFont', 9, 'bold'), bootstyle="info")
        current_label.pack(pady=(5, 20))

        # Buttons
        button_frame = ttk.Frame(info_frame)
        button_frame.pack(pady=(15, 0))

        def save_download_settings():
            new_chunk_size = chunk_size_var.get()
            self.config_data['download_chunk_size'] = new_chunk_size
            self.save_config()

            new_mb = new_chunk_size / (1024 * 1024)
            self.show_custom_info("Saved",
                                  f"Download chunk size set to {new_mb:.1f} MB\n\nThis will take effect on the next download.",
                                  parent=download_dialog, height=250)
            download_dialog.destroy()

        ttk.Button(button_frame, text=tr("Save"), command=save_download_settings,
                   bootstyle="primary").pack(side=LEFT, padx=5)
        ttk.Button(button_frame, text=tr("Cancel"), command=download_dialog.destroy,
                   bootstyle="secondary").pack(side=LEFT, padx=5)

        download_dialog.update_idletasks()
        self.center_window(download_dialog)


def main():
    if sys.platform not in ("linux", "darwin"):
        raise SystemExit("Switch Pack Manager supports Linux and macOS only.")
    try:
        os.chdir(prepare_data(Path(__file__).resolve().parent))
        root = ttk.Window(themename="darkly")
        app = SwitchPackManagerGUI(root)
        root.mainloop()
    except (OSError, ValueError) as exc:
        raise SystemExit(f"Switch Pack Manager startup failed: {exc}")


if __name__ == '__main__':
    main()
