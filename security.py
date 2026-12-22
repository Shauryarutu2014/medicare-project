"""Authentication, sessions, CSRF, rate limiting and role checks."""
import hashlib
import hmac
import re
import secrets
from datetime import datetime, timedelta, timezone
from functools import wraps

from flask import g, jsonify, redirect, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from . import db

EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}$")
# Verifying against this when the user does not exist keeps timing uniform.
_DUMMY_HASH = generate_password_hash(secrets.token_hex(16))
_TS = "%Y-%m-%d %H:%M:%S"


# ── helpers ──────────────────────────────────────────────────────────────────
def get_conn():
    if "ws_conn" not in g:
        g.ws_conn = db.connect()
    return g.ws_conn


def close_conn(_exc=None):
    conn = g.pop("ws_conn", None)
    if conn is not None:
        conn.close()


def parse_ts(value):
    return datetime.strptime(value, _TS).replace(tzinfo=timezone.utc)


def client_ip():
    return (request.remote_addr or "")[:64]


class tx:
    """BEGIN IMMEDIATE ... COMMIT/ROLLBACK context manager."""
    def __init__(self, conn):
        self.conn = conn

    def __enter__(self):
        self.conn.execute("BEGIN IMMEDIATE")
        return self.conn

    def __exit__(self, exc_type, *_):
        self.conn.execute("ROLLBACK" if exc_type else "COMMIT")
        return False


# ── passwords ────────────────────────────────────────────────────────────────
def hash_password(password):
    return generate_password_hash(password)  # scrypt with a per-password salt


def verify_password(stored_hash, password):
    return check_password_hash(stored_hash, password)


def validate_password(conn, password, email="", name=""):
    minimum = db.get_int_setting(conn, "min_password_length", 12)
    if not isinstance(password, str) or len(password) < minimum:
        return f"Password must be at least {minimum} characters."
    if len(password) > 128:
        return "Password must be at most 128 characters."
    if not (re.search(r"[A-Za-z]", password) and re.search(r"\d", password)):
        return "Password must contain letters and numbers."
    lowered = password.lower()
    if email and lowered == email.lower():
        return "Password must not be the same as the email address."
    if name and len(name) > 3 and name.lower().replace(" ", "") in lowered.replace(" ", ""):
        return "Password must not contain your name."
    return None


def generate_temp_password():
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz23456789"
    while True:
        pw = "".join(secrets.choice(alphabet) for _ in range(14)) + secrets.choice("!@#$%&*") + str(secrets.randbelow(90) + 10)
        if re.search(r"[a-z]", pw) and re.search(r"[A-Z]", pw) and re.search(r"\d", pw):
            return pw


# ── sessions ─────────────────────────────────────────────────────────────────
def _hash_token(token):
    return hashlib.sha256(token.encode()).hexdigest()


def start_session(conn, user_id):
    token = secrets.token_urlsafe(32)
    ts = db.now()
    conn.execute("INSERT INTO ws_sessions(user_id,token_hash,created_at,last_seen,ip,user_agent) VALUES (?,?,?,?,?,?)",
                 (user_id, _hash_token(token), ts, ts, client_ip(), (request.user_agent.string or "")[:200]))
    for key in [k for k in session.keys() if k.startswith("ws_")]:
        session.pop(key)
    session["ws_token"] = token
    session["ws_csrf"] = secrets.token_urlsafe(32)   # rotate on login (fixation)


def end_session(conn):
    token = session.get("ws_token")
    if token:
        conn.execute("DELETE FROM ws_sessions WHERE token_hash=?", (_hash_token(token),))
    for key in [k for k in session.keys() if k.startswith("ws_")]:
        session.pop(key)       # leave the public site's own session keys alone


def kill_user_sessions(conn, user_id, keep_current=False):
    if keep_current and session.get("ws_token"):
        conn.execute("DELETE FROM ws_sessions WHERE user_id=? AND token_hash<>?",
                     (user_id, _hash_token(session["ws_token"])))
    else:
        conn.execute("DELETE FROM ws_sessions WHERE user_id=?", (user_id,))


def current_user(conn):
    """Return the active user for this request or None. Role and status are
    always re-read from the database - never trusted from the cookie."""
    token = session.get("ws_token")
    if not token:
        return None
    row = conn.execute(
        """SELECT u.*, s.id AS sid, s.created_at AS s_created, s.last_seen AS s_seen
           FROM ws_sessions s JOIN ws_users u ON u.id = s.user_id WHERE s.token_hash=?""",
        (_hash_token(token),)).fetchone()
    if row is None or not row["is_active"]:
        return None
    now = datetime.now(timezone.utc)
    idle = db.get_int_setting(conn, "session_idle_minutes", 30)
    maximum = db.get_int_setting(conn, "session_max_hours", 12)
    if now - parse_ts(row["s_seen"]) > timedelta(minutes=idle) or \
       now - parse_ts(row["s_created"]) > timedelta(hours=maximum):
        conn.execute("DELETE FROM ws_sessions WHERE id=?", (row["sid"],))
        return None
    if now - parse_ts(row["s_seen"]) > timedelta(seconds=30):
        conn.execute("UPDATE ws_sessions SET last_seen=? WHERE id=?", (db.now(), row["sid"]))
    return row


# ── CSRF ─────────────────────────────────────────────────────────────────────
def csrf_token():
    if "ws_csrf" not in session:
        session["ws_csrf"] = secrets.token_urlsafe(32)
    return session["ws_csrf"]


def csrf_ok():
    expected = session.get("ws_csrf", "")
    sent = request.headers.get("X-CSRF-Token") or request.form.get("csrf_token", "")
    return bool(expected) and hmac.compare_digest(expected, sent)


# ── login throttling ─────────────────────────────────────────────────────────
def lockout_remaining(conn, identifier, ip):
    """Seconds until another login attempt is allowed (0 = allowed)."""
    limit = db.get_int_setting(conn, "max_failed_logins", 5)
    window = db.get_int_setting(conn, "lockout_minutes", 15)
    since = (datetime.now(timezone.utc) - timedelta(minutes=window)).strftime(_TS)
    last_ok = conn.execute("SELECT MAX(at) m FROM ws_login_attempts WHERE identifier=? AND success=1",
                           (identifier,)).fetchone()["m"]
    floor = max(since, last_ok) if last_ok else since
    by_id = conn.execute("SELECT COUNT(*) c, MAX(at) m FROM ws_login_attempts WHERE identifier=? AND success=0 AND at>?",
                         (identifier, floor)).fetchone()
    by_ip = conn.execute("SELECT COUNT(*) c, MAX(at) m FROM ws_login_attempts WHERE ip=? AND success=0 AND at>?",
                         (ip, since)).fetchone()
    until = None
    if by_id["c"] >= limit:
        until = parse_ts(by_id["m"]) + timedelta(minutes=window)
    if by_ip["c"] >= limit * 4:
        ip_until = parse_ts(by_ip["m"]) + timedelta(minutes=window)
        until = max(until, ip_until) if until else ip_until
    if until is None:
        return 0
    return max(0, int((until - datetime.now(timezone.utc)).total_seconds()) + 1)


def record_attempt(conn, identifier, ip, success):
    conn.execute("INSERT INTO ws_login_attempts(identifier,ip,success,at) VALUES (?,?,?,?)",
                 (identifier[:254], ip, int(success), db.now()))
    cutoff = (datetime.now(timezone.utc) - timedelta(days=2)).strftime(_TS)
    conn.execute("DELETE FROM ws_login_attempts WHERE at<?", (cutoff,))


# ── audit / notifications ────────────────────────────────────────────────────
def audit(conn, action, target_type=None, target_id=None, detail="", actor=None):
    actor = actor or g.get("ws_user")
    conn.execute(
        "INSERT INTO ws_audit_log(actor_id,actor_label,action,target_type,target_id,detail,ip,created_at) VALUES (?,?,?,?,?,?,?,?)",
        (actor["id"] if actor else None, (f'{actor["full_name"]} ({actor["employee_id"]})' if actor else ""),
         action, target_type, target_id, detail[:500], client_ip(), db.now()))


def notify(conn, user_id, title, body=""):
    conn.execute("INSERT INTO ws_notifications(user_id,title,body,created_at) VALUES (?,?,?,?)",
                 (user_id, title[:120], body[:500], db.now()))


# ── decorators ───────────────────────────────────────────────────────────────
_PASSWORD_GATE_OK = {"workspace.api_change_password", "workspace.api_bootstrap", "workspace.logout"}


def api(admin=False):
    """JSON endpoint guard: authenticated, active, (optionally) admin."""
    def deco(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            conn = get_conn()
            user = current_user(conn)
            if user is None:
                return jsonify(error="Not signed in.", code="unauthenticated"), 401
            g.ws_user = user
            if user["must_change_password"] and request.endpoint not in _PASSWORD_GATE_OK:
                return jsonify(error="You must change your password first.", code="password_change_required"), 403
            if admin and user["role"] != "admin":
                return jsonify(error="Administrator access required.", code="forbidden"), 403
            return fn(*args, **kwargs)
        return wrapper
    return deco


def page_login_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        conn = get_conn()
        user = current_user(conn)
        if user is None:
            return redirect(url_for("workspace.login"))
        g.ws_user = user
        return fn(*args, **kwargs)
    return wrapper
