"""Read-only archive integrity verification; not publisher authentication."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import zipfile

from src.package_lock import LOCK, MAX_LOCK_BYTES, parse_lock, verify_asset
from src.safety import (SafetyError, zip_entries, relative_name, component_files,
                        checked_tree, RESERVED_PACK_METADATA, PROTECTED,
                        MAX_MEMBERS, MAX_ARCHIVE_BYTES)

MANIFEST_LIMIT = 32 * 1024**2
_SHA = re.compile(r"^[0-9a-f]{64}$")
_METADATA = {"manifest.json", "component_version.txt", LOCK}


def _sha(value):
    if not isinstance(value, str) or not _SHA.fullmatch(value):
        raise SafetyError("Invalid package SHA-256.")
    return value


def _size(value):
    if type(value) is not int or not 0 <= value <= MAX_ARCHIVE_BYTES:
        raise SafetyError("Invalid package byte size.")
    return value


def _json(raw):
    def unique(pairs):
        data = {}
        for key, value in pairs:
            if key in data:
                raise SafetyError("Duplicate package manifest key.")
            data[key] = value
        return data
    try:
        return json.loads(raw, object_pairs_hook=unique)
    except (ValueError, UnicodeError, RecursionError) as exc:
        raise SafetyError("Invalid package manifest JSON.") from exc


def _digest(stream, check_cancel):
    digest = hashlib.sha256()
    size = 0
    for block in iter(lambda: stream.read(1024 * 1024), b""):
        check_cancel()
        digest.update(block)
        size += len(block)
        if size > MAX_ARCHIVE_BYTES:
            raise SafetyError("Package member exceeds size limit.")
    return {"size": size, "sha256": digest.hexdigest()}


def canonical_content_sha256(components, payload):
    """Canonical payload/provenance digest shared with the builder."""
    provenance = {cid: {"version": entry["version"],
                        "assets": [{k: asset[k] for k in ("filename", "size", "sha256")}
                                   for asset in entry["assets"]]}
                  for cid, entry in components.items()}
    data = json.dumps({"schema": 1, "components": provenance, "payload": payload},
                      ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(data).hexdigest()


def _version_tuple(value):
    # Recognize historical generator versions; not an authenticity signal.
    match = re.fullmatch(r"v?(\d{1,6})\.(\d{1,6})\.(\d{1,6})(?:[-+][^\s]+)?", value) if isinstance(value, str) else None
    return tuple(map(int, match.groups())) if match else None


def _modern(manifest, lock):
    version = _version_tuple(manifest.get("builder_version"))
    return (lock is not None or "payload" in manifest or "content_sha256" in manifest
            or any("assets" in entry for entry in manifest.get("components", {}).values())
            or (version is not None and version[0] == 0 and version >= (0, 2, 1))
            or (isinstance(manifest.get("content_hash"), str)
                and len(manifest["content_hash"]) in {12, 64}))


def _validate(archive, files, digests, manifest, lock):
    if not isinstance(manifest, dict) or not isinstance(manifest.get("components", {}), dict):
        raise SafetyError("Invalid package manifest structure.")
    components = manifest.get("components", {})
    if len(components) > MAX_MEMBERS:
        raise SafetyError("Too many manifest components.")
    owned = set()
    for cid, entry in components.items():
        if (not isinstance(cid, str) or not cid or len(cid) > 256
                or any(ord(c) < 32 for c in cid) or not isinstance(entry, dict)):
            raise SafetyError("Invalid manifest component.")
        names = component_files(entry)
        if len(names) != len(entry.get("files", [])):
            raise SafetyError("Duplicate component file path.")
        owned.update(names)
    modern = _modern(manifest, lock)
    if not modern:
        return {"status": "unverifiable", "content_sha256": None, "lock_verified": False,
                "warnings": ["Legacy package: archive structure and CRC checked, but no verifiable payload manifest is available.",
                             "No publisher authentication was performed."]}
    if not components or "payload" not in manifest or "content_sha256" not in manifest or _version_tuple(manifest.get("builder_version")) is None:
        raise SafetyError("Incomplete modern package integrity metadata.")
    digest = _sha(manifest["content_sha256"])
    if manifest.get("content_hash") != digest[:12]:
        raise SafetyError("Package content hash prefix mismatch.")
    payload = manifest["payload"]
    if not isinstance(payload, list) or not payload or len(payload) > MAX_MEMBERS:
        raise SafetyError("Invalid modern payload manifest.")
    if "manifest.json" not in files or "component_version.txt" not in files:
        raise SafetyError("Modern package is missing manager metadata.")
    actual = set(files) - _METADATA
    seen = set()
    canonical = []
    for row in payload:
        if not isinstance(row, dict) or set(row) != {"path", "size", "sha256"}:
            raise SafetyError("Invalid payload entry.")
        path = relative_name(row["path"])
        if path != row["path"] or path in seen or path.split("/")[0].casefold() in RESERVED_PACK_METADATA:
            raise SafetyError("Duplicate or reserved payload path.")
        seen.add(path)
        if path not in actual or digests[path] != {"size": _size(row["size"]), "sha256": _sha(row["sha256"])}:
            raise SafetyError(f"Payload size or SHA-256 mismatch: {path}")
        canonical.append(row)
    if seen != actual or not owned <= seen:
        raise SafetyError("Package payload membership differs from manifest.")
    if [r["path"] for r in canonical] != sorted(seen, key=PurePosixPath):
        raise SafetyError("Payload manifest order is not canonical.")
    asset_count = 0
    for entry in components.values():
        if "files" not in entry or any(relative_name(n) != n for n in entry["files"]):
            raise SafetyError("Invalid modern component file paths.")
        if "version" not in entry or (entry["version"] is not None and
            (not isinstance(entry["version"], str) or not entry["version"]
             or len(entry["version"]) > 256 or any(ord(c) < 32 for c in entry["version"]))):
            raise SafetyError("Invalid modern component version.")
        assets = entry.get("assets")
        if not isinstance(assets, list) or not assets:
            raise SafetyError("Missing component asset provenance.")
        for asset in assets:
            asset_count += 1
            if asset_count > MAX_MEMBERS or not isinstance(asset, dict):
                raise SafetyError("Invalid asset provenance.")
            name = asset.get("filename")
            if not isinstance(name, str) or len(name) > 256 or relative_name(name) != name or "/" in name:
                raise SafetyError("Invalid asset filename.")
            _size(asset.get("size"))
            _sha(asset.get("sha256"))
    if canonical_content_sha256(components, canonical) != digest:
        raise SafetyError("Canonical package content SHA-256 mismatch.")
    version = _version_tuple(manifest.get("builder_version"))
    if lock is None and version is not None and version[0] == 0 and version >= (0, 2, 2):
        raise SafetyError("Modern package lock is missing.")
    if lock is not None:
        if lock["content_sha256"] != digest or lock["order"] != list(components):
            raise SafetyError("Package lock content or component order mismatch.")
        for cid, entry in components.items():
            locked = lock["components"][cid]
            if locked["version"] != entry["version"] or len(locked["assets"]) != len(entry["assets"]):
                raise SafetyError("Package lock component version or asset count mismatch.")
            for expected, actual_asset in zip(locked["assets"], entry["assets"]):
                verify_asset(expected, actual_asset)
    warnings = ["Integrity matches the package's own manifest; no publisher authentication was performed."]
    if lock is None:
        warnings.append("Package has payload integrity metadata but predates the reproducibility lock.")
    return {"status": "verified", "content_sha256": digest, "lock_verified": lock is not None, "warnings": warnings}


def verify_open_archive(archive, infos=None, *, check_cancel=lambda: None):
    """Verify one already-open archive, with one streaming pass over each file."""
    try:
        infos = zip_entries(archive) if infos is None else infos
        files = {}
        digests = {}
        manifest = {}
        lock = None
        for item in infos:
            check_cancel()
            name = relative_name(item.filename)
            root = name.split("/")[0].casefold()
            if root in PROTECTED or root == "trash.json":
                raise SafetyError(f"Forbidden package path: {name}")
            if root in RESERVED_PACK_METADATA and (name not in _METADATA or item.is_dir()):
                raise SafetyError(f"Invalid manager metadata path: {name}")
            if item.is_dir():
                if item.file_size != 0:
                    raise SafetyError("ZIP directory contains unexpected data.")
                with archive.open(item) as stream:
                    if stream.read(1):
                        raise SafetyError("ZIP directory contains unexpected data.")
                continue
            files[name] = item
            if name == "manifest.json" or name == LOCK:
                limit = MANIFEST_LIMIT if name == "manifest.json" else MAX_LOCK_BYTES
                if item.file_size > limit:
                    raise SafetyError("Package metadata exceeds size limit.")
                raw = archive.read(item)
                digests[name] = {"size": len(raw), "sha256": hashlib.sha256(raw).hexdigest()}
                if name == "manifest.json":
                    manifest = _json(raw)
                else:
                    lock = parse_lock(raw)
            else:
                with archive.open(item) as stream:
                    digests[name] = _digest(stream, check_cancel)
            if digests[name]["size"] != item.file_size:
                raise SafetyError(f"ZIP member size mismatch: {name}")
        result = _validate(archive, files, digests, manifest, lock)
        if result["status"] == "unverifiable" and not any(
                n.split("/")[0].lower() in ("atmosphere", "bootloader", "switch") for n in files):
            raise SafetyError("ZIP does not look like a homebrew pack.")
        if result["status"] == "verified" and any(item.is_dir() or relative_name(item.filename) != item.filename for item in infos):
            raise SafetyError("Modern package contains unexpected directory entries or noncanonical paths.")
        return {**result, "file_count": len(files),
                "total_bytes": sum(d["size"] for d in digests.values()), "file_digests": digests}
    except (zipfile.BadZipFile, RuntimeError, NotImplementedError, EOFError) as exc:
        raise SafetyError("ZIP integrity or compression verification failed.") from exc


def verify_package(path, *, check_cancel=lambda: None):
    path = Path(path)
    if path.is_symlink() or not path.is_file():
        raise SafetyError("Select a regular ZIP file.")
    try:
        with zipfile.ZipFile(path) as archive:
            return verify_open_archive(archive, check_cancel=check_cancel)
    except (zipfile.BadZipFile, OSError) as exc:
        raise SafetyError("Could not read the selected ZIP package.") from exc


def verify_staged(staging, result, *, check_cancel=lambda: None):
    """Ensure extraction matches the freshly verified ZIP before any card writes."""
    root = Path(staging)
    actual = {}
    for path in checked_tree(root):
        check_cancel()
        with path.open("rb") as stream:
            actual[path.relative_to(root).as_posix()] = _digest(stream, check_cancel)
    if actual != result["file_digests"]:
        raise SafetyError("Extracted package differs from verified archive.")
