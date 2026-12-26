"""
editor.py - Component Editor Module
Handles all Component Editor tab logic and functionality
HATSKit Pro v2.0.2
"""
from src.i18n import tr

import ttkbootstrap as ttk
from src.safety import relative_name, confined, SafetyError, atomic_write, checked_tree
from ttkbootstrap.constants import *
import json
import fnmatch
import copy
from tkinter import messagebox
from src.repo_scan import parse_repo, scan_repo, ScanError
from src.catalog import ordered_catalog, validate_component, validate_ids
from src.dependencies import FIELDS as DEPENDENCY_FIELDS, validate_dependency_references, parse_version_rules
from src.processing import ACTIONS, validate_step
import threading
import datetime
import re
import shutil
from pathlib import Path
from tkinter import filedialog


class ComponentEditor:
    """Handles Component Editor functionality"""
    
    def __init__(self, main_gui):
        """Initialize with reference to main GUI"""
        self.gui = main_gui
        self.current_selection = None
        self.temp_asset_configs = {}  # Temporary storage for asset configs being edited
        self.selected_asset_item = None  # Track which asset pattern is selected for step editing
        self._step_values = {}

        self._scan_generation = 0
        self._scan_metadata = None
        # Connect event handlers
        self.connect_events()
        self._baseline = self._form_snapshot()
        self._selection_guard = False
    
    def connect_events(self):
        """Connect event handlers to UI elements"""
        # Listbox selection
        self.gui.editor_listbox.bind('<<TreeviewSelect>>', self.on_editor_selection_change)
        self.gui.editor_listbox.bind('<Button-1>', self.on_editor_list_click)

        # Asset pattern selection
        self.gui.editor_assets_list.bind('<<TreeviewSelect>>', self.on_asset_selection_change)

        # Search
        self.gui.editor_search.bind('<KeyRelease>', self.filter_editor_list)

        for widget in (self.gui.editor_repo, self.gui.editor_id, self.gui.editor_name,
                       self.gui.editor_description, self.gui.editor_requires, self.gui.editor_conflicts,
                       self.gui.editor_compatible_versions):
            widget.bind("<KeyRelease>", self._invalidate_repo_scan, add="+")
        for widget in (self.gui.editor_source_type, self.gui.editor_category):
            widget.bind("<<ComboboxSelected>>", self._invalidate_repo_scan, add="+")
        # Connect buttons
        self._connect_editor_buttons()
    
    def _connect_editor_buttons(self):
        """Find and connect editor tab buttons"""
        for attr, handler in (
            ("editor_add_new_button", self.add_new_component),
            ("editor_delete_button", self.delete_component),
            ("editor_edit_extras_button", self.open_component_extras_editor),
            ("editor_scan_repo_button", self.autofill_from_github_repo),
            ("editor_save_changes_button", self.save_changes),
            ("editor_load_preset_button", self.load_editor_preset),
            ("editor_save_preset_button", self.save_editor_preset),
            ("editor_delete_preset_button", self.delete_editor_preset),
            ("editor_add_step_button", self.add_step),
            ("editor_edit_step_button", self.edit_step),
            ("editor_remove_step_button", self.remove_step),
        ):
            getattr(self.gui, attr).config(command=handler)
        frame = self.gui.editor_asset_buttons_frame
        ttk.Button(frame, text=tr("+ Add"), bootstyle="success-outline", command=self.add_asset_pattern, width=10).pack(pady=2)
        ttk.Button(frame, text=tr("Edit"), bootstyle="info-outline", command=self.edit_asset_pattern, width=10).pack(pady=2)
        ttk.Button(frame, text=tr("Remove"), bootstyle="danger-outline", command=self.remove_asset_pattern, width=10).pack(pady=2)

    def _parse_github_repo(self, repo_value):
        return parse_repo(repo_value)

    def _form_snapshot(self):
        gui = self.gui
        fields = tuple(getattr(gui, "editor_" + key).get() for key in
                       ("id", "name", "category", "source_type", "repo", "url"))
        assets = [copy.deepcopy(self.temp_asset_configs.get(i, {}))
                  for i in gui.editor_assets_list.get_children()]
        steps = [copy.deepcopy(self._step_values.get(i, gui.editor_steps_list.item(i, "values")[0]))
                 for i in gui.editor_steps_list.get_children()] if fields[3] == "direct_url" else []
        return (fields, gui.editor_description.get("1.0", END), assets, steps,
                getattr(self, "_scan_metadata", None), self._dependency_snapshot())

    def _dependency_snapshot(self):
        return (self.gui.editor_requires.get(), self.gui.editor_conflicts.get(),
                self.gui.editor_compatible_versions.get("1.0", END).strip())

    def _read_dependency_rules(self, component):
        requires, conflicts, versions = self._dependency_snapshot()
        values = (
            [item.strip() for item in requires.split(",")] if requires.strip() else [],
            [item.strip() for item in conflicts.split(",")] if conflicts.strip() else [],
            parse_version_rules(versions),
        )
        for key, value in zip(DEPENDENCY_FIELDS, values):
            if value:
                component[key] = value
            else:
                component.pop(key, None)
        return component

    def confirm_leave(self):
        if self._form_snapshot() == self._baseline:
            return True
        answer = messagebox.askyesnocancel(tr("Unsaved Changes"),
            tr("Save changes before leaving? Yes: Save, No: Discard, Cancel: Stay."),
            parent=self.gui.root)
        if answer is None:
            return False
        if answer:
            return bool(self.save_changes())
        return True

    def reset_form(self):
        self.current_selection = None
        self.clear_form()
        self._baseline = self._form_snapshot()

    def _default_component_id_from_repo(self, repo_name):
        """Build a component ID candidate from a repository name."""
        comp_id = repo_name.lower().replace('-', '_').replace('.', '_')
        comp_id = re.sub(r"[^a-z0-9_]+", "_", comp_id)
        comp_id = re.sub(r"_+", "_", comp_id).strip('_')
        return comp_id or repo_name.lower()

    def _scan_snapshot(self):
        return (self.current_selection, self.gui.editor_source_type.get(),
                self.gui.editor_repo.get(), self.gui.editor_id.get(),
                self.gui.editor_name.get(), self.gui.editor_category.get(),
                self.gui.editor_description.get("1.0", END), self._dependency_snapshot(),
                tuple(self.gui.editor_assets_list.get_children()),
                json.dumps(self.temp_asset_configs, sort_keys=True),
                tuple(str(self.gui.editor_steps_list.item(i, "values"))
                      for i in self.gui.editor_steps_list.get_children()))

    def _invalidate_repo_scan(self, event=None):
        self._scan_generation += 1

    def autofill_from_github_repo(self):
        """Read metadata and let the user explicitly select literal assets."""
        if self.gui.editor_source_type.get() != 'github_release':
            self.gui.show_custom_info("Scan Repo", "Set Source Type to github_release first.")
            return
        repo = self._parse_github_repo(self.gui.editor_repo.get())
        if not repo:
            self.gui.show_custom_info("Invalid Repository", "Enter a GitHub repository as owner/repo or a full github.com URL.")
            return
        self._invalidate_repo_scan()
        generation, snapshot = self._scan_generation, self._scan_snapshot()
        token = getattr(self.gui, "github_token", "").strip()
        self.gui.editor_scan_repo_button.config(state=DISABLED)
        threading.Thread(target=self._worker_autofill_from_github_repo,
                         args=(repo, token, generation, snapshot), daemon=True).start()

    def _worker_autofill_from_github_repo(self, repo, token, generation, snapshot):
        try:
            result = scan_repo(repo, token)
            self.gui.post_ui(0, lambda: self._finish_repo_scan(generation, snapshot, result))
        except ScanError as exc:
            message = str(exc)
            self.gui.post_ui(0, lambda: self._finish_repo_scan(generation, snapshot, None, message))
        except Exception:
            self.gui.post_ui(0, lambda: self._finish_repo_scan(generation, snapshot, None,
                             "GitHub repository or release could not be read."))

    def _finish_repo_scan(self, generation, snapshot, result, error=None):
        self.gui.editor_scan_repo_button.config(state=NORMAL)
        if generation != self._scan_generation or snapshot != self._scan_snapshot():
            return
        if error:
            self.gui.show_custom_info("Scan Failed", error)
            return
        dialog = ttk.Toplevel(self.gui.root)
        dialog.title(tr("Repo Scanned"))
        dialog.geometry("650x450")
        dialog.transient(self.gui.root)
        dialog.grab_set()
        frame = ttk.Frame(dialog, padding=12)
        frame.pack(fill=BOTH, expand=True)
        ttk.Label(frame, text=result.repo).pack(anchor=W)
        ttk.Label(frame, text=tr("Latest published release") + ": " +
                  (result.tag + " / " + result.published if result.tag else tr("No published release"))).pack(anchor=W)
        ttk.Label(frame, text=tr("Select assets to add. Existing fields and asset steps are preserved."),
                  wraplength=610).pack(anchor=W, pady=8)
        tree = ttk.Treeview(frame, columns=("asset",), show="headings", selectmode="extended")
        tree.heading("asset", text=tr("Asset filename"))
        tree.pack(fill=BOTH, expand=True)
        ttk.Label(frame, text=tr("Review processing steps before building.")).pack(anchor=W)
        existing = {str(v.get("pattern", "")).casefold() for v in self.temp_asset_configs.values()}
        for index, name in enumerate(result.assets):
            if not any(fnmatch.fnmatchcase(name.casefold(), pattern) for pattern in existing):
                tree.insert("", END, iid=str(index), values=(name,))
        if result.omitted:
            ttk.Label(frame, text=tr("Unsafe, ambiguous or excess asset names omitted: {count}").format(count=result.omitted)).pack(anchor=W)
        def apply():
            if generation != self._scan_generation or snapshot != self._scan_snapshot():
                dialog.destroy()
                return
            self._apply_github_repo_autofill(result, [result.assets[int(i)] for i in tree.selection()])
            dialog.destroy()
        ttk.Button(frame, text=tr("Apply selected assets and metadata"), command=apply).pack(side=LEFT, pady=8)
        ttk.Button(frame, text=tr("Cancel"), command=dialog.destroy).pack(side=RIGHT, pady=8)

    def _apply_github_repo_autofill(self, result, selected_assets):
        if result.tag:
            self._scan_metadata = (result.repo.casefold(), result.tag, result.published)
        if not self.gui.editor_id.get().strip():
            comp_id = self._default_component_id_from_repo(result.name)
            if comp_id in self.gui.components_data:
                comp_id = self._default_component_id_from_repo(result.repo.split("/")[0] + "_" + result.name)
            if comp_id not in self.gui.components_data:
                self.gui.editor_id.insert(0, comp_id)
        if not self.gui.editor_name.get().strip():
            self.gui.editor_name.insert(0, result.name)
        if result.description and not self.gui.editor_description.get("1.0", END).strip():
            self.gui.editor_description.insert("1.0", result.description)
        existing = {str(v.get("pattern", "")).casefold() for v in self.temp_asset_configs.values()}
        for name in selected_assets:
            if name in result.assets and not any(fnmatch.fnmatchcase(name.casefold(), pattern) for pattern in existing):
                item = self.gui.editor_assets_list.insert("", END, values=(name,))
                self.temp_asset_configs[item] = {"pattern": name, "processing_steps": []}
                existing.add(name.casefold())

    # ==================== Component Extras Editor ====================

    def open_component_extras_editor(self):
        """Open the component-owned extras editor for the selected component."""
        comp_id = self.current_selection
        if not comp_id:
            self.gui.show_custom_info(
                "No Component",
                "Please save or select a component before editing extras.",
                width=450,
                height=200
            )
            return

        comp_data = copy.deepcopy(self.gui.components_data.get(comp_id))
        if not comp_data:
            self.gui.show_custom_info("No Component", "Selected component was not found.", width=400)
            return

        try:
            owner = relative_name(comp_id)
            if "/" in owner:
                raise SafetyError("Invalid component ID.")
            extras_dir = confined(Path.cwd(), "assets/component_extras/" + owner)
            extras_dir.mkdir(parents=True, exist_ok=True)
        except (OSError, ValueError) as exc:
            self.gui.show_custom_info("Extra refused", str(exc))
            return

        dialog = ttk.Toplevel(self.gui.root)
        dialog.title(tr(f"Component Extras - {comp_data.get('name', comp_id)}"))
        dialog.geometry(f"{min(1080, max(760, self.gui.root.winfo_screenwidth()-100))}x{min(620, max(460, self.gui.root.winfo_screenheight()-100))}")
        dialog.minsize(720, 440)
        dialog.transient(self.gui.root)
        dialog.grab_set()

        root_frame = ttk.Frame(dialog, padding=12)
        root_frame.pack(fill=BOTH, expand=True)

        header = ttk.Frame(root_frame)
        header.pack(fill=X, pady=(0, 8))
        ttk.Label(header, text=comp_data.get('name', comp_id), font=('TkDefaultFont', 10, 'bold')).pack(side=LEFT)
        extras_status = ttk.Label(header, text="", bootstyle="secondary")
        extras_status.pack(side=LEFT, padx=(10, 0))

        body = ttk.Frame(root_frame)
        body.pack(fill=BOTH, expand=True)

        list_frame = ttk.Frame(body)
        list_frame.pack(side=LEFT, fill=BOTH, expand=True)

        scroll = ttk.Scrollbar(list_frame, orient=VERTICAL, bootstyle="primary-round")
        scroll.pack(side=RIGHT, fill=Y)

        extras_tree = ttk.Treeview(
            list_frame,
            columns=('enabled', 'type', 'target', 'source'),
            show='headings',
            yscrollcommand=scroll.set,
            selectmode='browse',
            bootstyle="primary"
        )
        extras_tree.heading('enabled', text=tr('On'), anchor=CENTER)
        extras_tree.heading('type', text=tr('Type'), anchor=CENTER)
        extras_tree.heading('target', text=tr('Target Path'), anchor=W)
        extras_tree.heading('source', text=tr('Source'), anchor=W)
        extras_tree.column('enabled', width=45, minwidth=40, anchor=CENTER, stretch=False)
        extras_tree.column('type', width=70, minwidth=60, anchor=CENTER, stretch=False)
        extras_tree.column('target', width=280, minwidth=160)
        extras_tree.column('source', width=360, minwidth=200)
        extras_tree.pack(side=LEFT, fill=BOTH, expand=True)
        scroll.config(command=extras_tree.yview)

        button_frame = ttk.Frame(body)
        button_frame.pack(side=RIGHT, fill=Y, padx=(12, 0))
        button_frame.configure(width=170)
        button_frame.pack_propagate(False)

        def normalize_target(target):
            try:
                return relative_name(target.strip())
            except ValueError:
                return None

        def default_source_for(target):
            return confined(extras_dir, target)

        def source_for(extra, target):
            value = extra.get("source")
            if not value:
                return default_source_for(target)
            name = relative_name(value)
            prefix = f"assets/component_extras/{owner}/"
            # New extras use a catalog-relative path, never an arbitrary local file.
            if not name.startswith(prefix):
                raise SafetyError("Source must be owned by this component.")
            return confined(Path.cwd(), name)

        def is_text_target(path):
            return Path(path).suffix.lower() in {
                '.ini', '.txt', '.config', '.cfg', '.json', '.xml', '.md',
                '.lst', '.conf', '.properties', '.log'
            }

        def get_extras():
            return comp_data.setdefault('component_extras', [])

        def selected_index():
            selected = extras_tree.selection()
            if not selected:
                return None
            return int(selected[0])

        def refresh_list():
            for item in extras_tree.get_children():
                extras_tree.delete(item)

            extras = get_extras()
            for idx, extra in enumerate(extras):
                enabled = "[x]" if extra.get('enabled', True) else "[ ]"
                extra_type = extra.get('type', 'file')
                target = extra.get('target', '')
                source = extra.get('source', '')
                extras_tree.insert('', END, iid=str(idx), values=(enabled, extra_type, target, source))

            extras_status.config(text=tr(f"{len(extras)} extras"))
            if hasattr(self.gui, 'editor_extras_info'):
                self.gui.editor_extras_info.config(text=tr(f"{len(extras)} extras"))

        def persist():
            candidate = dict(self.gui.components_data)
            candidate[comp_id] = copy.deepcopy(comp_data)
            if not self.gui.save_components_file(candidate):
                comp_data.clear()
                comp_data.update(copy.deepcopy(self.gui.components_data[comp_id]))
                refresh_list()
                return False
            refresh_list()
            return True

        def prompt_target(title, default_value="", label="Target path inside pack:", allow_empty=False):
            prompt = ttk.Toplevel(dialog)
            prompt.title(title)
            prompt.geometry("560x210")
            prompt.transient(dialog)
            prompt.grab_set()

            frame = ttk.Frame(prompt, padding=18)
            frame.pack(fill=BOTH, expand=True)
            ttk.Label(frame, text=label, font=('TkDefaultFont', 9, 'bold')).pack(anchor=W)
            entry = ttk.Entry(frame)
            entry.pack(fill=X, pady=(6, 10))
            entry.insert(0, default_value)
            entry.focus_set()

            if label.startswith("Target folder"):
                ttk.Label(
                    frame,
                    text=tr("The selected file name will be kept automatically."),
                    font=('TkDefaultFont', 8),
                    foreground='gray'
                ).pack(anchor=W, pady=(0, 8))

            result = {'target': None}

            def accept():
                raw_target = entry.get().strip()
                if allow_empty and raw_target in ("", "/", "\\"):
                    result['target'] = ""
                    prompt.destroy()
                    return

                target = normalize_target(raw_target)
                if not target:
                    self.gui.show_custom_info("Invalid Target", "Enter a relative pack path.", parent=prompt)
                    return
                result['target'] = target
                prompt.destroy()

            buttons = ttk.Frame(frame)
            buttons.pack(fill=X)
            ttk.Button(buttons, text=tr("OK"), bootstyle="primary", command=accept).pack(side=RIGHT, padx=4)
            ttk.Button(buttons, text=tr("Cancel"), bootstyle="secondary", command=prompt.destroy).pack(side=RIGHT, padx=4)
            prompt.bind('<Return>', lambda _event: accept())
            self.gui.center_window(prompt)
            prompt.wait_window()
            return result['target']

        def prompt_target_folder(title, default_value=""):
            target = prompt_target(title, default_value, label=tr("Target folder inside pack:"), allow_empty=True)
            if target is None:
                return None
            if target == "":
                return ""
            return target.rstrip('/') + '/'

        def edit_target_path():
            idx = selected_index()
            if idx is None:
                self.gui.show_custom_info("No Selection", "Please select an extra to edit.", parent=dialog)
                return

            extras = get_extras()
            extra = extras[idx]
            old_target = extra.get('target', '')
            new_target = prompt_target("Edit Target Path", old_target)
            if new_target is None or new_target == old_target:
                return

            try:
                source_path = source_for(extra, old_target)
                new_source_path = default_source_for(new_target)
            except (OSError, ValueError) as exc:
                self.gui.show_custom_info("Extra refused", str(exc), parent=dialog)
                return
            moved_source = False

            try:
                source_path.resolve().relative_to(extras_dir.resolve())
                source_is_component_owned = True
            except ValueError:
                source_is_component_owned = False

            if source_is_component_owned and source_path.exists() and not new_source_path.exists():
                new_source_path.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(source_path), str(new_source_path))
                moved_source = True

            extra['target'] = new_target
            extra['type'] = "text" if is_text_target(new_target) else "file"
            if moved_source:
                extra['source'] = new_source_path.relative_to(Path.cwd()).as_posix()

            if not persist():
                if moved_source:
                    shutil.move(str(new_source_path), str(source_path))
                return

            if source_is_component_owned and source_path.exists() and new_source_path.exists():
                self.gui.show_custom_info(
                    "Target Path Updated",
                    "The target path was updated, but the source file was not moved because a file already exists at the new component extras path.",
                    parent=dialog,
                    width=560,
                    height=220
                )

        def edit_text_extra(existing_index):
            extras = get_extras()
            extra = extras[existing_index]
            target = extra.get('target', '')
            if not target:
                return

            try:
                source_path = source_for(extra, target)
            except (OSError, ValueError) as exc:
                self.gui.show_custom_info("Extra refused", str(exc), parent=dialog)
                return
            source_path.parent.mkdir(parents=True, exist_ok=True)
            content = ""
            if source_path.exists():
                try:
                    content = source_path.read_text(encoding='utf-8')
                except UnicodeDecodeError:
                    self.gui.show_custom_info(
                        "Encoding Error",
                        "This text extra is not valid UTF-8.",
                        parent=dialog,
                        width=450,
                        height=200
                    )
                    return

            editor = ttk.Toplevel(dialog)
            editor.title(tr(f"Edit Text Extra - {target}"))
            editor.geometry("820x620")
            editor.transient(dialog)
            editor.grab_set()

            frame = ttk.Frame(editor, padding=10)
            frame.pack(fill=BOTH, expand=True)
            ttk.Label(frame, text=target, font=('TkDefaultFont', 9, 'bold')).pack(anchor=W, pady=(0, 6))

            text_frame = ttk.Frame(frame)
            text_frame.pack(fill=BOTH, expand=True)
            text_scroll = ttk.Scrollbar(text_frame, orient=VERTICAL, bootstyle="primary-round")
            text_scroll.pack(side=RIGHT, fill=Y)
            text_widget = ttk.Text(text_frame, wrap='none', undo=True, yscrollcommand=text_scroll.set)
            text_widget.pack(side=LEFT, fill=BOTH, expand=True)
            text_scroll.config(command=text_widget.yview)
            text_widget.insert('1.0', content)

            buttons = ttk.Frame(frame)
            buttons.pack(fill=X, pady=(10, 0))

            def save_text():
                new_content = text_widget.get('1.0', END)
                if new_content.endswith('\n'):
                    new_content = new_content[:-1]
                previous = source_path.read_bytes() if source_path.exists() else None
                try:
                    atomic_write(source_path, new_content.encode('utf-8'))
                except (OSError, ValueError) as exc:
                    self.gui.show_custom_info('Error', str(exc), parent=editor)
                    return

                new_extra = {
                    **extra,
                    "type": "text",
                    "target": target,
                    "source": source_path.relative_to(Path.cwd()).as_posix(),
                    "enabled": extra.get('enabled', True),
                    "overwrite": extra.get('overwrite', True)
                }
                extras[existing_index] = new_extra
                if not persist():
                    if previous is None:
                        source_path.unlink(missing_ok=True)
                    else:
                        atomic_write(source_path, previous)
                    return
                editor.destroy()

            ttk.Button(buttons, text=tr("Save Text"), bootstyle="success", command=save_text).pack(side=RIGHT, padx=4)
            ttk.Button(buttons, text=tr("Cancel"), bootstyle="secondary", command=editor.destroy).pack(side=RIGHT, padx=4)
            self.gui.center_window(editor)

        def add_file_extra(existing_index=None):
            extras = get_extras()
            extra = extras[existing_index] if existing_index is not None else None
            picked = filedialog.askopenfilename(
                title=tr("Select extra file"),
                parent=dialog,
                filetypes=[("All files", "*.*")]
            )
            if not picked:
                return

            picked_name = Path(picked).name
            default_folder = ""
            if extra and extra.get('target'):
                target_path = Path(extra.get('target').replace('\\', '/'))
                default_folder = str(target_path.parent).replace('\\', '/')
                if default_folder == ".":
                    default_folder = ""
            target_folder = prompt_target_folder("Replace File Extra" if extra else "Add File Extra", default_folder)
            if target_folder is None:
                return
            target = f"{target_folder}{picked_name}"

            dest = default_source_for(target)
            dest.parent.mkdir(parents=True, exist_ok=True)
            previous = dest.read_bytes() if dest.exists() else None
            try:
                atomic_write(dest, Path(picked).read_bytes())
            except (OSError, ValueError) as exc:
                self.gui.show_custom_info("Error", str(exc), parent=dialog)
                return

            new_extra = {
                **(extra or {}),
                "type": "text" if is_text_target(target) else "file",
                "target": target,
                "source": dest.relative_to(Path.cwd()).as_posix(),
                "enabled": extra.get('enabled', True) if extra else True,
                "overwrite": extra.get('overwrite', True) if extra else True
            }
            if existing_index is None:
                extras.append(new_extra)
            else:
                extras[existing_index] = new_extra
            if not persist():
                if previous is None:
                    dest.unlink(missing_ok=True)
                else:
                    atomic_write(dest, previous)

        def scan_extras_folder():
            extras = get_extras()
            existing_by_target = {
                extra.get('target'): extra
                for extra in extras
                if extra.get('target')
            }

            try:
                files = sorted(checked_tree(extras_dir))
            except (OSError, ValueError) as exc:
                self.gui.show_custom_info("Scan refused", str(exc), parent=dialog)
                return
            if not files:
                self.gui.show_custom_info(
                    "No Files Found",
                    f"No files found in:\n{extras_dir}",
                    parent=dialog,
                    width=500,
                    height=220
                )
                return

            added = 0
            updated = 0
            for path in files:
                target = str(path.relative_to(extras_dir)).replace('\\', '/')
                source = path.relative_to(Path.cwd()).as_posix()
                extra_type = "text" if is_text_target(target) else "file"

                if target in existing_by_target:
                    existing_by_target[target].update({
                        "type": extra_type,
                        "source": source
                    })
                    updated += 1
                else:
                    extras.append({
                        "type": extra_type,
                        "target": target,
                        "source": source,
                        "enabled": True,
                        "overwrite": True
                    })
                    added += 1

            if not persist():
                return
            self.gui.show_custom_info(
                "Scan Complete",
                f"Scanned:\n{extras_dir}\n\nAdded: {added}\nUpdated: {updated}",
                parent=dialog,
                width=520,
                height=260
            )

        def edit_selected():
            idx = selected_index()
            if idx is None:
                self.gui.show_custom_info("No Selection", "Please select an extra to edit.", parent=dialog)
                return
            extra = get_extras()[idx]
            if extra.get('type') == 'text':
                edit_text_extra(idx)
            else:
                add_file_extra(idx)

        def toggle_selected():
            idx = selected_index()
            if idx is None:
                self.gui.show_custom_info("No Selection", "Please select an extra to toggle.", parent=dialog)
                return
            extras = get_extras()
            extras[idx]['enabled'] = not extras[idx].get('enabled', True)
            persist()

        def remove_selected():
            idx = selected_index()
            if idx is None:
                self.gui.show_custom_info("No Selection", "Please select an extra to remove.", parent=dialog)
                return
            extra = get_extras()[idx]
            if not self.gui.show_custom_confirm(
                "Remove Extra",
                f"Remove this component extra?\n\n{extra.get('target', '')}",
                yes_text=tr("Remove"),
                style="danger",
                width=500,
                height=240
            ):
                return
            del get_extras()[idx]
            persist()

        ttk.Button(button_frame, text=tr("Add File"), bootstyle="success-outline", command=lambda: add_file_extra()).pack(fill=X, pady=3)
        ttk.Button(button_frame, text=tr("Scan Folder"), bootstyle="primary", command=scan_extras_folder).pack(fill=X, pady=3)
        ttk.Button(button_frame, text=tr("Edit"), bootstyle="info-outline", command=edit_selected).pack(fill=X, pady=3)
        ttk.Button(button_frame, text=tr("Edit Target Path"), bootstyle="info-outline", command=edit_target_path).pack(fill=X, pady=3)
        ttk.Button(button_frame, text=tr("Enable/Disable"), bootstyle="warning-outline", command=toggle_selected).pack(fill=X, pady=3)
        ttk.Button(button_frame, text=tr("Remove"), bootstyle="danger-outline", command=remove_selected).pack(fill=X, pady=3)
        ttk.Button(button_frame, text=tr("Close"), bootstyle="secondary", command=dialog.destroy).pack(side=BOTTOM, fill=X, pady=3)

        extras_tree.bind('<Double-Button-1>', lambda _event: edit_selected())
        refresh_list()
        self.gui.center_window(dialog)
    
    def populate_editor_list(self):
        """Populate editor component list"""
        for item in self.gui.editor_listbox.get_children():
            self.gui.editor_listbox.delete(item)
        
        self.filter_editor_list()

    def filter_editor_list(self, event=None):
        """Filter the editor list based on the search term."""
        search_term = self.gui.editor_search.get().lower()
        
        # Remember selection
        selected_id = self.current_selection

        # Clear list
        for item in self.gui.editor_listbox.get_children():
            self.gui.editor_listbox.delete(item)

        # Re-populate with filtered items
        for comp_id, comp_data in ordered_catalog(self.gui.components_data).items():
            name = comp_data.get('name', comp_id).lower()
            if search_term and search_term not in name:
                continue
            
            checked = "[x]" if comp_id in self.gui.editor_preset_components else "[ ]"
            display_name = comp_data.get('name', comp_id)
            if comp_data.get('component_extras'):
                display_name = f"{display_name}  [extras]"
            self.gui.editor_listbox.insert('', END, iid=comp_id,
                                           values=(checked, display_name))

        # Re-apply selection
        if selected_id and self.gui.editor_listbox.exists(selected_id):
            self.gui.editor_listbox.selection_set(selected_id)
            self.gui.editor_listbox.focus(selected_id)
            self.gui.editor_listbox.see(selected_id)

    def on_editor_selection_change(self, event):
        """Load selected component data into editor form"""
        selected = self.gui.editor_listbox.selection()
        if self._selection_guard or not selected:
            return
        comp_id = selected[0]
        if comp_id == self.current_selection:
            return
        old_id = self.current_selection
        self._selection_guard = True
        try:
            leave = self.confirm_leave()
        finally:
            self._selection_guard = False
        if not leave:
            if old_id and self.gui.editor_listbox.exists(old_id):
                self.gui.editor_listbox.selection_set(old_id)
            else:
                self.gui.editor_listbox.selection_remove(selected)
            return
        self.current_selection = comp_id
        self.load_component_to_form(comp_id)

    def on_editor_list_click(self, event):
        """Toggle preset inclusion when clicking the checkbox column."""
        region = self.gui.editor_listbox.identify_region(event.x, event.y)
        column = self.gui.editor_listbox.identify_column(event.x)
        item = self.gui.editor_listbox.identify_row(event.y)

        if region != "cell" or column != "#1" or not item:
            return

        if item in self.gui.editor_preset_components:
            self.gui.editor_preset_components.remove(item)
        else:
            self.gui.editor_preset_components.add(item)

        values = list(self.gui.editor_listbox.item(item, 'values'))
        if values:
            values[0] = "[x]" if item in self.gui.editor_preset_components else "[ ]"
            self.gui.editor_listbox.item(item, values=values)

        return "break"

    def load_editor_preset(self):
        """Load a named preset into the editor checkbox column."""
        preset_name = self.gui.editor_preset_dropdown.get().strip()
        if not preset_name:
            self.gui.show_custom_info("No Preset", "Please select a preset to load.")
            return

        preset = self.gui.presets_data.get(preset_name)
        if not preset:
            self.gui.show_custom_info("Preset Not Found", f"Preset '{preset_name}' was not found.")
            return

        self.gui.current_editor_preset = preset_name
        self.gui.editor_preset_components = set(preset.get('components', []))
        self.gui.editor_preset_name.delete(0, END)
        self.gui.editor_preset_name.insert(0, preset_name)
        self.filter_editor_list()

    def save_editor_preset(self):
        """Save checked components as a named preset."""
        preset_name = self.gui.editor_preset_name.get().strip()
        if not preset_name:
            preset_name = self.gui.editor_preset_dropdown.get().strip()

        if not preset_name:
            self.gui.show_custom_info("Preset Name Required", "Please enter a preset name.")
            return

        selected_components = sorted([
            comp_id for comp_id in self.gui.editor_preset_components
            if comp_id in self.gui.components_data
        ])
        if not selected_components:
            self.gui.show_custom_info("No Components", "Please check at least one component for this preset.")
            return

        now = datetime.datetime.now(datetime.timezone.utc).isoformat()
        existing = self.gui.presets_data.get(preset_name, {})
        self.gui.presets_data[preset_name] = {
            "components": selected_components,
            "manual_versions": existing.get("manual_versions", {}),
            "created_at": existing.get("created_at", now),
            "updated_at": now
        }
        self.gui.save_presets_file()
        self.gui.current_editor_preset = preset_name
        self.gui.refresh_preset_controls()
        self.gui.editor_preset_dropdown.set(preset_name)
        if hasattr(self.gui, 'builder_preset_dropdown'):
            self.gui.builder_preset_dropdown.set(preset_name)
        self.gui.show_custom_info("Preset Saved", f"Preset '{preset_name}' saved with {len(selected_components)} components.")

    def delete_editor_preset(self):
        """Delete a named preset from presets.json."""
        preset_name = self.gui.editor_preset_dropdown.get().strip()
        if not preset_name:
            self.gui.show_custom_info("No Preset", "Please select a preset to delete.")
            return

        if preset_name not in self.gui.presets_data:
            self.gui.show_custom_info("Preset Not Found", f"Preset '{preset_name}' was not found.")
            return

        if not self.gui.show_custom_confirm("Delete Preset",
                                            f"Delete preset '{preset_name}'?",
                                            yes_text=tr("Delete"),
                                            style="danger"):
            return

        del self.gui.presets_data[preset_name]
        self.gui.save_presets_file()
        self.gui.refresh_preset_controls()
        self.gui.editor_preset_dropdown.set('')
        self.gui.editor_preset_name.delete(0, END)
        if hasattr(self.gui, 'builder_preset_dropdown') and self.gui.builder_preset_dropdown.get() == preset_name:
            self.gui.builder_preset_dropdown.set('')

        if self.gui.current_editor_preset == preset_name:
            self.gui.current_editor_preset = None
            self.gui.editor_preset_components = set(self.gui.components_data.keys())
            self.filter_editor_list()

        self.gui.show_custom_info("Preset Deleted", f"Preset '{preset_name}' has been deleted.")

    def load_component_to_form(self, comp_id):
        """Load a component's data into the editor form."""
        self.clear_form()
        comp_data = self.gui.components_data.get(comp_id, {})
        self.gui.editor_requires.insert(0, ", ".join(comp_data.get("requires", [])))
        self.gui.editor_conflicts.insert(0, ", ".join(comp_data.get("conflicts", [])))
        if comp_data.get("compatible_versions"):
            self.gui.editor_compatible_versions.insert("1.0", json.dumps(comp_data["compatible_versions"], ensure_ascii=False))


        # Populate form fields
        self.gui.editor_id.config(state=NORMAL)
        self.gui.editor_id.delete(0, END)
        self.gui.editor_id.insert(0, comp_id)
        self.gui.editor_id.config(state=DISABLED) # ID is not editable once loaded

        self.gui.editor_name.delete(0, END)
        self.gui.editor_name.insert(0, comp_data.get('name', ''))

        self.gui.editor_category.set(comp_data.get('category', ''))

        if hasattr(self.gui, 'editor_extras_info'):
            extras_count = len(comp_data.get('component_extras', []))
            self.gui.editor_extras_info.config(text=tr(f"{extras_count} extras"))

        # Enhanced description handling - supports both dict and string formats
        self.gui.editor_description.delete('1.0', END)
        desc_obj = comp_data.get('description', comp_data.get('descriptions', ''))
        if isinstance(desc_obj, dict):
            # Handle nested dict structures like {'descriptions': {'en': 'text'}} or {'en': 'text'}
            if 'descriptions' in desc_obj and isinstance(desc_obj['descriptions'], dict):
                desc = desc_obj['descriptions'].get('en', json.dumps(desc_obj, indent=2))
            else:
                desc = desc_obj.get('en', json.dumps(desc_obj, indent=2))
        else:
            desc = str(desc_obj) if desc_obj else ''
        self.gui.editor_description.insert('1.0', desc)

        # Set source type and trigger dynamic field visibility
        source_type = comp_data.get('source_type', 'github_release')
        self.gui.editor_source_type.set(source_type)

        # Trigger the event to show the correct fields
        self.gui.editor_source_type.event_generate('<<ComboboxSelected>>')

        # Populate source fields based on type
        if source_type == 'direct_url':
            self.gui.editor_url.delete(0, END)
            self.gui.editor_url.insert(0, comp_data.get('repo', ''))

            # Load processing steps for direct_url
            self.gui.editor_steps_info.config(text=tr("(direct URL)"))
            steps = (comp_data.get("asset_patterns") or [{}])[0].get("processing_steps", [])
            for step in steps:
                action = step.get('action', 'N/A')
                details = ', '.join([f"{k}='{v}'" for k, v in step.items() if k != 'action'])
                display = f"{action}: {details}" if details else action
                item = self.gui.editor_steps_list.insert('', END, values=(display,))
                self._step_values[item] = copy.deepcopy(step)
        else:  # github_release
            self.gui.editor_repo.delete(0, END)
            self.gui.editor_repo.insert(0, comp_data.get('repo', ''))

            self.temp_asset_configs.clear()
            for asset_config in comp_data.get('asset_patterns', []):
                pattern = asset_config.get('pattern', '')
                item_id = self.gui.editor_assets_list.insert('', END, values=(pattern,))
                self.temp_asset_configs[item_id] = copy.deepcopy(asset_config)
        self._baseline = self._form_snapshot()

    def on_asset_selection_change(self, event):
        """Handle asset pattern selection and load its processing steps"""
        if self.gui.editor_source_type.get() == "direct_url":
            return
        selected = self.gui.editor_assets_list.selection()
        if not selected:
            self.selected_asset_item = None
            self.clear_steps_list()
            self.gui.editor_steps_info.config(text=tr("(no asset selected)"))
            return

        item_id = selected[0]
        self.selected_asset_item = item_id

        # Get the asset config from temp storage
        if item_id in self.temp_asset_configs:
            asset_config = self.temp_asset_configs[item_id]
            pattern = asset_config.get('pattern', 'Unknown')
            self.gui.editor_steps_info.config(text=tr(f"{pattern}"))

            # Load processing steps
            self.clear_steps_list()
            steps = asset_config.get('processing_steps', [])
            for step in steps:
                action = step.get('action', 'N/A')
                details = ', '.join([f"{k}='{v}'" for k, v in step.items() if k != 'action'])
                display = f"{action}: {details}" if details else action
                item = self.gui.editor_steps_list.insert('', END, values=(display,))
                self._step_values[item] = copy.deepcopy(step)

    def clear_steps_list(self):
        """Clear the processing steps list"""
        self._step_values.clear()
        for item in self.gui.editor_steps_list.get_children():
            self.gui.editor_steps_list.delete(item)

    def clear_form(self):
        """Clear all fields in the editor form."""
        self._invalidate_repo_scan()
        self._scan_metadata = None
        self.gui.editor_id.config(state=NORMAL)
        self.gui.editor_id.delete(0, END)
        self.gui.editor_name.delete(0, END)
        self.gui.editor_category.set('')
        self.gui.editor_description.delete('1.0', END)
        self.gui.editor_requires.delete(0, END)
        self.gui.editor_conflicts.delete(0, END)
        self.gui.editor_compatible_versions.delete('1.0', END)
        self.gui.editor_source_type.set('')
        self.gui.editor_repo.delete(0, END)
        self.gui.editor_pattern.delete(0, END)
        self.gui.editor_url.delete(0, END)
        for item in self.gui.editor_assets_list.get_children():
            self.gui.editor_assets_list.delete(item)
        self.temp_asset_configs.clear()
        self.selected_asset_item = None
        self.clear_steps_list()
        self.gui.editor_steps_info.config(text=tr("(no asset selected)"))
        if hasattr(self.gui, 'editor_extras_info'):
            self.gui.editor_extras_info.config(text=tr("0 extras"))

    def add_new_component(self):
        """Add new component with proper initialization"""
        if not self.confirm_leave():
            return

        self.current_selection = None
        if self.gui.editor_listbox.selection():
            self.gui.editor_listbox.selection_remove(self.gui.editor_listbox.selection())

        self.clear_form()
        self.gui.editor_id.config(state=NORMAL)

        # Set default values for new component
        self.gui.editor_source_type.set('github_release')
        self.gui.editor_source_type.event_generate('<<ComboboxSelected>>')

        self._baseline = self._form_snapshot()
        self.gui.editor_id.focus_set()
        self.gui.show_custom_info("Add New Component",
                                 "Form cleared. Enter a unique Component ID and fill in the details, then click 'Save Changes'.",
                                 width=450)
    
    def delete_component(self):
        """Delete selected component"""
        if not self.current_selection:
            self.gui.show_custom_info("No Selection", "Please select a component to delete.")
            return
        
        if not self.confirm_leave():
            return
        comp_name = self.gui.components_data[self.current_selection].get('name', self.current_selection)
        if not self.gui.show_custom_confirm("Confirm Delete", f"Are you sure you want to permanently delete '{comp_name}'?",
                                            yes_text=tr("Delete"), style="danger"):
            return

        # Delete from data
        candidate = dict(self.gui.components_data)
        del candidate[self.current_selection]
        if not self.gui.save_components_file(candidate):
            return

        # Refresh UI
        self.reset_form()
        self.gui.reload_components(show_info=False) # Reload all lists
        self.gui.show_custom_info("Deleted", f"'{comp_name}' has been deleted.")
    
    def save_changes(self):
        """Save component changes with enhanced validation"""
        comp_id_entry = self.gui.editor_id
        comp_id = comp_id_entry.get().strip()
        try:
            if "/" in relative_name(comp_id):
                raise SafetyError("Component ID must be a single name.")
        except ValueError:
            self.gui.show_custom_info("Invalid component ID", "Use a simple non-empty ID without path separators.")
            return
        is_new_component = self.current_selection is None

        # Validation: Component ID
        if not comp_id:
            self.gui.show_custom_info("Validation Error", "Component ID cannot be empty.")
            comp_id_entry.config(state=DISABLED if not is_new_component else NORMAL)
            return

        # Validation: Component ID format (no spaces, alphanumeric with underscores/hyphens)
        if not comp_id.replace('_', '').replace('-', '').isalnum():
            self.gui.show_custom_info("Validation Error",
                                     "Component ID must contain only letters, numbers, underscores, and hyphens.",
                                     width=450)
            comp_id_entry.config(state=DISABLED if not is_new_component else NORMAL)
            return

        # If it's a new component, check if ID already exists
        if any(k.casefold() == comp_id.casefold() and k != self.current_selection for k in self.gui.components_data):
            self.gui.show_custom_info("Validation Error",
                                     f"Component ID '{comp_id}' already exists. Please choose a unique ID.",
                                     width=450)
            return

        # Validation: Component name
        comp_name = self.gui.editor_name.get().strip()
        if not comp_name:
            self.gui.show_custom_info("Validation Error", "Component name cannot be empty.")
            comp_id_entry.config(state=DISABLED if not is_new_component else NORMAL)
            return

        # Validation: Category
        category = self.gui.editor_category.get()
        if not category:
            self.gui.show_custom_info("Validation Error", "Please select a category.")
            comp_id_entry.config(state=DISABLED if not is_new_component else NORMAL)
            return

        source_type = self.gui.editor_source_type.get()

        # Validation: Source type
        if not source_type:
            self.gui.show_custom_info("Validation Error", "Please select a source type.")
            comp_id_entry.config(state=DISABLED if not is_new_component else NORMAL)
            return

        # Validation: Source-specific fields
        if source_type == 'direct_url':
            url = self.gui.editor_url.get().strip()
            if not url:
                self.gui.show_custom_info("Validation Error", "Direct URL cannot be empty.")
                comp_id_entry.config(state=DISABLED if not is_new_component else NORMAL)
                return
            repo_value = url

            extracted_version = "N/A"  # A direct URL does not attest a release tag.
        else:  # github_release
            repo = self._parse_github_repo(self.gui.editor_repo.get())
            if not repo:
                self.gui.show_custom_info("Validation Error",
                                          "Repository must be owner/repo or a full GitHub repository URL.",
                                          width=460)
                comp_id_entry.config(state=DISABLED if not is_new_component else NORMAL)
                return
            if not self.gui.editor_assets_list.get_children():
                self.gui.show_custom_info("Missing Asset Pattern",
                                          "Please add at least one asset pattern.")
                comp_id_entry.config(state=DISABLED if not is_new_component else NORMAL)
                return
            repo_value = repo
            extracted_version = None

        # Collect data from form
        # Preserve existing asset_info or create new one
        existing_component_data = self.gui.components_data.get(self.current_selection or comp_id, {})
        existing_asset_info = copy.deepcopy(existing_component_data.get('asset_info', {}))

        if repo_value != existing_component_data.get("repo") or source_type != existing_component_data.get("source_type"):
            for key in ("version", "available_version", "available_published", "last_download"):
                existing_asset_info.pop(key, None)
        if source_type == "direct_url" and extracted_version and "version" not in existing_asset_info:
            existing_asset_info["version"] = "N/A"
        scan = getattr(self, "_scan_metadata", None)
        if source_type == "github_release" and scan and scan[0] == repo_value.casefold():
            existing_asset_info["available_version"] = scan[1]
            existing_asset_info["available_published"] = scan[2]

        description = self.gui.editor_description.get("1.0", END).strip()
        new_data = copy.deepcopy(existing_component_data)
        new_data.update({
            "name": comp_name,
            "category": category,

            "source_type": source_type,
            "repo": repo_value,
            "asset_info": existing_asset_info
        })
        if is_new_component or self._baseline[1].strip() != description:
            old_desc = new_data.get("description")
            if isinstance(old_desc, dict):
                target = old_desc.get("descriptions", old_desc)
                if isinstance(target, dict):
                    target["en"] = description
            else:
                new_data["description"] = description
        if existing_component_data.get('component_extras'):
            new_data['component_extras'] = existing_component_data.get('component_extras', [])

        # Handle asset patterns (multi-asset vs single-asset)
        if source_type == 'github_release':
            asset_list_items = self.gui.editor_assets_list.get_children()

            if asset_list_items:
                # Multi-asset format
                asset_patterns = []

                # Get asset configs from temp storage
                for item_id in asset_list_items:
                    if item_id in self.temp_asset_configs:
                        asset_patterns.append(self.temp_asset_configs[item_id])
                    else:
                        # Fallback: try to get from existing component data
                        pattern = self.gui.editor_assets_list.item(item_id, 'values')[0]
                        comp_data = self.gui.components_data.get(self.current_selection or comp_id, {})
                        existing_asset_patterns = comp_data.get('asset_patterns', [])

                        asset_config = None
                        for existing_asset in existing_asset_patterns:
                            if existing_asset.get('pattern') == pattern:
                                asset_config = existing_asset
                                break

                        if asset_config:
                            asset_patterns.append(asset_config)
                        else:
                            # Default config if not found
                            asset_patterns.append({
                                'pattern': pattern,
                                'processing_steps': []
                            })

                new_data['asset_patterns'] = asset_patterns
        else:
            processing_steps = []
            for item_id in self.gui.editor_steps_list.get_children():
                step_str = self.gui.editor_steps_list.item(item_id, 'values')[0]
                processing_steps.append(copy.deepcopy(self._step_values[item_id]) if item_id in self._step_values else self._parse_step_string(step_str))
            old_assets = existing_component_data.get("asset_patterns", [])
            old_asset = copy.deepcopy(old_assets[0]) if old_assets and existing_component_data.get("source_type") == "direct_url" else {}
            if self._baseline[3] == self._form_snapshot()[3] and old_asset:
                processing_steps = old_asset["processing_steps"]
            old_asset.update(pattern="not_applicable", processing_steps=processing_steps)
            new_data["asset_patterns"] = [old_asset]

        try:
            if is_new_component or self._baseline[-1] != self._dependency_snapshot():
                self._read_dependency_rules(new_data)
            validate_component(comp_id, new_data)
            reference_catalog = dict(self.gui.components_data)
            reference_catalog[comp_id] = new_data
            validate_dependency_references(comp_id, new_data, reference_catalog)
        except json.JSONDecodeError:
            self.gui.show_custom_info("Validation Error", tr("Compatible versions must be a JSON object."))
            return False
        except ValueError as exc:
            self.gui.show_custom_info("Validation Error", str(exc))
            return False
        candidate = dict(self.gui.components_data)
        # If we are renaming a component (ID changed), we need to remove the old one
        if not is_new_component and comp_id != self.current_selection:
            if not self.gui.show_custom_confirm("Confirm ID Change",
                                                f"Changing the component ID from '{self.current_selection}' to '{comp_id}'.\n\n"
                                                "This will create a new component entry. Continue?",
                                                yes_text=tr("Yes, Change ID")):
                comp_id_entry.config(state=DISABLED)
                return
            del candidate[self.current_selection]

        # Update the main data dictionary
        candidate[comp_id] = copy.deepcopy(new_data)

        # Save to file
        if not self.gui.save_components_file(candidate):
            return False

        # Refresh UI
        self.current_selection = comp_id  # Update current selection to new ID
        self.gui.reload_components(show_info=False)

        # Re-select the item
        if self.gui.editor_listbox.exists(comp_id):
            self.gui.editor_listbox.selection_set(comp_id)
            self.gui.editor_listbox.focus(comp_id)
            self.gui.editor_listbox.see(comp_id)

        self.load_component_to_form(comp_id)
        comp_id_entry.config(state=DISABLED)
        self.gui.show_custom_info("Saved", f"Changes for '{new_data['name']}' have been saved to components.json.")
        return True

    def _parse_step_string(self, step_str):
        """Convert a display string back into a step dictionary with robust error handling."""
        try:
            if ':' not in step_str:
                # Handle actions with no parameters, like 'unzip_to_root'
                return {"action": step_str.strip()}

            action, params_str = step_str.split(':', 1)
            params = {}

            # Parse parameters - handle both quoted and unquoted values
            params_str = params_str.strip()
            if params_str:
                # Split by comma but respect quotes
                parts = []
                current_part = ""
                in_quotes = False

                for char in params_str:
                    if char == "'" or char == '"':
                        in_quotes = not in_quotes
                    elif char == ',' and not in_quotes:
                        if current_part:
                            parts.append(current_part.strip())
                        current_part = ""
                        continue
                    current_part += char

                if current_part:
                    parts.append(current_part.strip())

                # Parse each key=value pair
                for part in parts:
                    if '=' in part:
                        key, value = part.split('=', 1)
                        # Remove surrounding quotes if present
                        value = value.strip()
                        if (value.startswith("'") and value.endswith("'")) or \
                           (value.startswith('"') and value.endswith('"')):
                            value = value[1:-1]
                        params[key.strip()] = value

            return {"action": action.strip(), **params}

        except Exception as e:
            # If parsing fails completely, return a basic action
            print(f"Warning: Failed to parse step string '{step_str}': {e}")
            return {"action": step_str.strip()}

    # ==================== Processing Steps Management ====================

    def _can_edit_processing_steps(self):
        """Check if the current state allows direct editing of processing steps"""
        # Mode 1: Asset pattern selected (multi-asset github_release)
        if self.selected_asset_item:
            return True

        # Mode 3: Direct URL source type (single file with processing steps)
        # Check both existing component data and the UI dropdown value
        source_type = self.gui.editor_source_type.get()

        # If adding new component with direct_url selected
        if source_type == 'direct_url':
            return True

        # If editing existing direct_url component
        if self.current_selection:
            comp_data = self.gui.components_data.get(self.current_selection, {})
            if comp_data.get('source_type') == 'direct_url':
                return True

        return False

    def add_step(self):
        """Add a processing step to the selected asset pattern, or direct_url component"""
        # Check if we're in a mode that allows direct step editing
        # Modes: direct_url or asset pattern selected
        can_edit_steps = self._can_edit_processing_steps()

        if not can_edit_steps:
            self.gui.show_custom_info("No Asset Selected",
                                     "Please select an asset pattern first to add processing steps.")
            return

        self._show_step_dialog()

    def edit_step(self):
        """Edit the selected processing step"""
        # Check if we're in a mode that allows direct step editing
        can_edit_steps = self._can_edit_processing_steps()

        if not can_edit_steps:
            self.gui.show_custom_info("No Asset Selected",
                                     "Please select an asset pattern first.")
            return

        selected = self.gui.editor_steps_list.selection()
        if not selected:
            self.gui.show_custom_info("No Selection", "Please select a step to edit.")
            return

        item_id = selected[0]
        step_str = self.gui.editor_steps_list.item(item_id, 'values')[0]
        step_dict = copy.deepcopy(self._step_values[item_id]) if item_id in self._step_values else self._parse_step_string(step_str)
        self._show_step_dialog(step_to_edit=step_dict, item_id=item_id)

    def remove_step(self):
        """Remove the selected processing step"""
        # Check if we're in a mode that allows direct step editing
        can_edit_steps = self._can_edit_processing_steps()

        if not can_edit_steps:
            self.gui.show_custom_info("No Asset Selected",
                                     "Please select an asset pattern first.")
            return

        selected = self.gui.editor_steps_list.selection()
        if not selected:
            self.gui.show_custom_info("No Selection", "Please select a step to remove.")
            return

        if self.gui.show_custom_confirm("Confirm Remove",
                                        "Remove this processing step?",
                                        yes_text=tr("Remove"),
                                        style="danger"):
            item_id = selected[0]
            self.gui.editor_steps_list.delete(item_id)

            # Update the asset config in temp storage (only for multi-asset mode)
            if self.selected_asset_item:
                self._update_asset_config_steps()
            else:
                # For direct_url, no temp storage to update
                pass

    def _show_step_dialog(self, step_to_edit=None, item_id=None):
        """Show dialog to add or edit a processing step"""
        is_edit = step_to_edit is not None

        step_dialog = ttk.Toplevel(self.gui.root)
        step_dialog.title("Edit Step" if is_edit else "Add Step")
        step_dialog.geometry("500x450")
        step_dialog.resizable(False, False)
        step_dialog.transient(self.gui.root)
        step_dialog.grab_set()

        # Form
        form_frame = ttk.Frame(step_dialog, padding=15)
        form_frame.pack(fill=BOTH, expand=False, side=TOP)

        ttk.Label(form_frame, text=tr("Action:"), font=('TkDefaultFont', 9, 'bold')).pack(pady=(5, 2), anchor=W)
        action_var = ttk.StringVar()
        action_combo = ttk.Combobox(form_frame, textvariable=action_var, width=40, state='readonly')
        action_combo['values'] = ACTIONS
        action_combo.pack(pady=(0, 10), fill=X)

        if step_to_edit:
            action_var.set(step_to_edit.get('action', ''))
        else:
            action_combo.current(0)

        # Dynamic fields
        fields_frame = ttk.Frame(form_frame)
        fields_frame.pack(fill=X, expand=False, pady=5)

        field_widgets = {}

        def update_fields(*args):
            """Update fields based on selected action"""
            for widget in fields_frame.winfo_children():
                widget.destroy()
            field_widgets.clear()

            action = action_var.get()

            if action == 'unzip_to_path':
                ttk.Label(fields_frame, text=tr("Target Path:"), font=('TkDefaultFont', 9)).pack(pady=5, anchor=W)
                path_entry = ttk.Entry(fields_frame, width=50)
                path_entry.pack(pady=5, fill=X)
                field_widgets['target_path'] = path_entry
                if step_to_edit and 'target_path' in step_to_edit:
                    path_entry.insert(0, step_to_edit['target_path'])

                # Add helpful hint
                ttk.Label(fields_frame, text=tr("Example: switch/DBI/ or atmosphere/contents/"),
                         font=('TkDefaultFont', 8), foreground='gray').pack(pady=(0, 5), anchor=W)

            elif action == 'unzip_subfolder_to_path':
                ttk.Label(fields_frame, text=tr("Source Subfolder:"), font=('TkDefaultFont', 9)).pack(pady=5, anchor=W)
                subfolder_entry = ttk.Entry(fields_frame, width=50)
                subfolder_entry.pack(pady=5, fill=X)
                field_widgets['subfolder_name'] = subfolder_entry
                if step_to_edit and 'subfolder_name' in step_to_edit:
                    subfolder_entry.insert(0, step_to_edit['subfolder_name'])

                ttk.Label(fields_frame, text=tr("Target Path (optional):"), font=('TkDefaultFont', 9)).pack(pady=5, anchor=W)
                target_entry = ttk.Entry(fields_frame, width=50)
                target_entry.pack(pady=5, fill=X)
                field_widgets['target_path'] = target_entry
                if step_to_edit and 'target_path' in step_to_edit:
                    target_entry.insert(0, step_to_edit['target_path'])

                # Add helpful hints
                ttk.Label(fields_frame, text=tr("Source: e.g., 'SdOut' or 'theme-patches-master/systemPatches'"),
                         font=('TkDefaultFont', 8), foreground='gray').pack(pady=(0, 2), anchor=W)
                ttk.Label(fields_frame, text=tr("Target: e.g., 'themes/' or leave empty for root"),
                         font=('TkDefaultFont', 8), foreground='gray').pack(pady=(0, 5), anchor=W)

            elif action in ['copy_file', 'copy_file_to_auto_folder', 'find_and_copy', 'find_and_rename', 'copy_file_as']:
                if action in ['find_and_rename', 'find_and_copy']:
                    ttk.Label(fields_frame, text=tr("Source File Pattern:"), font=('TkDefaultFont', 9)).pack(pady=5, anchor=W)
                    pattern_entry = ttk.Entry(fields_frame, width=50)
                    pattern_entry.pack(pady=5, fill=X)
                    field_widgets['source_file_pattern'] = pattern_entry
                    if step_to_edit and 'source_file_pattern' in step_to_edit:
                        pattern_entry.insert(0, step_to_edit['source_file_pattern'])

                ttk.Label(fields_frame, text=tr("Target Path:"), font=('TkDefaultFont', 9)).pack(pady=5, anchor=W)
                target_entry = ttk.Entry(fields_frame, width=50)
                target_entry.pack(pady=5, fill=X)
                field_widgets['target_path'] = target_entry
                if step_to_edit and 'target_path' in step_to_edit:
                    target_entry.insert(0, step_to_edit['target_path'])

                # Add helpful hint for copy_file_to_auto_folder
                if action == 'copy_file_to_auto_folder':
                    ttk.Label(fields_frame, text=tr("A folder will be auto-created from the filename (without extension)"),
                             font=('TkDefaultFont', 8), foreground='gray').pack(pady=(0, 5), anchor=W)
                    ttk.Label(fields_frame, text=tr("Example: switch/ creates switch/FilenameWithoutExt/Filename.ext"),
                             font=('TkDefaultFont', 8), foreground='gray').pack(pady=(0, 5), anchor=W)

                if action in ('find_and_rename', 'copy_file_as'):
                    ttk.Label(fields_frame, text=tr("Target Filename:"), font=('TkDefaultFont', 9)).pack(pady=5, anchor=W)
                    filename_entry = ttk.Entry(fields_frame, width=50)
                    filename_entry.pack(pady=5, fill=X)
                    field_widgets['target_filename'] = filename_entry
                    if step_to_edit and 'target_filename' in step_to_edit:
                        filename_entry.insert(0, step_to_edit['target_filename'])

            elif action in ('copy_folder', 'move_path'):
                for field, label in (("source_path", "Source Path:"), ("target_path", "Target Path:")):
                    ttk.Label(fields_frame, text=tr(label), font=('TkDefaultFont', 9)).pack(pady=5, anchor=W)
                    entry = ttk.Entry(fields_frame, width=50)
                    entry.pack(pady=5, fill=X)
                    field_widgets[field] = entry
                    if step_to_edit and field in step_to_edit:
                        entry.insert(0, step_to_edit[field])
                ttk.Label(fields_frame, text=tr("Paths refer to the temporary package. Target is the exact destination."),
                          wraplength=430).pack(anchor=W, pady=5)

            elif action in ('delete_file', 'exclude_files'):
                ttk.Label(fields_frame, text=tr("Archive exclusion pattern:" if action == 'exclude_files' else "Path to Delete:"), font=('TkDefaultFont', 9)).pack(pady=5, anchor=W)
                path_entry = ttk.Entry(fields_frame, width=50)
                path_entry.pack(pady=5, fill=X)
                field_widgets['path'] = path_entry
                if step_to_edit and 'path' in step_to_edit:
                    path_entry.insert(0, step_to_edit['path'])
                if action == 'exclude_files':
                    ttk.Label(fields_frame, text=tr("Applies to all extraction steps for this asset; e.g. docs/* or *.md."),
                              wraplength=430).pack(anchor=W, pady=5)

        action_combo.bind('<<ComboboxSelected>>', update_fields)
        update_fields()

        # Buttons
        button_frame = ttk.Frame(step_dialog)
        button_frame.pack(side=BOTTOM, pady=10)

        def save_step():
            """Save the step"""
            action = action_var.get()
            if not action:
                self.gui.show_custom_info("Missing Action", "Please select an action.", parent=step_dialog)
                return

            step_dict = copy.deepcopy(step_to_edit) if is_edit and step_to_edit.get("action") == action else {}
            step_dict["action"] = action

            # Collect field values
            for key, widget in field_widgets.items():
                value = widget.get().strip()
                if value:
                    step_dict[key] = value
                else:
                    step_dict.pop(key, None)

            try:
                validate_step(step_dict)
            except SafetyError as exc:
                self.gui.show_custom_info("Validation Error", str(exc), parent=step_dialog)
                return

            # Format for display
            details = ', '.join([f"{k}='{v}'" for k, v in step_dict.items() if k != 'action'])
            display_str = f"{action}: {details}" if details else action

            # Update or add step
            if is_edit and item_id:
                self.gui.editor_steps_list.item(item_id, values=(display_str,))
                self._step_values[item_id] = step_dict
            else:
                step_id = self.gui.editor_steps_list.insert('', END, values=(display_str,))
                self._step_values[step_id] = step_dict

            # Update the asset config in temp storage (only for multi-asset mode)
            if self.selected_asset_item:
                self._update_asset_config_steps()

            step_dialog.destroy()

        ttk.Button(button_frame, text=tr("Save Step"), command=save_step, bootstyle="success").pack(side=LEFT, padx=5)
        ttk.Button(button_frame, text=tr("Cancel"), command=step_dialog.destroy, bootstyle="secondary").pack(side=LEFT, padx=5)

        self.gui.center_window(step_dialog)

    def _update_asset_config_steps(self):
        """Update the asset config in temp storage with current steps from the list"""
        if not self.selected_asset_item:
            return

        # Collect steps from the UI
        steps = []
        for step_item in self.gui.editor_steps_list.get_children():
            step_str = self.gui.editor_steps_list.item(step_item, 'values')[0]
            step_dict = copy.deepcopy(self._step_values[step_item]) if step_item in self._step_values else self._parse_step_string(step_str)
            steps.append(step_dict)

        # Update temp storage
        if self.selected_asset_item in self.temp_asset_configs:
            self.temp_asset_configs[self.selected_asset_item]['processing_steps'] = steps

    # ==================== Multi-Asset Pattern Management ====================

    def add_asset_pattern(self, asset_to_edit=None, item_id=None):
        """Add or edit an asset pattern (steps are managed in the main form)"""
        asset_dialog = ttk.Toplevel(self.gui.root)
        asset_dialog.title("Add Asset Pattern" if not asset_to_edit else "Edit Asset Pattern")
        asset_dialog.geometry("500x300")
        asset_dialog.resizable(False, False)
        asset_dialog.transient(self.gui.root)
        asset_dialog.grab_set()

        # Form
        form_frame = ttk.Frame(asset_dialog, padding=20)
        form_frame.pack(fill=BOTH, expand=True)

        # Asset pattern entry
        ttk.Label(form_frame, text=tr("Asset Pattern:"), font=('TkDefaultFont', 9, 'bold')).pack(pady=(5, 5), anchor=W)
        pattern_entry = ttk.Entry(form_frame, width=50)
        pattern_entry.pack(pady=(0, 10), fill=X)

        if asset_to_edit:
            pattern_entry.insert(0, asset_to_edit.get('pattern', ''))

        # Info label
        ttk.Label(form_frame, text=tr("Note: After adding/editing, select the asset above to manage its processing steps."),
                 font=('TkDefaultFont', 8), foreground='gray', wraplength=450).pack(pady=(5, 15), anchor=W)

        # Save/Cancel buttons
        button_frame = ttk.Frame(asset_dialog)
        button_frame.pack(side=BOTTOM, pady=15)

        def save_asset():
            """Save the asset pattern"""
            pattern = pattern_entry.get().strip()
            if not pattern:
                self.gui.show_custom_info("Missing Pattern", "Please enter an asset pattern.", parent=asset_dialog)
                return

            # Preserve existing processing steps if editing
            processing_steps = []
            if item_id and item_id in self.temp_asset_configs:
                processing_steps = self.temp_asset_configs[item_id].get('processing_steps', [])
            elif asset_to_edit:
                processing_steps = asset_to_edit.get('processing_steps', [])

            # Create asset config
            asset_config = copy.deepcopy(self.temp_asset_configs.get(item_id, asset_to_edit or {}))
            asset_config.update(pattern=pattern, processing_steps=processing_steps)

            # Update or add to the assets list
            if item_id:
                # Editing existing - update the values and temp storage
                self.gui.editor_assets_list.item(item_id, values=(pattern,))
                self.temp_asset_configs[item_id] = asset_config
            else:
                # Adding new
                new_item_id = self.gui.editor_assets_list.insert('', END, values=(pattern,))
                self.temp_asset_configs[new_item_id] = asset_config

            asset_dialog.destroy()

        ttk.Button(button_frame, text=tr("Save"), command=save_asset, bootstyle="success").pack(side=LEFT, padx=5)
        ttk.Button(button_frame, text=tr("Cancel"), command=asset_dialog.destroy, bootstyle="secondary").pack(side=LEFT, padx=5)

        self.gui.center_window(asset_dialog)

    def edit_asset_pattern(self):
        """Edit the selected asset pattern"""
        selected = self.gui.editor_assets_list.selection()
        if not selected:
            self.gui.show_custom_info("No Selection", "Please select an asset to edit.")
            return

        item_id = selected[0]
        pattern = self.gui.editor_assets_list.item(item_id, 'values')[0]

        # Retrieve the full asset config from current component data
        comp_id = self.current_selection
        if comp_id:
            comp_data = self.gui.components_data.get(comp_id, {})
            asset_patterns = comp_data.get('asset_patterns', [])

            # Find the matching asset config
            asset_to_edit = None
            for asset_config in asset_patterns:
                if asset_config.get('pattern') == pattern:
                    asset_to_edit = asset_config
                    break

            if asset_to_edit:
                self.add_asset_pattern(asset_to_edit=asset_to_edit, item_id=item_id)
            else:
                # Create a minimal config if not found
                self.add_asset_pattern(asset_to_edit={'pattern': pattern, 'processing_steps': []}, item_id=item_id)

    def remove_asset_pattern(self):
        """Remove the selected asset pattern"""
        selected = self.gui.editor_assets_list.selection()
        if not selected:
            self.gui.show_custom_info("No Selection", "Please select an asset to remove.")
            return

        if self.gui.show_custom_confirm("Confirm Remove", "Remove this asset pattern?", yes_text=tr("Remove"), style="danger"):
            for item in selected:
                # Clear steps if this is the currently selected asset
                if item == self.selected_asset_item:
                    self.selected_asset_item = None
                    self.clear_steps_list()
                    self.gui.editor_steps_info.config(text=tr("(no asset selected)"))

                # Remove from temp configs and list
                if item in self.temp_asset_configs:
                    del self.temp_asset_configs[item]
                self.gui.editor_assets_list.delete(item)
