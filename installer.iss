; MuteNoise installer (Inno Setup 6)
; Builds MuteNoise-Setup.exe from the PyInstaller ONEDIR build
; (dist\MuteNoise\*). Onedir inside an installer is flagged by
; SmartScreen/AV far less than a packed onefile exe. No UPX anywhere.
; NOTE: unsigned installer -> Windows SmartScreen may show
; "Windows protected your PC". That only goes away with a paid
; code-signing certificate (future step). Users: More info > Run anyway.

#define MyAppName "MuteNoise"
#define MyAppVersion "1.5.0"
#define MyAppPublisher "Saifullah Al Saif"
#define MyAppURL "https://github.com/Saifbro01/MuteNoise"
#define MyAppExeName "MuteNoise.exe"

[Setup]
AppId={{8F3A2C41-6B7D-4E9A-A1C2-5D4E6F708192}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} {#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppPublisherURL={#MyAppURL}
AppSupportURL={#MyAppURL}
AppUpdatesURL={#MyAppURL}
DefaultDirName={localappdata}\Programs\{#MyAppName}
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=dist-installer
OutputBaseFilename=MuteNoise-Setup
SetupIconFile=mutenoise.ico
UninstallDisplayIcon={app}\{#MyAppExeName}
UninstallDisplayName={#MyAppName}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes
RestartApplications=no
VersionInfoVersion={#MyAppVersion}.0
VersionInfoCompany={#MyAppPublisher}
VersionInfoDescription=MuteNoise Setup - live mic noise suppression for any Windows PC
VersionInfoProductName={#MyAppName}
VersionInfoProductVersion={#MyAppVersion}.0
VersionInfoCopyright=Copyright (c) 2026 Saifullah Al Saif. MIT License.

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Create a &Desktop icon (Home screen-e icon add koro)"; GroupDescription: "Shortcuts:"
Name: "autostart"; Description: "Start MuteNoise automatically with Windows (background-e, tray-te, window dekhabe na)"; GroupDescription: "Startup:"

[Files]
Source: "dist\MuteNoise\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "mutenoise.ico"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; IconFilename: "{app}\mutenoise.ico"; Comment: "Remove mic noise, send clean voice"
Name: "{group}\Uninstall {#MyAppName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; IconFilename: "{app}\mutenoise.ico"; Comment: "Remove mic noise, send clean voice"; Tasks: desktopicon

[Registry]
; Autostart hidden in tray at Windows login (app also has this toggle)
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "MuteNoise"; ValueData: """{app}\{#MyAppExeName}"" --background"; Flags: uninsdeletevalue; Tasks: autostart

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "Launch MuteNoise now"; Flags: nowait postinstall skipifsilent
; In-app update installs silently (/VERYSILENT): relaunch the new
; version automatically so the user lands back in MuteNoise.
Filename: "{app}\{#MyAppExeName}"; Flags: nowait; Check: WizardSilent

[Code]
procedure KillMuteNoise();
var
  ResultCode: Integer;
begin
  { Old app running in tray locks MuteNoise.exe -> cannot delete/
    overwrite. Kill it before install and before uninstall. }
  Exec('taskkill.exe', '/IM MuteNoise.exe /F', '', SW_HIDE,
    ewWaitUntilTerminated, ResultCode);
  Sleep(500);
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  KillMuteNoise();
  Result := '';
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if CurUninstallStep = usUninstall then
  begin
    KillMuteNoise();
    RegDeleteValue(HKEY_CURRENT_USER,
      'Software\Microsoft\Windows\CurrentVersion\Run', 'MuteNoise');
  end;
end;

function VBCableInstalled(): Boolean;
begin
  Result :=
    FileExists(ExpandConstant('{sys}\drivers\vbaudio_cable64_win10.sys')) or
    FileExists(ExpandConstant('{sys}\drivers\vbaudio_cable64_win7.sys')) or
    FileExists(ExpandConstant('{sys}\drivers\vbaudio_cable_win10.sys')) or
    DirExists(ExpandConstant('{pf}\VB\CABLE')) or
    DirExists(ExpandConstant('{pf32}\VB\CABLE'));
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  ErrorCode: Integer;
begin
  if (CurStep = ssPostInstall) and (not WizardSilent()) and (not VBCableInstalled()) then
  begin
    if MsgBox('VB-CABLE is not installed yet.' + #13#10 + #13#10 +
      'MuteNoise needs the free VB-CABLE virtual microphone driver ' +
      '(we cannot bundle it - VB-Audio licensing).' + #13#10 + #13#10 +
      'Open the official VB-CABLE download page now?' + #13#10 +
      'Install it, restart your PC, then open MuteNoise and press Start.' + #13#10 + #13#10 +
      'Bangla: VB-CABLE ekhono install hoy nai. Free driver ta official ' +
      'site theke install kore PC restart dao, tarpor MuteNoise khule Start dao.',
      mbConfirmation, MB_YESNO) = IDYES then
      ShellExec('open', 'https://vb-audio.com/Cable/', '', '',
        SW_SHOWNORMAL, ewNoWait, ErrorCode);
  end;
end;
