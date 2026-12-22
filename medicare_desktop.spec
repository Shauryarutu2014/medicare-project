# -*- mode: python ; coding: utf-8 -*-
# Build with:  pyinstaller medicare_windows/medicare_desktop.spec --noconfirm --clean
# One-folder build (not one-file): starts faster, is far less likely to be flagged by antivirus, and QtWebEngine
# needs its helper process and resource files next to the executable.
import os

SPEC_DIR = os.path.abspath(SPECPATH)            # .../medicare_windows
ROOT = os.path.dirname(SPEC_DIR)                # project root

a = Analysis(
    [os.path.join(ROOT, 'run_medicare_desktop.py')],
    pathex=[ROOT],
    datas=[
        (os.path.join(SPEC_DIR, 'assets'), 'assets'),
        (os.path.join(SPEC_DIR, 'default_config.json'), '.'),
    ],
    hiddenimports=[],
    excludes=['tkinter', 'flask', 'workspace', 'pytest'],   # the server code is never shipped inside the desktop app
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, [],
    exclude_binaries=True,
    name='MedicareDesktop',
    console=False,                                          # windowed application: no console window
    icon=os.path.join(SPEC_DIR, 'assets', 'medicare.ico'),
    version=os.path.join(SPEC_DIR, 'version_info.txt'),
    upx=False,
)
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name='MedicareDesktop')
