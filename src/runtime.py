"""Per-user Linux/macOS runtime paths and optional native credential vault."""
from pathlib import Path
import os
import platform
import shutil
import copy
import hashlib
import json

from src.catalog import ordered_catalog, validate_ids, validate_component
from src.safety import SafetyError, confined, load_json, write_json

SERVICE = "Switch Pack Manager"
ACCOUNT = "GitHub PAT"


def app_data_dir():
    override = os.environ.get("SWITCH_PACK_MANAGER_DATA_DIR")
    if override:
        root = Path(override).expanduser()
    elif platform.system() == "Darwin":
        root = Path.home() / "Library" / "Application Support" / "SwitchPackManager"
    else:
        root = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / "SwitchPackManager"
    if not root.is_absolute() or root.is_symlink():
        raise SafetyError("Switch Pack Manager data directory must be absolute and not a symbolic link.")
    return root


def normalize_catalog(data):
    """Convert legacy asset fields without changing component IDs or choices."""
    if not isinstance(data, dict):
        raise SafetyError("Invalid component catalog.")
    result = copy.deepcopy(data)
    for key, component in result.items():
        if not isinstance(key, str) or not isinstance(component, dict):
            raise SafetyError("Invalid component entry.")
        legacy = "asset_pattern" in component or "processing_steps" in component
        if legacy:
            pattern = component.get("asset_pattern")
            if not pattern and component.get("source_type") == "direct_url":
                pattern = "not_applicable"
            if not pattern:
                raise SafetyError(f"Missing legacy asset pattern: {key}")
            converted = [{"pattern": pattern,
                          "processing_steps": component.get("processing_steps", [])}]
            if "asset_patterns" in component and component["asset_patterns"] != converted:
                raise SafetyError(f"Conflicting asset formats: {key}; review before migration.")
            component["asset_patterns"] = converted
            component.pop("asset_pattern", None)
            component.pop("processing_steps", None)
        assets = component.get("asset_patterns")
        # Retain incomplete user-only drafts; the editor can complete them.
        # Do not coerce or overwrite unknown draft fields during migration.
        if assets is None and not legacy and not component.get("source_type"):
            continue
        if not isinstance(assets, list) or not assets:
            raise SafetyError(f"Missing asset patterns: {key}")
        if component.get("source_type") == "direct_url" and len(assets) != 1:
            raise SafetyError(f"Direct URL requires exactly one asset: {key}")
        for asset in assets:
            if (not isinstance(asset, dict) or not isinstance(asset.get("pattern"), str)
                    or not asset["pattern"] or not isinstance(asset.get("processing_steps"), list)
                    or any(not isinstance(step, dict) for step in asset["processing_steps"])):
                raise SafetyError(f"Invalid asset configuration: {key}")
    validate_ids(result)
    return ordered_catalog(result)


def _catalog_digest(data):
    encoded = json.dumps(data, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _catalogs(source, root):
    path = confined(Path(root), "components.json")
    local = normalize_catalog(load_json(path))
    incoming = normalize_catalog(load_json(confined(Path(source), "components.json")))
    return path, local, incoming


def preview_catalog_update(source, root=None):
    """Compare bundled catalog with local; no writes and no automatic replacements."""
    _, local, incoming = _catalogs(source, root or app_data_dir())
    return {
        "added": sorted(incoming.keys() - local.keys()),
        "changed": sorted(key for key in local.keys() & incoming.keys() if local[key] != incoming[key]),
        "local_only": sorted(local.keys() - incoming.keys()),
        "unchanged": sorted(key for key in local.keys() & incoming.keys() if local[key] == incoming[key]),
        "local_digest": _catalog_digest(local),
        "source_digest": _catalog_digest(incoming),
    }


def apply_catalog_update(source, preview, selected_ids, root=None):
    """Apply only explicitly reviewed additions/replacements, never delete locally."""
    root = root or app_data_dir()
    path, local, incoming = _catalogs(source, root)
    if (preview.get("local_digest") != _catalog_digest(local)
            or preview.get("source_digest") != _catalog_digest(incoming)):
        raise SafetyError("Catalog changed since preview. Review the update again.")
    selected = set(selected_ids)
    allowed = {key for key, value in incoming.items() if local.get(key) != value}
    if not selected <= allowed:
        raise SafetyError("Selection includes a component outside the reviewed updates.")
    if selected:
        for key in selected:
            if incoming[key].get("source_type"):
                validate_component(key, incoming[key])
            local[key] = incoming[key]
        validate_ids(local)
        local = ordered_catalog(local)
        write_json(path, local)
    return local


def builtin_presets(catalog):
    """Suggested component choices; never save or overwrite user selections."""
    minimal = ("atmosphere", "hekate")
    standard = (*minimal, "Daybreak", "90dns_tester", "jksv", "sphaira")
    return {name: {"components": [key for key in ids if key in catalog],
                   "manual_versions": {}}
            for name, ids in (("Minimal", minimal), ("Standard", standard), ("Custom", ()))}


def merge_builtin_presets(catalog, saved):
    defaults = builtin_presets(catalog)
    defaults.update(copy.deepcopy(saved))
    return defaults


def prepare_data(source):
    source = Path(source).resolve()
    root = app_data_dir()
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    if not root.is_dir():
        raise SafetyError("Invalid Switch Pack Manager data directory.")
    for item in ("components.json",):
        dst = confined(root, item)
        if not dst.exists():
            write_json(dst, normalize_catalog(load_json(source / item)))
        else:
            existing = load_json(dst)
            normalized = normalize_catalog(existing)
            if normalized != existing or list(normalized) != list(existing):
                write_json(dst, normalized)
    extras = confined(root, "assets/component_extras")
    if not extras.exists():
        extras.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(source / "assets" / "component_extras", extras)
    for folder in ("downloads", "backups"):
        confined(root, folder).mkdir(exist_ok=True, mode=0o700)
    return root


def secure_keyring():
    try:
        import keyring
        backend = keyring.get_keyring()
        module = type(backend).__module__
        if module in ("keyring.backends.macOS", "keyring.backends.SecretService", "keyring.backends.kwallet"):
            return backend
        # Chainer may contain plaintext fallback; deliberately refuse it.
    except Exception:
        pass
    return None


def load_token():
    backend = secure_keyring()
    if backend is not None:
        try:
            return backend.get_password(SERVICE, ACCOUNT) or ""
        except Exception:
            pass
    return ""


def save_token(value, persistent):
    backend = secure_keyring()
    if persistent and value:
        if backend is None:
            raise SafetyError("No supported native credential vault. Token remains session-only.")
        backend.set_password(SERVICE, ACCOUNT, value)
    elif backend is not None:
        if backend.get_password(SERVICE, ACCOUNT):
            backend.delete_password(SERVICE, ACCOUNT)
