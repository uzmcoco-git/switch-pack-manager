"""Read-only static checks of a selected local build recipe."""
from dataclasses import dataclass
from pathlib import Path
import re

from src.catalog import validate_component
from src.dependencies import check_selection
from src.i18n import tr
from src.processing import validate_step
from src.repo_scan import literal_asset_pattern
from src.safety import SafetyError, relative_name, confined, PROTECTED, RESERVED_PACK_METADATA

_ARCHIVE = {"unzip_to_root", "unzip_to_path", "unzip_subfolder_to_path", "find_and_copy"}
_RESERVED = set(PROTECTED) | RESERVED_PACK_METADATA


@dataclass(frozen=True)
class PreflightReport:
    errors: tuple
    warnings: tuple
    selected_count: int

    @property
    def ok(self):
        return not self.errors

    def require_ok(self):
        if self.errors:
            raise SafetyError("\n".join(self.errors))


def _msg(template, **kwargs):
    return tr(template).format(**kwargs)


def _identifier(cid):
    return isinstance(cid, str) and re.fullmatch(r"[A-Za-z0-9_-]+", cid)


def _base(value):
    return "" if value in ("", "/", "sd:/") else relative_name(value.lstrip("/\\").replace("\\", "/"))


def _target(step, asset_name):
    action = step["action"]
    base = _base(step.get("target_path", ""))
    if action in ("copy_file_as", "find_and_rename"):
        name = step["target_filename"]
    elif action == "copy_file" and asset_name:
        name = asset_name
    elif action == "copy_file_to_auto_folder" and asset_name:
        name = Path(asset_name).stem + "/" + asset_name
    else:
        return None
    return "/".join(filter(None, (base, name)))


def inspect_selection(catalog, selected_ids, root=None, *, lock=None, check_cancel=lambda: None):
    """Validate local selection, definitions and extras without network or writes.

    Only concrete file destinations are compared, never shared directory targets.
    Even duplicate destinations are warnings: identical contents may be legal.
    """
    selected = tuple(selected_ids)
    root = Path.cwd() if root is None else Path(root)
    errors, warnings = [], []
    destinations = {}
    dynamic = False

    def add_destination(path, cid):
        key = path.casefold()
        for other_key, (other, other_path) in destinations.items():
            if other != cid and (key == other_key or key.startswith(other_key + "/")
                                 or other_key.startswith(key + "/")):
                warning = _msg("Possible destination conflict: {first} and {second} ({path}).",
                               first=other, second=cid, path=path if key == other_key else other_path)
                if warning not in warnings:
                    warnings.append(warning)
        destinations.setdefault(key, (cid, path))

    if not selected:
        errors.append(tr("Please select at least one component to build."))
    elif any(not _identifier(cid) for cid in selected) or len(set(selected)) != len(selected):
        errors.append(tr("Invalid component selection."))
    else:
        try:
            check_selection(catalog, selected)
        except SafetyError as exc:
            # Dependency checker uses localized templates and validated IDs only.
            errors.append(str(exc))
        except (ValueError, TypeError, AttributeError, KeyError):
            errors.append(tr("Invalid component dependency definitions."))
    if lock is not None and (any(not _identifier(cid) for cid in selected)
                             or set(selected) != set(lock.get("order", []))):
        errors.append(tr("Selection differs from the package lock. Reload or clear the lock."))

    for cid in selected:
        check_cancel()
        if not _identifier(cid) or not isinstance(catalog.get(cid), dict):
            continue
        comp = catalog[cid]
        try:
            validate_component(cid, comp)
        except (ValueError, TypeError, AttributeError, KeyError):
            errors.append(_msg("{component}: invalid component source, asset or processing definition.", component=cid))
        assets = comp.get("asset_patterns", [])
        if isinstance(assets, list):
            for index, asset in enumerate(assets, 1):
                if not isinstance(asset, dict):
                    continue
                pattern = asset.get("pattern")
                if comp.get("source_type") == "github_release":
                    if (not isinstance(pattern, str) or not pattern.strip() or
                            pattern in (".", "..") or any(not c.isprintable() or c in "/\\:" for c in pattern)):
                        errors.append(_msg("{component}: invalid filename pattern for asset {number}.",
                                           component=cid, number=index))
                    asset_name = literal_asset_pattern(pattern)
                else:
                    # Do not infer a filename from a potentially sensitive direct URL.
                    asset_name = None
                steps = asset.get("processing_steps", [])
                if not isinstance(steps, list):
                    continue
                steps = steps or [{"action": "unzip_to_root"}]
                if any(isinstance(s, dict) and s.get("action") == "exclude_files" for s in steps) and not any(
                        isinstance(s, dict) and s.get("action") in _ARCHIVE for s in steps):
                    errors.append(_msg("{component}: asset {number} has exclusions without archive extraction.",
                                       component=cid, number=index))
                for step_number, step in enumerate(steps, 1):
                    try:
                        validate_step(step)
                        path = _target(step, asset_name)
                    except (ValueError, TypeError, AttributeError, KeyError):
                        errors.append(_msg("{component}: invalid processing action at asset {number}, step {step}.",
                                           component=cid, number=index, step=step_number))
                        continue
                    if path:
                        add_destination(path, cid)
                    elif step["action"] != "exclude_files":
                        dynamic = True

        extras = comp.get("component_extras", [])
        if not isinstance(extras, list):
            errors.append(_msg("{component}: invalid extra definitions.", component=cid))
            continue
        for index, extra in enumerate(extras, 1):
            check_cancel()
            if not isinstance(extra, dict):
                errors.append(_msg("{component}: invalid extra {number}.", component=cid, number=index))
                continue
            if not all(type(extra.get(key, default)) is bool for key, default in
                       (("enabled", True), ("required", False), ("overwrite", True))):
                errors.append(_msg("{component}: invalid extra {number}.", component=cid, number=index))
                continue
            if not extra.get("enabled", True):
                continue
            try:
                source = relative_name(extra.get("source", ""))
                target = relative_name(extra.get("target", ""))
                if (not source.startswith(f"assets/component_extras/{cid}/")
                        or target.split("/")[0].casefold() in _RESERVED
                        or any(c in target for c in "*?[") or any(c in source for c in "*?[")):
                    raise SafetyError("Invalid extra.")
                path = confined(root, source)
                if path.exists() and not path.is_file():
                    raise SafetyError("Invalid extra.")
            except (OSError, ValueError, TypeError):
                errors.append(_msg("{component}: invalid extra {number}.", component=cid, number=index))
                continue
            if not path.is_file():
                issue = _msg("{component}: required extra {number} is missing.", component=cid, number=index) if extra.get("required", False) else _msg("{component}: optional extra {number} is missing.", component=cid, number=index)
                (errors if extra.get("required", False) else warnings).append(issue)
            else:
                add_destination(target, cid)
    if dynamic:
        warnings.append(tr("Archive contents, wildcard filenames and dynamic processing paths cannot be fully checked until build."))
    return PreflightReport(tuple(dict.fromkeys(errors)), tuple(dict.fromkeys(warnings)), len(selected))
