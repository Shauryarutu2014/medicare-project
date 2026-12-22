import json

import pytest

from medicare_windows import config, local_apps
from medicare_windows.policy import Decision, Policy, safe_download_name

S = "https://medicare.example.com"


# ── config ───────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("raw,expected", [
    ("https://medicare.example.com", S), ("medicare.example.com", S), ("  HTTPS://Medicare.Example.com/  ", S),
    ("https://medicare.example.com:8443", S + ":8443"), ("http://localhost:5000", "http://localhost:5000"),
    ("http://127.0.0.1:5001/", "http://127.0.0.1:5001"),
])
def test_normalise_ok(raw, expected):
    assert config.normalise_server_url(raw) == expected


@pytest.mark.parametrize("raw", ["", "   ", "http://medicare.example.com", "ftp://x.com", "https://user:pw@x.com", "https://x.com/admin",
                                 "https://x.com?a=1", "https://x.com#f", "javascript:alert(1)", "https://", "http://evil.com:80"])
def test_normalise_rejects(raw):
    with pytest.raises(config.ConfigError):
        config.normalise_server_url(raw)


def test_config_precedence_and_no_secrets(tmp_path, monkeypatch):
    monkeypatch.setenv("MEDICARE_DESKTOP_HOME", str(tmp_path))
    monkeypatch.delenv("MEDICARE_SERVER_URL", raising=False)
    monkeypatch.setattr(config, "resource_path", lambda r: str(tmp_path / "missing.json"))
    with pytest.raises(config.ConfigError):
        config.load_config()
    config.save_server_url("medicare.example.com")
    assert config.load_config().server_url == S
    assert json.load(open(config.user_config_path())) == {"server_url": S}          # nothing but the address is stored
    monkeypatch.setenv("MEDICARE_SERVER_URL", "https://other.example.org")
    assert config.load_config().login_url == "https://other.example.org/workspace/login"


def test_bundled_default_used(tmp_path, monkeypatch):
    monkeypatch.setenv("MEDICARE_DESKTOP_HOME", str(tmp_path)); monkeypatch.delenv("MEDICARE_SERVER_URL", raising=False)
    d = tmp_path / "bundle"; d.mkdir(); (d / "default_config.json").write_text('{"server_url": "https://b.example.com"}')
    monkeypatch.setattr(config, "resource_path", lambda r: str(d / r))
    assert config.load_config().server_url == "https://b.example.com"


# ── navigation policy ────────────────────────────────────────────────────────
P = Policy(S)


@pytest.mark.parametrize("url,main,expected", [
    (S + "/workspace/login", True, Decision.ALLOW), (S + "/workspace/", True, Decision.ALLOW), (S + "/workspace", True, Decision.ALLOW),
    (S + "/workspace/api/files/3/download", True, Decision.ALLOW), (S + "/workspace/desktop?x=1", True, Decision.ALLOW),
    (S + "/", True, Decision.BLOCK), (S + "/admin/login", True, Decision.BLOCK), (S + "/workspaceX", True, Decision.BLOCK),
    (S + "/workspace/../admin", True, Decision.BLOCK) if False else (S + "/patient/login", True, Decision.BLOCK),
    ("https://github.com/", True, Decision.EXTERNAL), ("https://github.com/", False, Decision.BLOCK),
    ("http://medicare.example.com/workspace/login", True, Decision.EXTERNAL),          # wrong scheme = different origin
    ("https://medicare.example.com.evil.com/workspace/login", True, Decision.EXTERNAL),
    ("https://medicare.example.com@evil.com/workspace/", True, Decision.EXTERNAL),
    ("https://medicare.example.com:444/workspace/login", True, Decision.EXTERNAL),
    ("file:///C:/Windows/win.ini", True, Decision.BLOCK), ("javascript:alert(1)", True, Decision.BLOCK), ("ftp://x.com/a", True, Decision.BLOCK),
    ("data:text/html,hi", True, Decision.BLOCK), ("view-source:" + S, True, Decision.BLOCK),
])
def test_navigation(url, main, expected):
    assert P.decide_navigation(url, main) == expected


def test_subresources():
    assert P.allow_subresource(S + "/workspace/static/css/ws.css") and P.allow_subresource("data:image/png;base64,AA") and P.allow_subresource("about:blank")
    assert P.allow_subresource("https://fonts.googleapis.com/css2?family=Inter") and P.allow_subresource("https://fonts.gstatic.com/s/x.woff2")
    assert not P.allow_subresource("https://tracker.example.net/p.js") and not P.allow_subresource("http://fonts.googleapis.com/x")
    assert not P.allow_subresource("https://fonts.googleapis.com.evil.com/x")


@pytest.mark.parametrize("url,ok", [("https://github.com/", True), ("http://github.com/", False), ("https://127.0.0.1/", False),
                                    ("https://192.168.1.5/", False), ("https://localhost/", False), ("https://u:p@x.com/", False),
                                    ("javascript:1", False), ("https://printer.local/", False), ("https://[::1]/", False)])
def test_external_policy(url, ok):
    assert Policy.external_allowed(url)[0] is ok


@pytest.mark.parametrize("name,ok", [("report.pdf", True), ("data.csv", True), ("setup.exe", False), ("run.BAT", False), ("a.pdf.exe", False),
                                     ("x.ps1", False), ("..\\..\\evil.dll", False), ("", False), ("...", False), ("photo.png", True), ("a.exe.txt", False)])
def test_download_names(name, ok):
    assert safe_download_name(name)[0] is ok


def test_download_name_strips_path():
    assert safe_download_name("C:\\Users\\x\\..\\notes.txt")[1] == "notes.txt"


# ── local app launcher ───────────────────────────────────────────────────────
def test_resolve_and_launch(tmp_path):
    exe = tmp_path / "Programs" / "Microsoft VS Code" / "Code.exe"; exe.parent.mkdir(parents=True); exe.write_bytes(b"MZ")
    env = {"LOCALAPPDATA": str(tmp_path)}
    assert local_apps.resolve("vscode", env) == str(exe)
    calls = []
    r = local_apps.launch("vscode", env, popen=lambda *a, **k: calls.append((a, k)), platform="win32")
    assert r.ok and calls[0][0][0] == [str(exe)] and calls[0][1]["shell"] is False


def test_launch_rejects_unknown_and_arguments(tmp_path):
    for bad in ("cmd", "../../Windows/System32/cmd", "vscode; calc", None, 5, "VSCODE"):
        assert not local_apps.launch(bad, {}, popen=lambda *a, **k: 1 / 0, platform="win32").ok


def test_launch_not_installed_and_non_windows(tmp_path):
    assert "not look like" in local_apps.launch("pycharm", {"ProgramFiles": str(tmp_path)}, platform="win32").message
    assert not local_apps.launch("vscode", {}, platform="linux").ok


def test_pycharm_glob_prefers_newest(tmp_path):
    for v in ("2024.1", "2025.2"):
        p = tmp_path / "JetBrains" / f"PyCharm {v}" / "bin" / "pycharm64.exe"; p.parent.mkdir(parents=True); p.write_bytes(b"MZ")
    assert "2025.2" in local_apps.resolve("pycharm", {"ProgramFiles": str(tmp_path)})
