"""HTTPS transport with GitHub API-only authentication and safe redirects."""
from urllib.request import HTTPRedirectHandler, Request, build_opener
from urllib.parse import urlsplit

_SAFE_REDIRECT_HEADERS = {"accept", "accept-encoding", "user-agent", "range"}
_SECRET_HEADERS = {"authorization", "cookie", "proxy-authorization", "x-api-key",
                   "private-token", "x-auth-token"}


def checked_url(url):
    """Reject unsafe URLs without exposing their contents in an exception."""
    if not isinstance(url, str) or any(ord(c) <= 32 or ord(c) == 127 for c in url):
        raise ValueError("Only HTTPS downloads without embedded credentials are supported.")
    try:
        parsed = urlsplit(url)
        # Accessing .port also rejects malformed/out-of-range ports.
        port = parsed.port
        if (parsed.scheme != "https" or not parsed.hostname or
                parsed.username is not None or parsed.password is not None or
                port == 0 or "\\" in parsed.netloc):
            raise ValueError()
    except (TypeError, ValueError):
        raise ValueError("Only HTTPS downloads without embedded credentials are supported.") from None
    return parsed


def _origin(parsed):
    return (parsed.scheme, parsed.hostname, parsed.port or 443)


def _github_api(parsed):
    return _origin(parsed) == ("https", "api.github.com", 443)


def _clean_headers(headers, destination, *, cross_origin=False):
    clean = {}
    for name, value in headers:
        lower = name.lower()
        if cross_origin and lower not in _SAFE_REDIRECT_HEADERS:
            continue
        if lower in _SECRET_HEADERS:
            if lower != "authorization" or not _github_api(destination):
                continue
        clean[name] = value
    return clean


class SafeRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        dest = checked_url(newurl)
        old = checked_url(req.full_url)
        new = super().redirect_request(req, fp, code, msg, headers, newurl)
        if new is not None:
            clean = _clean_headers(new.header_items(), dest,
                                   cross_origin=_origin(old) != _origin(dest))
            for header, _ in new.header_items():
                new.remove_header(header)
            for header, value in clean.items():
                new.add_header(header, value)
        return new


def open_https(req, timeout):
    url = req.full_url if hasattr(req, "full_url") else req
    destination = checked_url(url)
    if isinstance(req, Request):
        # Copy caller's request instead of modifying it. Never send credentials
        # to an initial browser download URL (including github.com).
        req = Request(url, data=req.data, method=req.get_method(),
                      headers=_clean_headers(req.header_items(), destination),
                      origin_req_host=req.origin_req_host, unverifiable=req.unverifiable)
    else:
        req = Request(url)
    return build_opener(SafeRedirect()).open(req, timeout=timeout)
