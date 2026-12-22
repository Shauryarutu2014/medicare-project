# Medicare Desktop (Windows)

A native Windows application (PySide6 + QtWebEngine) that opens your **existing Medicare Workspace** (`/workspace`) in its own
window. It uses the same Flask backend, accounts and Admin / Engineer desktops. It has no user database of its own.

**Status: source code, build scripts and installer script are complete; the `.exe` and installer have NOT been built or run yet.**
They must be built on Windows - see "Testing report" for exactly what has and has not been verified.

## How it works

1. Double-click the Medicare icon -> splash screen -> the app loads `https://<your server>/workspace/login` inside the window.
2. The user signs in on the real Medicare login page. The **server** checks the password, account status and role, and serves the
   Admin or Engineer desktop. The app never sees or stores the password and never decides the role.
3. Apps open inside the Medicare workspace (its own windows). Third-party sites (GitHub, Teams...) open, after a confirmation,
   in an isolated in-app browser window that has a separate cookie jar, is https-only and cannot read the Medicare session.
4. VS Code, PyCharm, Git and browsers: the launcher window gets an **Open installed <app>** button that starts the *real installed
   program* if found in its standard install folder. If it is not installed you get the official download page. Nothing is faked.

| Concern | Design |
|---|---|
| Origins | Main window may only show `<server>/workspace/*` (exact scheme+host+port). Everything else is blocked or routed to the isolated browser. |
| Sub-resources | Same origin plus `fonts.googleapis.com` / `fonts.gstatic.com` only; all else blocked by a request interceptor. |
| Session | Off-the-record profile: cookies, cache and storage are in memory only, never on disk. Cleared on sign-out and exit. |
| Logout / expiry | Sign out (File menu) ends the server session; closing the app also ends it. Server idle/absolute timeouts return the user to the login page. |
| JS bridge | One function, `launchLocalApp(slug)`, fixed allow-list of 6 programs, no arguments/paths, refused unless the page is a Medicare workspace page. |
| Downloads | Only from the Medicare origin, user chooses the location, executable/script types refused. Isolated browser: all downloads refused. |
| TLS | HTTPS required (plain http only for localhost development). Certificate errors are always rejected, never bypassed. |
| Permissions | Camera, microphone, location, notifications, screen capture, plugins, fullscreen-from-page: all denied. |
| Stored locally | Only `%APPDATA%\MedicareDesktop\config.json` containing the server address. |

## Server requirements

* Deploy the updated `workspace/` package (it adds `GET /workspace/health`, used for the connection indicator).
* Serve over **HTTPS** and set `SESSION_COOKIE_SECURE=1` and a strong `SESSION_SECRET`.
* Accounts are the Workspace staff accounts (admins create them in Employee Management). Patient/doctor/pharmacy site accounts
  are a different system and do not sign in here.
* If you host on Render with SQLite, attach a persistent disk and set `WORKSPACE_DATA_DIR` (see `README_WORKSPACE.md`).

## Build (on Windows 10/11, 64-bit)

1. Install **Python 3.10-3.13 (64-bit)** and **Inno Setup 6**.
2. Put your server address in `medicare_windows\default_config.json`, e.g. `{"server_url": "https://medicare.yourcompany.com"}`.
   (If left empty, users are asked for it on first launch.)
3. In PowerShell at the project root: `.\build_windows.ps1`
   * runs the unit tests, generates icon + version info, builds `dist\MedicareDesktop\MedicareDesktop.exe` with PyInstaller,
     and builds `dist\installer\MedicareDesktop-Setup-1.0.0.exe` with Inno Setup.
   * `-SkipInstaller` builds only the executable.
4. Optional: download Microsoft's `vc_redist.x64.exe` into `installer\redist\` before building; the installer then installs it
   only if the machine lacks the Visual C++ runtime.

## Install (end users)

Run `MedicareDesktop-Setup-<version>.exe` -> Next -> leave **Create a desktop shortcut** ticked -> Finish. A Medicare icon appears
on the Windows desktop and in the Start menu. Upgrade by running a newer installer (it closes the old copy and installs over it).
Uninstall from Windows Settings -> Apps (or Start menu -> Uninstall Medicare Desktop). User data is never deleted.

## Develop

```
python -m venv .venv-desktop && .venv-desktop\Scripts\activate
pip install -r medicare_windows\requirements-build.txt
set MEDICARE_SERVER_URL=http://127.0.0.1:5001        (run `python run_workspace.py` in another terminal)
python run_medicare_desktop.py
python -m pytest medicare_windows\tests workspace\tests
```
Version number: `medicare_windows/__init__.py` (single source for the exe properties and the installer).

## Testing report

### Executed (Linux sandbox, automated) - 116 tests passing
* Server-address validation (https enforced, no credentials/paths, localhost-only http) and config precedence; only the address is saved.
* Navigation policy: 20+ allow/external/block cases including look-alike hosts, `@` tricks, wrong port/scheme, `file:`, `javascript:`, `data:`.
* Sub-resource allow-list, external-link policy (https only, no private/loopback addresses), download name/extension blocking.
* Installed-program launcher: allow-list, no arguments, no shell, not-installed message, newest PyCharm chosen.
* Against the **real running workspace** (Flask test client): login redirect, desktop, logout and signed-out redirect all stay inside the allowed
  URLs; every script/style/image the pages load is permitted by the policy; `/workspace/health`; CSP.
* Workspace server: 42 tests - login success/failure, lockout, CSRF, admin-only API for engineers, forced password change, sessions revoked on deactivate/reset, idle timeout, uploads.
* Static analysis (ruff) of all desktop code: no undefined names; source scanned for unsafe Chromium flags and hard-coded secrets.
* PyInstaller spec, generated version file: syntax-checked. Icon generated with 7 sizes (16-256 px).

### NOT executed - needs a Windows PC (this sandbox has no PySide6, PyInstaller, Inno Setup, Windows or display)
| Area | Status |
|---|---|
| Application launch, splash screen, window, menus, F11 full screen | Not run |
| Login success / failure in the embedded window | Not run (server side is tested) |
| Admin / Engineer desktops inside the app | Not run (server side is tested) |
| Session expiry -> login page; sign-out; sign-out on exit | Not run |
| Server unavailable -> error page, Retry, automatic recovery; connection indicator | Not run |
| External site confirmation + isolated browser; downloads | Not run |
| "Open installed VS Code / PyCharm ..." bridge | Not run |
| PyInstaller build, installer build, desktop shortcut, Start menu entry | Not run |
| Upgrade over an older version, uninstall (user data preserved) | Not run |

### Manual checklist to complete on Windows
1. `.\build_windows.ps1` finishes without errors; `dist\MedicareDesktop\MedicareDesktop.exe` starts.
2. Start the server; app shows splash then the Medicare sign-in page; status bar says **Connected**.
3. Wrong password -> clear error. Admin account -> Admin Desktop (7 admin apps). Engineer -> Engineer Desktop, no admin apps.
4. As engineer try `https://<server>/workspace/api/admin/users` in the app: must not be reachable/permitted (403).
5. Set Inactivity timeout to 5 min in System Settings, wait -> next click returns to sign-in with a "session ended" message.
6. File -> Sign out returns to login; Back button does not restore the desktop. Close the app, reopen: must sign in again.
7. Stop the server / unplug network: status turns red, error page appears with **Try again**; restore -> recovers automatically.
8. Click GitHub: confirmation, then isolated window; confirm it is not signed in to Medicare. Try a downloaded `.exe`: refused.
9. VS Code launcher: **Open installed Visual Studio Code** starts it (if installed) or reports not installed.
10. Install via the installer: desktop icon + Start menu entry exist. Install a newer build over it (upgrade), then uninstall; confirm `%APPDATA%\MedicareDesktop` remains.

## Known limitations
* Some third-party sign-in pages (notably Google and Microsoft) refuse to run inside embedded browsers; if so, the isolated window cannot
  complete sign-in there. This is a restriction of those services, not something the app bypasses.
* VS Code, PyCharm, Git and browsers are launched as the real installed programs; they are not embedded in the window.
* Windows SmartScreen will warn about an unsigned installer until it is code-signed with your own certificate.
* Medicare Desktop shows the Workspace. The public Medicare website is deliberately not reachable from this app.
