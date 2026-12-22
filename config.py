"""Configuration (Qt-free so it can be unit tested anywhere).

Only the server address is stored. No passwords, tokens or cookies are ever written to disk by this app.
Order of precedence: MEDICARE_SERVER_URL env var > user config (%APPDATA%\\MedicareDesktop) > bundled default_config.json.
"""
import json
import os
import sys
from dataclasses import dataclass
from urllib.parse import urlsplit


DATA_DIR_NAME = "MedicareDesktop"
LOGIN_PATH = "/workspace/login"
HEALTH_PATH = "/workspace/health"
LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}


class ConfigError(ValueError):
    pass


def user_data_dir():
    override = os.environ.get("MEDICARE_DESKTOP_HOME")
    if override:
        return override
    base = os.environ.get("APPDATA") if sys.platform == "win32" else os.path.join(os.path.expanduser("~"), ".config")
    return os.path.join(base or os.path.expanduser("~"), DATA_DIR_NAME)


def resource_path(relative):
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, relative)


def normalise_server_url(raw):
    """Return scheme://host[:port] or raise ConfigError. HTTPS is mandatory except for localhost development."""
    raw = (raw or "").strip()
    if not raw:
        raise ConfigError("The Medicare server address is not configured.")
    if "://" not in raw:
        raw = "https://" + raw
    try:
        parts = urlsplit(raw)
        host, port = parts.hostname, parts.port
    except ValueError:
        raise ConfigError("The server address is not valid.") from None
    if parts.scheme not in ("https", "http") or not host:
        raise ConfigError("The server address must start with https://")
    if parts.username or parts.password:
        raise ConfigError("The server address must not contain a user name or password.")
    if parts.query or parts.fragment or parts.path not in ("", "/"):
        raise ConfigError("Enter only the site address (for example https://medicare.example.com).")
    if parts.scheme == "http" and host not in LOCAL_HOSTS:
        raise ConfigError("Medicare Desktop requires HTTPS. Plain http:// is only allowed for localhost development.")
    shown = f"[{host}]" if ":" in host else host
    return f"{parts.scheme}://{shown}" + (f":{port}" if port else "")


@dataclass(frozen=True)
class Config:
    server_url: str

    @property
    def login_url(self):
        return self.server_url + LOGIN_PATH

    @property
    def health_url(self):
        return self.server_url + HEALTH_PATH


def _read_json(path):
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def user_config_path():
    return os.path.join(user_data_dir(), "config.json")


def load_config():
    candidates = [
        os.environ.get("MEDICARE_SERVER_URL"),
        _read_json(user_config_path()).get("server_url"),
        _read_json(resource_path("default_config.json")).get("server_url"),
    ]
    for value in candidates:
        if value and str(value).strip():
            return Config(normalise_server_url(str(value)))
    raise ConfigError("not configured")


def save_server_url(raw):
    url = normalise_server_url(raw)
    os.makedirs(user_data_dir(), exist_ok=True)
    with open(user_config_path(), "w", encoding="utf-8") as fh:
        json.dump({"server_url": url}, fh, indent=2)
    return url
