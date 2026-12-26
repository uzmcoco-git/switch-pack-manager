"""Shared streamed downloads, a verified local cache, and read-only app updates.

Cache policy: trusted upstream SHA-256 permits content-addressed reuse across
sources. Without a supplied SHA-256, reuse is limited to an explicit released
version and an immutable GitHub API release-asset ID, and the bytes must match
the locally recorded SHA-256 fingerprint every time. A local fingerprint is
not an upstream signature. Mutable/unversioned direct URLs are never reused.
No URL, query string, credential, or token is saved in cache metadata.
"""
from __future__ import annotations

from contextlib import contextmanager, suppress
from dataclasses import dataclass
import hashlib
from http.client import IncompleteRead, HTTPException
import json
import os
from pathlib import Path
import re
import socket
import stat
import tempfile
import threading
import time
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request

from src.network import checked_url, open_https
from src.safety import MAX_ARCHIVE_BYTES, SafetyError

DEFAULT_CHUNK = 1024 * 1024
_MAX_METADATA = 4096
_MAX_RELEASE_JSON = 8 * 1024 * 1024
_CACHE_LOCK = threading.RLock()
_HEX = re.compile(r"^[0-9a-f]{64}$")
_BLOB_NAME = re.compile(r"^sha256-([0-9a-f]{64})\.blob$")
_SOURCE_NAME = re.compile(r"^source-([0-9a-f]{64})\.json$")
_IMMUTABLE_API_ASSET = re.compile(r"^/repos/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+/releases/assets/[1-9][0-9]*$")
_APP_API = "https://api.github.com/repos/uzmcoco-git/switch-pack-manager/releases"
_APP_RELEASES = "https://github.com/uzmcoco-git/switch-pack-manager/releases"
_SEMVER = re.compile(
    r"^v?(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)"
    r"(?:-([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?"
    r"(?:\+([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?$")


class DownloadError(SafetyError):
    """Sanitized, user-displayable download or update-check failure."""
    def __init__(self, message, *, retryable=False):
        super().__init__(message)
        self.retryable = retryable


class DownloadCancelled(DownloadError):
    def __init__(self):
        super().__init__("Download cancelled.")


@dataclass(frozen=True)
class DownloadResult:
    path: Path
    size: int
    sha256: str
    from_cache: bool
    verification: str


def _cancelled(cancel):
    if cancel is None:
        return
    try:
        stopped = cancel.is_set() if hasattr(cancel, "is_set") else cancel()
    except Exception:
        raise DownloadError("Cancellation callback failed.") from None
    if stopped:
        raise DownloadCancelled()


def _progress(progress, done, total):
    if progress is not None:
        try:
            progress(done, total)
        except Exception:
            raise DownloadError("Download progress callback failed.") from None


def _normalize_digest(value):
    if value is None or value == "":
        return None
    if not isinstance(value, str):
        raise DownloadError("Invalid release asset SHA-256 metadata.")
    value = value.lower()
    if value.startswith("sha256:"):
        value = value[7:]
    if not _HEX.fullmatch(value):
        raise DownloadError("Invalid release asset SHA-256 metadata.")
    return value


def _normalize_size(value):
    if value is None:
        return None
    if type(value) is not int or not 0 <= value <= MAX_ARCHIVE_BYTES:
        raise DownloadError("Invalid or oversized release asset size.")
    return value


def _status_error(exc):
    code = exc.code
    if code == 401:
        message = "HTTP 401: authentication was rejected."
    elif code == 403:
        message = "HTTP 403: download forbidden or API rate limit reached."
    elif code == 404:
        message = "HTTP 404: requested release asset was not found."
    elif code == 429:
        message = "HTTP 429: API rate limit reached; try again later."
    elif 500 <= code <= 599:
        message = f"HTTP {code}: download server temporarily failed."
    else:
        message = f"HTTP {code}: download request failed."
    return DownloadError(message, retryable=code in (408, 429, 500, 502, 503, 504))


def _safe_stat(path):
    try:
        return path.lstat()
    except FileNotFoundError:
        return None


def _regular(path):
    info = _safe_stat(path)
    if info is None:
        return None
    if not stat.S_ISREG(info.st_mode):
        raise DownloadError("Unsafe download or cache file: symbolic link or special file refused.")
    return info


def _directory(path, *, create=False):
    path = Path(path)
    if create:
        path.mkdir(parents=True, exist_ok=True, mode=0o700)
    if path.is_symlink() or not path.is_dir():
        raise DownloadError("Unsafe or missing download directory.")
    return path


def _open_regular(path):
    # The descriptor is checked too, not just the pre-open pathname.
    _regular(path)
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    fd = os.open(path, flags)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise DownloadError("Unsafe download or cache file.")
        return os.fdopen(fd, "rb")
    except BaseException:
        os.close(fd)
        raise


@contextmanager
def _partial(parent):
    fd, path = tempfile.mkstemp(prefix=".download-part-", dir=parent)
    path = Path(path)
    try:
        with os.fdopen(fd, "wb") as out:
            yield path, out
    finally:
        with suppress(FileNotFoundError):
            path.unlink()


@contextmanager
def _locked_cache(cancel=None):
    # Serialize in-process cache read/write/clear and provide responsive cancel
    # while another download holds the cache lock.
    while not _CACHE_LOCK.acquire(timeout=.1):
        _cancelled(cancel)
    try:
        _cancelled(cancel)
        yield
    finally:
        _CACHE_LOCK.release()


def _safe_source_key(url, version):
    if not isinstance(version, str) or not version.strip() or version.strip().lower() in {
            "latest", "unknown", "n/a", "none", "auto", "current"}:
        return None
    parts = checked_url(url)
    if (parts.hostname != "api.github.com" or (parts.port or 443) != 443 or
            parts.query or parts.fragment or not _IMMUTABLE_API_ASSET.fullmatch(parts.path)):
        return None
    material = json.dumps([parts.path, version], ensure_ascii=False,
                          separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(material).hexdigest()


def _blob(root, digest):
    return root / ("sha256-" + digest + ".blob")


def _source_path(root, key):
    return root / ("source-" + key + ".json")


def _source_record(root, key):
    path = _source_path(root, key)
    if _regular(path) is None:
        return None
    try:
        with _open_regular(path) as file:
            data = file.read(_MAX_METADATA + 1)
        if len(data) > _MAX_METADATA:
            return None
        record = json.loads(data.decode("utf-8"))
        if (not isinstance(record, dict) or record.get("key") != key or
                not isinstance(record.get("sha256"), str) or
                not _HEX.fullmatch(record["sha256"]) or
                type(record.get("size")) is not int or not 0 <= record["size"] <= MAX_ARCHIVE_BYTES):
            return None
        return record
    except (ValueError, UnicodeError):
        return None


def _atomic_bytes(path, data):
    _regular(path)
    with _partial(path.parent) as (partial, out):
        out.write(data)
        out.flush()
        os.fsync(out.fileno())
        _regular(path)
        os.replace(partial, path)


def _copy_digest(source, out, *, chunk_size, cancel=None, progress=None, total=None):
    sha = hashlib.sha256()
    done = 0
    _progress(progress, 0, total)
    _cancelled(cancel)
    while True:
        _cancelled(cancel)
        chunk = source.read(chunk_size)
        if not chunk:
            break
        done += len(chunk)
        if done > MAX_ARCHIVE_BYTES or (total is not None and done > total):
            raise DownloadError("Downloaded data exceeds the declared size or safety limit.")
        sha.update(chunk)
        out.write(chunk)
        _progress(progress, done, total)
    _cancelled(cancel)
    return done, sha.hexdigest()


def _publish(partial, destination, out, cancel):
    _cancelled(cancel)
    out.flush()
    os.fsync(out.fileno())
    _regular(destination)
    _cancelled(cancel)
    os.replace(partial, destination)


def _read_cache(root, destination, digest, size, source_key, *, chunk_size, progress, cancel):
    if digest:
        cached_digest, cached_size, verification = digest, size, "upstream-sha256"
    elif source_key:
        record = _source_record(root, source_key)
        if record is None or (size is not None and record["size"] != size):
            return None
        cached_digest, cached_size, verification = record["sha256"], record["size"], "local-fingerprint"
    else:
        return None
    blob = _blob(root, cached_digest)
    info = _regular(blob)
    if info is None or (cached_size is not None and info.st_size != cached_size):
        return None
    with _partial(destination.parent) as (partial, out), _open_regular(blob) as source:
        try:
            actual_size, actual_digest = _copy_digest(source, out, chunk_size=chunk_size,
                                                      cancel=cancel, progress=progress,
                                                      total=info.st_size)
        except DownloadCancelled:
            raise
        except DownloadError as exc:
            # A blob that grew while copying is corrupt; don't reuse it. Callback
            # failures still need to reach the caller instead of being retried.
            if str(exc).startswith("Downloaded data exceeds"):
                return None
            raise
        if actual_size != info.st_size or actual_digest != cached_digest:
            return None
        if cached_size is not None and actual_size != cached_size:
            return None
        _publish(partial, destination, out, cancel)
    return DownloadResult(destination, actual_size, actual_digest, True, verification)


def _store_cache(root, partial, digest, size, source_key, *, chunk_size, cancel):
    target = _blob(root, digest)
    _regular(target)
    with _partial(root) as (cache_partial, out), _open_regular(partial) as source:
        actual_size, actual_digest = _copy_digest(source, out, chunk_size=chunk_size,
                                                  cancel=cancel, total=size)
        if (actual_size, actual_digest) != (size, digest):
            raise DownloadError("Staged download changed during cache verification.")
        _publish(cache_partial, target, out, cancel)
    if source_key:
        _cancelled(cancel)
        _atomic_bytes(_source_path(root, source_key),
                      json.dumps({"key": source_key, "sha256": digest, "size": size},
                                 separators=(",", ":")).encode("utf-8"))


def _content_length(headers):
    value = headers.get("Content-Length")
    if value is None:
        return None
    if not isinstance(value, str) or not value.isdecimal():
        raise DownloadError("Invalid HTTP Content-Length.")
    try:
        return _normalize_size(int(value))
    except (ValueError, OverflowError):
        raise DownloadError("Invalid HTTP Content-Length.") from None


def _request_for(value):
    try:
        url = value.full_url if isinstance(value, Request) else value
        checked_url(url)
        if isinstance(value, Request):
            if value.get_method() != "GET" or value.data is not None:
                raise ValueError()
            headers = dict(value.header_items())
        else:
            headers = {"User-Agent": "Switch-Pack-Manager"}
        # Download the representation exactly as it will be hashed.
        for key in list(headers):
            if key.lower() == "accept-encoding":
                headers.pop(key)
        headers["Accept-Encoding"] = "identity"
        return Request(url, headers=headers, method="GET")
    except (ValueError, TypeError):
        raise DownloadError("Invalid download URL or request; HTTPS GET required.") from None


def _fetch_once(req, destination, expected_size, expected_digest, *, root, source_key,
                timeout, chunk_size, progress, cancel):
    _cancelled(cancel)
    try:
        with _partial(destination.parent) as (partial, out):
            with open_https(req, timeout=timeout) as response:
                checked_url(response.geturl())
                status = getattr(response, "status", 200)
                if status != 200:
                    raise DownloadError("Server did not return a complete download.")
                encoding = response.headers.get("Content-Encoding", "identity").strip().lower()
                if encoding not in ("", "identity"):
                    raise DownloadError("Unexpected HTTP content encoding.")
                content_size = _content_length(response.headers)
                if (expected_size is not None and content_size is not None and
                        expected_size != content_size):
                    raise DownloadError("Release asset size metadata disagrees with HTTP Content-Length.")
                total = expected_size if expected_size is not None else content_size
                actual_size, actual_digest = _copy_digest(response, out, chunk_size=chunk_size,
                                                          cancel=cancel, progress=progress,
                                                          total=total)
                if total is not None and actual_size != total:
                    raise DownloadError("Incomplete download: received fewer bytes than expected.", retryable=True)
                if expected_digest is not None and actual_digest != expected_digest:
                    raise DownloadError("Release asset SHA-256 mismatch.")
            # Flush before copying verified bytes into the private cache.
            out.flush()
            if root is not None and (expected_digest is not None or source_key is not None):
                _store_cache(root, partial, actual_digest, actual_size, source_key,
                             chunk_size=chunk_size, cancel=cancel)
            _publish(partial, destination, out, cancel)
        verification = ("upstream-sha256" if expected_digest is not None else
                        "upstream-size" if expected_size is not None else
                        "content-length" if content_size is not None else "local-fingerprint")
        return DownloadResult(destination, actual_size, actual_digest, False, verification)
    except DownloadError:
        raise
    except HTTPError as exc:
        raise _status_error(exc) from None
    except IncompleteRead:
        raise DownloadError("Incomplete download: HTTP response ended early.", retryable=True) from None
    except (URLError, TimeoutError, socket.timeout, ConnectionError, HTTPException):
        raise DownloadError("Download connection failed or timed out.", retryable=True) from None
    except ValueError:
        raise DownloadError("Unsafe or invalid HTTP download response.") from None
    except OSError:
        raise DownloadError("Could not read/write the download or cache.") from None
    except Exception:
        # An exception may contain signed URL parameters, raw response data, or
        # credentials. Never expose exception text to UI or logs.
        raise DownloadError("Download failed because the response or transfer was invalid.") from None


def download_file(url_or_request, destination, *, expected_size=None, expected_digest=None,
                  version=None, cache_dir=None, progress=None, cancel=None, timeout=30,
                  retries=0, chunk_size=DEFAULT_CHUNK, force=False):
    """Stream to a random partial file, verify, and atomically replace destination.

    `progress(done, total)` receives monotonically increasing bytes per attempt,
    with total=None when unknown. `cancel` is an Event or bool-returning callable.
    Cancellation is cooperative between chunks/read timeout; existing destination
    contents stay unchanged on failure. `force` bypasses an existing cache hit.
    """
    req = _request_for(url_or_request)
    expected_size = _normalize_size(expected_size)
    expected_digest = _normalize_digest(expected_digest)
    if type(chunk_size) is not int or not 1 <= chunk_size <= 16 * DEFAULT_CHUNK:
        raise DownloadError("Invalid download chunk size.")
    if type(retries) is not int or not 0 <= retries <= 5:
        raise DownloadError("Invalid download retry count.")
    if not isinstance(timeout, (int, float)) or not 0 < timeout <= 300:
        raise DownloadError("Invalid download timeout.")
    _cancelled(cancel)
    try:
        destination = Path(destination)
        _directory(destination.parent)
        _regular(destination)
        # Reject a path alias that would overwrite the managed cache.
        if cache_dir is not None:
            root = _directory(cache_dir, create=True)
            if destination.resolve().is_relative_to(root.resolve()):
                raise DownloadError("Download destination must be outside the cache directory.")
        else:
            root = None
        source_key = _safe_source_key(req.full_url, version)
    except DownloadError:
        raise
    except (OSError, TypeError, ValueError):
        raise DownloadError("Unsafe or inaccessible download destination/cache.") from None

    def run():
        if root is not None and not force:
            cached = _read_cache(root, destination, expected_digest, expected_size, source_key,
                                 chunk_size=chunk_size, progress=progress, cancel=cancel)
            if cached is not None:
                return cached
        for attempt in range(retries + 1):
            try:
                return _fetch_once(req, destination, expected_size, expected_digest, root=root,
                                   source_key=source_key, timeout=timeout, chunk_size=chunk_size,
                                   progress=progress, cancel=cancel)
            except DownloadCancelled:
                raise
            except DownloadError as exc:
                if not exc.retryable or attempt >= retries:
                    raise
                # Short cooperative retry delay; no repeated HTTP loops.
                for _ in range(5):
                    _cancelled(cancel)
                    time.sleep(.1)

    try:
        if root is not None:
            with _locked_cache(cancel):
                return run()
        return run()
    except DownloadError:
        raise
    except OSError:
        raise DownloadError("Could not read/write the download or cache.") from None
    except Exception:
        raise DownloadError("Download failed because the cache or transfer was invalid.") from None


def cache_stats(cache_dir):
    """Count only recognized regular cached content blobs, not indexes/partials."""
    try:
        root = Path(cache_dir)
        with _locked_cache():
            if not root.exists() and not root.is_symlink():
                return {"files": 0, "bytes": 0}
            _directory(root)
            sizes = [info.st_size for path in root.iterdir()
                     if _BLOB_NAME.fullmatch(path.name)
                     and (info := _safe_stat(path)) is not None and stat.S_ISREG(info.st_mode)]
            return {"files": len(sizes), "bytes": sum(sizes)}
    except DownloadError:
        raise
    except OSError:
        raise DownloadError("Could not inspect the download cache.") from None


def clear_cache(cache_dir, *, confirmed=False):
    """Delete recognized cache blobs/indexes only, after explicit confirmation.

    Returns counts/bytes of removed blobs; unrelated files and symlinks are
    never followed or removed. Does not delete user download destinations.
    """
    if confirmed is not True:
        raise DownloadError("Cache clearing requires explicit confirmation.")
    try:
        root = Path(cache_dir)
        with _locked_cache():
            if not root.exists() and not root.is_symlink():
                return {"files": 0, "bytes": 0}
            _directory(root)
            removed = {"files": 0, "bytes": 0}
            for path in root.iterdir():
                blob = _BLOB_NAME.fullmatch(path.name)
                if not blob and not _SOURCE_NAME.fullmatch(path.name):
                    continue
                info = _safe_stat(path)
                if info is None or not stat.S_ISREG(info.st_mode):
                    continue
                path.unlink()
                if blob:
                    removed["files"] += 1
                    removed["bytes"] += info.st_size
            return removed
    except DownloadError:
        raise
    except OSError:
        raise DownloadError("Could not clear the managed download cache.") from None


def _version_key(value):
    if not isinstance(value, str) or len(value) > 100:
        return None
    m = _SEMVER.fullmatch(value)
    if m is None:
        return None
    major, minor, patch = map(int, m.group(1, 2, 3))
    pre = m.group(4)
    identifiers = ()
    if pre is not None:
        parts = pre.split(".")
        if any(p.isdigit() and len(p) > 1 and p.startswith("0") for p in parts):
            return None
        identifiers = tuple((0, int(p)) if p.isdigit() else (1, p) for p in parts)
    return (major, minor, patch, pre is None, identifiers)


def check_app_update(current_version, *, timeout=15):
    """Read official public GitHub releases including pre-releases, never install.

    Choose the greatest valid SemVer tag among published non-draft releases.
    The URL is constructed for the fixed official repository, not accepted
    from untrusted release metadata.
    """
    current = _version_key(current_version)
    if current is None:
        raise DownloadError("Current application version is not valid SemVer.")
    if not isinstance(timeout, (int, float)) or not 0 < timeout <= 120:
        raise DownloadError("Invalid update-check timeout.")
    newest = None
    try:
        for page in range(1, 11):
            url = f"{_APP_API}?per_page=100&page={page}"
            req = Request(url, headers={"Accept": "application/vnd.github+json",
                                        "User-Agent": "Switch-Pack-Manager"})
            with open_https(req, timeout=timeout) as response:
                # App update metadata must originate from the official API.
                if response.geturl() != url or getattr(response, "status", 200) != 200:
                    raise DownloadError("Official update endpoint returned an unexpected response.")
                raw = response.read(_MAX_RELEASE_JSON + 1)
            if len(raw) > _MAX_RELEASE_JSON:
                raise DownloadError("Update metadata exceeds the safety limit.")
            releases = json.loads(raw.decode("utf-8"))
            if not isinstance(releases, list) or len(releases) > 100:
                raise DownloadError("Invalid official update metadata.")
            for release in releases:
                if not isinstance(release, dict) or release.get("draft") is not False:
                    continue
                tag = release.get("tag_name")
                key = _version_key(tag)
                if key is None or type(release.get("prerelease")) is not bool:
                    continue
                if newest is None or key > newest[0]:
                    newest = (key, tag, release["prerelease"])
            if len(releases) < 100:
                break
        else:
            raise DownloadError("Too many release pages to verify the latest version safely.")
    except DownloadError:
        raise
    except HTTPError as exc:
        raise _status_error(exc) from None
    except (URLError, OSError):
        raise DownloadError("Could not connect to the official update service.") from None
    except (ValueError, TypeError, UnicodeError):
        raise DownloadError("Invalid official update metadata.") from None
    if newest is None:
        return {"current_version": current_version, "latest_version": None,
                "update_available": False, "url": None, "prerelease": False}
    key, tag, prerelease = newest
    return {"current_version": current_version, "latest_version": tag,
            "update_available": key > current,
            "url": _APP_RELEASES + "/tag/" + quote(tag, safe=""),
            "prerelease": prerelease}
