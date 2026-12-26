"""A local reproducibility lock, not a publisher signature or download URL list."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re
import zipfile

from src.safety import SafetyError, confined, relative_name, zip_entries, MAX_ARCHIVE_BYTES, MAX_MEMBERS
from src.network import checked_url
from urllib.parse import quote, urlunsplit

LOCK = "package-lock.json"
MAX_LOCK_BYTES = 8 * 1024 * 1024
_SHA = re.compile(r"^[0-9a-f]{64}$")


def _digest(data):
    return hashlib.sha256(json.dumps(data, ensure_ascii=False, sort_keys=True,
                                     separators=(",", ":")).encode()).hexdigest()


def _sha(value):
    if not isinstance(value, str) or not _SHA.fullmatch(value):
        raise SafetyError("Invalid lock SHA-256.")
    return value


def _text(value):
    if not isinstance(value, str) or not value or len(value) > 256 or any(ord(c) < 32 for c in value):
        raise SafetyError("Invalid lock text.")
    return value


def _filename(value):
    name = relative_name(_text(value))
    if "/" in name or name != value:
        raise SafetyError("Lock asset must be a filename.")
    return name


def recipe_snapshot(catalog, selected, root=None, check_cancel=lambda: None):
    """Hash current definitions and extras without storing paths/URLs or secrets."""
    root = Path.cwd() if root is None else Path(root)
    if not selected or len(selected) > MAX_MEMBERS or len(set(selected)) != len(selected):
        raise SafetyError("Invalid lock component selection.")
    result = {}
    for cid in selected:
        check_cancel()
        component = catalog.get(cid)
        if not isinstance(component, dict):
            raise SafetyError("Lock component not in the local catalog.")
        definition = {k: v for k, v in component.items() if k != "asset_info"}
        extras = []
        for entry in component.get("component_extras", []):
            if not entry.get("enabled", True):
                continue
            owner = relative_name(cid)
            source = relative_name(entry.get("source", ""))
            if "/" in owner or not source.startswith(f"assets/component_extras/{owner}/"):
                raise SafetyError("Invalid lock extra source.")
            path = confined(root, source)
            if not path.exists():
                if entry.get("required", False):
                    raise SafetyError("Required lock extra missing.")
                extras.append({"source": source, "sha256": None})
                continue
            if not path.is_file():
                raise SafetyError("Lock extra is not a file.")
            h = hashlib.sha256()
            with path.open("rb") as stream:
                for block in iter(lambda: stream.read(1024 * 1024), b""):
                    check_cancel()
                    h.update(block)
            extras.append({"source": source, "sha256": h.hexdigest()})
        result[cid] = _digest({"definition": definition, "extras": extras})
    return result


def validate_lock(lock):
    if not isinstance(lock, dict) or set(lock) != {"schema", "order", "components", "content_sha256"} or type(lock["schema"]) is not int or lock["schema"] != 1:
        raise SafetyError("Unsupported package lock.")
    order = lock["order"]
    components = lock["components"]
    if not isinstance(order, list) or not order or len(order) > MAX_MEMBERS or not isinstance(components, dict):
        raise SafetyError("Invalid lock component list.")
    for cid in order:
        _text(cid)
    if len(set(order)) != len(order) or set(order) != set(components):
        raise SafetyError("Invalid lock component order.")
    _sha(lock["content_sha256"])
    count = 0
    for cid in order:
        entry = components[cid]
        if not isinstance(entry, dict) or set(entry) != {"recipe_sha256", "version", "assets"}:
            raise SafetyError("Invalid locked component.")
        _sha(entry["recipe_sha256"])
        if entry["version"] is not None:
            _text(entry["version"])
        assets = entry["assets"]
        if not isinstance(assets, list) or not assets:
            raise SafetyError("Missing locked assets.")
        for asset in assets:
            count += 1
            if count > MAX_MEMBERS or not isinstance(asset, dict) or set(asset) != {"filename", "size", "sha256", "address"}:
                raise SafetyError("Invalid lock asset metadata.")
            _filename(asset["filename"])
            if type(asset["size"]) is not int or not 0 <= asset["size"] <= MAX_ARCHIVE_BYTES:
                raise SafetyError("Invalid lock asset size.")
            _sha(asset["sha256"])
            address = asset["address"]
            if address is not None:
                if not isinstance(address, str) or len(address) > 4096:
                    raise SafetyError("Invalid lock display address.")
                parsed = checked_url(address)
                if parsed.query or parsed.fragment:
                    raise SafetyError("Lock display address contains private parameters.")
    return lock


def parse_lock(raw):
    if len(raw) > MAX_LOCK_BYTES:
        raise SafetyError("Package lock exceeds size limit.")
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise SafetyError("Duplicate lock key.")
            result[key] = value
        return result
    return validate_lock(json.loads(raw, object_pairs_hook=unique))


def read_lock(path):
    path = Path(path)
    if path.is_symlink() or not path.is_file():
        raise SafetyError("Invalid package lock path.")
    if path.suffix.lower() == ".zip":
        try:
            with zipfile.ZipFile(path) as archive:
                zip_entries(archive)
                info = archive.getinfo(LOCK)
                if info.is_dir() or info.file_size > MAX_LOCK_BYTES:
                    raise SafetyError("Invalid or oversized package lock.")
                return parse_lock(archive.read(info))
        except (zipfile.BadZipFile, KeyError) as exc:
            raise SafetyError("ZIP has no valid root package lock.") from exc
    if path.stat().st_size > MAX_LOCK_BYTES:
        raise SafetyError("Invalid or oversized package lock.")
    with path.open("rb") as stream:
        return parse_lock(stream.read(MAX_LOCK_BYTES + 1))


def assert_recipe(lock, catalog, selected, recipes):
    validate_lock(lock)
    if list(selected) != lock["order"]:
        raise SafetyError("Lock component selection or build order differs.")
    for cid in selected:
        entry = lock["components"][cid]
        component = catalog[cid]
        if entry["recipe_sha256"] != recipes[cid]:
            raise SafetyError(f"Locked recipe or extras changed: {cid}")
        kind = component.get("source_type")
        if kind not in {"github_release", "direct_url"} or (entry["version"] is None) != (kind == "direct_url"):
            raise SafetyError("Locked source type or version differs.")
        for asset in entry["assets"]:
            if asset["address"] != _address(component, entry["version"], asset["filename"]):
                raise SafetyError("Lock display address differs from local catalog.")
        if len(entry["assets"]) != len(component.get("asset_patterns", [])):
            raise SafetyError("Locked asset count differs.")


def _address(component, version, filename):
    if component.get("source_type") == "github_release":
        repo = component.get("repo", "")
        if re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo) and version:
            return f"https://github.com/{repo}/releases/download/{quote(version, safe='')}/{quote(filename, safe='')}"
    elif component.get("source_type") == "direct_url":
        parsed = checked_url(component.get("repo"))
        # Preserve public origin only: direct path segments themselves may contain credentials.
        return urlunsplit((parsed.scheme, parsed.netloc, "", "", ""))
    return None


def make_lock(manifest, selected, recipes, catalog):
    return validate_lock({
        "schema": 1, "order": list(selected), "content_sha256": manifest["content_sha256"],
        "components": {cid: {"recipe_sha256": recipes[cid],
                             "version": manifest["components"][cid]["version"],
                             "assets": [{**{k: a[k] for k in ("filename", "size", "sha256")},
                                         "address": _address(catalog[cid], manifest["components"][cid]["version"], a["filename"])}
                                        for a in manifest["components"][cid]["assets"]]}
                       for cid in selected}
    })


def verify_asset(expected, actual):
    if any(actual.get(k) != expected[k] for k in ("filename", "size", "sha256")):
        raise SafetyError("Locked asset bytes or identity differ.")
