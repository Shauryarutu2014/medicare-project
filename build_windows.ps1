<#
 Builds Medicare Desktop on Windows 10/11:  tests -> icon/version -> PyInstaller -> Inno Setup installer.
 Usage (PowerShell, from the project root):   .\build_windows.ps1            full build
                                              .\build_windows.ps1 -SkipInstaller
 Prerequisites: Python 3.10-3.13 (64-bit) on PATH, and Inno Setup 6 (https://jrsoftware.org/isinfo.php) for the installer.
 Before building, put your server address in medicare_windows\default_config.json (or users will be asked on first launch).
#>
param([switch]$SkipInstaller, [switch]$SkipTests)
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

if (-not (Test-Path .venv-desktop)) { python -m venv .venv-desktop }
$py = Join-Path $PSScriptRoot ".venv-desktop\Scripts\python.exe"
& $py -m pip install --upgrade pip
& $py -m pip install -r medicare_windows\requirements-build.txt

if (-not $SkipTests) { & $py -m pytest medicare_windows\tests -q; if ($LASTEXITCODE -ne 0) { throw "Tests failed" } }

& $py tools\make_assets.py
& $py tools\make_version_info.py
& $py -m PyInstaller medicare_windows\medicare_desktop.spec --noconfirm --clean --distpath dist --workpath build
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed" }
Write-Host "Executable: dist\MedicareDesktop\MedicareDesktop.exe"

if (-not $SkipInstaller) {
  $version = (& $py -c "from medicare_windows import __version__; print(__version__)").Trim()
  $iscc = @("$env:ProgramFiles(x86)\Inno Setup 6\ISCC.exe", "$env:ProgramFiles\Inno Setup 6\ISCC.exe", "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe") | Where-Object { Test-Path $_ } | Select-Object -First 1
  if (-not $iscc) { throw "Inno Setup 6 not found. Install it, or run with -SkipInstaller." }
  & $iscc "/DMyAppVersion=$version" installer\medicare_installer.iss
  if ($LASTEXITCODE -ne 0) { throw "Inno Setup failed" }
  Write-Host "Installer: dist\installer\MedicareDesktop-Setup-$version.exe"
}
