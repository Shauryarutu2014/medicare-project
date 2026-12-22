"""Embedded browser pages: the Medicare workspace page (strict policy) and the isolated browser for other sites."""
import html
from urllib.parse import urlsplit

from PySide6.QtCore import Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QAction
from PySide6.QtWebEngineCore import QWebEnginePage
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import QLabel, QMainWindow, QToolBar, QVBoxLayout, QWidget

from .policy import Decision, Policy


def _deny_permissions(page):
    """Camera, microphone, location, notifications ... are all denied. Works on Qt 6.8+ and older 6.x."""
    if hasattr(page, "permissionRequested"):
        page.permissionRequested.connect(lambda perm: perm.deny())
    else:  # pragma: no cover - older PySide6
        page.featurePermissionRequested.connect(
            lambda origin, feature: page.setFeaturePermission(origin, feature, QWebEnginePage.PermissionPolicy.PermissionDeniedByUser))
    page.certificateError.connect(lambda err: err.rejectCertificate())      # never bypass certificate errors
    page.fullScreenRequested.connect(lambda req: req.reject())


class _LinkCatcher(QWebEnginePage):
    """Receives window.open()/target=_blank requests; hands the URL to the owner and discards itself."""

    def __init__(self, owner):
        super().__init__(owner.profile(), owner)
        self._owner = owner

    def acceptNavigationRequest(self, url, nav_type, is_main_frame):
        self._owner.handle_new_window(url)
        QTimer.singleShot(0, self.deleteLater)
        return False


class MedicarePage(QWebEnginePage):
    externalRequested = Signal(QUrl)
    blocked = Signal(QUrl)

    def __init__(self, profile, policy, parent=None):
        super().__init__(profile, parent)
        self._policy = policy
        self._internal_html = False
        _deny_permissions(self)
        self.loadFinished.connect(lambda ok: setattr(self, "_internal_html", False))

    def acceptNavigationRequest(self, url, nav_type, is_main_frame):
        if is_main_frame and url.scheme() == "data" and self._internal_html:
            return True                                           # our own error page
        decision = self._policy.decide_navigation(url.toString(), is_main_frame)
        if decision == Decision.ALLOW:
            return True
        if decision == Decision.EXTERNAL:
            self.externalRequested.emit(url)
        else:
            self.blocked.emit(url)
        return False

    def createWindow(self, window_type):
        return _LinkCatcher(self)

    def handle_new_window(self, url):
        decision = self._policy.decide_navigation(url.toString(), True)
        if decision == Decision.ALLOW:
            self.load(url)
        elif decision == Decision.EXTERNAL:
            self.externalRequested.emit(url)
        else:
            self.blocked.emit(url)

    def show_html(self, markup):
        self._internal_html = True
        self.setHtml(markup, QUrl("about:blank"))

    def javaScriptConsoleMessage(self, level, message, line, source):
        pass                                                      # keep page console output out of the app log


def error_page_html(title, detail, retry_url, server):
    e = html.escape
    return f"""<!DOCTYPE html><html><head><meta charset="utf-8"><title>Medicare Desktop</title><style>
body{{margin:0;min-height:100vh;display:grid;place-items:center;font-family:'Segoe UI',system-ui,sans-serif;color:#e7eef9;
background:radial-gradient(900px 600px at 80% 10%,rgba(56,211,192,.35),transparent 60%),linear-gradient(135deg,#04202f,#0a3556 55%,#1e3a8a)}}
.card{{max-width:460px;background:rgba(10,20,36,.82);border:1px solid rgba(255,255,255,.12);border-radius:18px;padding:34px 36px;text-align:center;box-shadow:0 24px 60px rgba(0,0,0,.45)}}
h1{{font-size:22px;margin:0 0 8px}}p{{color:#b6c6da;line-height:1.55;margin:6px 0}}small{{color:#7f93ad}}
a.btn{{display:inline-block;margin:18px 0 8px;padding:11px 26px;border-radius:10px;background:#2563eb;color:#fff;text-decoration:none;font-weight:600}}
a.btn:hover{{background:#1d4ed8}}</style></head><body><div class="card"><h1>{e(title)}</h1><p>{e(detail)}</p>
<a class="btn" href="{e(retry_url)}">Try again</a><br><small>Server: {e(server)}</small></div></body></html>"""


class _ExternalPage(QWebEnginePage):
    def __init__(self, profile, window):
        super().__init__(profile, window)
        self._window = window
        _deny_permissions(self)

    def acceptNavigationRequest(self, url, nav_type, is_main_frame):
        ok, reason = Policy.external_allowed(url.toString())
        if not ok:
            self._window.statusBar().showMessage("Blocked: " + reason, 6000)
            return False
        return True

    def createWindow(self, window_type):
        return _ExternalLinkCatcher(self)


class _ExternalLinkCatcher(QWebEnginePage):
    def __init__(self, owner):
        super().__init__(owner.profile(), owner)
        self._owner = owner

    def acceptNavigationRequest(self, url, nav_type, is_main_frame):
        ok, _ = Policy.external_allowed(url.toString())
        if ok:
            self._owner.load(url)
        QTimer.singleShot(0, self.deleteLater)
        return False


class ExternalBrowserWindow(QMainWindow):
    """Isolated, https-only window for third-party sites (GitHub, Teams, ...). Separate cookie jar from Medicare."""

    def __init__(self, profile, url, icon=None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Medicare Browser")
        if icon:
            self.setWindowIcon(icon)
        self.resize(1180, 780)
        self.view = QWebEngineView(self)
        self.page = _ExternalPage(profile, self)
        self.view.setPage(self.page)
        banner = QLabel("Isolated browser window - this site cannot access your Medicare session.")
        banner.setStyleSheet("background:#0a3556;color:#cfe3ff;padding:5px 12px;font-size:12px;")
        self.host = QLabel()
        self.host.setStyleSheet("padding:0 10px;font-weight:600;")
        bar = QToolBar(self)
        bar.setMovable(False)
        for text, slot in (("Back", self.view.back), ("Forward", self.view.forward), ("Reload", self.view.reload)):
            act = QAction(text, self)
            act.triggered.connect(slot)
            bar.addAction(act)
        bar.addWidget(self.host)
        self.addToolBar(bar)
        central = QWidget()
        lay = QVBoxLayout(central)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(banner)
        lay.addWidget(self.view)
        self.setCentralWidget(central)
        self.view.urlChanged.connect(self._url_changed)
        self.view.titleChanged.connect(lambda t: self.setWindowTitle((t + " - " if t else "") + "Medicare Browser"))
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.view.load(url)

    def _url_changed(self, url):
        host = urlsplit(url.toString()).hostname or ""
        self.host.setText("Secure connection: " + host)

