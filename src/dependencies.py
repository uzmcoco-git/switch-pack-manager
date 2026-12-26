"""Explicit optional dependency rules; no implicit selections or version guesses."""
import re
import json
from src.i18n import tr
from src.safety import SafetyError

FIELDS = ("requires", "conflicts", "compatible_versions")
_ID = re.compile(r"[A-Za-z0-9_-]+\Z")


def _fail(message, **values):
    raise SafetyError(tr(message).format(**values))


def _ids(value, field, owner):
    if (not isinstance(value, list) or any(not isinstance(item, str) or not _ID.fullmatch(item)
                                           or item == owner for item in value)
            or len(set(value)) != len(value)):
        _fail("Invalid dependency rule: {component} / {field}.", component=owner, field=field)
    return value


def parse_version_rules(text):
    """Reject duplicate JSON keys and non-object inputs before save."""
    if not text.strip():
        return {}
    def unique(pairs):
        data = {}
        for key, value in pairs:
            if key in data:
                _fail("Compatible versions must be a JSON object without duplicate keys.")
            data[key] = value
        return data
    try:
        data = json.loads(text, object_pairs_hook=unique)
    except json.JSONDecodeError:
        _fail("Compatible versions must be a JSON object.")
    if not isinstance(data, dict):
        _fail("Compatible versions must be a JSON object.")
    return data


def validate_dependency_rules(owner, component):
    """Validate schema with exact IDs and exact, non-empty release tags."""
    requires = _ids(component.get("requires", []), "requires", owner)
    conflicts = _ids(component.get("conflicts", []), "conflicts", owner)
    if set(requires) & set(conflicts):
        _fail("Dependency is both required and conflicting: {component}.", component=owner)
    versions = component.get("compatible_versions", {})
    if not isinstance(versions, dict):
        _fail("Invalid dependency rule: {component} / {field}.", component=owner, field="compatible_versions")
    for dep, tags in versions.items():
        if (dep not in requires or not isinstance(tags, list) or not tags
                or any(not isinstance(tag, str) or not tag or tag != tag.strip()
                       or len(tag) > 255 or not tag.isprintable() or tag == "N/A" for tag in tags)
                or len(set(tags)) != len(tags)):
            _fail("Invalid dependency rule: {component} / {field}.", component=owner, field="compatible_versions")
    return requires, conflicts, versions


def validate_dependency_references(owner, component, catalog):
    requires, conflicts, versions = validate_dependency_rules(owner, component)
    for dep in requires + conflicts:
        if dep not in catalog:
            _fail("Unknown dependency ID: {component} -> {dependency}.", component=owner, dependency=dep)
    return requires, conflicts, versions


def check_selection(catalog, selected_ids):
    """Fail before downloads; never auto-select or deselect any components."""
    selected = set(selected_ids)
    for owner in sorted(selected):
        if owner not in catalog:
            _fail("Unknown selected component: {component}.", component=owner)
        requires, conflicts, _ = validate_dependency_references(owner, catalog[owner], catalog)
        for dep in requires:
            if dep not in selected:
                _fail("Missing required component: {component} requires {dependency}.", component=owner, dependency=dep)
        for dep in conflicts:
            if dep in selected:
                _fail("Conflicting components: {component} and {dependency}.", component=owner, dependency=dep)


def check_resolved_versions(catalog, selected_ids, resolved_versions):
    """Only actual resolved release tags can satisfy exact compatibility rules."""
    selected = set(selected_ids)
    check_selection(catalog, selected)
    for owner in sorted(selected):
        _, _, versions = validate_dependency_rules(owner, catalog[owner])
        for dep, allowed in versions.items():
            tag = resolved_versions.get(dep)
            if catalog[dep].get("source_type") != "github_release" or not isinstance(tag, str) or not tag or tag == "N/A":
                _fail("Actual release tag unavailable: {component} requires {dependency}.", component=owner, dependency=dep)
            if tag not in allowed:
                _fail("Incompatible release: {component} requires {dependency} in [{allowed}], resolved {tag}.",
                      component=owner, dependency=dep, allowed=", ".join(allowed), tag=tag)
