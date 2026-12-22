import io
import re

import pytest
from flask import Flask

from workspace import db, init_workspace
from workspace.cli import _insert

PW = "Correct-horse-9battery"


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setenv("WORKSPACE_DATA_DIR", str(tmp_path))
    a = Flask(__name__)
    a.secret_key = "x" * 40
    a.config["MAX_CONTENT_LENGTH"] = 8 * 1024 * 1024
    init_workspace(a)
    conn = db.connect()
    _insert(conn, "boss@example.com", "Boss Person", "admin", "Administration", "Head", PW, False)
    _insert(conn, "eng@example.com", "Engy Neer", "engineer", "Engineering", "Engineer", PW, False)
    return a


class Client:
    def __init__(self, app):
        self.c = app.test_client(); self.csrf = None

    def login(self, email, pw=PW):
        r = self.c.get("/workspace/login")
        tok = re.search(r'name="csrf_token" value="([^"]+)"', r.text).group(1)
        r = self.c.post("/workspace/login", data={"email": email, "password": pw, "csrf_token": tok})
        if r.status_code == 302:
            self.csrf = self.c.get("/workspace/api/bootstrap").json["csrf"]
        return r

    def req(self, method, url, **kw):
        h = kw.pop("headers", {}); h.setdefault("X-CSRF-Token", self.csrf or "")
        return self.c.open("/workspace/api" + url, method=method, headers=h, **kw)

    def get(self, u): return self.req("GET", u)
    def post(self, u, j=None, **kw): return self.req("POST", u, json=j if j is not None else None, **kw) if not kw else self.req("POST", u, **kw)
    def put(self, u, j): return self.req("PUT", u, json=j)
    def delete(self, u): return self.req("DELETE", u)


@pytest.fixture
def admin(app):
    c = Client(app); assert c.login("boss@example.com").status_code == 302; return c


@pytest.fixture
def eng(app):
    c = Client(app); assert c.login("eng@example.com").status_code == 302; return c


def user_form(**over):
    d = {"full_name": "New Hire", "email": "new@example.com", "role": "engineer", "department_id": "1",
         "designation": "Engineer", "joining_date": "2026-01-05"}
    d.update(over); return d


# ── authentication ───────────────────────────────────────────────────────────
def test_login_page_and_redirects(app):
    c = app.test_client()
    assert c.get("/workspace/login").status_code == 200
    assert c.get("/workspace/desktop").headers["Location"].endswith("/workspace/login")
    assert c.get("/workspace/api/bootstrap").status_code == 401


def test_bad_password_generic_error(app):
    c = Client(app); r = c.login("boss@example.com", "wrong-password-1"); assert r.status_code == 401
    r2 = c.login("nobody@example.com", "wrong-password-1"); assert r2.status_code == 401
    assert "Invalid email or password" in r.text and "Invalid email or password" in r2.text


def test_login_requires_csrf(app):
    r = app.test_client().post("/workspace/login", data={"email": "boss@example.com", "password": PW})
    assert r.status_code == 403


def test_rate_limit_locks_out_even_correct_password(app):
    c = Client(app)
    for _ in range(5):
        assert c.login("eng@example.com", "bad-password-123").status_code == 401
    r = c.login("eng@example.com", PW)
    assert r.status_code == 429 and "Too many failed attempts" in r.text


def test_desktop_renders_for_both_roles(admin, eng):
    for c, role in ((admin, "admin"), (eng, "engineer")):
        r = c.c.get("/workspace/desktop"); assert r.status_code == 200 and f'data-role="{role}"' in r.text
        assert "frame-ancestors 'none'" in r.headers["Content-Security-Policy"]


def test_logout_ends_session(admin):
    r = admin.c.post("/workspace/logout", headers={"X-CSRF-Token": admin.csrf})
    assert r.status_code == 200
    assert admin.get("/bootstrap").status_code == 401


# ── role-based access control ────────────────────────────────────────────────
ADMIN_GETS = ["/admin/overview", "/admin/users", "/admin/departments", "/admin/apps", "/admin/audit", "/admin/settings"]


@pytest.mark.parametrize("url", ADMIN_GETS)
def test_engineer_forbidden_on_admin_api(eng, url):
    assert eng.get(url).status_code == 403


@pytest.mark.parametrize("url", ADMIN_GETS)
def test_anonymous_rejected_on_admin_api(app, url):
    assert app.test_client().get("/workspace/api" + url).status_code == 401


def test_engineer_cannot_write_admin_endpoints(eng):
    assert eng.req("POST", "/admin/users", data=user_form()).status_code == 403
    assert eng.post("/admin/departments", {"name": "X Dept"}).status_code == 403
    assert eng.post("/admin/announce", {"title": "hi"}).status_code == 403
    assert eng.put("/admin/settings", {"lockout_minutes": 1}).status_code == 403


def test_engineer_does_not_receive_admin_apps(eng, admin):
    slugs = {a["slug"] for a in eng.get("/bootstrap").json["apps"]}
    assert "vscode" in slugs and "terminal" in slugs and "employees" not in slugs and "control-centre" not in slugs
    assert {"employees", "control-centre", "app-manager"} <= {a["slug"] for a in admin.get("/bootstrap").json["apps"]}


def test_csrf_enforced_on_api(admin):
    r = admin.c.post("/workspace/api/admin/departments", json={"name": "Nope"})
    assert r.status_code == 403 and r.json["code"] == "csrf"


# ── employee management ──────────────────────────────────────────────────────
def test_create_user_flow_and_forced_password_change(app, admin):
    r = admin.req("POST", "/admin/users", data=user_form()); assert r.status_code == 201
    u, temp = r.json["user"], r.json["temp_password"]
    assert re.fullmatch(r"MC-\d{4}-\d{4}", u["employee_id"]) and u["must_change_password"]
    assert any(a["action"] == "user_create" for a in admin.get("/admin/audit").json["items"])
    assert temp not in str(admin.get("/admin/audit").json)               # secret never logged
    n = Client(app); assert n.login("new@example.com", temp).status_code == 302
    assert n.get("/files").status_code == 403 and n.get("/files").json["code"] == "password_change_required"
    assert n.post("/me/password", {"new": "short"}).status_code == 400
    assert n.post("/me/password", {"current": "browser-autofilled-junk", "new": "A-much-longer-pass-77"}).status_code == 200   # forced change ignores current
    assert n.get("/files").status_code == 200


def test_duplicate_email_and_validation(admin):
    assert admin.req("POST", "/admin/users", data=user_form()).status_code == 201
    assert admin.req("POST", "/admin/users", data=user_form(email="NEW@example.com")).status_code == 409
    assert admin.req("POST", "/admin/users", data=user_form(email="bad", full_name="X")).status_code == 400
    assert admin.req("POST", "/admin/users", data=user_form(role="root", email="a@b.co")).status_code == 400
    assert admin.req("POST", "/admin/users", data=user_form(joining_date="2026-13-45", email="c@b.co")).status_code == 400
    assert admin.req("POST", "/admin/users", data=user_form(department_id="999", email="d@b.co")).status_code == 400


def test_deactivate_kills_session_and_blocks_login(app, admin, eng):
    uid = next(u["id"] for u in admin.get("/admin/users?role=engineer").json["items"])
    assert admin.post(f"/admin/users/{uid}/status", {"active": False}).status_code == 200
    assert eng.get("/bootstrap").status_code == 401
    assert Client(app).login("eng@example.com").status_code == 401
    assert admin.post(f"/admin/users/{uid}/status", {"active": True}).status_code == 200
    assert Client(app).login("eng@example.com").status_code == 302


def test_reset_password_flow(app, admin, eng):
    uid = next(u["id"] for u in admin.get("/admin/users?role=engineer").json["items"])
    temp = admin.post(f"/admin/users/{uid}/reset-password").json["temp_password"]
    assert eng.get("/bootstrap").status_code == 401                         # sessions revoked
    assert Client(app).login("eng@example.com", PW).status_code == 401      # old password dead
    n = Client(app); assert n.login("eng@example.com", temp).status_code == 302
    assert n.get("/files").json["code"] == "password_change_required"


def test_admin_safety_rails(admin):
    me = next(u["id"] for u in admin.get("/admin/users?role=admin").json["items"])
    assert admin.post(f"/admin/users/{me}/status", {"active": False}).status_code == 400
    assert admin.post(f"/admin/users/{me}/reset-password").status_code == 400
    f = user_form(email="boss@example.com", full_name="Boss Person", role="engineer")
    assert admin.req("PUT", f"/admin/users/{me}", data=f).status_code == 400


def test_search_and_filter(admin):
    assert len(admin.get("/admin/users?q=Engy").json["items"]) == 1
    assert len(admin.get("/admin/users?role=admin").json["items"]) == 1
    assert admin.get("/admin/users?status=inactive").json["items"] == []
    assert admin.get("/admin/users?q=%25%27%3B--").status_code == 200       # injection-ish input is harmless


def test_avatar_upload_validates_image(admin):
    from PIL import Image
    buf = io.BytesIO(); Image.new("RGB", (400, 300), "teal").save(buf, "PNG"); buf.seek(0)
    ok = admin.req("POST", "/admin/users", data={**user_form(), "avatar": (buf, "me.png")}, content_type="multipart/form-data")
    assert ok.status_code == 201 and ok.json["user"]["avatar_url"]
    bad = admin.req("POST", "/admin/users", data={**user_form(email="z@z.co"), "avatar": (io.BytesIO(b"<script>alert(1)</script>"), "x.png")}, content_type="multipart/form-data")
    assert bad.status_code == 400


# ── departments / apps / access ──────────────────────────────────────────────
def test_department_crud_and_protection(admin):
    r = admin.post("/admin/departments", {"name": "Quality Assurance"}); assert r.status_code == 201
    qa = next(d for d in r.json["items"] if d["name"] == "Quality Assurance")
    assert admin.post("/admin/departments", {"name": "quality assurance"}).status_code == 409
    assert admin.put(f"/admin/departments/{qa['id']}", {"name": "QA", "description": "x"}).status_code == 200
    assert admin.delete(f"/admin/departments/{qa['id']}").status_code == 200
    eng_dept = next(d for d in admin.get("/admin/departments").json["items"] if d["name"] == "Engineering")
    assert admin.delete(f"/admin/departments/{eng_dept['id']}").status_code == 409   # has an employee


def test_custom_app_url_validation_and_visibility(admin, eng):
    base = {"name": "Intranet", "description": "", "icon": "globe", "color": "#112233", "category": "Other", "roles": ["engineer"]}
    for bad in ("javascript:alert(1)", "ftp://x.com", "notaurl", "https://", "data:text/html,hi"):
        assert admin.post("/admin/apps", {**base, "url": bad}).status_code == 400, bad
    assert admin.post("/admin/apps", {**base, "url": "https://intranet.example.com", "icon": "nope"}).status_code == 400
    r = admin.post("/admin/apps", {**base, "url": "https://intranet.example.com"}); assert r.status_code == 201
    assert "Intranet" in {a["name"] for a in eng.get("/bootstrap").json["apps"]}
    app_id = next(a["id"] for a in r.json["items"] if a["name"] == "Intranet")
    assert admin.delete(f"/admin/apps/{app_id}").status_code == 200
    assert "Intranet" not in {a["name"] for a in eng.get("/bootstrap").json["apps"]}


def test_system_apps_protected(admin):
    items = admin.get("/admin/apps").json["items"]
    cc = next(a for a in items if a["slug"] == "control-centre"); calc = next(a for a in items if a["slug"] == "calculator")
    assert admin.delete(f"/admin/apps/{calc['id']}").status_code == 409
    body = {"name": cc["name"], "description": "", "icon": cc["icon"], "color": cc["color"], "category": cc["category"], "roles": ["engineer", "admin"], "enabled": False}
    assert admin.put(f"/admin/apps/{cc['id']}", body).status_code == 400            # cannot lock admins out
    body["enabled"] = True
    admin.put(f"/admin/apps/{cc['id']}", body)
    cc2 = next(a for a in admin.get("/admin/apps").json["items"] if a["slug"] == "control-centre")
    assert cc2["roles"] == ["admin"]                                                  # engineers can never get admin tools


def test_per_user_access_override(admin, eng):
    uid = next(u["id"] for u in admin.get("/admin/users?role=engineer").json["items"])
    apps = {a["slug"]: a["id"] for a in admin.get("/admin/apps").json["items"]}
    assert admin.put(f"/admin/users/{uid}/access", {"overrides": {str(apps["github"]): False}}).status_code == 200
    assert "github" not in {a["slug"] for a in eng.get("/bootstrap").json["apps"]}
    assert admin.put(f"/admin/users/{uid}/access", {"overrides": {str(apps["control-centre"]): True}}).status_code == 400
    admin.put(f"/admin/users/{uid}/access", {"overrides": {str(apps["github"]): None}})
    assert "github" in {a["slug"] for a in eng.get("/bootstrap").json["apps"]}


def test_files_blocked_when_app_revoked(admin, eng):
    uid = next(u["id"] for u in admin.get("/admin/users?role=engineer").json["items"])
    fid = {a["slug"]: a["id"] for a in admin.get("/admin/apps").json["items"]}["files"]
    admin.put(f"/admin/users/{uid}/access", {"overrides": {str(fid): False}})
    assert eng.get("/files").status_code == 403


# ── engineer self-service ────────────────────────────────────────────────────
def test_engineer_edits_only_permitted_fields(eng):
    r = eng.put("/me", {"phone": "+91 98765 43210", "bio": "Hello", "role": "admin", "full_name": "Hacker", "email": "x@y.zz"})
    assert r.status_code == 200 and r.json["user"]["role"] == "engineer" and r.json["user"]["full_name"] == "Engy Neer"
    assert eng.put("/me", {"phone": "<script>"}).status_code == 400


def test_wrong_current_password_rejected(eng):
    assert eng.post("/me/password", {"current": "nope-nope-nope1", "new": "A-much-longer-pass-77"}).status_code == 400


def test_files_roundtrip_and_isolation(app, eng, admin):
    up = eng.req("POST", "/files", data={"file": (io.BytesIO(b"hello"), "notes.txt")}, content_type="multipart/form-data"); assert up.status_code == 200
    fid = eng.get("/files").json["items"][0]["id"]
    assert eng.get(f"/files/{fid}/download").data == b"hello"
    assert admin.get(f"/files/{fid}/download").status_code == 404              # other users cannot read it
    assert eng.req("POST", "/files", data={"file": (io.BytesIO(b"MZ"), "evil.exe")}, content_type="multipart/form-data").status_code == 400
    assert eng.req("POST", "/files", data={"file": (io.BytesIO(b"x" * (5 * 1024 * 1024 + 1)), "big.txt")}, content_type="multipart/form-data").status_code == 400
    assert eng.delete(f"/files/{fid}").status_code == 200


def test_notifications_and_recents_and_theme(admin, eng):
    assert admin.post("/admin/announce", {"title": "Maintenance", "body": "Tonight", "audience": "engineer"}).json["sent"] == 1
    items = eng.get("/notifications").json["items"]; assert items[0]["title"] == "Maintenance" and not items[0]["read"]
    eng.post("/notifications/read"); assert eng.get("/notifications").json["items"][0]["read"]
    assert eng.post("/recents", {"slug": "github"}).json["recents"] == ["github"]
    assert eng.post("/recents", {"slug": "employees"}).status_code == 404       # cannot record an app you lack
    assert eng.put("/prefs", {"theme": "dark"}).status_code == 200 and eng.get("/bootstrap").json["prefs"]["theme"] == "dark"
    assert eng.put("/prefs", {"theme": "<x>"}).status_code == 400


def test_idle_timeout_expires_session(admin):
    admin.put("/admin/settings", {"session_idle_minutes": 5})
    conn = db.connect(); conn.execute("UPDATE ws_sessions SET last_seen='2000-01-01 00:00:00'")
    assert admin.get("/bootstrap").status_code == 401


def test_settings_bounds(admin):
    assert admin.put("/admin/settings", {"lockout_minutes": 0}).status_code == 400
    assert admin.put("/admin/settings", {"bogus": 1}).status_code == 400
    assert admin.put("/admin/settings", {"max_failed_logins": 7}).json["settings"]["max_failed_logins"] == "7"


def test_overview_reflects_database(admin):
    s = admin.get("/admin/overview").json["stats"]
    assert (s["total"], s["admins"], s["engineers"], s["active"]) == (2, 1, 1, 2)


def test_static_assets_and_no_public_route_clash(app):
    c = app.test_client()
    for f in ("css/ws.css", "js/ws-core.js", "img/medicare-logo.jpg"):
        assert c.get("/workspace/static/" + f).status_code == 200


def test_voluntary_change_still_requires_current_password(eng):
    assert eng.post("/me/password", {"new": "A-much-longer-pass-77"}).status_code == 400
    assert eng.post("/me/password", {"current": PW, "new": "A-much-longer-pass-77"}).status_code == 200


def test_health_endpoint_is_public_and_minimal(app):
    r = app.test_client().get("/workspace/health")
    assert r.status_code == 200 and r.json == {"ok": True, "service": "medicare-workspace"}
    assert "Set-Cookie" not in r.headers
