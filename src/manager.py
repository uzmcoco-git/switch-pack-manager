"""
manager.py - Manager Module
Handles all Manager tab logic and functionality (HATS-Off)
Switch Pack Manager; adapted from HATSKit Pro by sthetix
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
from src.operations import preview_install, preview_snapshot, target_info, OperationHistory
from src.package_verify import verify_package
from src.downloads import download_file, DownloadCancelled
from src.i18n import tr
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
        self.latest_firmware_info = None
        self.download_thread = None

        # GitHub repo info
        self.GITHUB_REPO = "sthetix/HATS"
        self.GITHUB_API_URL = f"https://api.github.com/repos/{self.GITHUB_REPO}/releases/latest"
        self.FIRMWARE_REPO = "sthetix/NXFW"

        self.download_active = False
        self._cancel_download = threading.Event()
        self._card_busy = False
        self.connect_events()

    def connect_events(self):
        self.gui.manager_tree.bind("<<TreeviewSelect>>", self.on_manager_selection_change)
        bindings = {
            "manager_refresh_release_btn": self.check_latest_release,
            "manager_release_page_btn": self.open_github_releases,
            "download_btn": self.download_latest_pack,
            "firmware_refresh_btn": self.check_latest_firmware,
            "firmware_page_btn": lambda: webbrowser.open(f"https://github.com/{self.FIRMWARE_REPO}/releases"),
            "firmware_download_btn": self.download_latest_firmware,
            "cancel_download_btn": self._cancel_download.set,
            "manager_select_pack_btn": self.manager_select_pack,
            "install_btn": self.manager_install_pack,
            "preview_install_btn": self.manager_compare_pack,
            "verify_package_btn": self.manager_verify_package,
            "manager_backup_btn": self.manager_backup_card,
            "manager_restore_btn": self.manager_restore_backup,
            "manager_installed_btn": lambda: self.manager_switch_view("installed"),
            "manager_trash_btn": lambda: self.manager_switch_view("trash"),
            "manager_remove_btn": self.manager_move_to_trash,
            "manager_select_all_btn": self.manager_select_all,
            "manager_clear_selection_btn": self.manager_deselect_all,
        }
        for name, command in bindings.items():
            getattr(self.gui, name).configure(command=command)

    def _history(self, operation, status, count=None):
        try:
            OperationHistory(Path.cwd()).record(operation, status, count=count)
        except (OSError, ValueError):
            # A damaged history file must not interrupt backup or recovery.
            pass

    def manager_browse_sd(self):
        if self._card_busy:
            return
        folder = filedialog.askdirectory(title=tr("Select SD Card Root Folder"))
        if not folder:
            return
        try:
            info = target_info(folder)
        except (OSError, ValueError) as exc:
            self.gui.show_custom_info("SD card", str(exc))
            return
        text = (f"{tr('Target')}: {info['path']}\n"
                f"{tr('Device')}: {info.get('device') or '?'}\n"
                f"{tr('Filesystem')}: {info.get('filesystem') or '?'}\n"
                f"{tr('Free space')}: {self.format_size(info['free_bytes'])} / {self.format_size(info['total_bytes'])}\n\n"
                f"{tr('Confirm this is the intended removable SD card.')}")
        if not self.gui.show_custom_confirm("SD card", text, yes_text=tr("Select"), no_text=tr("Cancel"),height=340,width=540):
            return
        self.gui.sd_path.set(info["path"])
        self.update_install_button_state()
        self.manager_refresh()
        self.gui.update_system_config_sd_status()
        self.gui.auto_detect_system_settings_silent()

    def manager_refresh(self):
        """Refresh manager view"""
        sd_path = self.gui.sd_path.get()
        if not sd_path:
            self.manifest_data, self.trash_data = {}, {}
            self.populate_manager_tree()
            builder = getattr(self.gui, "builder", None)
            if hasattr(builder, "refresh_sd_filter"):
                builder.refresh_sd_filter()
            return

        # Load both manifests
        self.load_manifests()

        # Check if main manifest was found
        if not self.manifest_data:
            self.gui.status_bar.config(text=tr(f"SD card selected. No manifest.json found (normal for new setup)."))
            # Clear the tree and do nothing else, as there are no components to show.
            self.populate_manager_tree()
        else:
            self.populate_manager_tree()
            self.gui.status_bar.config(text=tr(f"Loaded {len(self.manifest_data.get('components', []))} components from {sd_path}"))
        builder = getattr(self.gui, "builder", None)
        if hasattr(builder, "refresh_sd_filter"):
            builder.refresh_sd_filter()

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

    def _run_card_task(self, title, action, operation=None, count=None):
        """Keep Tk operations on the main thread while card I/O runs in a worker."""
        if getattr(self, "_card_busy", False):
            return
        self._card_busy = True
        window = ttk.Toplevel(self.gui.root)
        window.title(tr(title))
        window.geometry("650x420")
        window.transient(self.gui.root)
        window.grab_set()
        window.protocol("WM_DELETE_WINDOW", lambda: None)
        progress = ttk.Progressbar(window, mode="indeterminate", bootstyle="success")
        progress.pack(fill=X, padx=12, pady=12)
        progress.start()
        log_box = scrolledtext.ScrolledText(window, height=12, wrap="word")
        log_box.pack(fill=BOTH, expand=True, padx=12, pady=5)
        close = ttk.Button(window, text=tr("Close"), state=DISABLED, command=window.destroy)
        close.pack(pady=10)
        self.gui.center_window(window)
        events = queue.Queue()

        def worker():
            if operation: self._history(operation, "started", count)
            try:
                message = action(lambda value: events.put(("log", value)))
                if operation: self._history(operation, "success", count)
                events.put(("done", message))
            except Exception as exc:
                if operation: self._history(operation, "failed", count)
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
            title=tr("Select Pack"),
            filetypes=[("ZIP files", "*.zip"), ("All files", "*.*")]
        )
        
        if pack_file:
            self.gui.pack_path.set(pack_file)
            self.update_install_button_state()

    def update_install_button_state(self):
        """Enable or disable the install button based on SD and Pack paths."""
        state = NORMAL if self.gui.sd_path.get() and self.gui.pack_path.get() and not self._card_busy else DISABLED
        self.gui.install_btn.config(state=state)
        self.gui.preview_install_btn.config(state=state)
        self.gui.verify_package_btn.config(state=NORMAL if self.gui.pack_path.get() and not self._card_busy else DISABLED)

    def manager_verify_package(self):
        """Verify the selected ZIP without accessing or selecting an SD card."""
        if self._card_busy or not self.gui.pack_path.get():
            return
        pack = Path(self.gui.pack_path.get()).expanduser()
        self._card_busy = True
        self.update_install_button_state()
        window = ttk.Toplevel(self.gui.root)
        window.title(tr("Verify Package"))
        window.geometry("540x210")
        window.transient(self.gui.root)
        window.grab_set()
        cancelled = threading.Event()
        ttk.Label(window, text=tr("Checking package integrity...")).pack(pady=15)
        bar = ttk.Progressbar(window, mode="indeterminate")
        bar.pack(fill=X, padx=15, pady=8)
        bar.start()
        cancel = ttk.Button(window, text=tr("Cancel"), command=cancelled.set, bootstyle="warning")
        cancel.pack(pady=8)
        window.protocol("WM_DELETE_WINDOW", cancelled.set)
        def check_cancel():
            if cancelled.is_set():
                raise SafetyError("Package verification cancelled.")
        def worker():
            try:
                result = verify_package(pack, check_cancel=check_cancel)
            except Exception as exc:
                self.gui.post_ui(0, finish, None, str(exc))
            else:
                self.gui.post_ui(0, finish, result, None)
        def finish(result, error):
            bar.stop()
            window.destroy()
            self._card_busy = False
            self.update_install_button_state()
            if cancelled.is_set():
                self.gui.show_custom_info("Verify Package", tr("Package verification cancelled."))
            elif error:
                self.gui.show_custom_info("Package verification failed", error, width=600)
            else:
                status = tr("Package integrity verified") if result["status"] == "verified" else tr("Package integrity unverifiable")
                message = (f"{status}\n{tr('Files')}: {result['file_count']} | {self.format_size(result['total_bytes'])}\n"
                           f"{tr('Content SHA-256')}: {result['content_sha256'] or '-'}\n"
                           f"{tr('Package lock verified')}: {tr('Yes') if result['lock_verified'] else tr('No')}\n\n"
                           + "\n".join(tr(warning) for warning in result["warnings"]))
                self.gui.show_custom_info("Verify Package", message, width=720, height=360)
        self.gui.center_window(window)
        threading.Thread(target=worker, daemon=False).start()

    def manager_compare_pack(self):
        self._inspect_pack(allow_install=False)

    def manager_install_pack(self):
        self._inspect_pack(allow_install=True)

    def _inspect_pack(self, allow_install):
        if self._card_busy:
            return
        try:
            store = self._store()
            pack = Path(self.gui.pack_path.get()).expanduser()
            if (Path.cwd() / "downloads" / "firmware").resolve() in pack.resolve().parents:
                raise SafetyError(tr("Firmware files cannot be installed as a homebrew pack."))
        except (OSError, ValueError) as exc:
            self.gui.show_custom_info("Install refused", str(exc)); return
        self._card_busy = True
        self.update_install_button_state()
        busy = ttk.Toplevel(self.gui.root)
        busy.title(tr("Compare / Preview"));busy.geometry("420x130");busy.transient(self.gui.root);busy.grab_set()
        busy.protocol("WM_DELETE_WINDOW", lambda: None)
        ttk.Label(busy,text=tr("Checking archive and destination...")).pack(pady=15)
        bar=ttk.Progressbar(busy,mode="indeterminate");bar.pack(fill=X,padx=15,pady=8);bar.start()
        def worker():
            try:
                result=preview_install(store.root,pack,backup_storage=store.storage)
            except Exception as exc:
                self.gui.post_ui(0,finish,None,str(exc))
            else:
                self.gui.post_ui(0,finish,result,None)
        def finish(result,error):
            busy.destroy()
            self._card_busy=False
            self.update_install_button_state()
            if error:
                self.gui.show_custom_info("Install refused", error);return
            self._show_preview(store,pack,result,allow_install)
        threading.Thread(target=worker,daemon=False).start()

    @staticmethod
    def _snapshot(result):
        # Free-space counts naturally change; can_install is rechecked separately.
        return preview_snapshot(result)

    def _show_preview(self, store, pack, result, allow_install):
        window=ttk.Toplevel(self.gui.root)
        window.title(tr("Compare / Preview"));window.geometry("820x560");window.transient(self.gui.root);window.grab_set()
        target=result["target"]
        text=(f"{tr('Target')}: {target['path']} ({target.get('device')}, {target.get('filesystem')})\n"
              f"{tr('Pack')}: {pack.name}\n{tr('Free space')}: {self.format_size(target['free_bytes'])} | "
              f"{tr('Required')}: {self.format_size(result['required_bytes'])} | "
              f"{tr('Backup')}: {self.format_size(result['backup_bytes'])}\n"
              + " | ".join(f"{tr(key.title())}: {len(result[key])}" for key in ("added","changed","unchanged","removed")))
        verification = result["verification"]
        verification_status = {"verified": "Package integrity verified",
                               "unverifiable": "Package integrity unverifiable",
                               "invalid": "Package verification failed"}[verification["status"]]
        text += "\n" + tr(verification_status)
        ttk.Label(window,text=text,wraplength=770,justify=LEFT).pack(fill=X,padx=12,pady=8)
        box=scrolledtext.ScrolledText(window,wrap="word",height=20);box.pack(fill=BOTH,expand=True,padx=12,pady=6)
        for v in result["versions"]:
            box.insert(END,f"{v['component']}: {v.get('installed') or '-'} → {v.get('incoming') or '-'} [{tr(v['status'])}]\n")
        for key in ("added","changed","unchanged","removed"):
            box.insert(END,f"\n{tr(key.title())} ({len(result[key])})\n")
            for item in result[key]:
                box.insert(END,f"  {item['path']} ({self.format_size(item.get('size') or 0)})\n")
        for key in ("conflicts","protected","warnings"):
            if result[key]:
                box.insert(END,f"\n{tr(key.title())}\n"+"\n".join(result[key])+"\n")
        box.configure(state=DISABLED)
        def install():
            if not result["can_install"]:
                return
            window.destroy()
            def action(log):
                # Reject a replaced archive or changed card/files before any write.
                store.check()
                backup=store.install(pack,log,expected_snapshot=self._snapshot(result))
                return f"Installation successful. Recovery backup: {backup}"
            self._run_card_task("Install Pack",action,"install",len(result["added"])+len(result["changed"]))
        ttk.Button(window,text=tr("Close"),command=window.destroy).pack(side=RIGHT,padx=12,pady=10)
        if allow_install:
            ttk.Button(window,text=tr("Install with backup"),command=install,bootstyle="warning",state=NORMAL if result["can_install"] else DISABLED).pack(side=LEFT,padx=12,pady=10)
        self.gui.center_window(window)

    def manager_backup_card(self):
        try:
            store = self._store()
            names = ["atmosphere", "sept", "bootloader", "config", "switch", "exosphere.ini",
                     "manifest.json", "trash.json", "component_version.txt", "package-lock.json"]
            names = [n for n in names if card_path(store.root, n).exists()]
            if not names:
                raise SafetyError("No managed homebrew/configuration files on the card.")
        except (OSError, ValueError) as exc:
            self.gui.show_custom_info("Backup refused", str(exc))
            return
        if not self.gui.show_custom_confirm("Backup card",
            f"Source: {store.root}\nBackup managed homebrew files and configurations to {store.storage}?\n"
            "This is not a full SD image; Nintendo and emuMMC data are excluded.",
            yes_text=tr("Backup"), width=500, height=310):
            return
        self._run_card_task("Create backup", lambda log: f"Backup saved: {store.capture(names, 'manual')}", "backup", len(names))

    def manager_restore_backup(self):
        try:
            store = self._store()
            picked = filedialog.askdirectory(title=tr("Select Switch Pack Manager backup"), initialdir=str(store.storage))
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
            yes_text=tr("Restore"), style="warning", width=500, height=320):
            return
        self._run_card_task("Restore backup", lambda log: f"Restored. Recovery backup: {store.restore(folder)}", "restore", len(info["paths"]))

    def on_manager_selection_change(self, event=None):
        """Update selection label when selection changes"""
        self.update_manager_selection_label()
    
    def update_manager_selection_label(self):
        """Update the manager selection count label"""
        selected = self.gui.manager_tree.selection()
        count = len(selected)
        
        files = sum(int(self.gui.manager_tree.set(i, "Files") or 0) for i in selected)
        self.gui.manager_selection_label.config(text=tr(f"{tr('Selected')}: {count} {tr('components')} ({files} {tr('files')})"))
        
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
            self.gui.manager_components_frame.config(text=tr("Installed Components"))
            self.gui.manager_remove_btn.config(text=tr("Move to Trash"), bootstyle="danger",
                                               command=self.manager_move_to_trash)
        else:
            self.gui.manager_trash_btn.config(bootstyle="primary")
            self.gui.manager_installed_btn.config(bootstyle="secondary")
            self.gui.manager_components_frame.config(text=tr("Trash Bin"))
            self.gui.manager_remove_btn.config(text=tr("Restore"), bootstyle="success",
                                               command=self.manager_restore_from_trash)
        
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
            yes_text=tr("Restore"), width=490, height=280):
            return
        def action(log):
            backup, count = restore_components(store, selected)
            return f"Restored {len(selected)} component entries and {count} file(s). Recovery backup: {backup}"
        self._run_card_task("Restore components", action, "restore-components", len(selected))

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
            yes_text=tr("Move to Trash"), style="warning", width=490, height=300):
            return
        def action(log):
            backup, count = trash_components(store, selected)
            return f"Backed up {count} file(s) and moved {len(selected)} component entries to Trash. Backup: {backup}"
        self._run_card_task("Move components to trash", action, "trash", len(selected))

    # ===== DOWNLOAD FUNCTIONALITY =====

    def check_latest_release(self):
        self._check_release("pack")

    def check_latest_firmware(self):
        self._check_release("firmware")

    def _check_release(self, kind):
        is_firmware=kind=="firmware"
        repo=self.FIRMWARE_REPO if is_firmware else self.GITHUB_REPO
        label=self.gui.latest_firmware_label if is_firmware else self.gui.latest_release_label
        button=self.gui.firmware_download_btn if is_firmware else self.gui.download_btn
        refresh=self.gui.firmware_refresh_btn if is_firmware else self.gui.manager_refresh_release_btn
        label.configure(text=tr("Checking..."));button.configure(state=DISABLED);refresh.configure(state=DISABLED)
        def fetch():
            try:
                response=requests.get(f"https://api.github.com/repos/{repo}/releases/latest",
                                      headers={"Accept":"application/vnd.github+json"},timeout=10,allow_redirects=False)
                response.raise_for_status()
                data=response.json()
                if response.status_code != 200 or not isinstance(data,dict):
                    raise ValueError("Invalid release metadata.")
                choices=(".zip",".7z") if is_firmware else (".zip",)
                assets=[a for a in data.get("assets",[]) if isinstance(a,dict) and isinstance(a.get("name"),str) and a["name"].lower().endswith(choices)]
                if not assets: raise ValueError("No supported release asset.")
                asset=assets[0]
                url=asset["browser_download_url"]
                checked_url(url)
                result={"tag":str(data.get("tag_name","Unknown")),"download_url":url,
                        "size":asset.get("size"),"filename":asset["name"],"digest":asset.get("digest")}
                self.gui.post_ui(0,finish,result,None)
            except Exception:
                self.gui.post_ui(0,finish,None,tr("Failed to fetch"))
        def finish(result,error):
            if is_firmware: self.latest_firmware_info=result
            else:self.latest_release_info=result
            refresh.configure(state=NORMAL)
            if error:
                label.configure(text=error,bootstyle="danger");button.configure(state=DISABLED)
            else:
                label.configure(text=f"{result['tag']} ({self.format_size(result['size'] or 0)})",bootstyle="success")
                button.configure(state=DISABLED if self.download_active else NORMAL)
        threading.Thread(target=fetch,daemon=True).start()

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
        return self._download_release("pack")

    def download_latest_firmware(self):
        return self._download_release("firmware")

    def _download_release(self, kind):
        """One release downloader, with separate output directories and no firmware installation."""
        if self.download_active:
            return
        is_firmware = kind == "firmware"
        release = dict((self.latest_firmware_info if is_firmware else self.latest_release_info) or {})
        if not release.get("download_url"):
            self.gui.show_custom_info("Error", "No download URL available. Please refresh release info.")
            return
        folder=Path.cwd()/"downloads"
        if is_firmware:
            if not self.gui.show_custom_confirm("Firmware Pack",tr("Only download firmware you are authorized to use. It will be saved separately, not installed."),yes_text="Continue",no_text="Cancel"):
                return
            folder=confined(folder,"firmware")
        folder.mkdir(exist_ok=True)
        try:
            filename=relative_name(release.get("filename","HATS-pack.zip"))
            if "/" in filename or not filename.lower().endswith((".zip",".7z") if is_firmware else (".zip",)):
                raise SafetyError("Invalid download filename.")
            destination=confined(folder,filename)
            if destination.exists():
                if not self.gui.show_custom_confirm("File Exists",tr("Replace the existing downloaded pack? It will be verified before replacement."),yes_text=tr("Replace"),no_text=tr("Cancel")):
                    return
        except (OSError, ValueError) as exc:
            self.gui.show_custom_info("Download refused",str(exc));return
        self.download_active=True
        self._cancel_download.clear()
        self.gui.download_btn.configure(state=DISABLED)
        self.gui.firmware_download_btn.configure(state=DISABLED)
        self.gui.cancel_download_btn.configure(state=NORMAL)
        self.gui.download_progress_frame.pack(side=LEFT,fill=X,expand=True,padx=10)
        self.gui.download_progress["value"]=0
        self.gui.download_status_label.configure(text=tr("Starting download..."))
        def progress(done,total):
            value=100*done/total if total else 0
            label=f"{tr('Downloaded')}: {self.format_size(done)}" + (f" / {self.format_size(total)} ({value:.1f}%)" if total else "")
            self.gui.post_ui(0,self.update_download_progress,value,label)
        def worker():
            self._history("download","started")
            try:
                res=download_file(release["download_url"],destination,expected_size=release.get("size") or None,
                    expected_digest=release.get("digest"),version=release.get("tag"),cache_dir=Path.cwd()/"cache",
                    progress=progress,cancel=self._cancel_download,chunk_size=int(self.gui.config_data.get("download_chunk_size",2097152)),
                    timeout=30,retries=1)
                self._history("download","success",1)
                self.gui.post_ui(0,self.download_complete,str(res.path),None,res.from_cache,kind)
            except DownloadCancelled:
                self._history("download","cancelled")
                self.gui.post_ui(0,self.download_complete,None,tr("Download cancelled."),False,kind)
            except Exception as exc:
                self._history("download","failed")
                self.gui.post_ui(0,self.download_complete,None,str(exc),False,kind)
        self.download_thread=threading.Thread(target=worker,daemon=False);self.download_thread.start()

    def update_download_progress(self,progress,status_text):
        self.gui.download_progress["value"]=progress
        self.gui.download_status_label.configure(text=status_text)

    def download_complete(self,path,error,from_cache=False,kind="pack"):
        self.download_active=False
        self.gui.download_progress_frame.pack_forget()
        self.gui.download_btn.configure(state=NORMAL if self.latest_release_info and self.latest_release_info.get("download_url") else DISABLED)
        self.gui.firmware_download_btn.configure(state=NORMAL if self.latest_firmware_info and self.latest_firmware_info.get("download_url") else DISABLED)
        self.gui.cancel_download_btn.configure(state=DISABLED)
        if error:
            self.gui.show_custom_info("Download result",error,width=500,height=260)
        else:
            if kind == "pack":
                self.gui.pack_path.set(path)
                self.update_install_button_state()
            self.gui.show_custom_info("Download Complete",f"{tr('Verified cache used.' if from_cache else ('Firmware saved separately.' if kind == 'firmware' else 'Pack downloaded successfully.'))}\n\n{path}",width=500,height=280)
