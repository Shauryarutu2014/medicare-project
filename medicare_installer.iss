; Inno Setup 6 script for Medicare Desktop.
; Build:  ISCC.exe /DMyAppVersion=1.0.0 installer\medicare_installer.iss   (build_windows.ps1 does this for you)
; Input:  dist\MedicareDesktop\   (output of PyInstaller)      Output: dist\installer\MedicareDesktop-Setup-<version>.exe

#ifndef MyAppVersion
  #define MyAppVersion "1.0.0"
#endif
#define MyAppName "Medicare Desktop"
#define MyAppExe  "MedicareDesktop.exe"

[Setup]
; Never change AppId: it is how Windows recognises an upgrade of the same product.
AppId={{B7A1C2E4-5D3F-4A89-9C61-2F0E7D4B8A15}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} {#MyAppVersion}
AppPublisher=Medicare
DefaultDirName={autopf}\Medicare Desktop
DisableProgramGroupPage=yes
UninstallDisplayName={#MyAppName}
UninstallDisplayIcon={app}\{#MyAppExe}
SetupIconFile=..\medicare_windows\assets\medicare.ico
OutputDir=..\dist\installer
OutputBaseFilename=MedicareDesktop-Setup-{#MyAppVersion}
VersionInfoVersion={#MyAppVersion}
VersionInfoProductName={#MyAppName}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
MinVersion=10.0
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
PrivilegesRequired=admin
PrivilegesRequiredOverridesAllowed=dialog
; Upgrades: close a running copy first, install over the top.
CloseApplications=yes
RestartApplications=no

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
; Ticked by default so the Medicare icon appears on the Windows desktop.
Name: "desktopicon"; Description: "Create a &desktop shortcut"; GroupDescription: "Shortcuts:"

[InstallDelete]
; Remove the previous version's runtime folder so no stale files survive an upgrade. User data lives in %APPDATA% and is untouched.
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "..\dist\MedicareDesktop\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion
; Optional: place Microsoft's vc_redist.x64.exe in installer\redist\ before building to have it installed when missing.
Source: "redist\vc_redist.x64.exe"; DestDir: "{tmp}"; Flags: deleteafterinstall skipifsourcedoesntexist; Check: NeedsVCRedist

[Icons]
Name: "{autoprograms}\{#MyAppName}"; Filename: "{app}\{#MyAppExe}"
Name: "{autoprograms}\Uninstall {#MyAppName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExe}"; Tasks: desktopicon

[Run]
Filename: "{tmp}\vc_redist.x64.exe"; Parameters: "/install /quiet /norestart"; StatusMsg: "Installing Microsoft Visual C++ runtime..."; Check: NeedsVCRedist; Flags: skipifdoesntexist
Filename: "{app}\{#MyAppExe}"; Description: "Launch {#MyAppName}"; Flags: nowait postinstall skipifsilent

; No [UninstallDelete] section on purpose: the uninstaller removes only what it installed and never touches
; %APPDATA%\MedicareDesktop (the saved server address).

[Code]
function NeedsVCRedist(): Boolean;
var
  Installed: Cardinal;
begin
  Result := True;
  if RegQueryDWordValue(HKLM64, 'SOFTWARE\Microsoft\VisualStudio\14.0\VC\Runtimes\x64', 'Installed', Installed) then
    Result := (Installed <> 1);
end;
