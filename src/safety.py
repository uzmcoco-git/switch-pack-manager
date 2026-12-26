"""Linux/macOS safety primitives. Never requires administrative privileges."""
from __future__ import annotations

import hashlib
import json
import os
import re
import plistlib
import subprocess
import sys
from pathlib import Path, PurePosixPath
import shutil
import stat
import tempfile
import uuid
import zipfile

MAX_ARCHIVE_BYTES = 16 * 1024**3
MAX_MEMBERS = 100_000
PROTECTED = {"nintendo", "emummc", ".hatskitpro-card-id"}
CARD_MARKER = ".hatskitpro-card-id"
RESERVED_PACK_METADATA = {"manifest.json", "trash.json", "component_version.txt", "package-lock.json"}


class SafetyError(ValueError):
    pass


def relative_name(value: str, *, allow_root=False) -> str:
    if not isinstance(value, str) or any(ord(c) < 32 for c in value):
        raise SafetyError("Invalid path.")
    value = value.replace("\\", "/")
    if allow_root and value in ("", "/", "sd:/"):
        return ""
    if not value or value.startswith("/") or ":" in value:
        raise SafetyError(f"Absolute or invalid path: {value!r}")
    pieces = value.rstrip("/").split("/")
    if any(p in ("", ".", "..") for p in pieces):
        raise SafetyError(f"Unsafe path: {value!r}")
    return "/".join(pieces)


def confined(root, name, *, allow_root=False):
    root = Path(root)
    name = relative_name(name, allow_root=allow_root)
    if root.is_symlink() or not root.is_dir():
        raise SafetyError("Root must be an existing non-symlink directory.")
    path = root
    for part in name.split("/") if name else ():
        path = path / part
        if path.is_symlink():
            raise SafetyError(f"Symbolic link refused: {path}")
        if path.exists() and not (path.is_file() or path.is_dir()):
            raise SafetyError(f"Special file refused: {path}")
    return path


def pack_target(root, value):
    """Component definitions historically use /switch or / for pack-relative paths."""
    value = str(value).replace("\\", "/")
    if value.startswith("//"):
        raise SafetyError("Invalid pack path.")
    if value in ("", "/", "sd:/"):
        return confined(root, "", allow_root=True)
    return confined(root, value.lstrip("/"))


def check_members(entries):
    """Validate names, type, case collisions, ancestors and uncompressed size."""
    seen = {}
    files = set()
    directories = set()
    total = 0
    for name, size, is_dir in entries:
        if type(size) is not int or size < 0:
            raise SafetyError("Unknown archive member size.")
        name = relative_name(name)
        parts = name.split("/")
        for i in range(1, len(parts)+1):
            path = "/".join(parts[:i])
            key = path.casefold()
            if key in seen and seen[key] != path:
                raise SafetyError(f"Case-insensitive path collision: {path}")
            seen[key] = path
            if i < len(parts) or is_dir:
                if key in files:
                    raise SafetyError(f"File/directory collision: {path}")
                directories.add(key)
            else:
                if key in files or key in directories:
                    raise SafetyError(f"Duplicate or conflicting file: {path}")
                files.add(key)
        total += size
        if total > MAX_ARCHIVE_BYTES or len(seen) > MAX_MEMBERS:
            raise SafetyError("Archive exceeds extraction limits.")
    return total


def zip_entries(archive):
    infos = archive.infolist()
    if len(infos) > MAX_MEMBERS:
        raise SafetyError("Too many archive entries.")
    entries = []
    for item in infos:
        mode = (item.external_attr >> 16) & 0o170000
        if mode not in (0, stat.S_IFREG, stat.S_IFDIR):
            raise SafetyError(f"Archive link/special file refused: {item.filename}")
        if item.flag_bits & 1:
            raise SafetyError("Encrypted archives are not supported.")
        entries.append((item.filename, item.file_size, item.is_dir()))
    check_members(entries)
    return infos


def extract_zip(archive_path, destination):
    destination = Path(destination)
    with zipfile.ZipFile(archive_path) as archive:
        infos = zip_entries(archive)
        total = sum(i.file_size for i in infos)
        if total > shutil.disk_usage(destination).free:
            raise SafetyError("Not enough free space to extract ZIP.")
        output = []
        for item in infos:
            target = confined(destination, item.filename)
            if item.is_dir():
                target.mkdir(parents=True, exist_ok=True)
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(item) as source, target.open("wb") as result:
                    shutil.copyfileobj(source, result, 1024*1024)
                if target.stat().st_size != item.file_size:
                    raise SafetyError("Extracted file size mismatch.")
                output.append(relative_name(item.filename))
        return output


def extract_7z(archive_path, destination):
    import py7zr
    destination = Path(destination)
    with tempfile.TemporaryDirectory(prefix="hats-7z-") as tmp:
        temp = Path(tmp)
        with py7zr.SevenZipFile(archive_path, "r") as archive:
            entries = []
            for item in archive.list():
                if item.is_symlink or not (item.is_directory or item.is_file):
                    raise SafetyError(f"Unsupported 7z member: {item.filename}")
                entries.append((item.filename, item.uncompressed or 0, item.is_directory))
            if len(entries) > MAX_MEMBERS:
                raise SafetyError("Too many archive entries.")
            total = check_members(entries)
            if total > shutil.disk_usage(temp).free or total > shutil.disk_usage(destination).free:
                raise SafetyError("Not enough free space to extract 7z.")
            archive.extractall(path=temp)
        result = []
        extracted = {p.relative_to(temp).as_posix(): p for p in checked_tree(temp)}
        expected = {relative_name(n): s for n, s, d in entries if not d}
        if set(extracted) != set(expected):
            raise SafetyError("7z extraction does not match validated metadata.")
        for name, src in extracted.items():
            if src.stat().st_size != expected[name]:
                raise SafetyError("Extracted 7z file size mismatch.")
            target = confined(destination, name)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, target)
            result.append(name)
        return result


def checked_tree(root):
    root = Path(root)
    if root.is_symlink() or not root.is_dir():
        raise SafetyError("Unsafe tree root.")
    device = root.stat().st_dev
    for base, dirs, files in os.walk(root, followlinks=False):
        for item in dirs + files:
            p = Path(base) / item
            if p.is_symlink() or not (p.is_dir() or p.is_file()):
                raise SafetyError(f"Link/special file refused: {p}")
            if p.stat().st_dev != device or os.path.ismount(p):
                raise SafetyError(f"Nested mount refused: {p}")
            if p.is_file():
                yield p


def atomic_write(path, content):
    path = Path(path)
    if path.is_symlink() or path.exists() and not path.is_file():
        raise SafetyError(f"Unsafe file: {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".hats-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as out:
            out.write(content)
            out.flush()
            os.fsync(out.fileno())
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def write_json(path, data):
    atomic_write(path, (json.dumps(data, indent=2, ensure_ascii=False) + "\n").encode("utf-8"))


def load_json(path, default=None):
    path = Path(path)
    if not path.exists():
        return default
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 32*1024**2:
        raise SafetyError(f"Invalid JSON file: {path}")
    return json.loads(path.read_text(encoding="utf-8"))


CARD_FILESYSTEMS = {"vfat", "msdos", "fat", "fat32", "exfat"}


def mount_info(root):
    """Return exact mount metadata, or refuse when origin cannot be verified."""
    root = Path(root)
    if sys.platform.startswith("linux"):
        def decode(value):
            return re.sub(r"\\([0-7]{3})", lambda m: chr(int(m[1], 8)), value)
        try:
            lines = Path("/proc/self/mountinfo").read_text().splitlines()
            matches = []
            for line in lines:
                left, right = line.split(" - ", 1)
                fields, fs = left.split(), right.split()
                if decode(fields[4]) == str(root):
                    matches.append((fields, fs))
            if len(matches) != 1:
                raise SafetyError("SD mount origin is ambiguous or unknown.")
            fields, fs = matches[0]
            device = decode(fs[1])
            if decode(fields[3]) != "/" or not device.startswith("/dev/"):
                raise SafetyError("Bind mounts and non-device mounts are not SD targets.")
            if fs[0] not in CARD_FILESYSTEMS or "rw" not in fields[5].split(","):
                raise SafetyError("Select a writable FAT32 or exFAT SD mount.")
            dev_stat = Path(device).stat()
            if not stat.S_ISBLK(dev_stat.st_mode):
                raise SafetyError("SD mount device is not a block device.")
            sysdev = Path(f"/sys/dev/block/{os.major(dev_stat.st_rdev)}:{os.minor(dev_stat.st_rdev)}")
            if not sysdev.exists():
                raise SafetyError("Cannot verify removable SD device origin.")
            ancestry = [sysdev.resolve(), *sysdev.resolve().parents]
            removable = any((p / "removable").is_file() and
                            (p / "removable").read_text().strip() == "1" for p in ancestry)
            usb = any((p / "subsystem").is_symlink() and
                      (p / "subsystem").resolve().name == "usb" for p in ancestry)
            sd = any((p / "type").is_file() and
                     (p / "type").read_text().strip() == "SD" for p in ancestry)
            if not (removable or usb or sd):
                raise SafetyError("Internal or unverified block-device mounts are not SD targets.")
            return {"device": device, "filesystem": fs[0]}
        except SafetyError:
            raise
        except (OSError, IndexError, ValueError) as exc:
            raise SafetyError("Cannot verify SD mount metadata.") from exc
    if sys.platform == "darwin":
        try:
            result = subprocess.run(["/usr/sbin/diskutil", "info", "-plist", str(root)],
                                    capture_output=True, timeout=5, check=True)
            info = plistlib.loads(result.stdout)
            fs = str(info.get("FilesystemType", "")).lower()
            if (info.get("MountPoint") != str(root) or (info.get("Internal") is not False and info.get("RemovableMedia") is not True)
                    or info.get("ReadOnlyVolume") is not False or fs not in CARD_FILESYSTEMS):
                raise SafetyError("Select a writable external FAT32 or exFAT volume.")
            device = info.get("DeviceNode")
            if not isinstance(device, str) or not device.startswith("/dev/disk"):
                raise SafetyError("Cannot verify SD device.")
            return {"device": device, "filesystem": fs}
        except SafetyError:
            raise
        except (OSError, subprocess.SubprocessError, ValueError, plistlib.InvalidFileException) as exc:
            raise SafetyError("Cannot verify SD mount metadata.") from exc
    raise SafetyError("SD target verification is supported on Linux and macOS only.")


def mount_root(path, *, require_mount=True):
    if not path or not str(path).strip():
        raise SafetyError("Select your SD card root first.")
    root = Path(path).expanduser()
    if not root.is_absolute() or not root.is_dir():
        raise SafetyError("Select an absolute mounted directory, not a symbolic link.")
    if root.is_symlink() or (require_mount and any(p.is_symlink() for p in root.parents)):
        raise SafetyError("Symbolic link in SD target path.")
    root = root.resolve()
    home = Path.home().resolve()
    if root == Path("/") or root == home or root in home.parents:
        raise SafetyError("System and home directories are not SD card targets.")
    if require_mount:
        if not os.path.ismount(root):
            raise SafetyError("Select the mount root of the SD card, not an ordinary folder.")
        if any(root == Path(p) or Path(p) in root.parents
               for p in ("/boot", "/efi", "/etc", "/usr", "/var", "/sys", "/proc",
                         "/dev", "/System", "/Library", "/Applications", "/private")):
            raise SafetyError("System mount targets are forbidden.")
        mount_info(root)
    if not os.access(root, os.W_OK | os.X_OK):
        raise SafetyError("SD card is not writable.")
    return root


def card_path(root, name):
    name = relative_name(name)
    if name.split("/")[0].casefold() in PROTECTED:
        raise SafetyError(f"Protected card data: {name}")
    root = Path(root)
    target = confined(root, name)
    current = root
    for part in name.split("/"):
        if current.is_dir():
            matches = [p.name for p in current.iterdir() if p.name.casefold() == part.casefold()]
            if matches and matches != [part]:
                raise SafetyError(f"Case-insensitive card path conflict: {name}")
        current = current / part
        if current.exists() and (os.path.ismount(current) or current.stat().st_dev != root.stat().st_dev):
            raise SafetyError(f"Nested mount refused: {name}")
    return target


def card_id(root, create=False):
    marker = confined(root, CARD_MARKER)
    if not marker.exists():
        if not create:
            raise SafetyError("This SD card has no Switch Pack Manager backup identity.")
        atomic_write(marker, (uuid.uuid4().hex + "\n").encode())
    value = marker.read_text(encoding="ascii").strip()
    if len(value) != 32 or any(c not in "0123456789abcdef" for c in value):
        raise SafetyError("Invalid card identity marker.")
    return value


def remove_path(path):
    if path.is_symlink():
        raise SafetyError(f"Symbolic link refused: {path}")
    if path.is_dir():
        list(checked_tree(path))
        shutil.rmtree(path)
    elif path.is_file():
        path.unlink()
    elif path.exists():
        raise SafetyError(f"Special file refused: {path}")


def collapse(names):
    out = []
    for name in sorted(set(relative_name(n) for n in names), key=lambda n: (n.count("/"), n)):
        if any(name == p or name.startswith(p+"/") for p in out):
            continue
        out.append(name)
    return out


class CardBackup:
    """Backup before modifying actual card paths. Backups live off the card."""
    def __init__(self, root, storage, *, require_mount=True):
        self.root = mount_root(root, require_mount=require_mount)
        storage = Path(storage).expanduser()
        if require_mount and any(p.is_symlink() for p in (storage, *storage.parents)):
            raise SafetyError("Backup storage cannot traverse symbolic links.")
        self.storage = storage.resolve()
        if self.storage == self.root or self.root in self.storage.parents:
            raise SafetyError("Backup storage must be outside the SD card.")
        parent = next(p for p in (self.storage, *self.storage.parents) if p.exists())
        if require_mount and parent.stat().st_dev == self.root.stat().st_dev:
            raise SafetyError("Backup storage must be on a different device.")
        self.storage.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.require_mount = require_mount
        st = self.root.stat()
        self.identity = (st.st_dev, st.st_ino)

    def check(self):
        root = self.root
        if (not root.is_dir() or root.is_symlink()
                or self.require_mount and not os.path.ismount(root)
                or not os.access(root, os.W_OK | os.X_OK)):
            raise SafetyError("SD card unavailable or disconnected.")
        st = root.stat()
        if (st.st_dev, st.st_ino) != self.identity:
            raise SafetyError("SD card changed or disconnected.")

    def capture(self, names, kind):
        self.check()
        names = collapse(names)
        sources = [(name, card_path(self.root, name)) for name in names]
        size = 0
        for _, source in sources:
            if source.is_dir():
                size += sum(p.stat().st_size for p in checked_tree(source))
            elif source.is_file():
                size += source.stat().st_size
        if size > shutil.disk_usage(self.storage).free:
            raise SafetyError("Not enough local space for backup.")
        folder = self.storage / uuid.uuid4().hex
        data = folder / "files"
        data.mkdir(parents=True, mode=0o700)
        existing = []
        try:
            for name, source in sources:
                self.check()
                if source.exists():
                    dest = confined(data, name)
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    if source.is_dir():
                        shutil.copytree(source, dest)
                    else:
                        shutil.copy2(source, dest)
                    existing.append(name)
            write_json(folder / "backup.json", {
                "schema": 1, "card_id": card_id(self.root, create=True), "kind": kind,
                "paths": names, "existing": existing,
            })
            return folder
        except Exception:
            shutil.rmtree(folder)
            raise

    def metadata(self, folder):
        self.check()
        folder = Path(folder)
        if folder.parent.resolve() != self.storage or folder.is_symlink() or not folder.is_dir():
            raise SafetyError("Choose a Switch Pack Manager backup from local backup storage.")
        info = load_json(folder / "backup.json")
        if not isinstance(info, dict) or info.get("schema") != 1 or info.get("card_id") != card_id(self.root):
            raise SafetyError("Backup does not belong to this SD card.")
        paths = info.get("paths")
        existing = info.get("existing")
        if not isinstance(paths, list) or not isinstance(existing, list) or not set(existing) <= set(paths):
            raise SafetyError("Invalid backup manifest.")
        for name in paths:
            card_path(self.root, name)
        data = confined(folder, "files")
        for name in existing:
            source = confined(data, name)
            if not source.exists():
                raise SafetyError("Backup file is missing.")
            if source.is_dir():
                list(checked_tree(source))
        return info

    def restore(self, folder, *, protect_current=True):
        folder = Path(folder)
        info = self.metadata(folder)
        recovery = self.capture(info["paths"], "before-restore") if protect_current else None
        try:
            self._restore(folder, info)
        except Exception as exc:
            if recovery is not None:
                try:
                    self._restore(recovery, self.metadata(recovery))
                except Exception as rollback:
                    raise SafetyError(f"Restore failed; recovery backup: {recovery}: {rollback}") from exc
            raise
        return recovery

    def _restore(self, folder, info):
        data = confined(folder, "files")
        for name in info["paths"]:
            self.check()
            dest = card_path(self.root, name)
            remove_path(dest)
            if name in info["existing"]:
                source = confined(data, name)
                dest.parent.mkdir(parents=True, exist_ok=True)
                if source.is_dir():
                    shutil.copytree(source, dest)
                else:
                    shutil.copy2(source, dest)

    def install(self, archive_path, log=lambda _: None, *, expected_snapshot=None):
        self.check()
        from src.operations import preview_install, preview_snapshot
        plan = preview_install(self.root, archive_path, backup_storage=self.storage,
                               require_mount=self.require_mount)
        if not plan["can_install"]:
            problems = plan["protected"] + plan["conflicts"] + plan["warnings"]
            raise SafetyError("Installation preflight failed: " + "; ".join(problems[:5]))
        if expected_snapshot is not None and preview_snapshot(plan) != expected_snapshot:
            raise SafetyError("The pack or card changed since preview. Compare again.")
        with tempfile.TemporaryDirectory(prefix="hats-install-") as tmp:
            staging = Path(tmp)
            names = extract_zip(archive_path, staging)
            from src.package_verify import verify_staged
            verify_staged(staging, plan["verification"])
            from src.package_lock import LOCK, read_lock
            if LOCK in names:
                read_lock(confined(staging, LOCK))
                names.remove(LOCK)
            if any(n.split("/")[0].casefold() == LOCK for n in names):
                raise SafetyError("Package lock must be a single root JSON file.")
            if not names or not any(n.split("/")[0].lower() in ("atmosphere", "bootloader", "switch") for n in names):
                raise SafetyError("ZIP does not look like a HATS/homebrew pack.")
            # Validate all destinations and protect games/emulated NAND.
            for name in names:
                card_path(self.root, name)
            if any(n.casefold() == "trash.json" for n in names):
                raise SafetyError("A pack must not contain trash metadata.")
            pack_manifest = load_json(confined(staging, "manifest.json"), {}) or {}
            if not isinstance(pack_manifest, dict) or not isinstance(pack_manifest.get("components", {}), dict):
                raise SafetyError("Invalid pack manifest.")
            for entry in pack_manifest.get("components", {}).values():
                if not isinstance(entry, dict):
                    raise SafetyError("Invalid component metadata.")
                for name in component_files(entry):
                    card_path(self.root, name)
                    if not confined(staging, name).is_file():
                        log(f"Manifest references a file absent from the ZIP: {name}")
            cleanup = install_cleanup(self.root)
            backup = self.capture(cleanup + names, "install")
            log(f"Validated ZIP and saved backup to {backup}")
            try:
                # Staging extraction and backup completed before removing old files.
                self.check()
                for name in cleanup:
                    remove_path(card_path(self.root, name))
                for name in names:
                    self.check()
                    dest = card_path(self.root, name)
                    if dest.is_dir():
                        raise SafetyError(f"Directory conflicts with pack file: {name}")
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(confined(staging, name), dest)
                log(f"Installed {len(names)} files. Original state backed up.")
            except Exception as exc:
                try:
                    self.restore(backup, protect_current=False)
                except Exception as rollback:
                    raise SafetyError(f"Installation failed; recovery backup: {backup}: {rollback}") from exc
                raise SafetyError(f"Installation failed; prior files restored: {exc}") from exc
            return backup


def install_cleanup(root):
    return ["atmosphere", "sept", "manifest.json", "trash.json", "component_version.txt", "package-lock.json"]


def component_files(component):
    files = component.get("files", [])
    if not isinstance(files, list):
        raise SafetyError("Invalid component file manifest.")
    names = {relative_name(name) for name in files}
    if any(name.split("/")[0].casefold() in RESERVED_PACK_METADATA for name in names):
        raise SafetyError("Component manifest cannot own manager metadata.")
    return names


def same_file(a, b):
    def digest(path):
        h = hashlib.sha256()
        with path.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024*1024), b""):
                h.update(chunk)
        return h.digest()
    return a.is_file() and b.is_file() and a.stat().st_size == b.stat().st_size and digest(a) == digest(b)


def manifests(store):
    main = load_json(card_path(store.root, "manifest.json"), {}) or {}
    trash = load_json(card_path(store.root, "trash.json"), {}) or {}
    for value in (main, trash):
        if not isinstance(value, dict) or not isinstance(value.get("components", {}), dict):
            raise SafetyError("Invalid manifest format.")
        value.setdefault("components", {})
    return main, trash


def save_manifests(store, main, trash):
    store.check()
    write_json(card_path(store.root, "manifest.json"), main)
    write_json(card_path(store.root, "trash.json"), trash)


def trash_components(store, selected):
    main, trash = manifests(store)
    components = main["components"]
    selected = list(dict.fromkeys(selected))
    if not selected or any(k not in components or k in trash["components"] for k in selected):
        raise SafetyError("Selected components are missing or already in trash.")
    remaining = set()
    for key, entry in components.items():
        if key not in selected:
            remaining.update(n.casefold() for n in component_files(entry))
    selected_files = {}
    files = set()
    for key in selected:
        owned = set()
        for name in component_files(components[key]):
            path = card_path(store.root, name)
            if path.exists() and not path.is_file():
                raise SafetyError(f"Manifest must list individual files: {name}")
            if path.is_file() and name.casefold() not in remaining:
                owned.add(name)
        selected_files[key] = sorted(owned)
        files.update(owned)
    backup = store.capture(["manifest.json", "trash.json", *files], "trash")
    try:
        for name in sorted(files):
            store.check()
            card_path(store.root, name).unlink()
        for key in selected:
            entry = components.pop(key)
            entry["hats_backup"] = backup.name
            entry["hats_removed_files"] = selected_files[key]
            trash["components"][key] = entry
        save_manifests(store, main, trash)
    except Exception as exc:
        try:
            store.restore(backup, protect_current=False)
        except Exception as rollback:
            raise SafetyError(f"Trash failed; recovery backup: {backup}: {rollback}") from exc
        raise SafetyError(f"Trash failed; prior files restored: {exc}") from exc
    return backup, len(files)


def restore_components(store, selected):
    main, trash = manifests(store)
    selected = list(dict.fromkeys(selected))
    if not selected or any(k not in trash["components"] or k in main["components"] for k in selected):
        raise SafetyError("Selected trash entries are missing or already installed.")
    paths = {}
    for key in selected:
        entry = trash["components"][key]
        backup_id = entry.get("hats_backup")
        removed = entry.get("hats_removed_files")
        if not isinstance(backup_id, str) or len(backup_id) != 32 or any(c not in "0123456789abcdef" for c in backup_id) or not isinstance(removed, list):
            raise SafetyError("Old trash entry has no real backup. Reinstall its component from a verified pack.")
        backup = confined(store.storage, backup_id)
        info = store.metadata(backup)
        if info["kind"] != "trash" or not set(removed) <= set(info["existing"]):
            raise SafetyError("Trash backup does not match removed files.")
        for name in removed:
            src = confined(backup / "files", name)
            dest = card_path(store.root, name)
            if not src.is_file():
                raise SafetyError("Trash backup missing file.")
            if dest.exists() and not same_file(src, dest):
                raise SafetyError(f"Cannot overwrite a different installed file: {name}")
            if name in paths and not same_file(paths[name], src):
                raise SafetyError(f"Conflicting files in selected backups: {name}")
            paths[name] = src
    recovery = store.capture(["manifest.json", "trash.json", *paths], "before-trash-restore")
    try:
        for name, source in paths.items():
            store.check()
            target = card_path(store.root, name)
            if not target.exists():
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source, target)
        for key in selected:
            entry = trash["components"].pop(key)
            entry.pop("hats_backup", None)
            entry.pop("hats_removed_files", None)
            main["components"][key] = entry
        save_manifests(store, main, trash)
    except Exception as exc:
        try:
            store.restore(recovery, protect_current=False)
        except Exception as rollback:
            raise SafetyError(f"Restore failed; recovery backup: {recovery}: {rollback}") from exc
        raise SafetyError(f"Restore failed; prior state restored: {exc}") from exc
    return recovery, len(paths)
