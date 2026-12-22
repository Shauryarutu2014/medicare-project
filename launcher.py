"""The main Medicare Desktop window."""
import os
from urllib.parse import urlsplit

import PySide6
from PySide6.QtCore import QEventLoop, QStandardPaths, QTimer, QUrl, Signal, qVersion
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import (QCheckBox, QFileDialog, QInputDialog, QLabel, QMainWindow, QMessageBox, QProgressBar)

from . import APP_NAME, __version__, config
from .auth_bridge import LOGOUT_ON_EXIT_JS, SIGN_OUT_JS, install_bridge
from .policy import Policy, safe_download_name
from .session_manager import ConnectionMonitor, clear_session, create_isolated_profile, create_medicare_profile
from .webview import ExternalBrowserWindow, MedicarePage, error_page_html


class MainWindow(QMainWindow):
    firstLoadDone = Signal()

    def __init__(self, cfg, icon=None):
        super().__init__()
        self.cfg = cfg
        self.policy = Policy(cfg.server_url)
        self.setWindowTitle(APP_NAME)
        if icon:
            self.setWindowIcon(icon)
        self.resize(1366, 820)
        self.setMinimumSize(900, 600)
        self._icon = icon
        self._first_load_reported = False
        self._showing_error = False
        self._was_signed_in = False
        self._clear_on_login = False
        self._approved_hosts = set()
        self._external_windows = []

        # Browser: in-memory profile (no cookies/cache on disk), strict navigation policy, narrow JS bridge.
        self.profile = create_medicare_profile(self.policy, self)
        self.profile.downloadRequested.connect(self._on_download)
        self.page = MedicarePage(self.profile, self.policy, self)
        self.view = QWebEngineView(self)
        self.view.setPage(self.page)
        self.setCentralWidget(self.view)
        install_bridge(self.page, self.policy)
        self.page.externalRequested.connect(self._on_external_requested)
        self.page.blocked.connect(self._on_blocked)
        self.page.loadFinished.connect(self._on_load_finished)
        self.page.loadProgress.connect(self._on_progress)
        self.page.urlChanged.connect(self._on_url_changed)
        self._external_profile = create_isolated_profile(self)
        self._external_profile.downloadRequested.connect(lambda d: d.cancel())

        self._build_status_bar()
        self._build_menus()
        self.monitor = ConnectionMonitor(cfg.health_url, self)
        self.monitor.statusChanged.connect(self._on_connection)
        self.monitor.start()

    # ── UI scaffolding ─────────────────────────────────────────────────────
    def _build_status_bar(self):
        sb = self.statusBar()
        self.conn_label = QLabel("● Checking connection…")
        self.conn_label.setStyleSheet("color:#b45309;font-weight:600;padding:0 8px;")
        self.progress = QProgressBar()
        self.progress.setMaximumWidth(140)
        self.progress.setMaximumHeight(12)
        self.progress.setTextVisible(False)
        self.progress.hide()
        host = urlsplit(self.cfg.server_url).netloc
        sb.addWidget(self.conn_label)
        sb.addWidget(self.progress)
        sb.addPermanentWidget(QLabel(f"{host}   |   v{__version__}  "))

    def _act(self, menu, text, slot, shortcut=None):
        a = QAction(text, self)
        if shortcut:
            a.setShortcut(QKeySequence(shortcut))
        a.triggered.connect(slot)
        menu.addAction(a)
        return a

    def _build_menus(self):
        mb = self.menuBar()
        m = mb.addMenu("&File")
        self._act(m, "&Sign out", self.sign_out, "Ctrl+Shift+L")
        m.addSeparator()
        self._act(m, "E&xit", self.close, "Ctrl+Q")
        v = mb.addMenu("&View")
        self._act(v, "&Reload", lambda: self.page.triggerAction(self.page.WebAction.Reload), "F5")
        self.fs_action = self._act(v, "&Full screen", self.toggle_fullscreen, "F11")
        v.addSeparator()
        self._act(v, "Zoom &in", lambda: self._zoom(+0.1), "Ctrl+=")
        self._act(v, "Zoom &out", lambda: self._zoom(-0.1), "Ctrl+-")
        self._act(v, "&Actual size", lambda: self.view.setZoomFactor(1.0), "Ctrl+0")
        s = mb.addMenu("&Server")
        self._act(s, "&Check connection now", self.monitor_check)
        self._act(s, "&Retry loading", self.load_login)
        self._act(s, "Change server &address…", self.change_server)
        h = mb.addMenu("&Help")
        self._act(h, "&About Medicare Desktop", self.about)
        esc = QAction(self)
        esc.setShortcut(QKeySequence("Esc"))
        esc.triggered.connect(lambda: self.isFullScreen() and self.toggle_fullscreen())
        self.addAction(esc)

    # ── loading ────────────────────────────────────────────────────────────
    def load_login(self):
        self._showing_error = False
        self.page.load(QUrl(self.cfg.login_url))

    def monitor_check(self):
        self.monitor.check()

    def _on_progress(self, pct):
        self.progress.setVisible(0 < pct < 100)
        self.progress.setValue(pct)

    def _on_load_finished(self, ok):
        if not ok and not self._showing_error:
            self._show_error("Cannot reach Medicare",
                             self.monitor.detail if self.monitor.online is False else "The Medicare workspace could not be loaded. Check your internet connection and try again.")
        elif ok and self.page.url().scheme() in ("http", "https"):
            self._showing_error = False                              # a real page loaded; the error screen is gone
        if not self._first_load_reported:
            self._first_load_reported = True
            self.firstLoadDone.emit()

    def _show_error(self, title, detail):
        self._showing_error = True
        self.page.show_html(error_page_html(title, detail, self.cfg.login_url, self.cfg.server_url))

    def _on_url_changed(self, url):
        s = url.toString()
        if not self.policy.is_trusted_origin(s):
            return
        path = url.path()
        if path.startswith("/workspace/desktop"):
            self._was_signed_in = True
        elif path.startswith("/workspace/login"):
            if self._clear_on_login:                              # after an explicit sign-out: drop every cookie
                self._clear_on_login = False
                clear_session(self.profile)
            elif self._was_signed_in:                             # redirected here by the server: session ended
                self.statusBar().showMessage("Your session has ended. Please sign in again.", 10000)
            self._was_signed_in = False

    # ── connection indicator ───────────────────────────────────────────────
    def _on_connection(self, online, detail):
        if online:
            self.conn_label.setText("● Connected")
            self.conn_label.setStyleSheet("color:#047857;font-weight:600;padding:0 8px;")
            if self._showing_error:
                self.load_login()                                 # server is back: recover automatically
        else:
            self.conn_label.setText("● Offline - " + detail)
            self.conn_label.setStyleSheet("color:#b91c1c;font-weight:600;padding:0 8px;")
        self.conn_label.setToolTip(detail)

    # ── navigation policy outcomes ─────────────────────────────────────────
    def _on_blocked(self, url):
        self.statusBar().showMessage("Blocked navigation to " + (urlsplit(url.toString()).hostname or url.scheme() or "unknown address"), 6000)

    def _on_external_requested(self, url):
        ok, reason = Policy.external_allowed(url.toString())
        if not ok:
            QMessageBox.warning(self, APP_NAME, "This link cannot be opened.\n\n" + reason)
            return
        host = urlsplit(url.toString()).hostname
        if host not in self._approved_hosts:
            box = QMessageBox(QMessageBox.Icon.Question, APP_NAME, f"Open {host} in the Medicare browser window?", QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, self)
            box.setInformativeText("It opens in an isolated window and cannot see your Medicare session. Only secure (https) websites are allowed.")
            remember = QCheckBox(f"Don't ask again for {host} until I close Medicare Desktop")
            box.setCheckBox(remember)
            if box.exec() != QMessageBox.StandardButton.Yes:
                return
            if remember.isChecked():
                self._approved_hosts.add(host)
        win = ExternalBrowserWindow(self._external_profile, url, self._icon, None)
        self._external_windows.append(win)
        win.destroyed.connect(lambda _=None, w=win: self._external_windows.remove(w) if w in self._external_windows else None)
        win.show()

    def _on_download(self, download):
        if not self.policy.is_trusted_origin(download.url().toString()):
            download.cancel()
            return
        ok, name, reason = safe_download_name(download.downloadFileName())
        if not ok:
            download.cancel()
            QMessageBox.warning(self, APP_NAME, "Download blocked.\n\n" + reason)
            return
        start = os.path.join(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DownloadLocation), name)
        path, _ = QFileDialog.getSaveFileName(self, "Save file", start)
        if not path:
            download.cancel()
            return
        folder, chosen = os.path.split(path)
        ok, _, reason = safe_download_name(chosen)
        if not ok:
            download.cancel()
            QMessageBox.warning(self, APP_NAME, "Download blocked.\n\n" + reason)
            return
        download.setDownloadDirectory(folder)
        download.setDownloadFileName(chosen)
        download.isFinishedChanged.connect(lambda d=download: self.statusBar().showMessage(f"Saved {chosen}" if d.state() == d.DownloadState.DownloadCompleted else "Download did not complete", 8000))
        download.accept()

    # ── user actions ───────────────────────────────────────────────────────
    def sign_out(self):
        self._clear_on_login = True
        self.page.runJavaScript(SIGN_OUT_JS)

    def toggle_fullscreen(self):
        if self.isFullScreen():
            self.showNormal()
            self.menuBar().show()
        else:
            self.showFullScreen()

    def _zoom(self, delta):
        self.view.setZoomFactor(max(0.5, min(2.5, self.view.zoomFactor() + delta)))

    def change_server(self):
        text, ok = QInputDialog.getText(self, "Server address", "Address of the Medicare server (https://…):", text=self.cfg.server_url)
        if not ok:
            return
        try:
            url = config.save_server_url(text)
        except config.ConfigError as exc:
            QMessageBox.warning(self, APP_NAME, str(exc))
            return
        QMessageBox.information(self, APP_NAME, f"Saved {url}.\n\nRestart Medicare Desktop to use the new address.")

    def about(self):
        QMessageBox.about(self, f"About {APP_NAME}",
                          f"<b>{APP_NAME}</b> version {__version__}<br><br>Server: {self.cfg.server_url}<br>"
                          f"Connection: {'connected' if self.monitor.online else 'not connected'}<br><br>"
                          f"PySide6 {PySide6.__version__} · Qt {qVersion()}<br>No passwords or session data are stored on this computer.")

    # ── shutdown ───────────────────────────────────────────────────────────
    def closeEvent(self, event):
        self.monitor.stop()
        if self._was_signed_in:                                   # end the server-side session before quitting
            loop, timer = QEventLoop(self), QTimer(self)
            timer.setSingleShot(True)
            timer.timeout.connect(loop.quit)
            timer.start(2000)
            self.page.runJavaScript(LOGOUT_ON_EXIT_JS, 0, lambda _r: loop.quit())
            loop.exec()
        for win in list(self._external_windows):
            win.close()
        clear_session(self.profile)
        super().closeEvent(event)
