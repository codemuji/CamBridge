; CamBridge installer — Inno Setup 6.
; Builds an installer that drops CamBridge.exe + cambridge.exe into
; %LOCALAPPDATA%\Programs\CamBridge (no admin needed) and runs setup.ps1
; afterwards to bootstrap mkcert, trust the CA and issue the LAN cert.
;
; Build (after `pyinstaller` produces dist\*.exe):
;   ISCC.exe packaging\installer.iss
; Output: installer\Output\CamBridgeSetup.exe

#define MyAppName "CamBridge"
#define MyAppVersion "0.1.0"
#define MyAppExe "CamBridge.exe"
#define SrcDir "..\dist"
#define SetupScript "setup.ps1"

[Setup]
AppId={{7B3E9C42-2F1A-4E8D-9C5B-0A1D2E3F4A5B}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
DefaultDirName={localappdata}\Programs\{#MyAppName}
DefaultGroupName={#MyAppName}
OutputDir=Output
OutputBaseFilename=CamBridgeSetup
Compression=lzma2/ultra64
SolidCompression=yes
WizardStyle=modern
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
UninstallDisplayIcon={app}\{#MyAppExe}

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Create a &desktop shortcut"; GroupDescription: "Additional icons:"

[Files]
Source: "{#SrcDir}\CamBridge.exe";  DestDir: "{app}"; Flags: ignoreversion
Source: "{#SrcDir}\cambridge.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#SetupScript}";          DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{group}\{#MyAppName}";        Filename: "{app}\{#MyAppExe}"
Name: "{group}\Uninstall {#MyAppName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExe}"; Tasks: desktopicon

[Run]
; Post-install: mkcert bootstrap + cert generation + iPhone instructions.
; Runs hidden-ish in a visible console so the user sees progress and the
; fingerprint; window stays open on failure via setup.ps1's exit codes.
Filename: "powershell.exe"; \
  Parameters: "-NoProfile -ExecutionPolicy Bypass -File ""{app}\{#SetupScript}"""; \
  Description: "Run first-time setup (mkcert + certificates)"; \
  Flags: postinstall nowait skipifsilent runascurrentuser
