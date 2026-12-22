"""Navigation, sub-resource and download policy for the embedded browser (Qt-free, unit tested).

Principles:
  * The Medicare window may only show pages under <server>/workspace. Everything else is refused.
  * Other web sites are never loaded in the Medicare window. They go through an explicit, controlled path
    (confirmation, https only) into an isolated browser window that has no access to Medicare cookies.
  * Only a tiny allow-list of third-party hosts (the Inter font) may be fetched as sub-resources.
"""
from enum import Enum
from urllib.parse import urlsplit

TRUSTED_PATH_PREFIX = "/workspace"
SUBRESOURCE_HOSTS = {"fonts.googleapis.com", "fonts.gstatic.com"}
BLOCKED_DOWNLOAD_EXT = {
    ".exe", ".msi", ".bat", ".cmd", ".com", ".scr", ".ps1", ".psm1", ".vbs", ".vbe", ".js", ".jse", ".wsf", ".wsh",
    ".lnk", ".dll", ".sys", ".jar", ".hta", ".reg", ".cpl", ".msc", ".pif", ".appx", ".msix", ".iso", ".apk",
}


class Decision(Enum):
    ALLOW = "allow"
    EXTERNAL = "external"
    BLOCK = "block"


def _origin(url):
    try:
        p = urlsplit(url)
        port = p.port or {"https": 443, "http": 80}.get(p.scheme)
        return (p.scheme, (p.hostname or "").lower(), port)
    except ValueError:
        return None


class Policy:
    def __init__(self, server_url):
        self.server_url = server_url
        self._origin = _origin(server_url)

    def is_trusted_origin(self, url):
        o = _origin(url)
        return o is not None and o == self._origin and o[1] != ""

    def is_workspace_path(self, url):
        try:
            path = urlsplit(url).path or "/"
        except ValueError:
            return False
        return path == TRUSTED_PATH_PREFIX or path.startswith(TRUSTED_PATH_PREFIX + "/")

    def decide_navigation(self, url, is_main_frame=True):
        try:
            p = urlsplit(url)
        except ValueError:
            return Decision.BLOCK
        if p.scheme not in ("http", "https"):
            return Decision.BLOCK                      # file:, javascript:, ftp:, custom schemes ...
        if self.is_trusted_origin(url):
            return Decision.ALLOW if self.is_workspace_path(url) else Decision.BLOCK
        return Decision.EXTERNAL if is_main_frame else Decision.BLOCK

    def allow_subresource(self, url):
        try:
            p = urlsplit(url)
        except ValueError:
            return False
        if p.scheme in ("data", "blob", "about"):
            return True
        if self.is_trusted_origin(url):
            return True
        return p.scheme == "https" and (p.hostname or "").lower() in SUBRESOURCE_HOSTS

    @staticmethod
    def external_allowed(url):
        """Explicit policy for sending the user to another site. Returns (ok, reason)."""
        try:
            p = urlsplit(url)
            host = p.hostname
        except ValueError:
            return False, "The address is not valid."
        if p.scheme != "https":
            return False, "Only secure (https) websites can be opened."
        if not host or p.username or p.password:
            return False, "The address is not valid."
        if host.replace(".", "").isdigit() or ":" in host or host == "localhost" or host.endswith((".local", ".internal")):
            return False, "Addresses on your own computer or network cannot be opened from here."
        return True, ""


def safe_download_name(filename):
    """Return (ok, clean_name, reason)."""
    name = (filename or "").replace("\\", "/").split("/")[-1].strip().strip(".")
    name = "".join(c for c in name if c.isprintable() and c not in '<>:"|?*')
    if not name:
        return False, "", "The file has no usable name."
    lowered = name.lower()
    for ext in BLOCKED_DOWNLOAD_EXT:
        if lowered.endswith(ext) or (ext + ".") in lowered:
            return False, name, "Downloading this type of file (" + ext + ") is not allowed."
    return True, name[:150], ""
