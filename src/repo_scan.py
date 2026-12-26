"""Read-only, bounded GitHub repository/release discovery."""
import json
import re
from dataclasses import dataclass
from datetime import datetime
from urllib.parse import urlsplit
from urllib.request import Request
from urllib.error import HTTPError
from src.network import open_https

MAX_RESPONSE = 2 * 1024 * 1024
MAX_ASSETS = 250


class ScanError(ValueError):
    """Safe, fixed diagnostic; never includes remote data or credentials."""


def parse_repo(value):
    try:
        value = value.strip()
        if "://" in value:
            parsed = urlsplit(value)
            if (parsed.scheme != "https" or parsed.netloc.lower() not in ("github.com", "www.github.com")
                    or parsed.query or parsed.fragment):
                return None
            value = parsed.path.strip("/")
        if value.endswith(".git"):
            value = value[:-4]
        parts = value.split("/")
        if len(parts) != 2:
            return None
        owner, repo = parts
        if not re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})", owner):
            return None
        if not re.fullmatch(r"[A-Za-z0-9_.-]{1,100}", repo) or repo in (".", ".."):
            return None
        return f"{owner}/{repo}"
    except (AttributeError, ValueError):
        return None


def _safe_text(value, limit):
    if not isinstance(value, str):
        return ""
    return "".join(c for c in value[:limit] if c.isprintable() or c == "\n")


def literal_asset_pattern(name):
    """Only suggest unambiguous literals for the builder's case-insensitive glob."""
    if (not isinstance(name, str) or not 1 <= len(name) <= 255
            or name in (".", "..") or name != name.strip()
            or any(not c.isprintable() or c in "/\\:*?[]" for c in name)):
        return None
    return name


@dataclass(frozen=True)
class RepoScan:
    repo: str
    name: str
    description: str
    tag: str
    published: str
    assets: tuple
    omitted: int = 0


def _fetch(path, token):
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "SwitchPackManager",
               "X-GitHub-Api-Version": "2022-11-28"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = Request("https://api.github.com" + path, headers=headers)
    try:
        with open_https(req, timeout=12) as response:
            raw = response.read(MAX_RESPONSE + 1)
        if len(raw) > MAX_RESPONSE:
            raise ScanError("GitHub response exceeded the scan limit.")
        result = json.loads(raw)
        if not isinstance(result, dict):
            raise ScanError("Invalid GitHub response.")
        return result
    except HTTPError as exc:
        if exc.code == 404 and path.endswith("/releases/latest"):
            return None
        if exc.code in (401, 403, 429):
            raise ScanError("GitHub denied the request or limited the scan.") from None
        raise ScanError("GitHub repository or release could not be read.") from None
    except ScanError:
        raise
    except Exception:
        raise ScanError("GitHub repository or release could not be read.") from None


def scan_repo(repo, token=""):
    repo = parse_repo(repo)
    if not repo:
        raise ScanError("Invalid Repository")
    base = "/repos/" + repo
    meta = _fetch(base, token)
    canonical = parse_repo(meta.get("full_name", ""))
    name = _safe_text(meta.get("name"), 100)
    if not canonical or canonical.lower() != repo.lower() or not name or name.lower() != canonical.split("/")[1].lower():
        raise ScanError("Invalid GitHub response.")
    description = _safe_text(meta.get("description"), 1000)
    release = _fetch(base + "/releases/latest", token)
    if release is None:
        return RepoScan(canonical, name, description, "", "", ())
    tag = _safe_text(release.get("tag_name"), 200)
    published = _safe_text(release.get("published_at"), 40)
    try:
        datetime.fromisoformat(published.replace("Z", "+00:00"))
    except ValueError:
        raise ScanError("Invalid GitHub response.") from None
    assets = release.get("assets")
    if (not tag or release.get("draft") is not False or release.get("prerelease") is not False
            or not isinstance(assets, list)):
        raise ScanError("Invalid GitHub response.")
    names = [literal_asset_pattern(item.get("name")) if isinstance(item, dict) else None for item in assets]
    # Any duplicate or case collision is unsafe for the case-insensitive builder.
    counts = {}
    for n in names:
        if n:
            counts[n.casefold()] = counts.get(n.casefold(), 0) + 1
    safe = tuple(n for n in names[:MAX_ASSETS] if n and counts[n.casefold()] == 1)
    return RepoScan(canonical, name, description, tag, published, safe, len(assets) - len(safe))
