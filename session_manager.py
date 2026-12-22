"""Web profiles (session handling), request filtering and server connection monitoring."""
import json

from PySide6.QtCore import QObject, QTimer, QUrl, Signal
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkReply, QNetworkRequest
from PySide6.QtWebEngineCore import (QWebEngineProfile, QWebEngineSettings, QWebEngineUrlRequestInfo,
                                     QWebEngineUrlRequestInterceptor)

from . import __version__


class RequestInterceptor(QWebEngineUrlRequestInterceptor):
    """Blocks every sub-resource that is not the Medicare origin or the tiny font allow-list.
    Top-level navigations are judged separately in MedicarePage.acceptNavigationRequest."""

    def __init__(self, policy, parent=None):
        super().__init__(parent)
        self._policy = policy

    def interceptRequest(self, info):
        if info.resourceType() == QWebEngineUrlRequestInfo.ResourceType.ResourceTypeMainFrame:
            return
        if not self._policy.allow_subresource(info.requestUrl().toString()):
            info.block(True)


def _harden(settings):
    A = QWebEngineSettings.WebAttribute
    for attr, value in ((A.JavascriptCanOpenWindows, True),      # needed so "open website" links can be routed by our policy
                        (A.JavascriptCanAccessClipboard, True),  # lets the admin copy a temporary password
                        (A.LocalContentCanAccessRemoteUrls, False), (A.LocalContentCanAccessFileUrls, False),
                        (A.PluginsEnabled, False), (A.ScreenCaptureEnabled, False), (A.AllowRunningInsecureContent, False),
                        (A.ErrorPageEnabled, False), (A.FullScreenSupportEnabled, False), (A.AutoLoadIconsForPage, False)):
        settings.setAttribute(attr, value)


def _memory_only(profile):
    # No storage name => off-the-record profile: nothing (cookies, cache, local storage) is written to disk.
    profile.setPersistentCookiesPolicy(QWebEngineProfile.PersistentCookiesPolicy.NoPersistentCookies)
    profile.setHttpCacheType(QWebEngineProfile.HttpCacheType.MemoryHttpCache)
    _harden(profile.settings())


def create_medicare_profile(policy, parent):
    profile = QWebEngineProfile(parent)
    _memory_only(profile)
    profile.setHttpUserAgent(f"{profile.httpUserAgent()} MedicareDesktop/{__version__}")
    interceptor = RequestInterceptor(policy, parent)
    profile.setUrlRequestInterceptor(interceptor)
    profile._medicare_interceptor = interceptor          # keep a Python reference alive
    return profile


def create_isolated_profile(parent):
    """Separate profile for third-party sites: its own cookie jar, so it can never see Medicare's session."""
    profile = QWebEngineProfile(parent)
    _memory_only(profile)
    return profile


def clear_session(profile):
    profile.cookieStore().deleteAllCookies()
    profile.clearHttpCache()


class ConnectionMonitor(QObject):
    """Polls the public /workspace/health endpoint. No cookies or credentials are involved."""
    statusChanged = Signal(bool, str)

    def __init__(self, health_url, parent=None, interval_ms=15000):
        super().__init__(parent)
        self._url = QUrl(health_url)
        self._nam = QNetworkAccessManager(self)
        self._timer = QTimer(self)
        self._timer.setInterval(interval_ms)
        self._timer.timeout.connect(self.check)
        self.online = None
        self.detail = "Checking…"

    def start(self):
        self._timer.start()
        self.check()

    def stop(self):
        self._timer.stop()

    def check(self):
        req = QNetworkRequest(self._url)
        req.setTransferTimeout(8000)
        req.setAttribute(QNetworkRequest.Attribute.RedirectPolicyAttribute, QNetworkRequest.RedirectPolicy.ManualRedirectPolicy)
        reply = self._nam.get(req)
        reply.finished.connect(lambda r=reply: self._done(r))

    def _done(self, reply):
        status = reply.attribute(QNetworkRequest.Attribute.HttpStatusCodeAttribute)
        err = reply.error()
        body = bytes(reply.readAll())
        reply.deleteLater()
        ok, detail = False, "The Medicare server did not respond."
        E = QNetworkReply.NetworkError
        if err == E.NoError and status == 200:
            try:
                ok = bool(json.loads(body).get("ok"))
            except (ValueError, AttributeError):
                ok = False
            detail = "Connected" if ok else "The Medicare server returned an unexpected response."
        elif err == E.HostNotFoundError:
            detail = "Cannot find the Medicare server. Check your internet connection."
        elif err in (E.ConnectionRefusedError, E.RemoteHostClosedError):
            detail = "The Medicare server is not accepting connections."
        elif err in (E.TimeoutError, E.OperationCanceledError):
            detail = "The Medicare server took too long to respond."
        elif err in (E.SslHandshakeFailedError,):
            detail = "A secure connection to the Medicare server could not be established."
        elif status and status >= 500:
            detail = "The Medicare server is temporarily unavailable (error %s)." % status
        if ok != self.online or detail != self.detail:
            self.online, self.detail = ok, detail
            self.statusChanged.emit(ok, detail)
