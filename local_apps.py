"""Launch software that is genuinely installed on this PC (VS Code, PyCharm, Git, browsers).

The web page can only ask for one of the slugs below; it can never supply a path, arguments or a command.
If the program is not installed we say so and point to the official download page - nothing is faked.
"""
import glob
import os
import re
import subprocess
import sys
from dataclasses import dataclass

CANDIDATES = {
    "vscode": [r"%LOCALAPPDATA%\Programs\Microsoft VS Code\Code.exe", r"%ProgramFiles%\Microsoft VS Code\Code.exe",
               r"%ProgramFiles(x86)%\Microsoft VS Code\Code.exe"],
    "pycharm": [r"%ProgramFiles%\JetBrains\PyCharm*\bin\pycharm64.exe", r"%LOCALAPPDATA%\Programs\PyCharm*\bin\pycharm64.exe",
                r"%LOCALAPPDATA%\JetBrains\Toolbox\apps\PyCharm*\ch-*\*\bin\pycharm64.exe"],
    "git": [r"%ProgramFiles%\Git\git-bash.exe", r"%ProgramFiles(x86)%\Git\git-bash.exe", r"%LOCALAPPDATA%\Programs\Git\git-bash.exe"],
    "chrome": [r"%ProgramFiles%\Google\Chrome\Application\chrome.exe", r"%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe",
               r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"],
    "edge": [r"%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe", r"%ProgramFiles%\Microsoft\Edge\Application\msedge.exe"],
    "firefox": [r"%ProgramFiles%\Mozilla Firefox\firefox.exe", r"%ProgramFiles(x86)%\Mozilla Firefox\firefox.exe"],
}
_VAR = re.compile(r"%([^%]+)%")


@dataclass
class LaunchResult:
    ok: bool
    message: str


def _expand(path, env):
    missing = []
    def sub(m):
        val = env.get(m.group(1)) or env.get(m.group(1).upper())
        if not val:
            missing.append(m.group(1))
            return m.group(0)
        return val
    out = _VAR.sub(sub, path)
    return None if missing else out.replace("\\", os.sep)


def resolve(slug, env=None):
    """Absolute path of the installed program, or None."""
    env = dict(os.environ if env is None else env)
    for pattern in CANDIDATES.get(slug, []):
        expanded = _expand(pattern, env)
        if not expanded:
            continue
        for hit in sorted(glob.glob(expanded), reverse=True):
            if os.path.isfile(hit) and hit.lower().endswith(".exe") and os.path.isabs(hit):
                return hit
    return None


def is_supported(slug):
    return slug in CANDIDATES


def launch(slug, env=None, popen=subprocess.Popen, platform=None):
    platform = platform or sys.platform
    if not isinstance(slug, str) or slug not in CANDIDATES:
        return LaunchResult(False, "This application cannot be started from Medicare Desktop.")
    if platform != "win32":
        return LaunchResult(False, "Starting installed programs is only supported on Windows.")
    exe = resolve(slug, env)
    if not exe:
        return LaunchResult(False, "It does not look like this program is installed. Use the official download page to install it.")
    try:
        flags = 0x00000008 | 0x00000200  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
        popen([exe], close_fds=True, creationflags=flags, shell=False)
    except OSError as exc:
        return LaunchResult(False, f"Windows could not start the program: {exc.strerror or exc}")
    return LaunchResult(True, "Started.")
