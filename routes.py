import json
import os
import re
import secrets
import sqlite3
import uuid
from datetime import date, datetime
from urllib.parse import urlparse

from flask import (Response, abort, g, jsonify, redirect, render_template, request,
                   send_file, session, url_for)
from werkzeug.exceptions import HTTPException
from werkzeug.utils import secure_filename

from . import bp, db
from .security import (api, audit, client_ip, csrf_ok, csrf_token, current_user, end_session,
                       generate_temp_password, get_conn, hash_password, kill_user_sessions,
                       lockout_remaining, notify, page_login_required, record_attempt,
                       start_session, tx, validate_password, verify_password, EMAIL_RE, _DUMMY_HASH)

ROLES = ("admin", "engineer")
ICON_KEYS = ["dashboard", "users", "engineer", "building", "apps", "log", "gear", "vscode", "pycharm",
             "github", "git", "replit", "terminal", "book", "teams", "video", "mail", "meet", "word",
             "excel", "powerpoint", "drive", "docs", "sheets", "calendar", "notion", "chrome", "edge",
             "firefox", "calculator", "folder", "user", "help", "globe", "code", "chat", "chart", "shield"]
CATEGORIES = ["Development", "Communication", "Productivity", "Internet & Utilities", "Administration", "Other"]
HEX_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
FILE_EXT = {"pdf", "png", "jpg", "jpeg", "txt", "md", "csv", "docx", "xlsx", "pptx"}
MAX_FILE = 5 * 1024 * 1024
MAX_FILES_PER_USER = 25
MAX_AVATAR = 2 * 1024 * 1024


# ── response helpers ─────────────────────────────────────────────────────────
def fail(message, status=400, **extra):
    return jsonify(error=message, **extra), status


def clean(value, maximum, required=False, label="Value"):
    value = (value or "").strip() if isinstance(value, str) or value is None else str(value).strip()
    if required and not value:
        raise ValueError(f"{label} is required.")
    if len(value) > maximum:
        raise ValueError(f"{label} must be at most {maximum} characters.")
    return value


def valid_date(value, label):
    try:
        d = date.fromisoformat(value)
    except (TypeError, ValueError):
        raise ValueError(f"{label} must be a valid date (YYYY-MM-DD).")
    if d.year < 1980 or d > date(date.today().year + 1, 12, 31):
        raise ValueError(f"{label} is out of range.")
    return d.isoformat()


def valid_url(value, label="URL"):
    value = clean(value, 500, True, label)
    parts = urlparse(value)
    if parts.scheme not in ("http", "https") or not parts.netloc or any(c.isspace() for c in value):
        raise ValueError(f"{label} must be a full http(s) address.")
    return value


def body():
    data = request.get_json(silent=True)
    return data if isinstance(data, dict) else {}


@bp.errorhandler(HTTPException)
def json_errors(exc):
    if request.path.startswith("/workspace/api/"):
        message = {413: "That file is too large."}.get(exc.code, exc.description)
        return jsonify(error=message), exc.code
    return exc


@bp.before_request
def protect_state_changes():
    if request.method in ("POST", "PUT", "PATCH", "DELETE") and not csrf_ok():
        if request.path.startswith("/workspace/api/"):
            return fail("Security token missing or expired. Reload the page.", 403, code="csrf")
        abort(403)


@bp.after_request
def secure_headers(resp):
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["X-Frame-Options"] = "DENY"
    resp.headers["Referrer-Policy"] = "same-origin"
    resp.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    resp.headers["Content-Security-Policy"] = (
        "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
        "font-src 'self' https://fonts.gstatic.com; img-src 'self' data: blob:; connect-src 'self'; "
        "frame-ancestors 'none'; base-uri 'self'; form-action 'self'; object-src 'none'")
    if request.endpoint != "workspace.static":
        resp.headers["Cache-Control"] = "no-store"
    return resp


# ── serialisers ──────────────────────────────────────────────────────────────
def user_dict(conn, row):
    dept = None
    if row["department_id"]:
        r = conn.execute("SELECT name FROM ws_departments WHERE id=?", (row["department_id"],)).fetchone()
        dept = r["name"] if r else None
    return {
        "id": row["id"], "employee_id": row["employee_id"], "email": row["email"],
        "full_name": row["full_name"], "role": row["role"], "department_id": row["department_id"],
        "department": dept, "designation": row["designation"], "joining_date": row["joining_date"],
        "is_active": bool(row["is_active"]), "must_change_password": bool(row["must_change_password"]),
        "phone": row["phone"], "bio": row["bio"], "created_at": row["created_at"],
        "last_login_at": row["last_login_at"],
        "avatar_url": url_for("workspace.avatar", user_id=row["id"], v=(row["updated_at"] or "").replace(" ", "")) if row["avatar_file"] else None,
    }


def app_dict(row, roles=None):
    d = {k: row[k] for k in ("id", "slug", "name", "description", "kind", "category", "icon", "color", "url",
                             "download_url", "web_alt_url")}
    d.update(needs_install=bool(row["needs_install"]), pinned=bool(row["pinned"]), enabled=bool(row["enabled"]),
             is_system=bool(row["is_system"]), admin_only=bool(row["admin_only"]))
    if roles is not None:
        d["roles"] = sorted(roles)
    return d


def role_map(conn):
    out = {}
    for r in conn.execute("SELECT app_id, role FROM ws_app_roles"):
        out.setdefault(r["app_id"], set()).add(r["role"])
    return out


def apps_for_user(conn, user):
    roles = role_map(conn)
    overrides = {r["app_id"]: bool(r["allowed"]) for r in
                 conn.execute("SELECT app_id, allowed FROM ws_user_app_access WHERE user_id=?", (user["id"],))}
    result = []
    for row in conn.execute("SELECT * FROM ws_applications WHERE enabled=1 ORDER BY sort_order, id"):
        if row["admin_only"]:
            allowed = user["role"] == "admin"
        elif row["id"] in overrides:
            allowed = overrides[row["id"]]
        else:
            allowed = user["role"] in roles.get(row["id"], set())
        if allowed:
            result.append(app_dict(row))
    return result


def get_prefs(conn, user_id):
    row = conn.execute("SELECT * FROM ws_prefs WHERE user_id=?", (user_id,)).fetchone()
    if row is None:
        conn.execute("INSERT OR IGNORE INTO ws_prefs(user_id) VALUES (?)", (user_id,))
        return {"theme": "light", "recents": []}
    try:
        recents = json.loads(row["recents"])
    except ValueError:
        recents = []
    return {"theme": row["theme"], "recents": recents}


def bootstrap_payload(conn, user):
    unread = conn.execute("SELECT COUNT(*) c FROM ws_notifications WHERE user_id=? AND read_at IS NULL",
                          (user["id"],)).fetchone()["c"]
    return {
        "user": user_dict(conn, user), "apps": apps_for_user(conn, user), "prefs": get_prefs(conn, user["id"]),
        "unread": unread, "csrf": csrf_token(), "company": db.get_setting(conn, "company_name", "Medicare"),
        "icons": ICON_KEYS, "categories": CATEGORIES,
    }


# ── pages ────────────────────────────────────────────────────────────────────
@bp.get("/health")
def health():
    """Unauthenticated liveness probe used by Medicare Desktop's connection indicator. Reveals nothing sensitive."""
    try:
        get_conn().execute("SELECT 1").fetchone()
    except Exception:
        return jsonify(ok=False, service="medicare-workspace"), 503
    return jsonify(ok=True, service="medicare-workspace")


@bp.get("/")
def index():
    return redirect(url_for("workspace.desktop" if current_user(get_conn()) else "workspace.login"))


@bp.route("/login", methods=["GET", "POST"])
def login():
    conn = get_conn()
    if request.method == "GET":
        if current_user(conn):
            return redirect(url_for("workspace.desktop"))
        return render_template("workspace/login.html", csrf=csrf_token(), error=None, email="")
    email = (request.form.get("email") or "").strip().lower()[:254]
    password = request.form.get("password") or ""
    ip = client_ip()
    wait = lockout_remaining(conn, email, ip)
    if wait:
        minutes = max(1, -(-wait // 60))
        return render_template("workspace/login.html", csrf=csrf_token(), email=email,
                               error=f"Too many failed attempts. Try again in about {minutes} minute(s)."), 429
    user = conn.execute("SELECT * FROM ws_users WHERE email=?", (email,)).fetchone()
    good = verify_password(user["password_hash"] if user else _DUMMY_HASH, password)
    if not (user and good and user["is_active"]):
        record_attempt(conn, email, ip, False)
        if user:
            audit(conn, "login_failed", "user", user["id"], "Invalid password" if not good else "Account inactive", actor=user)
        return render_template("workspace/login.html", csrf=csrf_token(), email=email,
                               error="Invalid email or password, or the account is not active."), 401
    record_attempt(conn, email, ip, True)
    start_session(conn, user["id"])
    conn.execute("UPDATE ws_users SET last_login_at=? WHERE id=?", (db.now(), user["id"]))
    audit(conn, "login", "user", user["id"], "", actor=user)
    return redirect(url_for("workspace.desktop"))


@bp.post("/logout")
def logout():
    conn = get_conn()
    user = current_user(conn)
    if user:
        audit(conn, "logout", "user", user["id"], "", actor=user)
    end_session(conn)
    if request.path.startswith("/workspace/api/") or request.headers.get("X-CSRF-Token"):
        return jsonify(ok=True)
    return redirect(url_for("workspace.login"))


@bp.get("/desktop")
@page_login_required
def desktop():
    conn = get_conn()
    return render_template("workspace/desktop.html", boot=bootstrap_payload(conn, g.ws_user),
                           role=g.ws_user["role"], theme=get_prefs(conn, g.ws_user["id"])["theme"])


@bp.get("/avatar/<int:user_id>")
@page_login_required
def avatar(user_id):
    row = get_conn().execute("SELECT avatar_file FROM ws_users WHERE id=?", (user_id,)).fetchone()
    if not row or not row["avatar_file"]:
        abort(404)
    path = os.path.join(db.data_dir(), "avatars", os.path.basename(row["avatar_file"]))
    if not os.path.isfile(path):
        abort(404)
    resp = send_file(path, mimetype="image/jpeg")
    resp.headers["Cache-Control"] = "private, max-age=3600"
    return resp


# ── avatar processing ────────────────────────────────────────────────────────
def save_avatar(storage):
    from PIL import Image, ImageOps
    raw = storage.read(MAX_AVATAR + 1)
    if not raw:
        raise ValueError("The profile picture is empty.")
    if len(raw) > MAX_AVATAR:
        raise ValueError("Profile picture must be 2 MB or smaller.")
    import io
    try:
        img = Image.open(io.BytesIO(raw))
        if img.format not in ("JPEG", "PNG", "WEBP"):
            raise ValueError
        if img.width * img.height > 25_000_000:
            raise ValueError
        img = ImageOps.exif_transpose(img).convert("RGB")
        img = ImageOps.fit(img, (256, 256))
    except Exception:
        raise ValueError("Profile picture must be a valid JPG, PNG or WebP image.")
    name = uuid.uuid4().hex + ".jpg"
    img.save(os.path.join(db.data_dir(), "avatars", name), "JPEG", quality=88)
    return name


def remove_avatar_file(name):
    if name:
        try:
            os.remove(os.path.join(db.data_dir(), "avatars", os.path.basename(name)))
        except OSError:
            pass


# ── bootstrap, prefs, notifications ──────────────────────────────────────────
@bp.get("/api/bootstrap")
@api()
def api_bootstrap():
    return jsonify(bootstrap_payload(get_conn(), g.ws_user))


@bp.put("/api/prefs")
@api()
def api_prefs():
    theme = body().get("theme")
    if theme not in ("light", "dark"):
        return fail("Theme must be light or dark.")
    conn = get_conn()
    get_prefs(conn, g.ws_user["id"])
    conn.execute("UPDATE ws_prefs SET theme=? WHERE user_id=?", (theme, g.ws_user["id"]))
    return jsonify(ok=True)


@bp.post("/api/recents")
@api()
def api_recents():
    slug = body().get("slug")
    conn = get_conn()
    if slug not in {a["slug"] for a in apps_for_user(conn, g.ws_user)}:
        return fail("Unknown application.", 404)
    prefs = get_prefs(conn, g.ws_user["id"])
    recents = [slug] + [s for s in prefs["recents"] if s != slug]
    conn.execute("UPDATE ws_prefs SET recents=? WHERE user_id=?", (json.dumps(recents[:8]), g.ws_user["id"]))
    return jsonify(recents=recents[:8])


@bp.get("/api/notifications")
@api()
def api_notifications():
    rows = get_conn().execute("SELECT * FROM ws_notifications WHERE user_id=? ORDER BY id DESC LIMIT 30",
                              (g.ws_user["id"],)).fetchall()
    return jsonify(items=[{"id": r["id"], "title": r["title"], "body": r["body"], "created_at": r["created_at"],
                           "read": r["read_at"] is not None} for r in rows])


@bp.post("/api/notifications/read")
@api()
def api_notifications_read():
    get_conn().execute("UPDATE ws_notifications SET read_at=? WHERE user_id=? AND read_at IS NULL",
                       (db.now(), g.ws_user["id"]))
    return jsonify(ok=True)


# ── own profile ──────────────────────────────────────────────────────────────
@bp.get("/api/me")
@api()
def api_me():
    return jsonify(user=user_dict(get_conn(), g.ws_user))


@bp.put("/api/me")
@api()
def api_me_update():
    data, conn = body(), get_conn()
    try:
        phone = clean(data.get("phone", ""), 20, label="Phone")
        bio = clean(data.get("bio", ""), 300, label="About")
    except ValueError as e:
        return fail(str(e))
    if not re.fullmatch(r"[0-9+()\- ]*", phone):
        return fail("Phone may only contain digits, spaces, + ( ) and -.")
    conn.execute("UPDATE ws_users SET phone=?, bio=?, updated_at=? WHERE id=?", (phone, bio, db.now(), g.ws_user["id"]))
    audit(conn, "profile_update", "user", g.ws_user["id"], "Personal details changed")
    return jsonify(user=user_dict(conn, conn.execute("SELECT * FROM ws_users WHERE id=?", (g.ws_user["id"],)).fetchone()))


@bp.post("/api/me/avatar")
@api()
def api_me_avatar():
    conn = get_conn()
    f = request.files.get("avatar")
    if not f:
        return fail("Choose an image first.")
    try:
        name = save_avatar(f)
    except ValueError as e:
        return fail(str(e))
    remove_avatar_file(g.ws_user["avatar_file"])
    conn.execute("UPDATE ws_users SET avatar_file=?, updated_at=? WHERE id=?", (name, db.now(), g.ws_user["id"]))
    audit(conn, "avatar_update", "user", g.ws_user["id"], "")
    return jsonify(user=user_dict(conn, conn.execute("SELECT * FROM ws_users WHERE id=?", (g.ws_user["id"],)).fetchone()))


@bp.post("/api/me/password")
@api()
def api_change_password():
    data, conn, me = body(), get_conn(), g.ws_user
    # A forced first-login change follows a sign-in with the temporary password, so it is not asked for again
    # (browsers auto-fill that field with an unrelated saved password). Voluntary changes still require it.
    if not me["must_change_password"] and not verify_password(me["password_hash"], data.get("current") or ""):
        return fail("Your current password is incorrect.", 400)
    new = data.get("new") or ""
    err = validate_password(conn, new, me["email"], me["full_name"])
    if err:
        return fail(err)
    if verify_password(me["password_hash"], new):
        return fail("Choose a password different from the current one.")
    conn.execute("UPDATE ws_users SET password_hash=?, must_change_password=0, updated_at=? WHERE id=?",
                 (hash_password(new), db.now(), me["id"]))
    kill_user_sessions(conn, me["id"], keep_current=True)
    audit(conn, "password_change", "user", me["id"], "")
    notify(conn, me["id"], "Password changed", "Your password was changed. Other sessions were signed out.")
    return jsonify(ok=True)


# ── personal files (File Manager) ────────────────────────────────────────────
def _require_files():
    if "files" not in {a["slug"] for a in apps_for_user(get_conn(), g.ws_user)}:
        abort(403)


@bp.get("/api/files")
@api()
def api_files():
    _require_files()
    rows = get_conn().execute("SELECT * FROM ws_files WHERE user_id=? ORDER BY id DESC", (g.ws_user["id"],)).fetchall()
    return jsonify(items=[{"id": r["id"], "name": r["original_name"], "size": r["size"], "created_at": r["created_at"]} for r in rows],
                   limit=MAX_FILES_PER_USER, max_bytes=MAX_FILE, extensions=sorted(FILE_EXT))


@bp.post("/api/files")
@api()
def api_files_upload():
    _require_files()
    conn, f = get_conn(), request.files.get("file")
    if not f or not f.filename:
        return fail("Choose a file first.")
    name = secure_filename(f.filename) or "file"
    ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    if ext not in FILE_EXT:
        return fail("File type not allowed. Allowed: " + ", ".join(sorted(FILE_EXT)) + ".")
    if conn.execute("SELECT COUNT(*) c FROM ws_files WHERE user_id=?", (g.ws_user["id"],)).fetchone()["c"] >= MAX_FILES_PER_USER:
        return fail(f"You can store at most {MAX_FILES_PER_USER} files.")
    data = f.read(MAX_FILE + 1)
    if len(data) > MAX_FILE:
        return fail("Files must be 5 MB or smaller.")
    stored = uuid.uuid4().hex + "." + ext
    with open(os.path.join(db.data_dir(), "files", stored), "wb") as fh:
        fh.write(data)
    conn.execute("INSERT INTO ws_files(user_id,original_name,stored_name,size,created_at) VALUES (?,?,?,?,?)",
                 (g.ws_user["id"], name, stored, len(data), db.now()))
    return jsonify(ok=True)


def _own_file(file_id):
    row = get_conn().execute("SELECT * FROM ws_files WHERE id=? AND user_id=?", (file_id, g.ws_user["id"])).fetchone()
    if not row:
        abort(404)
    return row


@bp.get("/api/files/<int:file_id>/download")
@api()
def api_files_download(file_id):
    _require_files()
    row = _own_file(file_id)
    return send_file(os.path.join(db.data_dir(), "files", os.path.basename(row["stored_name"])),
                     as_attachment=True, download_name=row["original_name"], mimetype="application/octet-stream")


@bp.delete("/api/files/<int:file_id>")
@api()
def api_files_delete(file_id):
    _require_files()
    row = _own_file(file_id)
    try:
        os.remove(os.path.join(db.data_dir(), "files", os.path.basename(row["stored_name"])))
    except OSError:
        pass
    get_conn().execute("DELETE FROM ws_files WHERE id=?", (file_id,))
    return jsonify(ok=True)


# ═════════════════════════════ ADMIN ═════════════════════════════════════════
def _active_admins(conn, excluding=None):
    q = "SELECT COUNT(*) c FROM ws_users WHERE role='admin' AND is_active=1"
    args = ()
    if excluding:
        q += " AND id<>?"
        args = (excluding,)
    return conn.execute(q, args).fetchone()["c"]


@bp.get("/api/admin/overview")
@api(admin=True)
def admin_overview():
    c = get_conn()
    one = lambda q, *a: c.execute(q, a).fetchone()[0]
    stats = {
        "total": one("SELECT COUNT(*) FROM ws_users"),
        "active": one("SELECT COUNT(*) FROM ws_users WHERE is_active=1"),
        "inactive": one("SELECT COUNT(*) FROM ws_users WHERE is_active=0"),
        "admins": one("SELECT COUNT(*) FROM ws_users WHERE role='admin'"),
        "engineers": one("SELECT COUNT(*) FROM ws_users WHERE role='engineer'"),
        "active_engineers": one("SELECT COUNT(*) FROM ws_users WHERE role='engineer' AND is_active=1"),
        "must_change_password": one("SELECT COUNT(*) FROM ws_users WHERE must_change_password=1"),
        "online_sessions": one("SELECT COUNT(DISTINCT user_id) FROM ws_sessions WHERE last_seen >= datetime('now','-10 minutes')"),
        "departments": one("SELECT COUNT(*) FROM ws_departments"),
        "applications": one("SELECT COUNT(*) FROM ws_applications WHERE enabled=1"),
    }
    by_dept = [dict(r) for r in c.execute(
        """SELECT d.name, COUNT(u.id) AS count FROM ws_departments d LEFT JOIN ws_users u ON u.department_id=d.id
           GROUP BY d.id ORDER BY count DESC, d.name""")]
    recent = [dict(r) for r in c.execute(
        "SELECT actor_label, action, detail, created_at FROM ws_audit_log ORDER BY id DESC LIMIT 8")]
    return jsonify(stats=stats, by_department=by_dept, recent=recent)


@bp.get("/api/admin/audit")
@api(admin=True)
def admin_audit():
    try:
        limit = min(max(int(request.args.get("limit", 100)), 1), 300)
    except ValueError:
        limit = 100
    q = (request.args.get("q") or "").strip()[:60]
    sql, args = "SELECT * FROM ws_audit_log", []
    if q:
        sql += " WHERE action LIKE ? OR actor_label LIKE ? OR detail LIKE ?"
        args = [f"%{q}%"] * 3
    rows = get_conn().execute(sql + " ORDER BY id DESC LIMIT ?", (*args, limit)).fetchall()
    return jsonify(items=[dict(r) for r in rows])


# ---- users ------------------------------------------------------------------
def _user_form(conn, existing=None):
    f = request.form
    full_name = clean(f.get("full_name"), 120, True, "Full name")
    if len(full_name) < 2:
        raise ValueError("Full name is too short.")
    email = clean(f.get("email"), 254, True, "Official email").lower()
    if not EMAIL_RE.match(email):
        raise ValueError("Enter a valid official email address.")
    role = f.get("role")
    if role not in ROLES:
        raise ValueError("Role must be admin or engineer.")
    try:
        dept = int(f.get("department_id", ""))
    except ValueError:
        raise ValueError("Choose a department.")
    if not conn.execute("SELECT 1 FROM ws_departments WHERE id=?", (dept,)).fetchone():
        raise ValueError("That department does not exist.")
    designation = clean(f.get("designation"), 100, True, "Designation")
    joining = valid_date(f.get("joining_date"), "Joining date")
    phone = clean(f.get("phone", existing["phone"] if existing else ""), 20, label="Phone")
    if not re.fullmatch(r"[0-9+()\- ]*", phone):
        raise ValueError("Phone may only contain digits, spaces, + ( ) and -.")
    return dict(full_name=full_name, email=email, role=role, department_id=dept,
                designation=designation, joining_date=joining, phone=phone)


@bp.get("/api/admin/users")
@api(admin=True)
def admin_users():
    conn = get_conn()
    sql, args = ["SELECT * FROM ws_users WHERE 1=1"], []
    q = (request.args.get("q") or "").strip()[:80]
    if q:
        sql.append("AND (full_name LIKE ? OR email LIKE ? OR employee_id LIKE ? OR designation LIKE ?)")
        args += [f"%{q}%"] * 4
    if request.args.get("role") in ROLES:
        sql.append("AND role=?"); args.append(request.args["role"])
    if request.args.get("department_id", "").isdigit():
        sql.append("AND department_id=?"); args.append(int(request.args["department_id"]))
    if request.args.get("status") in ("active", "inactive"):
        sql.append("AND is_active=?"); args.append(1 if request.args["status"] == "active" else 0)
    sql.append("ORDER BY full_name COLLATE NOCASE LIMIT 500")
    return jsonify(items=[user_dict(conn, r) for r in conn.execute(" ".join(sql), args)])


@bp.get("/api/admin/users/<int:user_id>")
@api(admin=True)
def admin_user(user_id):
    conn = get_conn()
    row = conn.execute("SELECT * FROM ws_users WHERE id=?", (user_id,)).fetchone()
    if not row:
        return fail("Account not found.", 404)
    return jsonify(user=user_dict(conn, row))


@bp.post("/api/admin/users")
@api(admin=True)
def admin_create_user():
    conn = get_conn()
    try:
        v = _user_form(conn)
        avatar_name = save_avatar(request.files["avatar"]) if request.files.get("avatar") and request.files["avatar"].filename else None
    except ValueError as e:
        return fail(str(e))
    temp = generate_temp_password()
    ts = db.now()
    try:
        with tx(conn):
            cur = conn.execute(
                """INSERT INTO ws_users(employee_id,email,full_name,role,department_id,designation,joining_date,
                   is_active,password_hash,must_change_password,avatar_file,phone,created_at,updated_at,created_by)
                   VALUES (?,?,?,?,?,?,?,1,?,1,?,?,?,?,?)""",
                ("PENDING-" + secrets.token_hex(4), v["email"], v["full_name"], v["role"], v["department_id"],
                 v["designation"], v["joining_date"], hash_password(temp), avatar_name, v["phone"], ts, ts, g.ws_user["id"]))
            uid = cur.lastrowid
            conn.execute("UPDATE ws_users SET employee_id=? WHERE id=?", (f"MC-{datetime.now().year}-{uid:04d}", uid))
            audit(conn, "user_create", "user", uid, f'Created {v["role"]} account for {v["email"]}')
            notify(conn, uid, "Welcome to Medicare Workspace", "Your account was created by an administrator. Please change your temporary password.")
    except sqlite3.IntegrityError:
        remove_avatar_file(avatar_name)
        return fail("An account with that email already exists.", 409)
    row = conn.execute("SELECT * FROM ws_users WHERE id=?", (uid,)).fetchone()
    return jsonify(user=user_dict(conn, row), temp_password=temp), 201


@bp.put("/api/admin/users/<int:user_id>")
@api(admin=True)
def admin_update_user(user_id):
    conn = get_conn()
    row = conn.execute("SELECT * FROM ws_users WHERE id=?", (user_id,)).fetchone()
    if not row:
        return fail("Account not found.", 404)
    try:
        v = _user_form(conn, row)
        new_avatar = save_avatar(request.files["avatar"]) if request.files.get("avatar") and request.files["avatar"].filename else None
    except ValueError as e:
        return fail(str(e))
    if v["role"] != "admin" and row["role"] == "admin":
        if row["id"] == g.ws_user["id"]:
            return fail("You cannot remove your own administrator role.")
        if row["is_active"] and _active_admins(conn, excluding=row["id"]) == 0:
            return fail("At least one active administrator is required.")
    avatar = row["avatar_file"]
    if new_avatar:
        remove_avatar_file(avatar); avatar = new_avatar
    elif request.form.get("remove_avatar") == "1":
        remove_avatar_file(avatar); avatar = None
    changes = [k for k in ("full_name", "email", "role", "department_id", "designation", "joining_date", "phone") if str(row[k] or "") != str(v[k] or "")]
    try:
        conn.execute("""UPDATE ws_users SET full_name=?,email=?,role=?,department_id=?,designation=?,joining_date=?,
                        phone=?,avatar_file=?,updated_at=? WHERE id=?""",
                     (v["full_name"], v["email"], v["role"], v["department_id"], v["designation"], v["joining_date"],
                      v["phone"], avatar, db.now(), user_id))
    except sqlite3.IntegrityError:
        return fail("Another account already uses that email.", 409)
    if v["role"] != row["role"]:
        kill_user_sessions(conn, user_id, keep_current=(user_id == g.ws_user["id"]))
    audit(conn, "user_update", "user", user_id, "Changed: " + (", ".join(changes) or "profile picture"))
    return jsonify(user=user_dict(conn, conn.execute("SELECT * FROM ws_users WHERE id=?", (user_id,)).fetchone()))


@bp.post("/api/admin/users/<int:user_id>/status")
@api(admin=True)
def admin_user_status(user_id):
    conn = get_conn()
    row = conn.execute("SELECT * FROM ws_users WHERE id=?", (user_id,)).fetchone()
    if not row:
        return fail("Account not found.", 404)
    active = bool(body().get("active"))
    if not active:
        if row["id"] == g.ws_user["id"]:
            return fail("You cannot deactivate your own account.")
        if row["role"] == "admin" and row["is_active"] and _active_admins(conn, excluding=row["id"]) == 0:
            return fail("At least one active administrator is required.")
    conn.execute("UPDATE ws_users SET is_active=?, updated_at=? WHERE id=?", (int(active), db.now(), user_id))
    if not active:
        kill_user_sessions(conn, user_id)
    audit(conn, "user_activate" if active else "user_deactivate", "user", user_id, row["email"])
    return jsonify(user=user_dict(conn, conn.execute("SELECT * FROM ws_users WHERE id=?", (user_id,)).fetchone()))


@bp.post("/api/admin/users/<int:user_id>/reset-password")
@api(admin=True)
def admin_reset_password(user_id):
    conn = get_conn()
    row = conn.execute("SELECT * FROM ws_users WHERE id=?", (user_id,)).fetchone()
    if not row:
        return fail("Account not found.", 404)
    if row["id"] == g.ws_user["id"]:
        return fail("Use Settings to change your own password.")
    temp = generate_temp_password()
    conn.execute("UPDATE ws_users SET password_hash=?, must_change_password=1, updated_at=? WHERE id=?",
                 (hash_password(temp), db.now(), user_id))
    kill_user_sessions(conn, user_id)
    audit(conn, "password_reset", "user", user_id, f"Temporary password issued for {row['email']}")
    return jsonify(temp_password=temp)


def _access_rows(conn, target):
    roles = role_map(conn)
    overrides = {r["app_id"]: bool(r["allowed"]) for r in
                 conn.execute("SELECT app_id, allowed FROM ws_user_app_access WHERE user_id=?", (target["id"],))}
    items = []
    for a in conn.execute("SELECT * FROM ws_applications WHERE enabled=1 AND admin_only=0 ORDER BY sort_order, id"):
        default = target["role"] in roles.get(a["id"], set())
        override = overrides.get(a["id"])
        items.append({"app_id": a["id"], "name": a["name"], "category": a["category"], "icon": a["icon"], "color": a["color"],
                      "role_default": default, "override": override,
                      "effective": default if override is None else override})
    return items


@bp.get("/api/admin/users/<int:user_id>/access")
@api(admin=True)
def admin_get_access(user_id):
    conn = get_conn()
    target = conn.execute("SELECT * FROM ws_users WHERE id=?", (user_id,)).fetchone()
    if not target:
        return fail("Account not found.", 404)
    return jsonify(items=_access_rows(conn, target))


@bp.put("/api/admin/users/<int:user_id>/access")
@api(admin=True)
def admin_set_access(user_id):
    conn = get_conn()
    target = conn.execute("SELECT * FROM ws_users WHERE id=?", (user_id,)).fetchone()
    if not target:
        return fail("Account not found.", 404)
    overrides = body().get("overrides")
    if not isinstance(overrides, dict):
        return fail("overrides must be an object.")
    valid = {a["id"] for a in conn.execute("SELECT id FROM ws_applications WHERE admin_only=0")}
    parsed = {}
    for key, val in overrides.items():
        if not str(key).isdigit() or int(key) not in valid or val not in (True, False, None):
            return fail("Invalid application in access list.")
        parsed[int(key)] = val
    with tx(conn):
        for app_id, val in parsed.items():
            conn.execute("DELETE FROM ws_user_app_access WHERE user_id=? AND app_id=?", (user_id, app_id))
            if val is not None:
                conn.execute("INSERT INTO ws_user_app_access(user_id,app_id,allowed) VALUES (?,?,?)", (user_id, app_id, int(val)))
        audit(conn, "access_update", "user", user_id, f"{len(parsed)} application permission(s) changed for {target['email']}")
        notify(conn, user_id, "Application access updated", "An administrator changed your available applications.")
    return jsonify(items=_access_rows(conn, target))


# ---- departments ------------------------------------------------------------
def _dept_list(conn):
    return [dict(r) for r in conn.execute(
        """SELECT d.id, d.name, d.description, COUNT(u.id) AS employees FROM ws_departments d
           LEFT JOIN ws_users u ON u.department_id=d.id GROUP BY d.id ORDER BY d.name COLLATE NOCASE""")]


@bp.get("/api/admin/departments")
@api(admin=True)
def admin_departments():
    return jsonify(items=_dept_list(get_conn()))


@bp.post("/api/admin/departments")
@api(admin=True)
def admin_dept_create():
    conn, data = get_conn(), body()
    try:
        name = clean(data.get("name"), 80, True, "Department name")
        desc = clean(data.get("description"), 200, label="Description")
    except ValueError as e:
        return fail(str(e))
    try:
        cur = conn.execute("INSERT INTO ws_departments(name,description,created_at) VALUES (?,?,?)", (name, desc, db.now()))
    except sqlite3.IntegrityError:
        return fail("A department with that name already exists.", 409)
    audit(conn, "department_create", "department", cur.lastrowid, name)
    return jsonify(items=_dept_list(conn)), 201


@bp.put("/api/admin/departments/<int:dept_id>")
@api(admin=True)
def admin_dept_update(dept_id):
    conn, data = get_conn(), body()
    if not conn.execute("SELECT 1 FROM ws_departments WHERE id=?", (dept_id,)).fetchone():
        return fail("Department not found.", 404)
    try:
        name = clean(data.get("name"), 80, True, "Department name")
        desc = clean(data.get("description"), 200, label="Description")
        conn.execute("UPDATE ws_departments SET name=?, description=? WHERE id=?", (name, desc, dept_id))
    except ValueError as e:
        return fail(str(e))
    except sqlite3.IntegrityError:
        return fail("A department with that name already exists.", 409)
    audit(conn, "department_update", "department", dept_id, name)
    return jsonify(items=_dept_list(conn))


@bp.delete("/api/admin/departments/<int:dept_id>")
@api(admin=True)
def admin_dept_delete(dept_id):
    conn = get_conn()
    row = conn.execute("SELECT * FROM ws_departments WHERE id=?", (dept_id,)).fetchone()
    if not row:
        return fail("Department not found.", 404)
    n = conn.execute("SELECT COUNT(*) c FROM ws_users WHERE department_id=?", (dept_id,)).fetchone()["c"]
    if n:
        return fail(f"{n} employee(s) belong to this department. Move them to another department first.", 409)
    conn.execute("DELETE FROM ws_departments WHERE id=?", (dept_id,))
    audit(conn, "department_delete", "department", dept_id, row["name"])
    return jsonify(items=_dept_list(conn))


# ---- application catalogue --------------------------------------------------
def _app_list(conn):
    roles = role_map(conn)
    return [app_dict(r, roles.get(r["id"], set())) for r in conn.execute("SELECT * FROM ws_applications ORDER BY sort_order, id")]


def _app_fields(data, current=None):
    out = {}
    out["name"] = clean(data.get("name"), 60, True, "Name")
    out["description"] = clean(data.get("description"), 160, label="Description")
    icon = data.get("icon")
    if icon not in ICON_KEYS:
        raise ValueError("Choose an icon from the list.")
    out["icon"] = icon
    color = data.get("color") or "#2563eb"
    if not HEX_RE.match(color):
        raise ValueError("Colour must look like #2563eb.")
    out["color"] = color
    cat = data.get("category") or "Other"
    if cat not in CATEGORIES:
        raise ValueError("Unknown category.")
    out["category"] = cat
    roles = data.get("roles") or []
    if not isinstance(roles, list) or any(r not in ROLES for r in roles):
        raise ValueError("Roles must be admin and/or engineer.")
    out["roles"] = sorted(set(roles))
    return out


@bp.get("/api/admin/apps")
@api(admin=True)
def admin_apps():
    return jsonify(items=_app_list(get_conn()), icons=ICON_KEYS, categories=CATEGORIES)


@bp.post("/api/admin/apps")
@api(admin=True)
def admin_app_create():
    conn, data = get_conn(), body()
    try:
        f = _app_fields(data)
        url = valid_url(data.get("url"), "Website address")
    except ValueError as e:
        return fail(str(e))
    order = conn.execute("SELECT COALESCE(MAX(sort_order),0)+1 FROM ws_applications").fetchone()[0]
    with tx(conn):
        cur = conn.execute(
            """INSERT INTO ws_applications(slug,name,description,kind,category,icon,color,url,pinned,sort_order)
               VALUES (?,?,?,?,?,?,?,?,?,?)""",
            ("custom-" + secrets.token_hex(4), f["name"], f["description"], "web", f["category"], f["icon"],
             f["color"], url, int(bool(data.get("pinned"))), order))
        for r in f["roles"]:
            conn.execute("INSERT INTO ws_app_roles(app_id,role) VALUES (?,?)", (cur.lastrowid, r))
        audit(conn, "app_create", "application", cur.lastrowid, f"{f['name']} -> {url}")
    return jsonify(items=_app_list(conn)), 201


@bp.put("/api/admin/apps/<int:app_id>")
@api(admin=True)
def admin_app_update(app_id):
    conn, data = get_conn(), body()
    row = conn.execute("SELECT * FROM ws_applications WHERE id=?", (app_id,)).fetchone()
    if not row:
        return fail("Application not found.", 404)
    try:
        f = _app_fields(data)
        url = row["url"]
        if row["kind"] != "builtin":
            url = valid_url(data.get("url"), "Website address")
    except ValueError as e:
        return fail(str(e))
    enabled = bool(data.get("enabled", True))
    if row["slug"] in ("app-manager", "control-centre") and not enabled:
        return fail("This application cannot be disabled - it is needed to administer the workspace.")
    roles = ["admin"] if row["admin_only"] else f["roles"]
    with tx(conn):
        conn.execute("""UPDATE ws_applications SET name=?,description=?,category=?,icon=?,color=?,url=?,pinned=?,enabled=?
                        WHERE id=?""", (f["name"], f["description"], f["category"], f["icon"], f["color"], url,
                                       int(bool(data.get("pinned"))), int(enabled), app_id))
        conn.execute("DELETE FROM ws_app_roles WHERE app_id=?", (app_id,))
        for r in roles:
            conn.execute("INSERT INTO ws_app_roles(app_id,role) VALUES (?,?)", (app_id, r))
        audit(conn, "app_update", "application", app_id, f["name"])
    return jsonify(items=_app_list(conn))


@bp.delete("/api/admin/apps/<int:app_id>")
@api(admin=True)
def admin_app_delete(app_id):
    conn = get_conn()
    row = conn.execute("SELECT * FROM ws_applications WHERE id=?", (app_id,)).fetchone()
    if not row:
        return fail("Application not found.", 404)
    if row["is_system"] or row["kind"] == "builtin":
        return fail("Built-in applications cannot be removed. Disable them instead.", 409)
    conn.execute("DELETE FROM ws_applications WHERE id=?", (app_id,))
    audit(conn, "app_delete", "application", app_id, row["name"])
    return jsonify(items=_app_list(conn))


# ---- settings & announcements -----------------------------------------------
SETTING_RULES = {
    "session_idle_minutes": (5, 480), "session_max_hours": (1, 72), "max_failed_logins": (3, 20),
    "lockout_minutes": (1, 1440), "min_password_length": (10, 64),
}


@bp.get("/api/admin/settings")
@api(admin=True)
def admin_settings():
    conn = get_conn()
    return jsonify(settings={r["key"]: r["value"] for r in conn.execute("SELECT * FROM ws_settings")},
                   rules={k: list(v) for k, v in SETTING_RULES.items()})


@bp.put("/api/admin/settings")
@api(admin=True)
def admin_settings_update():
    conn, data = get_conn(), body()
    updates = {}
    for key, value in data.items():
        if key == "company_name":
            try:
                updates[key] = clean(value, 60, True, "Company name")
            except ValueError as e:
                return fail(str(e))
        elif key in SETTING_RULES:
            lo, hi = SETTING_RULES[key]
            try:
                n = int(value)
            except (TypeError, ValueError):
                return fail(f"{key.replace('_', ' ').capitalize()} must be a number.")
            if not lo <= n <= hi:
                return fail(f"{key.replace('_', ' ').capitalize()} must be between {lo} and {hi}.")
            updates[key] = str(n)
        else:
            return fail(f"Unknown setting: {key}")
    with tx(conn):
        for k, v in updates.items():
            conn.execute("INSERT INTO ws_settings(key,value) VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (k, v))
        audit(conn, "settings_update", "settings", None, ", ".join(sorted(updates)))
    return admin_settings()


@bp.post("/api/admin/announce")
@api(admin=True)
def admin_announce():
    conn, data = get_conn(), body()
    try:
        title = clean(data.get("title"), 120, True, "Title")
        text = clean(data.get("body"), 500, label="Message")
    except ValueError as e:
        return fail(str(e))
    audience = data.get("audience", "all")
    if audience not in ("all", "admin", "engineer"):
        return fail("Audience must be all, admin or engineer.")
    sql = "SELECT id FROM ws_users WHERE is_active=1" + ("" if audience == "all" else " AND role=?")
    ids = [r["id"] for r in conn.execute(sql, () if audience == "all" else (audience,))]
    with tx(conn):
        for uid in ids:
            notify(conn, uid, title, text)
        audit(conn, "announcement", "notification", None, f"'{title}' sent to {len(ids)} user(s)")
    return jsonify(sent=len(ids))
