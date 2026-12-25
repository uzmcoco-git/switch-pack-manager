"""Per-user Linux/macOS runtime paths and optional native credential vault."""
from pathlib import Path
import os
import platform
import shutil

from src.safety import SafetyError, confined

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


def prepare_data(source):
    source = Path(source).resolve()
    root = app_data_dir()
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    if not root.is_dir():
        raise SafetyError("Invalid Switch Pack Manager data directory.")
    for item in ("components.json",):
        dst = confined(root, item)
        if not dst.exists():
            shutil.copy2(source / item, dst)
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
