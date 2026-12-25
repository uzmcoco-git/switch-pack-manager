"""
manager.py - Manager Module
Handles all Manager tab logic and functionality (HATS-Off)
HATSKit Pro v2.0.2
"""

import ttkbootstrap as ttk
from ttkbootstrap.constants import *
from tkinter import filedialog, messagebox, scrolledtext
import json
import os
import zipfile
import py7zr
import shutil
from pathlib import Path
import requests
import threading
import webbrowser
import queue
import hashlib
from src.network import checked_url
from src.safety import (SafetyError, CardBackup, mount_root, card_path, manifests,
                        component_files, trash_components, restore_components, confined,
                        relative_name, zip_entries)


class PackManager:
    """Handles Manager/HATS-Off functionality"""
    
    def __init__(self, main_gui):
        """Initialize with reference to main GUI"""
        self.gui = main_gui
        self.manifest_data = {}
        self.trash_data = {}
        self.current_view = 'installed' # 'installed' or 'trash'
        self.latest_release_info = None
        self.download_thread = None

        # GitHub repo info
        self.GITHUB_REPO = "sthetix/HATS"
        self.GITHUB_API_URL = f"https://api.github.com/repos/{self.GITHUB_REPO}/releases/latest"

        # Firmware repo info
        self.FIRMWARE_REPO = "sthetix/NXFW"
        self.FIRMWARE_API_URL = f"https://api.github.com/repos/{self.FIRMWARE_REPO}/releases/latest"
        self.latest_firmware_info = None
        self.firmware_download_thread = None

        # Connect event handlers
        self.connect_events()

        # Check for latest release on startup
        self.check_latest_release()
        self.check_latest_firmware()
    
    def connect_events(self):
        """Connect event handlers to UI elements"""
        # Tree selection
        self.gui.manager_tree.bind('<<TreeviewSelect>>', self.on_manager_selection_change)
        
        # Connect buttons
        self._connect_manager_buttons()
    
    def _connect_manager_buttons(self):
        """Find and connect manager tab buttons"""
        def find_buttons(widget):
            for child in widget.winfo_children():
                if isinstance(child, ttk.Button):
                    text = child.cget('text')
                    if text == "Browse...":
                        child.config(command=self.manager_browse_sd)
                    elif text == "Select Pack (.zip)...":
                        child.config(command=self.manager_select_pack)
                    elif text == "Install to SD Card":
                        child.config(command=self.manager_install_pack)
                    elif text == "Backup Pack Files":
                        child.config(command=self.manager_backup_card)
                    elif text == "Restore Backup":
                        child.config(command=self.manager_restore_backup)
                    elif text == "Installed Components":
                        child.config(command=lambda: self.manager_switch_view('installed'))
                    elif text == "Trash Bin":
                        child.config(command=lambda: self.manager_switch_view('trash'))
                    elif text == "Move to Trash":
                        child.config(command=self.manager_move_to_trash)
                    elif text == "Select All":
                        child.config(command=self.manager_select_all)
                    elif text == "Clear Selection":
                        child.config(command=self.manager_deselect_all)
                    elif text == "Download Latest":
                        # Check parent to determine if HATS or Firmware
                        parent = child.master
                        while parent and not isinstance(parent, ttk.Labelframe):
                            parent = parent.master
                        if parent and "Firmware" in parent.cget('text'):
                            child.config(command=self.download_latest_firmware)
                        else:
                            child.config(command=self.download_latest_pack)
                    elif text == "Refresh":
                        # Check parent to determine if HATS or Firmware
                        parent = child.master
                        while parent and not isinstance(parent, ttk.Labelframe):
                            parent = parent.master
                        if parent and "Firmware" in parent.cget('text'):
                            child.config(command=self.check_latest_firmware)
                        else:
                            child.config(command=self.check_latest_release)
                    elif text == "View on GitHub":
                        # Check parent to determine if HATS or Firmware
                        parent = child.master
                        while parent and not isinstance(parent, ttk.Labelframe):
                            parent = parent.master
                        if parent and "Firmware" in parent.cget('text'):
                            child.config(command=self.open_github_firmware)
                        else:
                            child.config(command=self.open_github_releases)
                find_buttons(child)

        find_buttons(self.gui.manager_tab)
    
    def manager_browse_sd(self):
        """Browse for SD card (silent mode - no popups)"""
        folder = filedialog.askdirectory(title="Select SD Card Root Folder")
        if folder:
            try:
                path = mount_root(folder)
            except (OSError, ValueError) as exc:
                self.gui.show_custom_info("SD card", str(exc))
                return
            self.gui.sd_path.set(str(path))
            self.update_install_button_state()
            self.manager_refresh()
            # Update System Config tab status display
            self.gui.update_system_config_sd_status()
            # Silently auto-detect settings for Extra Config tab (no popup)
            self.gui.auto_detect_system_settings_silent()
    
    def manager_refresh(self):
        """Refresh manager view"""
        sd_path = self.gui.sd_path.get()
        if not sd_path: return

        # Load both manifests
        self.load_manifests()

        # Check if main manifest was found
        if not self.manifest_data:
            self.gui.status_bar.config(text=f"SD card selected. No manifest.json found (normal for new setup).")
            # Clear the tree and do nothing else, as there are no components to show.
            self.populate_manager_tree()
        else:
            self.populate_manager_tree()
            self.gui.status_bar.config(text=f"Loaded {len(self.manifest_data.get('components', []))} components from {sd_path}")

    def load_manifests(self):
        """Read only the selected, validated mounted card."""
        self.manifest_data, self.trash_data = {}, {}
        sd_path = self.gui.sd_path.get()
        if not sd_path:
            return
        try:
            store = self._store()
            self.manifest_data, self.trash_data = manifests(store)
        except (OSError, ValueError) as e:
            self.gui.show_custom_info("Manifest Error", str(e), width=450)

    def _store(self):
        return CardBackup(self.gui.sd_path.get(), Path.cwd() / "backups")

    def _run_card_task(self, title, action):
        """Keep Tk operations on the main thread while card I/O runs in a worker."""
        if getattr(self, "_card_busy", False):
            return
        self._card_busy = True
        window = ttk.Toplevel(self.gui.root)
        window.title(title)
        window.geometry("650x420")
        window.transient(self.gui.root)
        window.grab_set()
        window.protocol("WM_DELETE_WINDOW", lambda: None)
        progress = ttk.Progressbar(window, mode="indeterminate", bootstyle="success")
        progress.pack(fill=X, padx=12, pady=12)
        progress.start()
        log_box = scrolledtext.ScrolledText(window, height=12, wrap="word")
        log_box.pack(fill=BOTH, expand=True, padx=12, pady=5)
        close = ttk.Button(window, text="Close", state=DISABLED, command=window.destroy)
        close.pack(pady=10)
        self.gui.center_window(window)
        events = queue.Queue()

        def worker():
            try:
                message = action(lambda value: events.put(("log", value)))
                events.put(("done", message))
            except Exception as exc:
                events.put(("error", str(exc)))

        def poll():
            try:
                while True:
                    kind, text = events.get_nowait()
                    log_box.insert(END, str(text) + "\n")
                    log_box.see(END)
                    if kind in ("done", "error"):
                        progress.stop()
                        close.config(state=NORMAL)
                        window.protocol("WM_DELETE_WINDOW", window.destroy)
                        self._card_busy = False
                        if kind == "done":
                            self.manager_refresh()
                        return
            except queue.Empty:
                self.gui.post_ui(80, poll)

        threading.Thread(target=worker, daemon=False).start()
        self.gui.post_ui(80, poll)

    def populate_manager_tree(self):
        """Populate the manager tree based on the current view."""
        for item in self.gui.manager_tree.get_children():
            self.gui.manager_tree.delete(item)

        data_source = self.manifest_data if self.current_view == 'installed' else self.trash_data
        components = data_source.get('components', {})

        for comp_id, comp_data in components.items():
            self.gui.manager_tree.insert('', END, iid=comp_id,
                                     values=(comp_data.get('name', comp_id), comp_data.get('version', 'N/A'),
                                             comp_data.get('category', 'Unknown'),
                                             len(comp_data.get('files', []))))
        
        self.update_manager_selection_label()

    def manager_select_pack(self):
        """Opens a file dialog to select a HATS pack zip file."""
        pack_file = filedialog.askopenfilename(
            title="Select HATS Pack",
            filetypes=[("ZIP files", "*.zip"), ("All files", "*.*")]
        )
        
        if pack_file:
            self.gui.pack_path.set(pack_file)
            self.update_install_button_state()

    def update_install_button_state(self):
        """Enable or disable the install button based on SD and Pack paths."""
        self.gui.install_btn.config(state=NORMAL if self.gui.sd_path.get() and self.gui.pack_path.get() else DISABLED)

    def manager_install_pack(self):
        """Inspect ZIP, confirm exact card, stage and back up before modifying it."""
        try:
            store = self._store()
            pack = Path(self.gui.pack_path.get()).expanduser()
            if not pack.is_file() or pack.is_symlink():
                raise SafetyError("Choose a regular HATS ZIP file.")
            with zipfile.ZipFile(pack) as archive:
                entries = zip_entries(archive)
                for entry in entries:
                    card_path(store.root, entry.filename)
            count = sum(not x.is_dir() for x in entries)
        except (OSError, ValueError, zipfile.BadZipFile) as exc:
            self.gui.show_custom_info("Install refused", str(exc), width=450)
            return
        if not self.gui.show_custom_confirm(
            "Confirm clean installation",
            f"Target: {store.root}\nPack: {pack.name}\nFiles: {count}\n\n"
            "Old Atmosphere/sept and replaced files will be backed up locally before replacement. Games and emuMMC data are protected. Continue?",
            yes_text="Install with backup", style="warning", width=540, height=360):
            return
        def action(log):
            backup = store.install(pack, log)
            return f"Installation successful. Recovery backup: {backup}"
        self._run_card_task("Install HATS Pack", action)

    def manager_backup_card(self):
        try:
            store = self._store()
            names = ["atmosphere", "sept", "bootloader", "config", "switch", "exosphere.ini",
                     "manifest.json", "trash.json", "HATS_VERSION.txt"]
            names += [p.name for p in store.root.glob("HATS-*.txt") if p.is_file()]
            names = [n for n in names if card_path(store.root, n).exists()]
            if not names:
                raise SafetyError("No managed homebrew/configuration files on the card.")
        except (OSError, ValueError) as exc:
            self.gui.show_custom_info("Backup refused", str(exc))
            return
        if not self.gui.show_custom_confirm("Backup card",
            f"Source: {store.root}\nBackup managed homebrew files and configurations to {store.storage}?\n"
            "This is not a full SD image; Nintendo and emuMMC data are excluded.",
            yes_text="Backup", width=500, height=310):
            return
        self._run_card_task("Create backup", lambda log: f"Backup saved: {store.capture(names, 'manual')}")

    def manager_restore_backup(self):
        try:
            store = self._store()
            picked = filedialog.askdirectory(title="Select HATSKitPro backup", initialdir=str(store.storage))
            if not picked:
                return
            folder = Path(picked)
            info = store.metadata(folder)
        except (OSError, ValueError) as exc:
            self.gui.show_custom_info("Restore refused", str(exc))
            return
        if not self.gui.show_custom_confirm("Restore backup",
            f"Target: {store.root}\nBackup: {folder.name}\nAffected paths: {len(info['paths'])}\n"
            "The current state will first be backed up. Saved files will be restored to the original card.",
            yes_text="Restore", style="warning", width=500, height=320):
            return
        self._run_card_task("Restore backup", lambda log: f"Restored. Recovery backup: {store.restore(folder)}")

    def on_manager_selection_change(self, event=None):
        """Update selection label when selection changes"""
        self.update_manager_selection_label()
    
    def update_manager_selection_label(self):
        """Update the manager selection count label"""
        selected = self.gui.manager_tree.selection()
        count = len(selected)
        
        # TODO: Calculate total files when we have real manifest data
        self.gui.manager_selection_label.config(text=f"Selected: {count} components")
        
        # Enable/disable remove button
        if count > 0:
            self.gui.manager_remove_btn.config(state=NORMAL)
        else:
            self.gui.manager_remove_btn.config(state=DISABLED)
    
    def manager_switch_view(self, view):
        """Switch between installed and trash views"""
        self.current_view = view

        if view == 'installed':
            self.gui.manager_installed_btn.config(bootstyle="primary")
            self.gui.manager_trash_btn.config(bootstyle="secondary")
            self.gui.manager_components_frame.config(text="Installed Components")
            self.gui.manager_remove_btn.config(text="Move to Trash", bootstyle="danger",
                                               command=self.manager_move_to_trash)
        else:
            self.gui.manager_trash_btn.config(bootstyle="primary")
            self.gui.manager_installed_btn.config(bootstyle="secondary")
            self.gui.manager_components_frame.config(text="Trash Bin")
            self.gui.manager_remove_btn.config(text="Restore", bootstyle="success",
                                               command=self.manager_restore_from_trash)
            # TODO: Add a "Delete Permanently" button and logic
        
        self.populate_manager_tree()
        # After populating, ensure the selection count is updated correctly
        self.update_manager_selection_label()
    
    def manager_select_all(self):
        """Select all components in manager"""
        for item in self.gui.manager_tree.get_children():
            self.gui.manager_tree.selection_add(item)
        self.update_manager_selection_label()
    
    def manager_deselect_all(self):
        """Deselect all components in manager"""
        self.gui.manager_tree.selection_remove(self.gui.manager_tree.selection())
        self.update_manager_selection_label()
    
    def manager_restore_from_trash(self):
        selected = list(self.gui.manager_tree.selection())
        if not selected:
            return
        try:
            store = self._store()
        except (OSError, ValueError) as exc:
            self.gui.show_custom_info("Restore refused", str(exc))
            return
        if not self.gui.show_custom_confirm("Confirm Restore",
            f"Restore {len(selected)} component(s) and their backed-up files to {store.root}? Shared or changed files will not be overwritten.",
            yes_text="Restore", width=490, height=280):
            return
        def action(log):
            backup, count = restore_components(store, selected)
            return f"Restored {len(selected)} component entries and {count} file(s). Recovery backup: {backup}"
        self._run_card_task("Restore components", action)

    def manager_move_to_trash(self):
        selected = list(self.gui.manager_tree.selection())
        if not selected:
            return
        try:
            store = self._store()
        except (OSError, ValueError) as exc:
            self.gui.show_custom_info("Removal refused", str(exc))
            return
        if not self.gui.show_custom_confirm("Move to Trash",
            f"Move {len(selected)} component(s) on {store.root} into local backup storage? Files shared with retained components will remain.",
            yes_text="Move to Trash", style="warning", width=490, height=300):
            return
        def action(log):
            backup, count = trash_components(store, selected)
            return f"Backed up {count} file(s) and moved {len(selected)} component entries to Trash. Backup: {backup}"
        self._run_card_task("Move components to trash", action)

    # ===== DOWNLOAD FUNCTIONALITY =====

    def check_latest_release(self):
        """Check GitHub for the latest release"""
        def fetch_release():
            try:
                headers = {
                    'Accept': 'application/vnd.github+json',
                }

                response = requests.get(self.GITHUB_API_URL, headers=headers, timeout=10)
                response.raise_for_status()
                release_data = response.json()

                self.latest_release_info = {
                    'tag': release_data.get('tag_name', 'Unknown'),
                    'name': release_data.get('name', 'Unknown'),
                    'published_at': release_data.get('published_at', ''),
                    'download_url': None,
                    'size': 0
                }

                # Find the .zip asset
                for asset in release_data.get('assets', []):
                    if asset['name'].endswith('.zip'):
                        self.latest_release_info['download_url'] = asset['browser_download_url']
                        self.latest_release_info['size'] = asset['size']
                        self.latest_release_info['filename'] = asset['name']
                        self.latest_release_info['digest'] = asset.get('digest')
                        break

                # Update UI on main thread
                self.gui.post_ui(0, self.update_release_ui, True, None)

            except requests.RequestException as e:
                self.gui.post_ui(0, self.update_release_ui, False, str(e))

        # Run in background thread
        threading.Thread(target=fetch_release, daemon=True).start()

    def update_release_ui(self, success, error_msg):
        """Update the UI with release information"""
        if success and self.latest_release_info:
            release_text = f"{self.latest_release_info['tag']} ({self.format_size(self.latest_release_info['size'])})"
            self.gui.latest_release_label.config(text=release_text, bootstyle="success")
            self.gui.download_btn.config(state=NORMAL)
        else:
            error_text = "Failed to fetch"
            if error_msg:
                error_text += f" - {error_msg[:50]}"
            self.gui.latest_release_label.config(text=error_text, bootstyle="danger")
            self.gui.download_btn.config(state=DISABLED)

    def format_size(self, size_bytes):
        """Format bytes to human-readable size"""
        for unit in ['B', 'KB', 'MB', 'GB']:
            if size_bytes < 1024.0:
                return f"{size_bytes:.1f} {unit}"
            size_bytes /= 1024.0
        return f"{size_bytes:.1f} TB"

    def open_github_releases(self):
        """Open GitHub releases page in browser"""
        webbrowser.open(f"https://github.com/{self.GITHUB_REPO}/releases")

    def download_latest_pack(self):
        """Download the latest pack with progress tracking"""
        if not self.latest_release_info or not self.latest_release_info.get('download_url'):
            self.gui.show_custom_info("Error", "No download URL available. Please refresh release info.")
            return

        # Create downloads directory
        downloads_dir = Path("downloads")
        downloads_dir.mkdir(exist_ok=True)

        filename = self.latest_release_info.get('filename', 'HATS-pack.zip')
        try:
            filename = relative_name(filename)
            if "/" in filename:
                raise SafetyError("Invalid download filename.")
            save_path = confined(downloads_dir, filename)
        except (OSError, ValueError) as exc:
            self.gui.show_custom_info("Download refused", str(exc))
            return

        filename = self.latest_release_info.get('filename', 'HATS-pack.7z')
        try:
            filename = relative_name(filename)
            if "/" in filename:
                raise SafetyError("Invalid download filename.")
            save_path = confined(downloads_dir, filename)
        except (OSError, ValueError) as exc:
            self.gui.show_custom_info("Download refused", str(exc))
            return

        # Check if already downloaded
        if save_path.exists():
            if not self.gui.show_custom_confirm(
                "File Exists",
                f"The file {filename} already exists.\n\nDo you want to re-download it?",
                yes_text="Re-download",
                no_text="Use Existing",
                height=280
            ):
                # User chose to use existing file
                self.gui.pack_path.set(str(save_path))
                self.update_install_button_state()
                self.gui.show_custom_info(
                    "Using Existing Pack",
                    f"Using existing pack:\n\n{save_path}\n\nYou can now install it to your SD card.",
                    width=500,
                    height=280
                )
                return

        # Disable download button
        self.gui.download_btn.config(state=DISABLED)

        # Show progress bar
        self.gui.download_progress_frame.pack(side=LEFT, fill=X, expand=True, padx=10)
        self.gui.download_progress['value'] = 0
        self.gui.download_status_label.config(text="Starting download...")

        def download_with_progress():
            part_path = save_path.with_name(save_path.name + ".part")
            try:
                if part_path.is_symlink():
                    raise SafetyError("Unsafe partial download.")

                # Get chunk size from config (default 2MB)
                chunk_size = self.gui.config_data.get('download_chunk_size', 2 * 1024 * 1024)

                checked_url(self.latest_release_info['download_url'])
                response = requests.get(
                    self.latest_release_info['download_url'],
                    stream=True,
                    timeout=30
                )
                response.raise_for_status()

                checked_url(response.url)
                total_size = int(response.headers.get('content-length', 0))
                downloaded = 0

                with open(part_path, 'wb') as f:
                    for chunk in response.iter_content(chunk_size=chunk_size):
                        if chunk:
                            f.write(chunk)
                            downloaded += len(chunk)

                            # Update progress on main thread
                            if total_size > 0:
                                progress = (downloaded / total_size) * 100
                                status_text = f"Downloaded: {self.format_size(downloaded)} / {self.format_size(total_size)} ({progress:.1f}%)"
                                self.gui.post_ui(0, self.update_download_progress, progress, status_text)

                if total_size and downloaded != total_size:
                    raise SafetyError("Incomplete download.")
                expected_size = self.latest_release_info.get("size", 0)
                if expected_size and downloaded != expected_size:
                    raise SafetyError("Release asset size mismatch.")
                digest = self.latest_release_info.get("digest") or ""
                if digest.startswith("sha256:"):
                    h = hashlib.sha256()
                    with part_path.open("rb") as contents:
                        for chunk in iter(lambda: contents.read(1024*1024), b""):
                            h.update(chunk)
                    if h.hexdigest() != digest[7:]:
                        raise SafetyError("Release asset SHA-256 mismatch.")
                if save_path.is_symlink():
                    raise SafetyError("Unsafe download target.")
                os.replace(part_path, save_path)
                # Download complete
                self.gui.post_ui(0, self.download_complete, str(save_path), None)

            except Exception as e:
                self.gui.post_ui(0, self.download_complete, None, str(e))

        # Start download in background thread
        self.download_thread = threading.Thread(target=download_with_progress, daemon=True)
        self.download_thread.start()

    def update_download_progress(self, progress, status_text):
        """Update download progress bar (runs on main thread)"""
        self.gui.download_progress['value'] = progress
        self.gui.download_status_label.config(text=status_text)

    def download_complete(self, save_path, error_msg):
        """Handle download completion (runs on main thread)"""
        # Hide progress bar
        self.gui.download_progress_frame.pack_forget()

        # Re-enable download button
        self.gui.download_btn.config(state=NORMAL)

        if error_msg:
            self.gui.show_custom_info("Download Failed", f"Failed to download pack:\n\n{error_msg}", width=450, height=250)
        else:
            # Auto-populate pack path
            self.gui.pack_path.set(save_path)
            self.update_install_button_state()

            # Force GUI update before showing dialog
            self.gui.root.update_idletasks()

            # Delay the popup slightly to ensure all GUI updates complete
            def show_completion_popup():
                self.gui.show_custom_info(
                    "Download Complete",
                    f"Pack downloaded successfully!\n\n{save_path}\n\nYou can now install it to your SD card.",
                    width=500,
                    height=300
                )

            self.gui.post_ui(200, show_completion_popup)

    # ===== FIRMWARE DOWNLOAD FUNCTIONALITY =====

    def check_latest_firmware(self):
        """Check GitHub for the latest firmware release"""
        def fetch_firmware():
            try:
                headers = {
                    'Accept': 'application/vnd.github+json',
                }

                response = requests.get(self.FIRMWARE_API_URL, headers=headers, timeout=10)
                response.raise_for_status()
                release_data = response.json()

                self.latest_firmware_info = {
                    'tag': release_data.get('tag_name', 'Unknown'),
                    'name': release_data.get('name', 'Unknown'),
                    'published_at': release_data.get('published_at', ''),
                    'download_url': None,
                    'size': 0
                }

                # Find the .zip asset
                for asset in release_data.get('assets', []):
                    if asset['name'].endswith('.zip'):
                        self.latest_firmware_info['download_url'] = asset['browser_download_url']
                        self.latest_firmware_info['size'] = asset['size']
                        self.latest_firmware_info['filename'] = asset['name']
                        self.latest_firmware_info['digest'] = asset.get('digest')
                        break

                # Update UI on main thread
                self.gui.post_ui(0, self.update_firmware_ui, True, None)

            except requests.RequestException as e:
                self.gui.post_ui(0, self.update_firmware_ui, False, str(e))

        # Run in background thread
        threading.Thread(target=fetch_firmware, daemon=True).start()

    def update_firmware_ui(self, success, error_msg):
        """Update the UI with firmware release information"""
        if success and self.latest_firmware_info:
            release_text = f"{self.latest_firmware_info['tag']} ({self.format_size(self.latest_firmware_info['size'])})"
            self.gui.latest_firmware_label.config(text=release_text, bootstyle="success")
            self.gui.firmware_download_btn.config(state=NORMAL)
        else:
            error_text = "Failed to fetch"
            if error_msg:
                error_text += f" - {error_msg[:50]}"
            self.gui.latest_firmware_label.config(text=error_text, bootstyle="danger")
            self.gui.firmware_download_btn.config(state=DISABLED)

    def open_github_firmware(self):
        """Open GitHub firmware releases page in browser"""
        webbrowser.open(f"https://github.com/{self.FIRMWARE_REPO}/releases")

    def download_latest_firmware(self):
        """Download the latest firmware pack with progress tracking"""
        if not self.latest_firmware_info or not self.latest_firmware_info.get('download_url'):
            self.gui.show_custom_info("Error", "No download URL available. Please refresh release info.")
            return

        # Create downloads directory
        downloads_dir = Path("downloads")
        downloads_dir.mkdir(exist_ok=True)

        filename = self.latest_firmware_info.get('filename', 'FW-pack.zip')
        try:
            filename = relative_name(filename)
            if "/" in filename:
                raise SafetyError("Invalid download filename.")
            save_path = confined(downloads_dir, filename)
        except (OSError, ValueError) as exc:
            self.gui.show_custom_info("Download refused", str(exc))
            return

        # Check if already downloaded
        if save_path.exists():
            if not self.gui.show_custom_confirm(
                "File Exists",
                f"The file {filename} already exists.\n\nDo you want to re-download it?",
                yes_text="Re-download",
                no_text="Use Existing",
                height=250
            ):
                # User chose to use existing file
                self.gui.show_custom_info("Success", f"Using existing firmware pack:\n{save_path}")
                return

        # Disable download button
        self.gui.firmware_download_btn.config(state=DISABLED)

        # Show progress bar
        self.gui.firmware_progress_frame.pack(side=LEFT, fill=X, expand=True, padx=10)
        self.gui.firmware_progress['value'] = 0
        self.gui.firmware_status_label.config(text="Starting download...")

        def download_with_progress():
            part_path = save_path.with_name(save_path.name + ".part")
            try:
                if part_path.is_symlink():
                    raise SafetyError("Unsafe partial download.")

                # Get chunk size from config (default 2MB)
                chunk_size = self.gui.config_data.get('download_chunk_size', 2 * 1024 * 1024)

                checked_url(self.latest_firmware_info['download_url'])
                response = requests.get(
                    self.latest_firmware_info['download_url'],
                    stream=True,
                    timeout=30
                )
                response.raise_for_status()

                checked_url(response.url)
                total_size = int(response.headers.get('content-length', 0))
                downloaded = 0

                with open(part_path, 'wb') as f:
                    for chunk in response.iter_content(chunk_size=chunk_size):
                        if chunk:
                            f.write(chunk)
                            downloaded += len(chunk)

                            # Update progress on main thread
                            if total_size > 0:
                                progress = (downloaded / total_size) * 100
                                status_text = f"Downloaded: {self.format_size(downloaded)} / {self.format_size(total_size)} ({progress:.1f}%)"
                                self.gui.post_ui(0, self.update_firmware_progress, progress, status_text)

                if total_size and downloaded != total_size:
                    raise SafetyError("Incomplete download.")
                expected_size = self.latest_firmware_info.get("size", 0)
                if expected_size and downloaded != expected_size:
                    raise SafetyError("Release asset size mismatch.")
                digest = self.latest_firmware_info.get("digest") or ""
                if digest.startswith("sha256:"):
                    h = hashlib.sha256()
                    with part_path.open("rb") as contents:
                        for chunk in iter(lambda: contents.read(1024*1024), b""):
                            h.update(chunk)
                    if h.hexdigest() != digest[7:]:
                        raise SafetyError("Release asset SHA-256 mismatch.")
                if save_path.is_symlink():
                    raise SafetyError("Unsafe download destination.")
                os.replace(part_path, save_path)
                # Download complete
                self.gui.post_ui(0, self.firmware_download_complete, str(save_path), None)

            except Exception as e:
                self.gui.post_ui(0, self.firmware_download_complete, None, str(e))

        # Start download in background thread
        self.firmware_download_thread = threading.Thread(target=download_with_progress, daemon=True)
        self.firmware_download_thread.start()

    def update_firmware_progress(self, progress, status_text):
        """Update firmware download progress bar (runs on main thread)"""
        self.gui.firmware_progress['value'] = progress
        self.gui.firmware_status_label.config(text=status_text)

    def firmware_download_complete(self, save_path, error_msg):
        """Handle firmware download completion (runs on main thread)"""
        # Hide progress bar
        self.gui.firmware_progress_frame.pack_forget()

        # Re-enable download button
        self.gui.firmware_download_btn.config(state=NORMAL)

        if error_msg:
            self.gui.show_custom_info("Download Failed", f"Failed to download firmware pack:\n\n{error_msg}", width=450, height=250)
        else:
            # Force GUI update before showing dialog
            self.gui.root.update_idletasks()

            # Delay the popup slightly to ensure all GUI updates complete
            def show_completion_popup():
                self.gui.show_custom_info(
                    "Download Complete",
                    f"Firmware pack downloaded successfully!\n\n{save_path}\n\nYou can manually extract this to your SD card.",
                    width=500,
                    height=300
                )

            self.gui.post_ui(200, show_completion_popup)
