; Daemon installer (Inno Setup 6). Build with: powershell -File installer\build-installer.ps1
; Keep AppVersion in sync with APP_VERSION in src/system/auto_updater.py.
#define AppVersion "0.1.0"

[Setup]
AppId={{8E3D5B2A-4F71-4C9E-9A2D-5B6C7D8E9F01}
AppName=Daemon
AppVersion={#AppVersion}
AppPublisher=Daemon
DefaultDirName={localappdata}\Daemon
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=..\dist-installer
OutputBaseFilename=DaemonSetup-v{#AppVersion}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
UninstallDisplayIcon={app}\Daemon.exe

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Shortcuts:"
Name: "startup"; Description: "Start Daemon with Windows"; GroupDescription: "Startup:"

[Files]
Source: "..\dist\Daemon\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autodesktop}\Daemon"; Filename: "{app}\Daemon.exe"; Tasks: desktopicon
Name: "{autoprograms}\Daemon"; Filename: "{app}\Daemon.exe"

[Registry]
; Optional logon startup (per-user HKCU; removed cleanly on uninstall).
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "Daemon"; ValueData: """{app}\Daemon.exe"""; Flags: uninsdeletevalue; Tasks: startup

[Run]
Filename: "{app}\Daemon.exe"; Description: "Launch Daemon"; Flags: nowait postinstall skipifsilent

; NOTE: Daemon's writable data (config/memory) lives under %LOCALAPPDATA%\Daemon
; in packaged mode, outside {app} when a custom dir is chosen and untouched by
; the uninstaller either way -- uninstalling retains user data by design.

[Code]
function OpencodeOnPath: Boolean;
var
  ResultCode: Integer;
begin
  Result := Exec(ExpandConstant('{sys}\where.exe'), 'opencode.exe', '', SW_HIDE, ewWaitUntilTerminated, ResultCode) and (ResultCode = 0);
end;

procedure InitializeWizard;
begin
  if not OpencodeOnPath then
    MsgBox('opencode.exe was not found on PATH. Daemon chat features need the opencode CLI (https://opencode.ai); the pet UI and TTS still work without it. You can install opencode later.', mbInformation, MB_OK);
end;
