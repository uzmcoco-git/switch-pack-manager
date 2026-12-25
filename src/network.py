"""Use HTTPS only, with credentials limited to GitHub API and no redirect leak."""
from urllib.request import HTTPRedirectHandler, build_opener
from urllib.parse import urlsplit


def checked_url(url):
    parsed = urlsplit(url)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError("Only HTTPS downloads without embedded credentials are supported.")
    return parsed


class SafeRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        dest = checked_url(newurl)
        old = checked_url(req.full_url)
        new = super().redirect_request(req, fp, code, msg, headers, newurl)
        if new is not None and (old.hostname, old.port) != (dest.hostname, dest.port):
            for header in ("Authorization", "Cookie", "Proxy-Authorization"):
                new.remove_header(header)
        return new


def open_https(req, timeout):
    url = req.full_url if hasattr(req, "full_url") else req
    checked_url(url)
    return build_opener(SafeRedirect()).open(req, timeout=timeout)
