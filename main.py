"""Medicare Desktop entry point."""
import os
import sys
import tempfile

from PySide6 import QtWebEngineCore, QtWebEngineWidgets  # noqa: F401  (must be imported before QApplication is created)
from PySide6.QtCore import QCoreApplication, QLockFile, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QIcon, QLinearGradient, QPainter, QPixmap
from PySide6.QtWidgets import QApplication, QInputDialog, QMessageBox, QSplashScreen

from . import APP_NAME, __version__, config


def _asset(name):
    return config.resource_path(os.path.join("assets", name))


def _make_splash():
    w, h = 560, 330
    pm = QPixmap(w, h)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    g = QLinearGradient(0, 0, w, h)
    g.setColorAt(0, QColor("#04202f"))
    g.setColorAt(0.55, QColor("#0a3556"))
    g.setColorAt(1, QColor("#1e3a8a"))
    p.fillRect(0, 0, w, h, g)
    logo = QPixmap(_asset("medicare-logo.png"))
    if not logo.isNull():
        p.drawPixmap((w - 110) // 2, 40, logo.scaled(110, 110, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
    p.setPen(QColor("#ffffff"))
    f = QFont("Segoe UI", 22)
    f.setWeight(QFont.Weight.DemiBold)
    p.setFont(f)
    p.drawText(0, 175, w, 40, Qt.AlignmentFlag.AlignHCenter, APP_NAME)
    p.setPen(QColor("#9fb8d0"))
    p.setFont(QFont("Segoe UI", 10))
    p.drawText(0, 305, w, 20, Qt.AlignmentFlag.AlignHCenter, f"Version {__version__}")
    p.end()
    return pm


def _ensure_config(parent=None):
    try:
        return config.load_config()
    except config.ConfigError as first:
        message = "Enter the address of your Medicare server (for example https://medicare.example.com):"
        if str(first) != "not configured":
            message = f"{first}\n\n{message}"
        while True:
            text, ok = QInputDialog.getText(parent, f"{APP_NAME} setup", message)
            if not ok:
                return None
            try:
                config.save_server_url(text)
                return config.load_config()
            except config.ConfigError as exc:
                message = f"{exc}\n\nEnter the address of your Medicare server:"


def main():
    QCoreApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts)
    if sys.platform == "win32":
        try:                                                      # own taskbar identity + icon grouping
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Medicare.Desktop")
        except Exception:
            pass
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setApplicationVersion(__version__)
    app.setOrganizationName("Medicare")
    icon = QIcon(_asset("medicare.ico"))
    app.setWindowIcon(icon)

    lock = QLockFile(os.path.join(tempfile.gettempdir(), "MedicareDesktop.lock"))
    if not lock.tryLock(200):
        QMessageBox.information(None, APP_NAME, f"{APP_NAME} is already running.")
        return 0

    splash = QSplashScreen(_make_splash())
    splash.show()
    app.processEvents()
    splash.showMessage("Starting…", Qt.AlignmentFlag.AlignBottom | Qt.AlignmentFlag.AlignHCenter, QColor("#cfe3ff"))

    cfg = _ensure_config()
    if cfg is None:
        splash.close()
        return 0

    from .launcher import MainWindow                              # imported late: heavy WebEngine startup
    splash.showMessage("Connecting to Medicare…", Qt.AlignmentFlag.AlignBottom | Qt.AlignmentFlag.AlignHCenter, QColor("#cfe3ff"))
    window = MainWindow(cfg, icon)
    shown = {"done": False}

    def reveal():
        if shown["done"]:
            return
        shown["done"] = True
        window.show()
        splash.finish(window)

    window.firstLoadDone.connect(lambda: QTimer.singleShot(250, reveal))
    QTimer.singleShot(12000, reveal)                              # never leave the splash up forever
    window.load_login()
    code = app.exec()
    lock.unlock()
    return code


if __name__ == "__main__":
    sys.exit(main())
