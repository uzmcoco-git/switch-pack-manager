"""Validated, portable processing steps within the temporary package only."""
from pathlib import Path
import shutil
import tempfile

from src.safety import SafetyError, checked_tree, confined, relative_name, same_file, PROTECTED

ACTIONS = (
    "unzip_to_root", "unzip_to_path", "copy_file", "copy_file_to_auto_folder",
    "find_and_rename", "delete_file", "find_and_copy", "unzip_subfolder_to_path",
    "copy_file_as", "copy_folder", "move_path", "exclude_files",
)
_REQUIRED = {
    "unzip_to_path": ("target_path",), "copy_file": ("target_path",),
    "copy_file_to_auto_folder": ("target_path",),
    "find_and_rename": ("source_file_pattern", "target_filename"),
    "delete_file": ("path",), "find_and_copy": ("source_file_pattern",),
    "unzip_subfolder_to_path": ("subfolder_name",),
    "copy_file_as": ("target_path", "target_filename"),
    "copy_folder": ("source_path", "target_path"),
    "move_path": ("source_path", "target_path"),
    "exclude_files": ("path",),
}
_OPTIONAL = {
    "find_and_rename": ("target_path",), "find_and_copy": ("target_path",),
    "unzip_subfolder_to_path": ("target_path",),
}
_RESERVED = set(PROTECTED) | {"manifest.json", "trash.json", "hats_version.txt", "component_version.txt", "package-lock.json"}


def _relative(value, *, root=False, pattern=False):
    if not isinstance(value, str):
        raise SafetyError("Processing path must be text.")
    value = value.replace("\\", "/")
    if value.startswith("//"):
        raise SafetyError("Network or absolute processing path refused.")
    if value == "sd:/" and root:
        return ""
    # Legacy definitions use a leading slash for the *pack* root.
    value = value.removeprefix("/")
    result = relative_name(value, allow_root=root)
    if not pattern and any(ch in result for ch in "*?["):
        raise SafetyError("Wildcard is not allowed in a destination path.")
    if result.split("/", 1)[0].casefold() in _RESERVED:
        raise SafetyError("Protected or manager-owned processing path refused.")
    return result


def validate_step(step):
    if not isinstance(step, dict) or step.get("action") not in ACTIONS:
        raise SafetyError("Unknown processing action.")
    action = step["action"]
    required = _REQUIRED.get(action, ())
    allowed = {"action", *required, *_OPTIONAL.get(action, ())}
    if set(step) - allowed:
        raise SafetyError(f"Unexpected field for {action}.")
    for field in required:
        if not isinstance(step.get(field), str) or not step[field].strip():
            raise SafetyError(f"{action} requires {field}.")
    if "target_path" in step:
        _relative(step["target_path"], root=action != "move_path")
    if "source_path" in step:
        _relative(step["source_path"])
    if "target_filename" in step:
        name = _relative(step["target_filename"])
        if name != step["target_filename"] or "/" in name:
            raise SafetyError("Target filename must be a single filename.")
    for field in ("source_file_pattern", "subfolder_name", "path"):
        if field in step:
            if action == "exclude_files" and field == "path":
                _archive_pattern(step[field])
            else:
                _relative(step[field], pattern=True)
    return step


def _safe_destination(root, name):
    name = _relative(name, root=True)
    path = confined(root, name, allow_root=True)
    current = Path(root)
    for part in name.split("/") if name else ():
        if current.exists():
            if not current.is_dir():
                raise SafetyError(f"File/directory collision: {name}")
            aliases = [p.name for p in current.iterdir() if p.name.casefold() == part.casefold()]
            if any(alias != part for alias in aliases):
                raise SafetyError(f"Case-insensitive path collision: {name}")
        current /= part
    return path


def _copy_set(root, pairs):
    """Preflight the complete operation; never replace different file content."""
    planned = {}
    paths = {}
    for source, name in pairs:
        source = Path(source)
        if source.is_symlink() or not source.is_file():
            raise SafetyError("Processing source is not a regular file.")
        norm = _relative(name)
        target = _safe_destination(root, norm)
        parts = norm.split("/")
        for i in range(1, len(parts) + 1):
            label = "/".join(parts[:i]); key = label.casefold()
            if key in paths and paths[key] != label:
                raise SafetyError(f"Case-insensitive processing collision: {label}")
            paths[key] = label
        if norm in planned:
            if not same_file(planned[norm][0], source):
                raise SafetyError(f"Multiple sources conflict: {norm}")
            continue
        if target.exists() and not same_file(source, target):
            raise SafetyError(f"Existing destination conflicts: {norm}")
        planned[norm] = (source, target)
    for norm in planned:
        parts = norm.split("/")
        if any("/".join(parts[:i]) in planned for i in range(1, len(parts))):
            raise SafetyError(f"File/directory processing collision: {norm}")
    for source, target in planned.values():
        if not target.exists():
            target.parent.mkdir(parents=True, exist_ok=True)
            with source.open("rb") as src, target.open("xb") as dst:
                shutil.copyfileobj(src, dst, 1024 * 1024)
            if target.stat().st_size != source.stat().st_size:
                raise SafetyError("Copied file size mismatch.")
    return [target for _, target in planned.values()]


def _matches(root, pattern, *, recursive=True, directory=None):
    raw = _relative(pattern, pattern=True)
    # A leading slash or explicit nested path is anchored to the package root.
    anchored = pattern.startswith(("/", "\\")) or "/" in raw or not recursive
    iterator = root.glob(raw) if anchored else root.rglob(raw)
    matches = []
    for path in iterator:
        if path.is_symlink():
            raise SafetyError("Processing match is a symbolic link.")
        if directory is True and not path.is_dir():
            continue
        if directory is False and not path.is_file():
            continue
        relative = path.relative_to(root).as_posix()
        _safe_destination(root, relative)
        matches.append(path)
    return sorted(matches, key=lambda p: (p.relative_to(root).as_posix().casefold(), p.as_posix()))


def _archive_pattern(value):
    """Read-only exclusion may include manager metadata inside the archive."""
    if not isinstance(value, str):
        raise SafetyError("Archive exclusion pattern must be text.")
    normalized = value.replace("\\", "/")
    if normalized.startswith("//"):
        raise SafetyError("Invalid archive exclusion pattern.")
    return relative_name(normalized.removeprefix("/"))


def _excluded_files(root, patterns):
    excluded = set()
    for pattern in patterns:
        normal = _archive_pattern(pattern)
        anchored = pattern.startswith(("/", "\\")) or "/" in normal
        matches = root.glob(normal) if anchored else root.rglob(normal)
        for match in matches:
            match = confined(root, match.relative_to(root).as_posix())
            if match.is_dir():
                excluded.update(checked_tree(match))
            elif match.is_file():
                excluded.add(match)
    return excluded


def process_asset(asset, staging, steps, extract, log):
    asset, staging = Path(asset), Path(staging)
    if not asset.is_file() or asset.is_symlink():
        raise SafetyError("Downloaded asset is not a regular file.")
    # Detect a compromised staging tree and validate every step before writing.
    list(checked_tree(staging))
    if not isinstance(steps, list):
        raise SafetyError("Processing steps must be a list.")
    steps = steps or [{"action": "unzip_to_root"}]
    for step in steps:
        validate_step(step)
    exclusions = [step["path"] for step in steps if step["action"] == "exclude_files"]
    if exclusions and not any(step["action"] in ("unzip_to_root", "unzip_to_path", "unzip_subfolder_to_path", "find_and_copy") for step in steps):
        raise SafetyError("Archive exclusions require an extraction or archive copy step.")
    output = []
    for step in steps:
        action = step["action"]
        log(f"  - Executing step: {action}")
        target_base = _relative(step.get("target_path", ""), root=True)
        def under(name):
            return "/".join(filter(None, (target_base, name)))
        if action == "exclude_files":
            # Directive applies before copying from this asset, regardless of position.
            continue
        if action in ("copy_file", "copy_file_to_auto_folder", "copy_file_as"):
            name = relative_name(asset.name)
            if action == "copy_file_to_auto_folder":
                name = relative_name(asset.stem) + "/" + name
            elif action == "copy_file_as":
                name = relative_name(step["target_filename"])
            output.extend(_copy_set(staging, [(asset, under(name))]))
        elif action in ("unzip_to_root", "unzip_to_path", "unzip_subfolder_to_path", "find_and_copy"):
            with tempfile.TemporaryDirectory(dir=asset.parent) as temp:
                unpacked = Path(temp)
                extract(asset, unpacked)
                files = list(checked_tree(unpacked))
                excluded = _excluded_files(unpacked, exclusions)
                files = [p for p in files if p not in excluded]
                if action == "unzip_subfolder_to_path":
                    matches = _matches(unpacked, step["subfolder_name"], recursive=False, directory=True)
                    if len(matches) != 1:
                        raise SafetyError(f"Expected exactly one source folder; found {len(matches)}.")
                    source = matches[0]
                    files = [p for p in files if p.is_relative_to(source)]
                    pairs = [(p, under(p.relative_to(source).as_posix())) for p in files]
                elif action == "find_and_copy":
                    matches = [p for p in _matches(unpacked, step["source_file_pattern"], directory=False) if p not in excluded]
                    pairs = [(p, under(p.name)) for p in matches]
                else:
                    pairs = [(p, under(p.relative_to(unpacked).as_posix())) for p in files]
                if not pairs:
                    raise SafetyError(f"{action}: no matching files in archive.")
                output.extend(_copy_set(staging, pairs))
        elif action in ("copy_folder", "move_path"):
            source = _safe_destination(staging, step["source_path"])
            target = _safe_destination(staging, step["target_path"])
            if not source.exists() or source == target or target.is_relative_to(source):
                raise SafetyError("Source missing or destination lies inside source.")
            if action == "move_path" and target.exists():
                raise SafetyError("Move destination already exists.")
            if source.is_dir():
                pairs = [(p, (target / p.relative_to(source)).relative_to(staging).as_posix())
                         for p in checked_tree(source)]
                if not pairs:
                    raise SafetyError("Source folder contains no regular files.")
            elif action == "move_path" and source.is_file():
                pairs = [(source, target.relative_to(staging).as_posix())]
            else:
                raise SafetyError("copy_folder requires an existing folder.")
            output.extend(_copy_set(staging, pairs))
            if action == "move_path":
                if source.is_dir():
                    shutil.rmtree(source)
                else:
                    source.unlink()
        elif action == "find_and_rename":
            matches = _matches(staging, step["source_file_pattern"], directory=False)
            if len(matches) != 1:
                raise SafetyError(f"Expected exactly one file to rename; found {len(matches)}.")
            source = matches[0]
            target = _safe_destination(staging, under(step["target_filename"]))
            if source != target:
                output.extend(_copy_set(staging, [(source, target.relative_to(staging).as_posix())]))
                source.unlink()
            else:
                output.append(source)
        elif action == "delete_file":
            matches = _matches(staging, step["path"])
            if not matches:
                # Optional cleanup is intentional: versions may omit the file.
                log("    Optional cleanup: no matching file.")
                continue
            for match in sorted(matches, key=lambda p: len(p.parts), reverse=True):
                if match.is_dir():
                    shutil.rmtree(match)
                else:
                    match.unlink(missing_ok=True)
                log(f"    Removed: {match.relative_to(staging).as_posix()}")
    return [p for p in dict.fromkeys(output) if p.is_file() and not p.is_symlink()]
