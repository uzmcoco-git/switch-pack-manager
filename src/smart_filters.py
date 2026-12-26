"""Read-only installed status and deterministic selection/filter helpers."""
import re
from src.safety import mount_root, card_path, load_json, SafetyError

STATUS_FILTERS = ("All", "Selected", "Installed", "Update available", "Different available version")


def installed_components(sd_path):
    """Read the same main manifest used by Manager, never the last build/trash."""
    if not sd_path:
        return None, "No SD card selected; installed status unknown."
    try:
        root = mount_root(sd_path)
        data = load_json(card_path(root, "manifest.json"))
        if data is None:
            return None, "No SD card manifest; installed status unknown."
        if not isinstance(data, dict) or not isinstance(data.get("components"), dict):
            raise SafetyError("Invalid manifest")
        if any(not isinstance(v, dict) for v in data["components"].values()):
            raise SafetyError("Invalid component metadata")
        return data["components"], "Installed status from selected SD manifest."
    except (OSError, ValueError):
        return None, "SD manifest unavailable; installed status unknown."


def version_relation(installed, available):
    """Only strict dotted numeric release versions have trusted ordering."""
    if not isinstance(installed, str) or not isinstance(available, str):
        return "unknown"
    if any(not tag.strip() or tag.strip().casefold() in ("n/a", "unknown", "latest", "none") for tag in (installed, available)):
        return "unknown"
    if installed == available:
        return "same"
    numeric = re.compile(r"[vV]?(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)")
    left, right = numeric.fullmatch(installed[:80]), numeric.fullmatch(available[:80])
    if len(installed) > 80 or len(available) > 80:
        return "different"
    if left and right:
        old, new = tuple(map(int, left.groups())), tuple(map(int, right.groups()))
        if new > old:
            return "newer"
        if new < old:
            return "older"
        return "same"
    return "different"


def matches_status(cid, component, selected, installed, status):
    if status == "All":
        return True
    if status == "Selected":
        return cid in selected
    if installed is None or cid not in installed:
        return False
    if status == "Installed":
        return True
    if component.get("source_type") != "github_release":
        return False
    # Only a known fetched release, not a built/downloaded/manual version.
    available = component.get("asset_info", {}).get("available_version")
    relation = version_relation(installed[cid].get("version"), available)
    return (status == "Update available" and relation == "newer"
            or status == "Different available version" and relation == "different")


def merge_visible_selection(selected, visible, selected_visible):
    """Replacing the visible selection must not modify hidden selections."""
    visible = set(visible)
    return (set(selected) - visible) | (set(selected_visible) & visible)
