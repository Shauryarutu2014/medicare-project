"""Runs the REAL workspace (Flask test client) and checks it cooperates with the desktop app's security policy."""
import json
import os
import re
import sys

import pytest
from flask import Flask

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)

from medicare_windows.policy import Decision, Policy  # noqa: E402

BASE = "https://medicare.example.com"
POLICY = Policy(BASE)
PW = "Correct-horse-9battery"


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("WORKSPACE_DATA_DIR", str(tmp_path))
    from workspace import db, init_workspace
    from workspace.cli import _insert
    app = Flask(__name__)
    app.secret_key = "k" * 40
    init_workspace(app)
    _insert(db.connect(), "eng@example.com", "Engy Neer", "engineer", "Engineering", "Engineer", PW, False)
    return app.test_client()


def as_url(location):
    return location if location.startswith("http") else BASE + location


def test_login_flow_stays_inside_allowed_urls(client):
    page = client.get("/workspace/login")
    token = re.search(r'name="csrf_token" value="([^"]+)"', page.text).group(1)
    assert POLICY.decide_navigation(BASE + "/workspace/login") == Decision.ALLOW
    r = client.post("/workspace/login", data={"email": "eng@example.com", "password": PW, "csrf_token": token})
    assert r.status_code == 302 and POLICY.decide_navigation(as_url(r.headers["Location"])) == Decision.ALLOW
    desk = client.get("/workspace/desktop")
    assert desk.status_code == 200
    csrf = json.loads(re.search(r'id="ws-boot" type="application/json">(.*?)</script>', desk.text, re.S).group(1))["csrf"]
    out = client.post("/workspace/logout", headers={"X-CSRF-Token": csrf})
    assert out.status_code == 200
    r = client.get("/workspace/desktop")                              # signed out: server sends us back to the sign-in page
    assert r.status_code == 302 and POLICY.decide_navigation(as_url(r.headers["Location"])) == Decision.ALLOW
    assert POLICY.decide_navigation(BASE + "/workspace/") == Decision.ALLOW


def test_every_asset_the_pages_load_is_permitted(client):
    for path in ("/workspace/login",):
        html = client.get(path).text
        for ref in re.findall(r'(?:src|href|action)="([^"#]+)"', html):
            url = ref if ref.startswith("http") else BASE + ref
            if "action=" in html and ref.endswith("/workspace/login"):
                assert POLICY.decide_navigation(url) == Decision.ALLOW
            else:
                assert POLICY.allow_subresource(url), f"blocked sub-resource: {ref}"


def test_desktop_page_assets_permitted(client):
    page = client.get("/workspace/login")
    token = re.search(r'name="csrf_token" value="([^"]+)"', page.text).group(1)
    client.post("/workspace/login", data={"email": "eng@example.com", "password": PW, "csrf_token": token})
    html = client.get("/workspace/desktop").text
    refs = re.findall(r'(?:src|href)="([^"#]+)"', html)
    assert any(r.endswith("ws-core.js") for r in refs)
    for ref in refs:
        url = ref if ref.startswith("http") else BASE + ref
        assert POLICY.allow_subresource(url), f"blocked sub-resource: {ref}"
    for js in ("ws-core.js", "ws-start.js"):                         # hard-coded asset paths in the scripts are allowed too
        for ref in re.findall(r"'(/workspace/static/[^']+)'", client.get("/workspace/static/js/" + js).text):
            assert POLICY.allow_subresource(BASE + ref)


def test_health_matches_what_the_app_polls(client):
    from medicare_windows import config
    r = client.get(config.HEALTH_PATH)
    assert r.status_code == 200 and r.json["ok"] is True


def test_server_csp_does_not_conflict_with_desktop_requirements(client):
    csp = client.get("/workspace/login").headers["Content-Security-Policy"]
    assert "frame-ancestors 'none'" in csp and "script-src 'self'" in csp       # no inline/remote scripts


def test_version_info_generator():
    sys.path.insert(0, os.path.join(ROOT, "tools"))
    import make_version_info as m
    text = m.render("2.10.3")
    assert "filevers=(2, 10, 3, 0)" in text and "'2.10.3.0'" in text and "MedicareDesktop.exe" in text
    with pytest.raises(SystemExit):
        m.render("1.0")


def test_packaged_resources_exist_and_default_config_is_safe():
    pkg = os.path.join(ROOT, "medicare_windows")
    for rel in ("assets/medicare.ico", "assets/medicare-logo.png", "default_config.json", "medicare_desktop.spec"):
        assert os.path.isfile(os.path.join(pkg, rel)), rel
    default = json.load(open(os.path.join(pkg, "default_config.json")))
    assert set(default) == {"server_url"}                           # only an address; never credentials


def test_no_secrets_or_unsafe_flags_in_desktop_source():
    banned = ["disable-web-security", "ignore-certificate-errors", "allow-running-insecure", "--no-sandbox", "ignoreSslErrors",
              "setAllowUniversalAccessFromFileUrls", "password =", "api_key", "postgresql://"]
    pkg = os.path.join(ROOT, "medicare_windows")
    for name in os.listdir(pkg):
        if name.endswith(".py"):
            src = open(os.path.join(pkg, name), encoding="utf-8").read()
            for token in banned:
                assert token not in src, f"{token!r} found in {name}"
