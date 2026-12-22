"""SQLite storage for the Medicare Workspace (standard library only).

The workspace keeps its own database file so it never touches the public
site's PostgreSQL tables. Point WORKSPACE_DATA_DIR at persistent storage in
production.
"""
import os
import sqlite3
import threading
from datetime import datetime, timezone

from .catalog import DEFAULT_APPS, DEFAULT_DEPARTMENTS, DEFAULT_SETTINGS

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_lock = threading.Lock()
_ready_paths = set()


def data_dir():
    path = os.environ.get("WORKSPACE_DATA_DIR") or os.path.join(BASE_DIR, "workspace_data")
    os.makedirs(os.path.join(path, "avatars"), exist_ok=True)
    os.makedirs(os.path.join(path, "files"), exist_ok=True)
    return path


def db_path():
    return os.path.join(data_dir(), "workspace.db")


def now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


SCHEMA = """
CREATE TABLE IF NOT EXISTS ws_departments (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL UNIQUE COLLATE NOCASE,
  description TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS ws_users (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  employee_id TEXT NOT NULL UNIQUE,
  email TEXT NOT NULL UNIQUE COLLATE NOCASE,
  full_name TEXT NOT NULL,
  role TEXT NOT NULL CHECK (role IN ('admin','engineer')),
  department_id INTEGER REFERENCES ws_departments(id) ON DELETE RESTRICT,
  designation TEXT NOT NULL DEFAULT '',
  joining_date TEXT,
  is_active INTEGER NOT NULL DEFAULT 1,
  password_hash TEXT NOT NULL,
  must_change_password INTEGER NOT NULL DEFAULT 0,
  avatar_file TEXT,
  phone TEXT NOT NULL DEFAULT '',
  bio TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  last_login_at TEXT,
  created_by INTEGER REFERENCES ws_users(id) ON DELETE SET NULL
);
CREATE TABLE IF NOT EXISTS ws_sessions (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL REFERENCES ws_users(id) ON DELETE CASCADE,
  token_hash TEXT NOT NULL UNIQUE,
  created_at TEXT NOT NULL,
  last_seen TEXT NOT NULL,
  ip TEXT, user_agent TEXT
);
CREATE TABLE IF NOT EXISTS ws_login_attempts (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  identifier TEXT NOT NULL, ip TEXT,
  success INTEGER NOT NULL, at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_ws_attempts ON ws_login_attempts(identifier, at);
CREATE TABLE IF NOT EXISTS ws_applications (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  slug TEXT NOT NULL UNIQUE,
  name TEXT NOT NULL,
  description TEXT NOT NULL DEFAULT '',
  kind TEXT NOT NULL CHECK (kind IN ('builtin','web','local')),
  category TEXT NOT NULL DEFAULT 'Other',
  icon TEXT NOT NULL DEFAULT 'apps',
  color TEXT NOT NULL DEFAULT '#2563eb',
  url TEXT, download_url TEXT, web_alt_url TEXT,
  needs_install INTEGER NOT NULL DEFAULT 0,
  is_system INTEGER NOT NULL DEFAULT 0,
  admin_only INTEGER NOT NULL DEFAULT 0,
  pinned INTEGER NOT NULL DEFAULT 0,
  enabled INTEGER NOT NULL DEFAULT 1,
  sort_order INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS ws_app_roles (
  app_id INTEGER NOT NULL REFERENCES ws_applications(id) ON DELETE CASCADE,
  role TEXT NOT NULL CHECK (role IN ('admin','engineer')),
  PRIMARY KEY (app_id, role)
);
CREATE TABLE IF NOT EXISTS ws_user_app_access (
  user_id INTEGER NOT NULL REFERENCES ws_users(id) ON DELETE CASCADE,
  app_id INTEGER NOT NULL REFERENCES ws_applications(id) ON DELETE CASCADE,
  allowed INTEGER NOT NULL,
  PRIMARY KEY (user_id, app_id)
);
CREATE TABLE IF NOT EXISTS ws_prefs (
  user_id INTEGER PRIMARY KEY REFERENCES ws_users(id) ON DELETE CASCADE,
  theme TEXT NOT NULL DEFAULT 'light',
  recents TEXT NOT NULL DEFAULT '[]'
);
CREATE TABLE IF NOT EXISTS ws_notifications (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL REFERENCES ws_users(id) ON DELETE CASCADE,
  title TEXT NOT NULL, body TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL, read_at TEXT
);
CREATE TABLE IF NOT EXISTS ws_audit_log (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  actor_id INTEGER REFERENCES ws_users(id) ON DELETE SET NULL,
  actor_label TEXT NOT NULL DEFAULT '',
  action TEXT NOT NULL, target_type TEXT, target_id INTEGER,
  detail TEXT NOT NULL DEFAULT '', ip TEXT, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS ws_files (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL REFERENCES ws_users(id) ON DELETE CASCADE,
  original_name TEXT NOT NULL, stored_name TEXT NOT NULL UNIQUE,
  size INTEGER NOT NULL, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS ws_settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""


def connect():
    path = db_path()
    conn = sqlite3.connect(path, timeout=15, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    if path not in _ready_paths:
        with _lock:
            if path not in _ready_paths:
                _init(conn)
                _ready_paths.add(path)
    return conn


def _init(conn):
    conn.executescript(SCHEMA)
    ts = now()
    for name, desc in DEFAULT_DEPARTMENTS:
        conn.execute("INSERT OR IGNORE INTO ws_departments(name,description,created_at) VALUES (?,?,?)",
                     (name, desc, ts))
    for key, value in DEFAULT_SETTINGS.items():
        conn.execute("INSERT OR IGNORE INTO ws_settings(key,value) VALUES (?,?)", (key, value))
    for order, app in enumerate(DEFAULT_APPS):
        if conn.execute("SELECT 1 FROM ws_applications WHERE slug=?", (app["slug"],)).fetchone():
            continue  # never overwrite an admin's edits
        cur = conn.execute(
            """INSERT INTO ws_applications(slug,name,description,kind,category,icon,color,url,download_url,
               web_alt_url,needs_install,is_system,admin_only,pinned,sort_order)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (app["slug"], app["name"], app["description"], app["kind"], app["category"], app["icon"],
             app["color"], app["url"], app["download_url"], app["web_alt_url"], app["needs_install"],
             app["is_system"], app["admin_only"], app["pinned"], order))
        for role in app["roles"]:
            conn.execute("INSERT INTO ws_app_roles(app_id,role) VALUES (?,?)", (cur.lastrowid, role))


def get_setting(conn, key, default=None):
    row = conn.execute("SELECT value FROM ws_settings WHERE key=?", (key,)).fetchone()
    return row["value"] if row else default


def get_int_setting(conn, key, default):
    try:
        return int(get_setting(conn, key, default))
    except (TypeError, ValueError):
        return int(default)
