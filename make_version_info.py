"""Write medicare_windows/version_info.txt (Windows file properties) from medicare_windows.__version__."""
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from medicare_windows import APP_NAME, __version__  # noqa: E402


def render(version=__version__):
    if not re.fullmatch(r"\d+\.\d+\.\d+", version):
        raise SystemExit(f"Version must look like 1.2.3, got {version!r}")
    major, minor, patch = (int(x) for x in version.split("."))
    tup, dotted = f"({major}, {minor}, {patch}, 0)", f"{major}.{minor}.{patch}.0"
    return f"""# UTF-8
VSVersionInfo(
  ffi=FixedFileInfo(filevers={tup}, prodvers={tup}, mask=0x3f, flags=0x0, OS=0x40004, fileType=0x1, subtype=0x0, date=(0, 0)),
  kids=[
    StringFileInfo([StringTable('040904B0', [
      StringStruct('CompanyName', 'Medicare'),
      StringStruct('FileDescription', '{APP_NAME}'),
      StringStruct('FileVersion', '{dotted}'),
      StringStruct('InternalName', 'MedicareDesktop'),
      StringStruct('LegalCopyright', 'Copyright (c) Medicare'),
      StringStruct('OriginalFilename', 'MedicareDesktop.exe'),
      StringStruct('ProductName', '{APP_NAME}'),
      StringStruct('ProductVersion', '{dotted}')])]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])
  ]
)
"""


if __name__ == "__main__":
    out = os.path.join(ROOT, "medicare_windows", "version_info.txt")
    with open(out, "w", encoding="utf-8") as fh:
        fh.write(render())
    print("wrote", out)
