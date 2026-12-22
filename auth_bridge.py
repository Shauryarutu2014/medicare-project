"""The ONLY Python functionality visible to web pages, plus sign-out handling.

Exposed to JavaScript (as window.MedicareDesktop) from Medicare pages only:
    launchLocalApp(slug) -> {ok, message}      slug must be in a fixed allow-list (see local_apps.py)
Nothing else is exposed: no file access, no process arguments, no credentials. Roles and permissions are never taken from
the client - the server decides them for every request.
"""
import json

from PySide6.QtCore import QFile, QIODevice, QObject, Slot
from PySide6.QtWebChannel import QWebChannel
from PySide6.QtWebEngineCore import QWebEngineScript

from . import __version__, local_apps


class DesktopBridge(QObject):
    def __init__(self, page, policy):
        super().__init__(page)
        self._page = page
        self._policy = policy

    @Slot(str, result=str)
    def launchLocalApp(self, slug):
        # Defence in depth: refuse unless the calling page really is a Medicare workspace page.
        url = self._page.url().toString()
        if not (self._policy.is_trusted_origin(url) and self._policy.is_workspace_path(url)):
            return json.dumps({"ok": False, "message": "Not allowed from this page."})
        result = local_apps.launch(slug)
        return json.dumps({"ok": result.ok, "message": result.message})


_WRAPPER = """
;(function () {
  if (window.MedicareDesktop || !window.qt || !qt.webChannelTransport) return;
  new QWebChannel(qt.webChannelTransport, function (channel) {
    var bridge = channel.objects.desktop;
    window.MedicareDesktop = Object.freeze({
      version: "%(version)s",
      launchLocalApp: function (slug) {
        return new Promise(function (resolve) {
          bridge.launchLocalApp(String(slug), function (raw) {
            try { resolve(JSON.parse(raw)); } catch (e) { resolve({ ok: false, message: "Unexpected response." }); }
          });
        });
      }
    });
  });
})();
"""


def install_bridge(page, policy):
    bridge = DesktopBridge(page, policy)
    channel = QWebChannel(page)
    channel.registerObject("desktop", bridge)
    page.setWebChannel(channel, QWebEngineScript.ScriptWorldId.MainWorld)
    f = QFile(":/qtwebchannel/qwebchannel.js")
    if not f.open(QIODevice.OpenModeFlag.ReadOnly):
        raise RuntimeError("Qt WebChannel script is missing from this Qt installation.")
    source = bytes(f.readAll()).decode("utf-8") + _WRAPPER % {"version": __version__}
    f.close()
    script = QWebEngineScript()
    script.setName("medicare-desktop-bridge")
    script.setSourceCode(source)
    script.setInjectionPoint(QWebEngineScript.InjectionPoint.DocumentCreation)
    script.setWorldId(QWebEngineScript.ScriptWorldId.MainWorld)
    script.setRunsOnSubFrames(False)
    page.scripts().insert(script)
    page._medicare_channel = channel                    # keep references alive
    return bridge


# Runs in the page: ask the server to end the session, then go to the sign-in page.
SIGN_OUT_JS = "if (window.WS && WS.signOut) { WS.signOut(); } else { location.href = '/workspace/login'; }"
# Used when the application closes: tell the server to end the session so it cannot be reused.
# Synchronous on purpose: QtWebEngine does not wait for promises, and the app must not quit before the server has replied.
LOGOUT_ON_EXIT_JS = ("(function(){ try { if (window.WS && WS.csrf) { var x = new XMLHttpRequest(); x.open('POST', '/workspace/logout', false); "
                     "x.setRequestHeader('X-CSRF-Token', WS.csrf); x.send(); return x.status; } } catch (e) {} return 0; })()")
