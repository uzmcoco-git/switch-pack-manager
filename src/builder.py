"""
builder.py - Pack Builder Module
Handles all Pack Builder tab logic and functionality
HATSKit Pro v2.0.2
"""

import ttkbootstrap as ttk
import threading
import os
import urllib.request
import urllib.error
import json
from ttkbootstrap.constants import *
from tkinter import filedialog, messagebox, scrolledtext
import zipfile
import py7zr
import tempfile
import shutil
from pathlib import Path
import datetime
import hashlib
import fnmatch
import re
from src.safety import SafetyError, relative_name, confined, pack_target, extract_zip, extract_7z, zip_entries, checked_tree, write_json
from src.network import open_https, checked_url
from src.downloads import download_file, DownloadError, DownloadCancelled
from src.i18n import tr
from src.operations import OperationHistory


class PackBuilder:
    """Handles Pack Builder functionality"""

    ATMOSPHERE_REPO = "Atmosphere-NX/Atmosphere"

    def __init__(self, main_gui):
        """Initialize with reference to main GUI"""
        self.gui = main_gui
        self.fetch_button = None # To hold a reference to the button
        self.active_builder_preset = None
        self._build_busy = False

        # Connect event handlers to UI widgets
        self.connect_events()

    def _github_api_request(self, url):
        """Create a GitHub API request with optional PAT authentication."""
        headers = {
            'Accept': 'application/vnd.github.v3+json',
            'User-Agent': 'HATSKit-Pro-Builder'
        }

        token = getattr(self.gui, 'github_token', '').strip()
        if token:
            headers['Authorization'] = f'Bearer {token}'
            headers['X-GitHub-Api-Version'] = '2022-11-28'

        return urllib.request.Request(url, headers=headers)

    def _github_asset_request(self, url):
        """Create a request that downloads a GitHub release asset."""
        headers = {
            'Accept': 'application/octet-stream',
            'User-Agent': 'HATSKit-Pro-Builder'
        }

        token = getattr(self.gui, 'github_token', '').strip()
        if token:
            headers['Authorization'] = f'Bearer {token}'
            headers['X-GitHub-Api-Version'] = '2022-11-28'

        return urllib.request.Request(url, headers=headers)

    def _sanitize_filename_part(self, value):
        """Return a filesystem-safe filename segment."""
        safe_value = re.sub(r'[<>:"/\\|?*\s]+', '-', value.strip())
        safe_value = re.sub(r'-+', '-', safe_value).strip('-.')
        return safe_value

    def connect_events(self):
        """Connect event handlers to UI elements"""
        # Search and filter
        self.gui.builder_search.bind('<KeyRelease>', self.filter_builder_components)
        self.gui.builder_category_filter.bind('<<ComboboxSelected>>', self.filter_builder_components)

        # Selection change
        self.gui.builder_list.bind('<<TreeviewSelect>>', self.on_builder_selection_change)

        # Double-click to edit version
        self.gui.builder_list.bind('<Double-Button-1>', self.on_version_double_click)

        self._connect_builder_buttons()

    def _connect_builder_buttons(self):
        """Bind actions by stable widget reference, not translated button text."""
        for attr, handler in (
            ("builder_select_all_button", self.builder_select_all),
            ("builder_clear_selection_button", self.builder_clear_selection),
            ("builder_fetch_versions_button", self.fetch_github_versions),
            ("builder_view_details_button", self.show_component_details),
            ("builder_build_pack_button", self.build_pack),
            ("builder_load_preset_button", self.load_builder_preset),
        ):
            getattr(self.gui, attr).config(command=handler)
        self.fetch_button = self.gui.builder_fetch_versions_button

    def on_version_double_click(self, event):
        """Handle double-click on component to edit manual version"""
        region = self.gui.builder_list.identify_region(event.x, event.y)
        if region != "cell":
            return

        # Get the clicked item
        item = self.gui.builder_list.identify_row(event.y)
        if not item:
            return

        comp_id = item
        comp_data = self.gui.components_data.get(comp_id)
        if not comp_data:
            return

        # Show version input dialog
        self.show_version_input_dialog(comp_id, comp_data)

    def show_version_input_dialog(self, comp_id, comp_data):
        """Show dialog to input manual version for a component"""
        dialog = ttk.Toplevel(self.gui.root)
        dialog.title(tr(f"Set Version - {comp_data['name']}"))
        dialog.geometry("500x350")
        dialog.transient(self.gui.root)
        dialog.grab_set()

        info_frame = ttk.Frame(dialog, padding=20)
        info_frame.pack(fill=BOTH, expand=True)

        ttk.Label(info_frame, text=tr(f"Component: {comp_data['name']}"),
                  font=('TkDefaultFont', 10, 'bold')).pack(pady=(0, 10))

        ttk.Label(info_frame, text=tr("Enter a specific version to download (e.g., v1.7.1, 6.2.0)\n"
                                   "Leave empty to fetch the latest version automatically."),
                  wraplength=450).pack(pady=(0, 15))

        # Current manual version
        current_manual = self.gui.manual_versions.get(comp_id, "")

        ttk.Label(info_frame, text=tr("Version:")).pack(anchor=W)
        version_entry = ttk.Entry(info_frame, width=30)
        version_entry.pack(fill=X, pady=5)
        version_entry.insert(0, current_manual)
        version_entry.focus()

        # Info about current version
        fetched_version = comp_data.get('asset_info', {}).get('version', 'N/A')
        if fetched_version != 'N/A':
            ttk.Label(info_frame, text=tr(f"Latest fetched version: {fetched_version}"),
                      font=('TkDefaultFont', 8), bootstyle="secondary").pack(pady=(5, 0))

        button_frame = ttk.Frame(info_frame)
        button_frame.pack(pady=(15, 0))

        def save_version():
            version = version_entry.get().strip()
            if version:
                self.gui.manual_versions[comp_id] = version
            else:
                # Remove manual version if empty
                self.gui.manual_versions.pop(comp_id, None)

            # Refresh the display
            self.filter_builder_components()
            self.update_builder_preview()
            dialog.destroy()

        def clear_version():
            self.gui.manual_versions.pop(comp_id, None)
            self.filter_builder_components()
            self.update_builder_preview()
            dialog.destroy()

        ttk.Button(button_frame, text=tr("Save"), command=save_version,
                   bootstyle="primary").pack(side=LEFT, padx=5)
        ttk.Button(button_frame, text=tr("Clear"), command=clear_version,
                   bootstyle="warning").pack(side=LEFT, padx=5)
        ttk.Button(button_frame, text=tr("Cancel"), command=dialog.destroy,
                   bootstyle="secondary").pack(side=LEFT, padx=5)

        self.gui.center_window(dialog)

    def compute_content_hash(self, selected_components):
        """
        Compute a content hash based on selected components and their versions.
        This provides a unique identifier for the pack contents.
        """
        hasher = hashlib.sha1()
        for comp_id in sorted(selected_components.keys()):
            version = selected_components[comp_id].get('asset_info', {}).get('version', 'N/A')
            hasher.update(f"{comp_id}:{version}".encode('utf-8'))
        return hasher.hexdigest()[:7]

    def extract_firmware_version_from_body(self, release_body):
        """
        Extract supported firmware version from Atmosphere release body.
        Based on atmos.py logic with inheritance support.
        """
        if not release_body:
            return "N/A"

        # 1. PRIMARY PATTERN: "Basic support was added for 20.4.0" (or similar)
        pattern_1 = re.search(r'(?:support|support was added|HOS)\s*.*?(?:for|up to)\s*(\d+\.\d+\.\d+)',
                             release_body, re.IGNORECASE)
        if pattern_1:
            return pattern_1.group(1)

        # 2. FALLBACK PATTERN: Explicit HOS/firmware mention
        match_2 = re.search(r'(?:HOS|firmware)\s*(\d+\.\d+\.\d+)', release_body, re.IGNORECASE)
        if match_2:
            return match_2.group(1)

        # 3. SECONDARY FALLBACK: General "supports up to" mention
        match_3 = re.search(r'supports\s*up\s*to\s*(\d+\.\d+\.\d+)', release_body, re.IGNORECASE)
        if match_3:
            return match_3.group(1)

        return "N/A"

    def get_atmosphere_firmware_info(self, atmosphere_version, log=None):
        """
        Fetch firmware info for a specific Atmosphere version.
        Uses inheritance logic from previous releases if current release doesn't specify.

        Returns: (firmware_version, content_hash)
        """
        try:
            # Fetch recent releases to build inheritance chain (3 is enough for inheritance)
            api_url = f"https://api.github.com/repos/{self.ATMOSPHERE_REPO}/releases?per_page=3"
            req = self._github_api_request(api_url)

            if log:
                log(f"  Fetching Atmosphere release info to determine supported firmware...")

            with open_https(req, timeout=15) as response:
                releases = json.loads(response.read().decode())

            # Clean the atmosphere version for comparison
            clean_version = atmosphere_version.lstrip('v')

            # Build firmware mapping with inheritance
            latest_known_fw = "N/A"
            target_fw = "N/A"
            content_hash = "N/A"

            for release in releases:
                tag = release.get('tag_name', '').lstrip('v')
                body = release.get('body', '')

                # Extract firmware from this release
                fw_found = self.extract_firmware_version_from_body(body)

                # Update inheritance tracker
                if fw_found != "N/A":
                    latest_known_fw = fw_found
                    current_fw = fw_found
                else:
                    current_fw = latest_known_fw

                # Check if this is our target version
                if tag == clean_version:
                    target_fw = current_fw
                    # Extract content hash from tag or commit
                    # Typically format: "1.9.3-master-8b8e4438e"
                    hash_match = re.search(r'-([a-f0-9]{7,})', release.get('tag_name', ''))
                    if hash_match:
                        content_hash = hash_match.group(1)[:7]
                    break

            if log:
                if target_fw != "N/A":
                    log(f"  ✅ Atmosphere {atmosphere_version} supports firmware up to {target_fw}")
                else:
                    log(f"  ⚠️ Could not determine firmware support for Atmosphere {atmosphere_version}")

            return target_fw, content_hash

        except Exception as e:
            if log:
                log(f"  ⚠️ Error fetching Atmosphere firmware info: {e}")
            return "N/A", "N/A"

    def populate_builder_list(self):
        """Populate builder list with components"""
        # Clear existing items
        for item in self.gui.builder_list.get_children():
            self.gui.builder_list.delete(item)
        
        components = self.gui.components_data
        categories = set(comp.get('category', 'Unknown') for comp in components.values())
        
        # Update category filter
        self.gui.builder_category_filter['values'] = ['All Categories'] + sorted(list(categories))
        self.gui.builder_category_filter.set('All Categories')
        
        # Now, populate the list using the filter logic
        self.filter_builder_components(initial_load=True)
    
    def filter_builder_components(self, event=None, initial_load=False):
        """Filter components based on search and category. Also handles initial population."""
        
        if not initial_load:
            selected_ids = self.gui.builder_list.selection()

        search_term = self.gui.builder_search.get().lower()
        category_filter = self.gui.builder_category_filter.get()
        last_build_components = self.gui.last_build_data.get('components', {})

        for item in self.gui.builder_list.get_children():
            self.gui.builder_list.delete(item)

        for comp_id, comp_data in sorted(self.gui.components_data.items(), key=lambda x: x[1]['name']):
            name = comp_data['name'].lower()
            category = comp_data['category']

            # Apply filters
            if search_term and search_term not in name:
                continue
            if category_filter != 'All Categories' and category != category_filter:
                continue

            display_name = comp_data['name']

            # Get manual version if set
            manual_version = self.gui.manual_versions.get(comp_id, "Latest")

            self.gui.builder_list.insert('', END, iid=comp_id,
                                         values=(display_name, category, manual_version))

        # Handle selection
        if initial_load: # On first load, prioritize last build, then defaults
            if last_build_components: # Restore from last build
                for comp_id in last_build_components:
                    if self.gui.builder_list.exists(comp_id):
                        self.gui.builder_list.selection_add(comp_id)
            else: # Or, select defaults
                for comp_id, comp_data in self.gui.components_data.items():
                    if comp_data.get('default', False) and self.gui.builder_list.exists(comp_id):
                        self.gui.builder_list.selection_add(comp_id)
        else: # On subsequent filters, just re-apply the previous selection
            for comp_id in selected_ids: 
                if self.gui.builder_list.exists(comp_id):
                    self.gui.builder_list.selection_add(comp_id)
        
        self.update_builder_preview()

    def on_builder_selection_change(self, event=None):
        """Update preview when selection changes"""
        self.update_builder_preview()
    
    def update_builder_preview(self):
        """Update the selected components preview"""
        # Clear preview
        for item in self.gui.builder_preview.get_children():
            self.gui.builder_preview.delete(item)

        # Get selected items
        selected = self.gui.builder_list.selection()

        # Get last build components for version info
        last_build_components = self.gui.last_build_data.get('components', {})

        # Update preview
        for comp_id in selected:
            comp = self.gui.components_data.get(comp_id, {})

            # Priority 1: Manual version input (highest priority)
            manual_version = self.gui.manual_versions.get(comp_id, "")

            # Priority 2: Use fetched version from asset_info if available
            fetched_version = comp.get('asset_info', {}).get('version', 'N/A')

            # Determine which version to use
            if manual_version:
                version = manual_version
            else:
                version = fetched_version

            # Priority 3: If no fetched version and no manual, try last build version
            if version == 'N/A' and comp_id in last_build_components:
                version = last_build_components[comp_id].get('version', 'N/A')

            # Priority 4: If still no version and it's a direct_url, try to extract from URL for preview
            if version == 'N/A' and comp.get('source_type') == 'direct_url':
                url = comp.get('repo', '')
                if url:
                    version_match = re.search(r'/([vV]?\d+(?:\.\d+)*(?:\.\d+)?)/', url)
                    if version_match:
                        version = version_match.group(1)
                        if not manual_version:
                            fetched_version = version  # Update fetched_version for comparison

            # Determine component name and check if it's new/updated
            display_name = comp.get('name', comp_id)
            is_updated = False

            # Mark components that were not present in the last build manifest
            if comp_id not in last_build_components:
                display_name = display_name + " +"
                is_updated = True
            # Check if this component has a newer version than last build
            elif fetched_version != 'N/A':
                last_build_version = last_build_components[comp_id].get('version', 'N/A')
                # If versions differ, mark as updated
                if last_build_version != 'N/A' and fetched_version != last_build_version:
                    display_name = display_name + " *"
                    is_updated = True

            # Insert with appropriate tag
            item_id = self.gui.builder_preview.insert('', END, values=(display_name,
                                                                        version,
                                                                        comp.get('category', 'Unknown')))
            if is_updated:
                self.gui.builder_preview.item(item_id, tags=('updated',))

        # Update label
        count = len(selected)
        self.gui.selection_label.config(text=tr(f"Selected: {count} components"))
    
    def builder_select_all(self):
        """Select all visible components"""
        for item in self.gui.builder_list.get_children():
            self.gui.builder_list.selection_add(item)
        self.update_builder_preview()
    
    def builder_clear_selection(self):
        """Clear all selections"""
        self.gui.builder_list.selection_remove(self.gui.builder_list.selection())
        self.update_builder_preview()

    def load_builder_preset(self):
        """Load a named preset into the Pack Builder selection."""
        preset_name = self.gui.builder_preset_dropdown.get().strip()
        if not preset_name:
            self.gui.show_custom_info("No Preset", "Please select a preset to load.")
            return

        preset = self.gui.presets_data.get(preset_name)
        if not preset:
            self.gui.show_custom_info("Preset Not Found", f"Preset '{preset_name}' was not found.")
            return

        preset_components = preset.get('components', [])
        missing_components = []

        self.gui.builder_search.delete(0, END)
        self.gui.builder_category_filter.set('All Categories')
        self.filter_builder_components()
        self.gui.builder_list.selection_remove(self.gui.builder_list.selection())
        for comp_id in preset_components:
            if self.gui.builder_list.exists(comp_id):
                self.gui.builder_list.selection_add(comp_id)
            else:
                missing_components.append(comp_id)

        self.gui.manual_versions = {
            comp_id: version
            for comp_id, version in preset.get('manual_versions', {}).items()
            if comp_id in self.gui.components_data
        }
        self.active_builder_preset = preset_name
        self.filter_builder_components()
        self.update_builder_preview()

        message = f"Loaded preset '{preset_name}' with {len(preset_components) - len(missing_components)} components."
        if missing_components:
            message += "\n\nMissing components skipped:\n" + "\n".join(missing_components[:10])
            if len(missing_components) > 10:
                message += f"\n...and {len(missing_components) - 10} more"
        self.gui.show_custom_info("Preset Loaded", message, height=300 if missing_components else 220)
    
    def show_component_details(self):
        """Show detailed component information"""
        selected = self.gui.builder_list.selection()
        if not selected:
            self.gui.show_custom_info("No Selection", "Please select at least one component to view details.")
            return
        
        # Create details window
        details_window = ttk.Toplevel(self.gui.root)
        details_window.title(tr("Component Details"))
        details_window.geometry("700x500")
        details_window.transient(self.gui.root)
        
        # Create table
        table_frame = ttk.Frame(details_window, padding=10)
        table_frame.pack(fill=BOTH, expand=True)
        
        tree = ttk.Treeview(table_frame, columns=('Name', 'Version', 'Category', 'Description'),
                              show='headings', bootstyle="primary")
        
        tree.heading('Name', text=tr('Component Name'))
        tree.heading('Version', text=tr('Version'))
        tree.heading('Category', text=tr('Category'))
        tree.heading('Description', text=tr('Description'))
        
        tree.column('Name', width=150)
        tree.column('Version', width=80)
        tree.column('Category', width=120)
        tree.column('Description', width=300)
        
        scroll = ttk.Scrollbar(table_frame, orient=VERTICAL, command=tree.yview, bootstyle="primary-round")
        tree.configure(yscrollcommand=scroll.set)
        
        scroll.pack(side=RIGHT, fill=Y)
        tree.pack(fill=BOTH, expand=True)
        
        # Populate
        for comp_id in selected:
            comp = self.gui.components_data.get(comp_id, {})
            version = comp.get('asset_info', {}).get('version', 'N/A')
            desc = comp.get('description', 'No description')
            if isinstance(desc, dict):
                desc = desc.get('descriptions', {}).get('en', 'No description')
            tree.insert('', END, values=(comp.get('name', comp_id),
                                          version,
                                          comp.get('category', 'Unknown'), 
                                          desc))
        
        # Close button
        ttk.Button(details_window, text=tr("Close"), command=details_window.destroy,
                   bootstyle="secondary").pack(pady=10)

        # Center the window using the main GUI's helper
        self.gui.center_window(details_window) 

    def build_pack(self):
        """Build the HATS pack"""
        if self._build_busy:
            self.gui.show_custom_info("Build Busy", "Wait for the current build to finish or cancel it.")
            return
        selected = self.gui.builder_list.selection()
        if not selected:
            self.gui.show_custom_info("No Selection", "Please select at least one component to build.")
            return

        # Ask where to save - use temporary name, we'll rename after computing hash
        now = datetime.datetime.now(datetime.timezone.utc)
        date_str = now.strftime("%Y-%m-%d")
        initial_file = f"HATS-{date_str}-building.zip"

        output_file = filedialog.asksaveasfilename(
            title=tr("Save HATS Pack"),
            defaultextension=".zip",
            filetypes=[("ZIP files", "*.zip"), ("All files", "*.*")],
            initialfile=initial_file
        )

        if not output_file:
            return

        # Get build comment
        build_comment = self.gui.build_comment.get().strip()

        # Show progress window
        preset_name = self.active_builder_preset if self.active_builder_preset in self.gui.presets_data else None
        self.show_build_progress(selected, output_file, build_comment, preset_name)
    
    def fetch_github_versions(self):
        """Fetch latest versions from GitHub for components without a specific version set"""
        # Check if any components are selected
        selected = self.gui.builder_list.selection()
        if not selected:
            self.gui.show_custom_info("No Selection", "Please select at least one component to fetch versions.")
            return

        if self.fetch_button:
            self.fetch_button.config(state=DISABLED)

        # Create progress window
        progress_window = ttk.Toplevel(self.gui.root)
        progress_window.title(tr("Fetching Versions"))
        progress_window.geometry("600x650")
        progress_window.transient(self.gui.root)
        progress_window.grab_set()
        self.gui.center_window(progress_window)

        ttk.Label(progress_window, text=tr("Fetching latest component versions..."),
                  font=('TkDefaultFont', 10, 'bold')).pack(pady=10)

        progress = ttk.Progressbar(progress_window, mode='indeterminate', bootstyle="info")
        progress.pack(fill=X, padx=20, pady=10)
        progress.start()

        log_text = scrolledtext.ScrolledText(progress_window, height=15, width=70, wrap='word')
        log_text.pack(fill=BOTH, expand=True, padx=10, pady=10)
        log_text.config(state='disabled')

        close_btn = ttk.Button(progress_window, text=tr("Close"), state=DISABLED,
                               command=progress_window.destroy, bootstyle="primary")
        close_btn.pack(pady=10)

        def run_fetch_worker():
            try:
                self._worker_fetch_versions(progress_window, log_text, progress, close_btn, selected)
            except Exception as e:
                error_msg = f"Version fetch failed unexpectedly:\n{e}"
                self.gui.post_ui(100, lambda: [
                    progress.stop(),
                    self.fetch_button.config(state=NORMAL) if self.fetch_button else None,
                    close_btn.config(state=NORMAL),
                    self.gui.show_custom_info("Fetch Failed", error_msg, parent=progress_window, height=220)
                ])

        # Run the fetch in a separate thread
        thread = threading.Thread(target=run_fetch_worker, daemon=True)
        thread.start()

    def _worker_fetch_versions(self, window, log_widget, progress_bar, close_button, selected_ids):
        """Worker thread to fetch versions from GitHub API for selected components."""
        def log(message):
            def render():
                if not log_widget.winfo_exists():
                    return
                log_widget.config(state='normal')
                log_widget.insert(END, message + "\n")
                log_widget.see(END)
                log_widget.config(state='disabled')
            self.gui.post_ui(0, render)

        updated_count = 0
        failed_count = 0

        # Only check selected GitHub release components
        components_to_check = []
        direct_url_components = []
        other_skipped_components = []
        manual_version_components = []

        for cid in selected_ids:
            cdata = self.gui.components_data.get(cid)
            if not cdata:
                continue

            # Skip components with manual versions
            if cid in self.gui.manual_versions:
                manual_version_components.append((cid, cdata))
                continue

            source_type = cdata.get('source_type')

            if source_type == 'direct_url':
                direct_url_components.append((cid, cdata))
            elif source_type == 'github_release' and cdata.get('repo'):
                components_to_check.append((cid, cdata))
            else:
                other_skipped_components.append((cid, cdata))

        if len(manual_version_components) > 0:
            log(f"Skipped {len(manual_version_components)} components with manual versions set:")
            for cid, cdata in manual_version_components:
                manual_ver = self.gui.manual_versions.get(cid, "")
                log(f"  - {cdata.get('name', cid)}: {manual_ver} (manual)")

        log(f"\nFound {len(components_to_check)} GitHub components to fetch...")

        # Process direct URL components to extract versions from URLs
        if len(direct_url_components) > 0:
            log(f"\nProcessing {len(direct_url_components)} direct URL components...")
            for cid, cdata in direct_url_components:
                url = cdata.get('repo', '')
                log(f"Checking: {cdata.get('name', cid)}")

                if url:
                    # Extract version from URL (e.g., /658/DBI.nro -> 658, /v1.2.3/file.zip -> v1.2.3)
                    version_match = re.search(r'/([vV]?\d+(?:\.\d+)*(?:\.\d+)?)/', url)
                    if version_match:
                        extracted_version = version_match.group(1)
                        log(f"  -> Extracted version from URL: {extracted_version}")

                        # Store the version in asset_info
                        if 'asset_info' not in self.gui.components_data[cid]:
                            self.gui.components_data[cid]['asset_info'] = {}
                        self.gui.components_data[cid]['asset_info']['version'] = extracted_version
                        updated_count += 1
                    else:
                        # No version in URL (e.g., branch archives like /master.zip) - this is OK
                        log(f"  -> No version info in URL (will use latest)")
                        # Set version to 'N/A' or keep existing if not a failure
                        if 'asset_info' not in self.gui.components_data[cid]:
                            self.gui.components_data[cid]['asset_info'] = {}
                        if self.gui.components_data[cid]['asset_info'].get('version') != 'N/A':
                            self.gui.components_data[cid]['asset_info']['version'] = 'N/A'
                else:
                    log(f"  -> No URL found for component")
                    failed_count += 1

        if len(other_skipped_components) > 0:
            log(f"\nSkipped {len(other_skipped_components)} other non-GitHub components")

        for comp_id, comp_data in components_to_check:
            repo = comp_data['repo']
            # Fetch the list of releases. The first one is always the newest.
            api_url = f"https://api.github.com/repos/{repo}/releases?per_page=5"
            log(f"Checking: {comp_data['name']} ({repo})")

            try:
                req = self._github_api_request(api_url)
                with open_https(req, timeout=10) as response:
                    if response.status == 200:
                        releases = json.loads(response.read().decode())
                        if releases:
                            latest_release = releases[0]
                            latest_version = latest_release.get('tag_name')

                            if latest_version:
                                log(f"  -> Found latest version: {latest_version}")
                                # Create asset_info dict if it doesn't exist
                                if 'asset_info' not in self.gui.components_data[comp_id]:
                                    self.gui.components_data[comp_id]['asset_info'] = {}
                                self.gui.components_data[comp_id]['asset_info']['version'] = latest_version
                                updated_count += 1
                            else:
                                log(f"  -> No version tag found in the latest release.")
                                failed_count += 1
                        else:
                            log(f"  -> No releases found for repository.")
                            failed_count += 1
                    else:
                        log(f"  -> FAILED: HTTP {response.status}")
                        failed_count += 1
            except Exception as e:
                log(f"  -> ERROR: {e}")
                failed_count += 1

        total_skipped = len(other_skipped_components) + len(manual_version_components)

        log("\n" + "="*30)
        log("Fetch complete!")
        log(f"Updated: {updated_count} | Failed: {failed_count} | Skipped: {total_skipped}")
        if len(manual_version_components) > 0:
            log(f"  (includes {len(manual_version_components)} with manual versions)")
        if len(direct_url_components) > 0:
            log(f"  (includes {len(direct_url_components)} direct URL components)")

        # Stop progress and re-enable button from the main thread
        summary = f"Finished checking versions.\nUpdated: {updated_count}\nFailed: {failed_count}"
        if len(direct_url_components) > 0:
            summary += f"\nDirect URL: {len(direct_url_components)} (no version check)"
        if total_skipped > 0:
            summary += f"\nSkipped: {total_skipped} (other components)"

        # Save components.json if versions were updated
        if updated_count > 0:
            self.gui.save_components_file()

        self.gui.post_ui(100, lambda: [
            progress_bar.stop(),
            self.fetch_button.config(state=NORMAL) if self.fetch_button else None,
            close_button.config(state=NORMAL),
            self.update_builder_preview(), # Update the preview to show new versions
            self.gui.show_custom_info("Fetch Complete", summary, parent=window, height=230)
        ])

    def show_build_progress(self, selected, output_file, build_comment="", preset_name=None):
        """Show build progress window"""
        progress_window = ttk.Toplevel(self.gui.root)
        progress_window.title(tr("Building Pack"))
        progress_window.geometry("700x700")
        progress_window.transient(self.gui.root)
        progress_window.grab_set()
        self.gui.center_window(progress_window)
        
        ttk.Label(progress_window, text=tr("Building HATS Pack..."),
                  font=('TkDefaultFont', 10, 'bold')).pack(pady=10)
        
        progress = ttk.Progressbar(progress_window, length=100, mode='determinate', bootstyle="success")
        progress.pack(fill=X, padx=20, pady=10)
        
        log_text = scrolledtext.ScrolledText(progress_window, height=20, width=80, wrap='word')
        log_text.pack(fill=BOTH, expand=True, padx=10, pady=10)
        log_text.config(state='disabled')

        close_btn = ttk.Button(progress_window, text=tr("Close"), state=DISABLED,
                               command=progress_window.destroy, bootstyle="primary")
        close_btn.pack(pady=10)

        # Cancel applies only to temporary downloads/staging and ZIP creation,
        # never to an installation or an SD-card transaction.
        cancel_event = threading.Event()
        finished = threading.Event()
        committed = threading.Event()
        commit_lock = threading.Lock()

        def request_cancel():
            with commit_lock:
                if finished.is_set():
                    progress_window.destroy()
                    return
                if committed.is_set():
                    cancel_btn.config(state=DISABLED, text=tr("Finishing..."))
                    return
                cancel_event.set()
            cancel_btn.config(state=DISABLED, text=tr("Cancelling..."))

        cancel_btn = ttk.Button(progress_window, text=tr("Cancel Build"),
                                command=request_cancel, bootstyle="warning")
        cancel_btn.pack(pady=(0, 10))
        self._build_busy = True
        progress_window.protocol("WM_DELETE_WINDOW", request_cancel)

        def finish_ui():
            if progress_window.winfo_exists():
                cancel_btn.config(state=DISABLED)
                close_btn.config(state=NORMAL)
                progress_window.protocol("WM_DELETE_WINDOW", progress_window.destroy)

        def record(status, count=None):
            try:
                OperationHistory(Path.cwd()).record("build", status, count=count)
            except (OSError, ValueError):
                pass  # A history failure must not interrupt the build.

        def run_worker():
            record("started")
            try:
                self._worker_build_pack(selected, output_file, progress_window, log_text, progress, close_btn,
                                        build_comment, preset_name, cancel_event=cancel_event,
                                        committed=committed, commit_lock=commit_lock)
                record("success", len(selected)) if committed.is_set() else record("failed")
            except DownloadCancelled:
                record("cancelled")
                self.gui.post_ui(0, lambda: self.gui.show_custom_info(
                    "Build Cancelled", "Build cancelled. No final ZIP was created.",
                    parent=progress_window, height=230))
            except Exception as exc:
                record("success", len(selected)) if committed.is_set() else record("failed")
                error = str(exc)
                self.gui.post_ui(0, lambda: self.gui.show_custom_info(
                    "Build failed", error, parent=progress_window, height=260))
            finally:
                finished.set()
                self._build_busy = False
                self.gui.post_ui(0, finish_ui)
        thread = threading.Thread(target=run_worker, daemon=False)
        thread.start()

    @staticmethod
    def _check_build_cancel(cancel_event):
        if cancel_event is not None and cancel_event.is_set():
            raise DownloadCancelled()

    def _worker_build_pack(self, selected_ids, output_file, window, log_widget, progress_bar, close_button,
                           build_comment="", preset_name=None, *, cancel_event=None,
                           committed=None, commit_lock=None):
        """Worker thread to build the HATS pack."""
        def check_cancel():
            self._check_build_cancel(cancel_event)
        check_cancel()
        def log(message):
            def render():
                if not log_widget.winfo_exists():
                    return
                log_widget.config(state='normal')
                log_widget.insert(END, message + "\n")
                log_widget.see(END)
                log_widget.config(state='disabled')
            self.gui.post_ui(0, render)

        def update_progress(value):
            self.gui.post_ui(0, lambda: progress_bar.configure(value=value) if progress_bar.winfo_exists() else None)

        total_steps = len(selected_ids) + 2 # (download/process per component + manifest + zip)
        current_step = 0
        any_component_failed = False # Flag to track if any component fails

        # Check if we should inherit firmware info from last build
        last_build_fw = self.gui.last_build_data.get('supported_firmware', 'N/A')

        manifest = {
            "pack_name": Path(output_file).name,
            "build_date": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "builder_version": self.gui.VERSION,
            "supported_firmware": last_build_fw,  # Inherit from last build initially
            "content_hash": "pending",            # Will be computed after downloads
            "preset": preset_name or "",
            "components": {}
        }

        with tempfile.TemporaryDirectory() as temp_dir:
            staging_dir = Path(temp_dir) / "staging"
            staging_dir.mkdir()
            log(f"Created temporary staging area: {staging_dir}")

            # All bundled extras were migrated to their component owners.
            log("Using component-owned extras (no global skeleton archive).")

            for comp_id in selected_ids:
                check_cancel()
                comp_data = self.gui.components_data.get(comp_id)
                if not comp_data:
                    log(f"❌ ERROR: Component '{comp_id}' not found in definitions. Skipping.")
                    any_component_failed = True
                    break

                # Check for manual version first, otherwise use fetched version
                manual_version = self.gui.manual_versions.get(comp_id, "")
                if manual_version:
                    version_to_build = manual_version
                    log(f"\n▶ Processing: {comp_data['name']} ({version_to_build}) [MANUAL]")
                else:
                    version_to_build = comp_data.get('asset_info', {}).get('version', 'N/A')
                    log(f"\n▶ Processing: {comp_data['name']} ({version_to_build})")

                # Get asset configurations (handles both single and multiple assets)
                asset_configs = self._get_asset_configs(comp_data)

                if not asset_configs:
                    log(f"  ❌ No asset patterns defined. Skipping component.")
                    any_component_failed = True
                    break

                all_component_files = []
                component_failed = False

                # Process each asset (may be one or multiple)
                for idx, asset_config in enumerate(asset_configs, 1):
                    check_cancel()
                    asset_pattern = asset_config.get('pattern')
                    asset_processing_steps = asset_config.get('processing_steps', [])

                    if len(asset_configs) > 1:
                        log(f"  → Asset {idx}/{len(asset_configs)}: {asset_pattern}")

                    # 1. Download asset
                    def asset_progress(done, total):
                        if total:
                            fraction = ((idx - 1) + min(1.0, done / total)) / len(asset_configs)
                            update_progress((current_step + fraction) / total_steps * 100)
                    try:
                        asset_path = self._download_asset(
                            comp_data, Path(temp_dir), log, pattern=asset_pattern,
                            version=version_to_build, cancel=cancel_event, progress=asset_progress)
                        check_cancel()
                        if not asset_path:
                            log(f"  ❌ FAILED to download '{asset_pattern}'. Skipping this asset.")
                            component_failed = True
                            break
                    except DownloadCancelled:
                        raise
                    except Exception as e:
                        log(f"  ❌ FAILED during download of '{asset_pattern}': {e}")
                        component_failed = True
                        break

                    # 2. Process asset
                    try:
                        processed_files = self._process_asset(asset_path, comp_data, staging_dir, log, processing_steps=asset_processing_steps)
                        check_cancel()
                        if processed_files is None:
                            log(f"  ❌ FAILED during processing of '{asset_pattern}'.")
                            component_failed = True
                            break
                        all_component_files.extend(processed_files)
                    except DownloadCancelled:
                        raise
                    except Exception as e:
                        log(f"  ❌ FAILED during processing of '{asset_pattern}': {e}")
                        component_failed = True
                        break

                if component_failed:
                    log(f"  ❌ Component '{comp_data['name']}' failed. Halting build.")
                    any_component_failed = True
                    break # Exit the main component loop

                check_cancel()
                extra_files = self._apply_component_extras(comp_id, comp_data, staging_dir, log)
                check_cancel()
                if extra_files is None:
                    log(f"  ❌ Component extras for '{comp_data['name']}' failed. Halting build.")
                    any_component_failed = True
                    break
                all_component_files.extend(extra_files)

                # Add to manifest
                manifest['components'][comp_id] = {
                    "name": comp_data['name'],
                    "version": version_to_build,
                    "category": comp_data.get('category', 'Unknown'),
                    "repo": self._public_source(comp_data),
                    "files": [p.relative_to(staging_dir).as_posix() for p in dict.fromkeys(all_component_files) if p.is_file() and not p.is_symlink()]
                }

                # 3. If this is Atmosphere, fetch firmware support info
                if comp_id == "atmosphere":
                    log(f"\n▶ Scanning Atmosphere release for firmware support info...")
                    firmware_ver, _ = self.get_atmosphere_firmware_info(version_to_build, log)
                    check_cancel()
                    manifest['supported_firmware'] = firmware_ver

                current_step += 1
                update_progress((current_step / total_steps) * 100)

            # --- Halt build if any component failed ---
            check_cancel()
            if any_component_failed:
                log("\n\n❌ Build failed because one or more components could not be processed.")
                log("The pack was not created. Please review the errors above.")
                self.gui.post_ui(100, lambda: [
                    close_button.config(state=NORMAL),
                    self.gui.show_custom_info("Build Failed", "One or more components failed to download or process.\nThe ZIP file was not created.", parent=window, height=250)
                ])
                return

            # --- Compute content hash AFTER all downloads are complete ---
            log("\n▶ Computing content hash from downloaded versions...")
            selected_components = {comp_id: self.gui.components_data[comp_id] for comp_id in selected_ids if comp_id in self.gui.components_data}
            content_hash = self.compute_content_hash(selected_components)
            check_cancel()
            manifest['content_hash'] = content_hash
            log(f"  ✅ Content hash: {content_hash}")

            # --- Determine final filename with correct hash ---
            now = datetime.datetime.now(datetime.timezone.utc)
            date_str = now.strftime("%Y-%m-%d")
            preset_filename_suffix = ""
            if preset_name:
                safe_preset_name = self._sanitize_filename_part(preset_name)
                if safe_preset_name:
                    preset_filename_suffix = f"-{safe_preset_name}"
            final_base_name = f"HATS-{date_str}-{content_hash}{preset_filename_suffix}"
            version_base_name = f"HATS-{date_str}-{content_hash}"

            # Determine the final output path
            output_path = Path(output_file)
            final_output_file = output_path.parent / f"{final_base_name}.zip"
            suffix = 2
            while final_output_file.exists() or final_output_file.is_symlink():
                final_output_file = output_path.parent / f"{final_base_name}-{suffix}.zip"
                suffix += 1

            # Update manifest with the correct pack name
            manifest["pack_name"] = final_output_file.name

            # --- Generate metadata files ---

            # 3. Create manifest
            log("\n▶ Generating manifest.json...")
            manifest_path = staging_dir / "manifest.json"
            for entry in manifest["components"].values():
                entry["files"] = [n for n in entry["files"] if confined(staging_dir, n).is_file()]
            write_json(manifest_path, manifest)
            check_cancel()
            log("  ✅ Manifest created.")
            current_step += 1
            update_progress((current_step / total_steps) * 100)

            # 4. Create ZIP file
            log("\n▶ Creating ZIP archive...")
            try:
                # --- Generate the single metadata .txt file ---
                # Use fixed filename so only one version file exists (no accumulation)
                metadata_path = staging_dir / "HATS_VERSION.txt"
                log(f"▶ Generating {metadata_path.name}...")
                last_build_components = self.gui.last_build_data.get('components', {})

                with open(metadata_path, 'w', encoding='utf-8') as f:
                    # First line: version string as markdown header
                    preset_suffix = f" [{preset_name}]" if preset_name else ""
                    f.write(f"# {version_base_name}{preset_suffix}\n")
                    f.write("# HATS Pack Summary\n\n")

                    # Metadata section with markdown formatting
                    f.write(f"**Generated on:** {datetime.datetime.now(datetime.timezone.utc).strftime('%d-%m-%Y %H:%M:%S')} UTC  \n")
                    f.write(f"**Builder Version:** {manifest.get('builder_version', self.gui.VERSION)}-GUI  \n")

                    # Add content hash if available
                    if manifest.get('content_hash') and manifest['content_hash'] != "N/A":
                        f.write(f"**Content Hash:** {manifest['content_hash']}  \n")

                    # Add supported firmware info
                    supported_fw = manifest.get('supported_firmware', 'N/A')
                    if supported_fw != "N/A":
                        f.write(f"**Supported Firmware:** Up to {supported_fw}  \n")

                    f.write("\n---\n\n")

                    # Changelog section - detect new, removed, and updated components
                    new_components = []
                    removed_components = []
                    version_changes = []

                    # Check for new and updated components
                    for comp_id, comp_data in manifest['components'].items():
                        last_comp = last_build_components.get(comp_id)
                        if not last_comp:
                            # New component (not in last build)
                            new_components.append(f"- **{comp_data['name']}** ({comp_data['version']})")
                        elif last_comp.get('version') != comp_data['version']:
                            # Version changed
                            version_changes.append(f"- **{comp_data['name']}:** {last_comp.get('version')} → **{comp_data['version']}**")

                    # Check for removed components (in last build but not in new)
                    for comp_id, last_comp in last_build_components.items():
                        if comp_id not in manifest['components']:
                            removed_components.append(f"- **{last_comp.get('name', comp_id)}** ({last_comp.get('version', 'N/A')})")

                    if new_components or removed_components or version_changes or build_comment:
                        f.write("## CHANGELOG (What's New Since Last Build)\n\n")

                        if build_comment:
                            f.write(f"### Build Notes:\n{build_comment}\n\n")

                        if new_components:
                            f.write("### New Components Added:\n")
                            for item in new_components:
                                f.write(f"{item}\n")
                            f.write("\n")

                        if removed_components:
                            f.write("### Components Removed:\n")
                            for item in removed_components:
                                f.write(f"{item}\n")
                            f.write("\n")

                        if version_changes:
                            f.write("### Version Updates:\n")
                            for change in version_changes:
                                f.write(f"{change}\n")
                            f.write("\n")

                        f.write("---\n\n")

                    # --- Included Components Section ---
                    f.write("## INCLUDED COMPONENTS\n")

                    # Group components by category
                    components_by_category = {}
                    for comp_id, comp_data in manifest['components'].items():
                        category = comp_data.get('category', 'Uncategorized')
                        if category not in components_by_category:
                            components_by_category[category] = []
                        components_by_category[category].append(comp_data)

                    for category, components in sorted(components_by_category.items()):
                        f.write(f"\n### {category.upper()}\n")
                        for comp in sorted(components, key=lambda x: x['name']):
                            # Extract owner/repo from repo field
                            repo_info = comp.get('repo', '')
                            if repo_info:
                                f.write(f"- **{comp['name']}** ({comp['version']}) - {repo_info}\n")
                            else:
                                f.write(f"- **{comp['name']}** ({comp['version']})\n")

                    # Footer
                    f.write("\n---\n\n")
                    f.write("<sub>Generated with Switch Pack Manager (based on HATSKit Pro)</sub>\n")

                log(f"  ✅ {metadata_path.name} created.")

                created = False
                try:
                    check_cancel()
                    with final_output_file.open("xb") as stream:
                        created = True
                        with zipfile.ZipFile(stream, "w", zipfile.ZIP_DEFLATED) as zipf:
                            for file_path in checked_tree(staging_dir):
                                check_cancel()
                                zipf.write(file_path, file_path.relative_to(staging_dir))
                    with zipfile.ZipFile(final_output_file) as zipf:
                        zip_entries(zipf)
                        if zipf.testzip() is not None:
                            raise SafetyError("Created ZIP failed CRC verification.")
                    # Define the precise completion boundary so a late click
                    # cannot claim cancellation after the validated ZIP exists.
                    if commit_lock is not None:
                        with commit_lock:
                            check_cancel()
                            if committed is not None:
                                committed.set()
                    else:
                        check_cancel()
                        if committed is not None:
                            committed.set()
                except Exception:
                    if created:
                        final_output_file.unlink(missing_ok=True)
                    raise
                log(f"  ✅ Pack saved to: {final_output_file}")
            except DownloadCancelled:
                raise
            except Exception as e:
                log(f"  ❌ FAILED to create ZIP: {e}")
                self.gui.post_ui(100, lambda: close_button.config(state=NORMAL))
                return

            current_step += 1
            update_progress(100)

            # 5. Save local manifest.json (for last build reference)
            self.gui.last_build_data = manifest
            try:
                write_json(self.gui.MANIFEST_FILE, manifest)
                log("  ✅ Updated local manifest.json (last build reference).")
            except Exception as e:
                log(f"  ⚠️ Could not save local manifest.json: {e}")

        log("\n🎉 Build complete!")
        self.gui.post_ui(100, lambda: [
            close_button.config(state=NORMAL),
            self.gui.prepare_for_install(str(final_output_file)),
            self.gui.show_custom_info("Build Complete", f"HATS Pack successfully built!\n\nSaved to:\n{final_output_file}\n\nThe Manager tab is now ready for installation.", parent=window, height=320)
        ])

    def _get_asset_configs(self, comp_data):
        """Return canonical asset configurations (normalized at data preparation)."""
        return comp_data.get("asset_patterns", [])

    def _apply_component_extras(self, comp_id, comp_data, staging_dir, log):
        """Copy component-owned extras into the staging directory."""
        extras = comp_data.get('component_extras', [])
        if not extras:
            return []

        log(f"  → Applying {len(extras)} component extra(s)...")
        processed_files = []

        for extra in extras:
            if not extra.get('enabled', True):
                continue

            try:
                target = relative_name(extra.get("target", ""))
                source = relative_name(extra.get("source", ""))
                owner = relative_name(comp_id)
                if "/" in owner:
                    raise SafetyError("Invalid component ID.")
                owned = f"assets/component_extras/{owner}/"
                if not source.startswith(owned):
                    raise SafetyError("Extra source is outside its component directory.")
                source_path = confined(Path.cwd(), source)
                if not source_path.is_file():
                    raise SafetyError("Extra source missing.")
                required = bool(extra.get("required", False))
                overwrite = bool(extra.get("overwrite", True))
            except (OSError, ValueError) as exc:
                log(f"    Invalid extra: {exc}")
                if extra.get("required", False):
                    return None
                continue
            target_path = confined(staging_dir, target)
            if target_path.exists() and not overwrite:
                log(f"    → Skipped existing extra: {target}")
                continue

            try:
                target_path.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source_path, target_path)
                processed_files.append(target_path)
                log(f"    ✅ Extra added: {target}")
            except Exception as e:
                log(f"    ❌ Failed to add extra '{target}': {e}")
                if required:
                    return None

        return processed_files

    @staticmethod
    def _public_source(comp_data):
        source = comp_data.get("repo", "")
        if comp_data.get("source_type") != "direct_url":
            return source
        from urllib.parse import urlunsplit
        try:
            parsed = checked_url(source)
            return urlunsplit((parsed.scheme, parsed.netloc, parsed.path, "", ""))
        except ValueError:
            return ""

    def _download_asset(self, comp_data, temp_dir, log, pattern=None, version=None, *, cancel=None, progress=None):
        """
        Downloads the asset for a component with progress tracking and timeout.

        Args:
            comp_data: Component configuration
            temp_dir: Temporary directory for downloads
            log: Logging function
            pattern: Specific asset pattern to download (for multi-asset components)
            version: Specific version to download (if None, fetches latest)
        """
        self._check_build_cancel(cancel)
        source_type = comp_data.get('source_type')
        if source_type == 'github_release':
            repo = comp_data.get('repo')
            if not repo or not pattern:
                log("  ❌ Invalid component: missing 'repo' or asset pattern.")
                return None

            # Fetch releases - more if looking for specific version
            per_page = 10 if version and version != 'N/A' else 5
            api_url = f"https://api.github.com/repos/{repo}/releases?per_page={per_page}"

            if version and version != 'N/A':
                log(f"  Fetching release info for version {version}...")
            else:
                log(f"  Fetching latest release info...")

            req = self._github_api_request(api_url)

            try:
                with open_https(req, timeout=15) as response:
                    raw = response.read(8 * 1024 * 1024 + 1)
                    if len(raw) > 8 * 1024 * 1024:
                        raise DownloadError("Release metadata exceeds the safety limit.")
                    releases = json.loads(raw.decode())
                    self._check_build_cancel(cancel)
                    if not isinstance(releases, list):
                        raise DownloadError("Invalid release metadata.")
                    if releases:
                        target_release = None

                        # If specific version requested, find it
                        if version and version != 'N/A':
                            for release in releases:
                                tag = release.get('tag_name', '')
                                # Match with or without 'v' prefix
                                if tag == version or tag == f"v{version}" or tag.lstrip('v') == version.lstrip('v'):
                                    target_release = release
                                    log(f"  ✅ Found release: {tag}")
                                    break

                            if not target_release:
                                log(f"  ❌ Version '{version}' not found in recent releases.")
                                log(f"     Available versions: {', '.join([r.get('tag_name', 'N/A') for r in releases[:5]])}")
                                return None
                        else:
                            # No specific version, use latest
                            target_release = releases[0]

                        # Download asset from target release
                        for asset in target_release.get('assets', []):
                            if fnmatch.fnmatch(asset['name'].lower(), pattern.lower()):
                                url = asset.get('url') or asset.get('browser_download_url')
                                name = relative_name(asset["name"])
                                if "/" in name:
                                    raise SafetyError("Asset name must be a filename.")
                                filename = confined(temp_dir, name)
                                asset_size = asset.get('size')
                                log(f"  Downloading release asset: {name}")
                                if type(asset_size) is int and asset_size >= 0:
                                    log(f"  Size: {asset_size / (1024 * 1024):.2f} MB")
                                result = self._download_file_with_progress(
                                    url, filename, log, expected_size=asset_size,
                                    expected_digest=asset.get("digest"),
                                    version=target_release.get("tag_name"),
                                    cancel=cancel, progress=progress)
                                log(f"  ✅ Downloaded to: {filename.name} ({result.verification})")
                                return filename
                        log(f"  ❌ Asset matching '{pattern}' not found in release {target_release.get('tag_name')}.")
                    else:
                        log(f"  ❌ No releases found for repository '{repo}'.")
            except DownloadCancelled:
                raise
            except DownloadError:
                raise
            except urllib.error.HTTPError as e:
                raise DownloadError(f"GitHub release metadata request failed (HTTP {e.code}).") from None
            except (OSError, ValueError, TypeError, KeyError):
                raise DownloadError("Could not read valid GitHub release metadata.") from None
        elif source_type == 'direct_url':
            url = comp_data.get('repo')  # For direct_url, the URL is stored in 'repo' field
            if not url:
                log("  ❌ Invalid component: missing 'repo' (URL) for direct_url type.")
                return None

            # Log only the file name; direct URLs may contain signed query parameters.
            try:
                parts = checked_url(url)
                filename = Path(parts.path).name or "downloaded_file"
                filepath = confined(temp_dir, relative_name(filename))
            except (ValueError, TypeError):
                raise DownloadError("Invalid direct download URL or filename.") from None
            log(f"  Downloading direct file: {filename}")
            result = self._download_file_with_progress(
                url, filepath, log, version=version, cancel=cancel, progress=progress)
            self._check_build_cancel(cancel)
            log(f"  ✅ Downloaded to: {filename} ({result.verification})")
            version_match = re.search(r'/([vV]?\d+(?:\.\d+)*(?:\.\d+)?)/', parts.path)
            if version_match:
                extracted_version = version_match.group(1)
                log(f"  ℹ️ Extracted version from URL: {extracted_version}")
                comp_data.setdefault("asset_info", {})["version"] = extracted_version
            return filepath
        else:
            log(f"  ❌ Unsupported source_type: '{source_type}'")
            return None

    def _download_file_with_progress(self, url, filepath, log, timeout=120, retries=2, *,
                                     expected_size=None, expected_digest=None, version=None,
                                     cancel=None, progress=None):
        """Stream and verify using the shared download/cache implementation."""
        try:
            parts = checked_url(url)
        except ValueError:
            raise DownloadError("Invalid HTTPS download URL.") from None
        if parts.hostname == "api.github.com" and (parts.port or 443) == 443:
            req = self._github_asset_request(url) if "/releases/assets/" in parts.path else self._github_api_request(url)
        else:
            req = urllib.request.Request(url, headers={"User-Agent": "Switch-Pack-Manager"})
        last_percent = -10
        last_bytes = 0
        def on_progress(done, total):
            nonlocal last_percent, last_bytes
            if done == 0:
                last_percent, last_bytes = -10, 0
            if total:
                pct = min(100, int(done * 100 / total))
                if pct >= last_percent + 10 or pct == 100:
                    if progress is not None:
                        progress(done, total)
                    log(f"  ⬇ {pct}% ({done / (1024*1024):.1f} MB / {total / (1024*1024):.1f} MB)")
                    last_percent = pct
            elif done >= last_bytes + 1024*1024:
                if progress is not None:
                    progress(done, total)
                log(f"  ⬇ {done / (1024*1024):.1f} MB downloaded (total unknown)")
                last_bytes = done
        result = download_file(
            req, filepath, expected_size=expected_size, expected_digest=expected_digest,
            version=version, cache_dir=Path.cwd() / "cache", progress=on_progress,
            cancel=cancel, timeout=timeout, retries=retries)
        if result.from_cache:
            log("  ✅ Reused integrity-checked cache entry.")
        if result.verification != "upstream-sha256":
            log("  ℹ️ Upstream SHA-256 unavailable; local fingerprint is not publisher authentication.")
        return result

    def _extract_archive(self, archive_path, extract_to):
        if zipfile.is_zipfile(archive_path):
            return extract_zip(archive_path, extract_to)
        if py7zr.is_7zfile(archive_path):
            return extract_7z(archive_path, extract_to)
        raise SafetyError("Unsupported or corrupt archive.")

    def _get_archive_contents(self, archive_path):
        if zipfile.is_zipfile(archive_path):
            with zipfile.ZipFile(archive_path) as z:
                return [relative_name(i.filename) for i in zip_entries(z)]
        if py7zr.is_7zfile(archive_path):
            with py7zr.SevenZipFile(archive_path) as z:
                return [relative_name(n) for n in z.getnames()]
        raise SafetyError("Unsupported archive.")

    def _process_asset(self, asset_path, comp_data, staging_dir, log, processing_steps=None):
        """
        Processes a downloaded asset based on component's processing_steps.

        Args:
            asset_path: Path to downloaded asset
            comp_data: Component configuration
            staging_dir: Staging directory for extraction
            log: Logging function
            processing_steps: Specific processing steps (for multi-asset components)
        """
        if processing_steps is None:
            steps = comp_data.get('asset_patterns', [{}])[0].get('processing_steps', [])
        else:
            steps = processing_steps
        all_processed_files = []

        if not steps: # If no steps, assume it's a simple archive to root
            steps = [{"action": "unzip_to_root"}]

        for step in steps:
            action = step.get('action')
            log(f"  - Executing step: {action}")
            if action == 'unzip_to_root':
                extracted = self._extract_archive(asset_path, staging_dir)
                for member in extracted:
                    all_processed_files.append(staging_dir / member)
            elif action == 'unzip_to_path':
                target_path_str = step.get('target_path', '')
                if not target_path_str:
                    log("    ❌ 'unzip_to_path' is missing 'target_path'.")
                    continue

                target_dir = pack_target(staging_dir, target_path_str)
                target_dir.mkdir(parents=True, exist_ok=True)

                extracted = self._extract_archive(asset_path, target_dir)
                for member in extracted:
                    all_processed_files.append(target_dir / member)
                log(f"    ✅ Extracted to: {target_path_str}")
            elif action == 'copy_file':
                target_dir_str = step.get('target_path', '')
                if not target_dir_str:
                    log("    ❌ 'copy_file' is missing 'target_path'.")
                    continue

                # target_path is a directory, use original filename
                target_dir = pack_target(staging_dir, target_dir_str)
                target_dir.mkdir(parents=True, exist_ok=True)

                # Get the filename from the downloaded asset
                filename = asset_path.name
                target_path = target_dir / filename

                shutil.copy(asset_path, target_path)
                all_processed_files.append(target_path)
                log(f"    ✅ Copied to: {target_path.relative_to(staging_dir)}")
            elif action == 'copy_file_to_auto_folder':
                target_dir_str = step.get('target_path', '')
                if not target_dir_str:
                    log("    ❌ 'copy_file_to_auto_folder' is missing 'target_path'.")
                    continue

                # Get the filename without extension from the downloaded asset
                filename = asset_path.name
                filename_without_ext = asset_path.stem  # Removes extension

                # Create auto-generated folder path: target_path/filename_without_ext/
                auto_folder = pack_target(staging_dir, target_dir_str) / relative_name(filename_without_ext)
                auto_folder.mkdir(parents=True, exist_ok=True)

                # Copy the file into the auto-created folder
                target_path = auto_folder / filename

                shutil.copy(asset_path, target_path)
                all_processed_files.append(target_path)
                log(f"    ✅ Copied to: {target_path.relative_to(staging_dir)}")
            elif action == 'find_and_rename':
                pattern = step.get('source_file_pattern')
                target_name = step.get('target_filename')
                target_folder_str = step.get('target_path', '/')
                if not pattern or not target_name:
                    log("    ❌ 'find_and_rename' is missing 'source_file_pattern' or 'target_filename'.")
                    continue
                
                found = False
                for f in staging_dir.rglob(relative_name(pattern)):
                    if not f.is_file() or f.is_symlink():
                        continue
                    target_folder = pack_target(staging_dir, target_folder_str)
                    target_folder.mkdir(parents=True, exist_ok=True)
                    new_path = confined(target_folder, relative_name(target_name))
                    shutil.move(str(f), new_path)
                    all_processed_files.append(new_path)
                    log(f"    ✅ Renamed '{f.name}' to '{new_path.relative_to(staging_dir)}'")
                    found = True
                    break
                if not found:
                    log(f"    ⚠️ Could not find file matching '{pattern}' to rename.")
            elif action == 'delete_file':
                path_str = step.get('path', '').lstrip('/')
                relative_name(path_str)
                if not path_str:
                    log("    ❌ 'delete_file' is missing 'path'.")
                    continue
                
                found = False
                # Use rglob to find matching files/folders
                for item_to_delete in staging_dir.rglob(path_str):
                    try:
                        if item_to_delete.is_dir():
                            shutil.rmtree(item_to_delete)
                        else:
                            item_to_delete.unlink()
                        log(f"    ✅ Deleted: {item_to_delete.relative_to(staging_dir)}")
                        found = True
                    except OSError as e:
                        log(f"    ❌ Error deleting {item_to_delete.name}: {e}")
                if not found:
                    log(f"    ⚠️ Could not find '{path_str}' to delete.")
            elif action == 'find_and_copy':
                pattern = step.get('source_file_pattern')
                target_folder_str = step.get('target_path', '/')
                if not pattern:
                    log("    ❌ 'find_and_copy' is missing 'source_file_pattern'.")
                    continue

                # Extract to a temporary location to search inside
                with tempfile.TemporaryDirectory(dir=asset_path.parent) as extract_dir:
                    self._extract_archive(asset_path, extract_dir)

                    found = False
                    for f in Path(extract_dir).rglob(relative_name(pattern)):
                        if not f.is_file() or f.is_symlink():
                            continue
                        target_folder = pack_target(staging_dir, target_folder_str)
                        target_folder.mkdir(parents=True, exist_ok=True)
                        new_path = target_folder / f.name
                        shutil.copy(str(f), new_path)
                        all_processed_files.append(new_path)
                        log(f"    ✅ Found and copied '{f.name}' to '{new_path.relative_to(staging_dir)}'")
                        found = True

                    if not found:
                        log(f"    ⚠️ Could not find file matching '{pattern}' in the archive.")
            elif action == 'unzip_subfolder_to_path':
                all_paths = self._get_archive_contents(asset_path)

                # Get subfolder name from step
                subfolder_name = step.get('subfolder_name', '')
                if not subfolder_name:
                    log("    ❌ 'unzip_subfolder_to_path' is missing 'subfolder_name'.")
                    continue

                # Get target path (defaults to root if not specified)
                target_dir_str = step.get('target_path', '')
                if not target_dir_str or target_dir_str in ('/', 'sd:/', 'sd:\\'):
                    target_base_dir = staging_dir
                    log(f"    → Extracting to root")
                else:
                    target_base_dir = pack_target(staging_dir, target_dir_str)
                    target_base_dir.mkdir(parents=True, exist_ok=True)
                    log(f"    → Extracting to: {target_dir_str}")

                # Extract to temp dir first
                with tempfile.TemporaryDirectory(dir=asset_path.parent) as extract_dir:
                    self._extract_archive(asset_path, extract_dir)
                    temp_root = Path(extract_dir)

                    # Find the source folder (support nested paths like "theme-patches-master/systemPatches")
                    source_folder = confined(temp_root, relative_name(subfolder_name))
                    source_label = subfolder_name

                    if not source_folder.exists() and any(char in subfolder_name for char in '*?['):
                        subfolder_pattern = relative_name(subfolder_name)
                        matches = sorted(
                            (path for path in temp_root.glob(subfolder_pattern) if path.is_dir()),
                            key=lambda path: path.as_posix().lower()
                        )
                        if matches:
                            source_folder = matches[0]
                            source_label = source_folder.relative_to(temp_root).as_posix()
                            if len(matches) > 1:
                                log(f"    ⚠️ Multiple folders matched '{subfolder_name}', using '{source_label}'.")

                    if source_folder.exists() and source_folder.is_dir():
                        # Copy all files from source folder to target
                        for item in source_folder.rglob('*'):
                            if item.is_file():
                                relative_path = item.relative_to(source_folder)
                                dest_path = target_base_dir / relative_path
                                dest_path.parent.mkdir(parents=True, exist_ok=True)
                                shutil.copy(str(item), str(dest_path))
                                all_processed_files.append(dest_path)
                        log(f"    ✅ Extracted '{source_label}' → {target_base_dir.relative_to(staging_dir)}")
                    else:
                        # Try to find the folder as a top-level directory (legacy behavior)
                        top_level_dirs = set()
                        for path in all_paths:
                            if '/' in path or '\\' in path:
                                top_level_dir = path.split('/')[0].split('\\')[0]
                                top_level_dirs.add(top_level_dir)

                        if subfolder_name in top_level_dirs:
                            source_folder = confined(temp_root, relative_name(subfolder_name))
                            for item in source_folder.rglob('*'):
                                if item.is_file():
                                    relative_path = item.relative_to(source_folder)
                                    dest_path = target_base_dir / relative_path
                                    dest_path.parent.mkdir(parents=True, exist_ok=True)
                                    shutil.copy(str(item), str(dest_path))
                                    all_processed_files.append(dest_path)
                            log(f"    ✅ Extracted '{subfolder_name}' → {target_base_dir.relative_to(staging_dir)}")
                        else:
                            log(f"    ❌ Source folder '{subfolder_name}' not found in archive.")
            else:
                log(f"    ⚠️ Unimplemented action: {action}")
        
        return [p for p in dict.fromkeys(all_processed_files) if p.is_file() and not p.is_symlink()]
