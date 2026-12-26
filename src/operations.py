"""Read-only install preview and bounded, privacy-preserving local history."""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import zipfile
import threading

from src.safety import (
    SafetyError, mount_root, mount_info, card_path, relative_name, zip_entries,
    install_cleanup, checked_tree, collapse, load_json, write_json, component_files,
    PROTECTED,
)

MANIFEST_LIMIT = 32 * 1024**2


def _digest(stream):
    h = hashlib.sha256()
    for block in iter(lambda: stream.read(1024 * 1024), b""):
        h.update(block)
    return h.hexdigest()


def _versions(manifest):
    if not isinstance(manifest, dict) or not isinstance(manifest.get("components", {}), dict):
        raise SafetyError("Invalid pack manifest.")
    result = {}
    for key, component in manifest.get("components", {}).items():
        if (not isinstance(key, str) or not key or len(key) > 256
                or any(ord(c) < 32 for c in key) or not isinstance(component, dict)):
            raise SafetyError("Invalid component metadata.")
        version = component.get("version")
        if version is not None and (not isinstance(version, str) or len(version) > 256
                                    or any(ord(c) < 32 for c in version)):
            raise SafetyError("Invalid component version.")
        component_files(component)
        result[key] = version
    return result


def _compare_versions(old, new):
    # Version tags need not be semantic versions. Do not guess ordering.
    return [{"component": key, "installed": old.get(key), "incoming": new.get(key),
             "status": ("added" if key not in old else "not_in_pack" if key not in new
                        else "unknown" if old[key] is None or new[key] is None
                        else "unchanged" if old[key] == new[key] else "changed")}
            for key in sorted(old.keys() | new.keys())]


def target_info(root, require_mount=True):
    """Validated mount summary. No files are created."""
    root = mount_root(root, require_mount=require_mount)
    disk = shutil.disk_usage(root)
    metadata = mount_info(root) if require_mount else {"device": None, "filesystem": None}
    return dict(path=str(root), total_bytes=disk.total, free_bytes=disk.free, **metadata)


def preview_install(root, archive_path, *, backup_storage=None, require_mount=True):
    """Inspect validated archive and mounted destination without writing either.

    Space requirement conservatively counts all incoming bytes, not reclaimed data.
    Results describe a snapshot, not authorization or an assurance against races.
    """
    root = mount_root(root, require_mount=require_mount)
    stat_before = root.stat()
    identity = (stat_before.st_dev, stat_before.st_ino)
    disk = shutil.disk_usage(root)
    metadata = mount_info(root) if require_mount else {"device": None, "filesystem": None}
    plan = dict(target=dict(path=str(root), total_bytes=disk.total, free_bytes=disk.free, **metadata),
                added=[], changed=[], unchanged=[], removed=[], conflicts=[], protected=[],
                required_bytes=0, backup_bytes=0, enough_space=True, can_install=False,
                versions=[], warnings=[])
    cleanup = install_cleanup(root)
    incoming = set()
    old_versions, new_versions = {}, {}
    old_valid, new_valid = True, True
    archive_path = Path(archive_path)
    if archive_path.is_symlink() or not archive_path.is_file():
        raise SafetyError("Select a regular ZIP package.")
    with zipfile.ZipFile(archive_path) as archive:
        infos = zip_entries(archive)
        files = {relative_name(i.filename): i for i in infos if not i.is_dir()}
        from src.package_lock import LOCK
        from src.package_verify import verify_open_archive
        try:
            verification = verify_open_archive(archive, infos)
            plan["verification"] = verification
            plan["warnings"].extend(verification["warnings"])
        except (SafetyError, OSError, ValueError) as exc:
            plan["verification"] = {"status": "invalid", "warnings": [], "file_digests": {}}
            plan["conflicts"].append(f"Package integrity: {exc}")
            plan["protected"] = [relative_name(i.filename) for i in infos
                                 if relative_name(i.filename).split("/")[0].casefold() in PROTECTED]
            # Invalid archive must not be read or considered for installation again.
            return plan
        files.pop(LOCK, None)
        incoming = set(files)
        if not files or not any(n.split("/")[0].lower() in ("atmosphere", "bootloader", "switch") for n in files):
            plan["conflicts"].append("ZIP does not look like a homebrew pack.")
        plan["required_bytes"] = sum(i.file_size for i in files.values())
        if metadata["filesystem"] in {"vfat", "fat", "fat32", "msdos"}:
            for name, entry in files.items():
                if entry.file_size >= 2**32:
                    plan["conflicts"].append(f"FAT32 file size limit exceeded: {name}")
        for info in infos:
            name = relative_name(info.filename)
            if name.split("/")[0].casefold() == LOCK:
                continue  # ZIP-only recipe, not installed on the card.
            if name.split("/")[0].casefold() in PROTECTED:
                plan["protected"].append(name)
                continue
            if name.casefold() == "trash.json":
                plan["conflicts"].append("Pack contains trash metadata.")
                continue
            try:
                dest = card_path(root, name)
                if any(p.is_file() for p in dest.parents if p != root and root in p.parents):
                    raise SafetyError("Parent is an existing file.")
                if dest.exists() and (info.is_dir() != dest.is_dir()):
                    raise SafetyError("File/directory conflict.")
                if info.is_dir():
                    continue
                digest = verification["file_digests"][name]["sha256"]
                detail = dict(path=name, size=info.file_size, sha256=digest)
                if not dest.exists():
                    plan["added"].append(detail)
                else:
                    detail["previous_size"] = dest.stat().st_size
                    with dest.open("rb") as stream:
                        detail["previous_sha256"] = _digest(stream)
                    plan["unchanged" if digest == detail["previous_sha256"] else "changed"].append(detail)
            except SafetyError as exc:
                plan["conflicts"].append(f"{name}: {exc}")
        try:
            if "manifest.json" in files:
                info = files["manifest.json"]
                if info.file_size > MANIFEST_LIMIT:
                    raise SafetyError("Pack manifest too large.")
                manifest = json.loads(archive.read(info))
                new_versions = _versions(manifest)
                for entry in manifest.get("components", {}).values():
                    for name in component_files(entry):
                        card_path(root, name)
                        if name not in incoming:
                            plan["warnings"].append(f"Manifest references absent file: {name}")
        except (SafetyError, ValueError, UnicodeError) as exc:
            new_valid = False
            plan["conflicts"].append(f"Incoming manifest: {exc}")
        try:
            old_versions = _versions(load_json(card_path(root, "manifest.json"), {}) or {})
        except (SafetyError, ValueError, OSError) as exc:
            old_valid = False
            plan["warnings"].append(f"Existing manifest not comparable: {exc}")
    plan["versions"] = _compare_versions(old_versions, new_versions) if old_valid and new_valid else []
    for name in cleanup:
        try:
            path = card_path(root, name)
            descendants = checked_tree(path) if path.is_dir() else [path] if path.is_file() else []
            for p in descendants:
                rel = p.relative_to(root).as_posix()
                if rel not in incoming:
                    plan["removed"].append(dict(path=rel, size=p.stat().st_size, sha256=None))
        except SafetyError as exc:
            plan["conflicts"].append(f"{name}: {exc}")
    for name in collapse(cleanup + list(incoming)):
        try:
            path = card_path(root, name)
            if path.is_dir():
                plan["backup_bytes"] += sum(p.stat().st_size for p in checked_tree(path))
            elif path.is_file():
                plan["backup_bytes"] += path.stat().st_size
        except SafetyError as exc:
            plan["conflicts"].append(f"{name}: {exc}")
    plan["enough_space"] = plan["required_bytes"] <= disk.free
    if not plan["enough_space"]:
        plan["warnings"].append("Not enough destination space for incoming files (conservative).")
    if backup_storage is not None:
        storage = Path(backup_storage).expanduser().resolve()
        if storage == root or root in storage.parents:
            raise SafetyError("Backup storage must be off-card.")
        parent = next(p for p in (storage, *storage.parents) if p.exists())
        if require_mount and parent.stat().st_dev == root.stat().st_dev:
            raise SafetyError("Backup storage shares the SD device.")
        if plan["backup_bytes"] > shutil.disk_usage(parent).free:
            plan["enough_space"] = False
            plan["warnings"].append("Insufficient local backup space.")
    current = root.stat()
    if (current.st_dev, current.st_ino) != identity:
        raise SafetyError("SD target changed during preview.")
    plan["can_install"] = not (plan["protected"] or plan["conflicts"]) and plan["enough_space"]
    return plan


def preview_snapshot(result):
    """Stable approved preview fields; space counts naturally change."""
    return tuple(result[key] for key in ("added", "changed", "unchanged", "removed",
                                        "versions", "conflicts", "protected", "verification"))


_HISTORY_LOCK = threading.Lock()


class OperationHistory:
    """Store only allowlisted action/status codes, UTC timestamps and optional count."""
    OPERATIONS = {"install", "backup", "restore", "trash", "restore-components",
                  "build", "download", "update", "delete", "export", "import"}
    STATUSES = {"started", "success", "failed", "cancelled"}

    def __init__(self, storage, *, card_root=None, limit=200):
        self.storage = Path(storage).expanduser()
        if not self.storage.is_absolute():
            raise SafetyError("History storage must be absolute.")
        if any(p.is_symlink() for p in (self.storage, *self.storage.parents)):
            raise SafetyError("History storage cannot traverse symbolic links.")
        self.storage = self.storage.resolve()
        self.card_root = Path(card_root).resolve() if card_root else None
        self.limit = max(1, min(int(limit), 1000))
        self.path = self.storage / "operation-history.json"
        self._check()

    def _check(self):
        if any(p.is_symlink() for p in (self.path, self.storage, *self.storage.parents)):
            raise SafetyError("History storage cannot traverse symbolic links.")
        if self.card_root:
            if self.storage == self.card_root or self.card_root in self.storage.parents:
                raise SafetyError("History must be stored off-card.")
            parent = next(p for p in (self.storage, *self.storage.parents) if p.exists())
            if os.path.ismount(self.card_root) and parent.stat().st_dev == self.card_root.stat().st_dev:
                raise SafetyError("History must be stored outside SD device.")

    def entries(self):
        self._check()
        data = load_json(self.path, [])
        if not isinstance(data, list) or len(data) > 1000:
            raise SafetyError("Invalid operation history.")
        result = []
        for item in data:
            if not isinstance(item, dict) or item.get("operation") not in self.OPERATIONS or item.get("status") not in self.STATUSES:
                raise SafetyError("Invalid operation history entry.")
            timestamp = item.get("timestamp")
            if not isinstance(timestamp, str) or len(timestamp) > 40:
                raise SafetyError("Invalid history timestamp.")
            try:
                parsed = datetime.fromisoformat(timestamp)
                if parsed.tzinfo is None:
                    raise ValueError()
            except ValueError as exc:
                raise SafetyError("Invalid history timestamp.") from exc
            row = dict(timestamp=parsed.isoformat(), operation=item["operation"], status=item["status"])
            count = item.get("count")
            if count is not None:
                if type(count) is not int or not 0 <= count <= 100_000_000:
                    raise SafetyError("Invalid history count.")
                row["count"] = count
            result.append(row)
        return result[:self.limit]

    def record(self, operation, status, *, count=None):
        if operation not in self.OPERATIONS or status not in self.STATUSES:
            raise SafetyError("Unknown operation or status.")
        if count is not None and (type(count) is not int or not 0 <= count <= 100_000_000):
            raise SafetyError("Invalid history count.")
        row = dict(timestamp=datetime.now(timezone.utc).isoformat(), operation=operation, status=status)
        if count is not None:
            row["count"] = count
        with _HISTORY_LOCK:
            entries = self.entries()
            self.storage.mkdir(parents=True, exist_ok=True, mode=0o700)
            self._check()
            write_json(self.path, [row, *entries][:self.limit])
        return row
