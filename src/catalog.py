"""Canonical display order and validation without changing nested component data."""
import re
from src.repo_scan import parse_repo
from src.network import checked_url
from src.safety import SafetyError, relative_name
from src.processing import validate_step
from src.dependencies import validate_dependency_rules, validate_dependency_references

CATEGORIES = ("Essential", "Homebrew Apps", "Patches", "Tesla Overlays", "Payloads")
_RANKS = {name.casefold(): i for i, name in enumerate(CATEGORIES)}

def category_key(name):
    name = str(name)
    folded = name.casefold()
    return (_RANKS.get(folded, len(CATEGORIES)), folded, name)

def ordered_catalog(data):
    return dict(sorted(data.items(), key=lambda item: (
        category_key(item[1].get("category", "Unknown")),
        str(item[1].get("name", item[0])).casefold(), item[0].casefold(), item[0])))

def validate_component(cid, component):
    if not re.fullmatch(r"[A-Za-z0-9_-]+", cid) or "/" in relative_name(cid):
        raise SafetyError("Invalid component ID")
    if not str(component.get("name", "")).strip() or not str(component.get("category", "")).strip():
        raise SafetyError("Component name and category are required.")
    validate_dependency_rules(cid, component)
    source = component.get("source_type")
    if source == "github_release":
        if not parse_repo(component.get("repo", "")):
            raise SafetyError("Invalid GitHub repository.")
    elif source == "direct_url":
        checked_url(component.get("repo", ""))
    else:
        raise SafetyError("Invalid source type.")
    assets = component.get("asset_patterns")
    if not isinstance(assets, list) or not assets or source == "direct_url" and len(assets) != 1:
        raise SafetyError("Missing or invalid asset patterns.")
    for asset in assets:
        pattern = asset.get("pattern", "") if isinstance(asset, dict) else ""
        if not isinstance(pattern, str) or not pattern.strip() or (source == "github_release" and pattern == "not_applicable"):
            raise SafetyError("Missing or invalid asset patterns.")
        steps = asset.get("processing_steps", [])
        if not isinstance(steps, list):
            raise SafetyError("Processing steps must be a list.")
        for step in steps:
            validate_step(step)

def validate_ids(data):
    seen = set()
    for cid in data:
        folded = cid.casefold()
        if folded in seen:
            raise SafetyError("Component IDs must be unique (case-insensitive).")
        seen.add(folded)
    for cid, component in data.items():
        validate_dependency_references(cid, component, data)
