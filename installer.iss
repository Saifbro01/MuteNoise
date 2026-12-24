; MuteNoise installer (Inno Setup 6.3+)
; Builds MuteNoise-Setup.exe from the PyInstaller ONEDIR build
; (dist\MuteNoise\*). Onedir inside an installer is flagged by
; SmartScreen/AV far less than a packed onefile exe. No UPX anywhere.
; NOTE: unsigned installer -> Windows SmartScreen may show
; "Windows protected your PC". That only goes away with a paid
; code-signing certificate (future step). Users: More info > Run anyway.
;
; Custom command-line parameters (in-app updater, updater.py):
;   /MUTENOISEBACKGROUND=1  relaunch hidden in the tray after a
;                           silent update instead of showing window
;   /ALLOWDOWNGRADE=1       permit installing over a newer version
;   /LOG="C:\path\setup.log"  Inno Setup's native install log
; Uninstall keeps user settings in %APPDATA%\MuteNoise on purpose
; (reinstall/update keeps mic choice etc.); delete that folder by
; hand for a completely clean removal. See README.

#define MyAppName "MuteNoise"
#define MyAppVersion "1.9.0"
#define MyAppPublisher "Saifullah Al Saif"
#define MyAppURL "https://github.com/Saifbro01/MuteNoise"
#define MyAppExeName "MuteNoise.exe"
; Keep in sync with AppId below (without the escaped leading brace).
#define MyAppId "{8F3A2C41-6B7D-4E9A-A1C2-5D4E6F708192}"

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
; 64-bit Windows 10/11 only (rnnoise.dll + PyInstaller build are x64).
; x64compatible also allows ARM64 Windows running the x64 build.
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.10240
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
; Unchecked by default: nothing is added unless the user ticks it.
; On update these entries are skipped entirely (Check: not IsUpdate
; below), so an icon/autostart the user removed is never resurrected
; by an in-app update; existing ones are left as they are.
Name: "desktopicon"; Description: "Create a &Desktop icon"; GroupDescription: "Shortcuts:"; Flags: unchecked
Name: "autostart"; Description: "Start MuteNoise automatically with Windows (hidden in the system tray)"; GroupDescription: "Startup:"; Flags: unchecked

[InstallDelete]
; PyInstaller onedir payload lives in _internal; delete the old one
; wholesale so stale DLLs from a previous version cannot linger and
; get loaded by the new exe. Runs after PrepareToInstall stopped
; the running app, before the new files are copied.
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "dist\MuteNoise\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "mutenoise.ico"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; IconFilename: "{app}\mutenoise.ico"; Comment: "Remove mic noise, send clean voice"
Name: "{group}\Uninstall {#MyAppName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; IconFilename: "{app}\mutenoise.ico"; Comment: "Remove mic noise, send clean voice"; Tasks: desktopicon; Check: not IsUpdate

[Registry]
; Autostart hidden in tray at Windows login (app also has this toggle).
; Fresh installs only - updates must not resurrect a removed entry.
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "MuteNoise"; ValueData: """{app}\{#MyAppExeName}"" --background"; Flags: uninsdeletevalue; Tasks: autostart; Check: not IsUpdate

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "Launch MuteNoise now"; Flags: nowait postinstall skipifsilent
; In-app update installs silently (/VERYSILENT): relaunch the new
; version automatically so the user lands back in MuteNoise - in
; the tray if the updater passed /MUTENOISEBACKGROUND=1, else with
; its window showing.
Filename: "{app}\{#MyAppExeName}"; Flags: nowait; Check: WizardSilent and (not RelaunchBackground)
Filename: "{app}\{#MyAppExeName}"; Parameters: "--background"; Flags: nowait; Check: WizardSilent and RelaunchBackground

[UninstallDelete]
; Leftovers the file list does not track. Settings in
; %APPDATA%\MuteNoise are deliberately NOT deleted (see header).
Type: filesandordirs; Name: "{app}\_internal"
Type: filesandordirs; Name: "{localappdata}\Temp\MuteNoise-update"
Type: dirifempty; Name: "{app}"

[Code]
const
  UninstallKey =
    'Software\Microsoft\Windows\CurrentVersion\Uninstall\{#MyAppId}_is1';

function ParamFlag(Value: String): Boolean;
begin
  Value := Lowercase(Value);
  Result := (Value = '1') or (Value = 'true') or (Value = 'yes');
end;

function RelaunchBackground(): Boolean;
begin
  Result := ParamFlag(ExpandConstant('{param:MUTENOISEBACKGROUND|0}'));
end;

function AllowDowngrade(): Boolean;
begin
  Result := ParamFlag(ExpandConstant('{param:ALLOWDOWNGRADE|0}'));
end;

function InstalledVersion(): String;
begin
  Result := '';
  if not RegQueryStringValue(HKEY_CURRENT_USER, UninstallKey,
       'DisplayVersion', Result) then
    RegQueryStringValue(HKEY_LOCAL_MACHINE, UninstallKey,
      'DisplayVersion', Result);
end;

function IsUpdate(): Boolean;
begin
  Result := InstalledVersion() <> '';
end;

{ Compare dotted versions numerically: -1, 0 or 1. Non-numeric
  parts count as 0, so a malformed DisplayVersion never blocks. }
function CompareVersions(A, B: String): Integer;
var
  PartA, PartB, P: Integer;
begin
  Result := 0;
  while (A <> '') or (B <> '') do
  begin
    P := Pos('.', A);
    if P > 0 then begin PartA := StrToIntDef(Copy(A, 1, P - 1), 0); Delete(A, 1, P); end
    else begin PartA := StrToIntDef(A, 0); A := ''; end;
    P := Pos('.', B);
    if P > 0 then begin PartB := StrToIntDef(Copy(B, 1, P - 1), 0); Delete(B, 1, P); end
    else begin PartB := StrToIntDef(B, 0); B := ''; end;
    if PartA <> PartB then
    begin
      if PartA < PartB then Result := -1 else Result := 1;
      Exit;
    end;
  end;
end;

function InitializeSetup(): Boolean;
var
  Installed: String;
begin
  Result := True;
  Installed := InstalledVersion();
  if (Installed <> '') and
     (CompareVersions(Installed, '{#MyAppVersion}') > 0) and
     (not AllowDowngrade()) then
  begin
    { Downgrading over a newer install can strand settings/files
      the old build does not understand. Refuse unless explicitly
      forced with /ALLOWDOWNGRADE=1. }
    Log('Refusing downgrade: installed ' + Installed +
        ' > setup {#MyAppVersion}');
    if not WizardSilent() then
      MsgBox('MuteNoise ' + Installed + ' is already installed, ' +
        'which is newer than this Setup ({#MyAppVersion}).' + #13#10 +
        #13#10 + 'Setup will now exit. Uninstall MuteNoise first ' +
        'if you really want the older version.',
        mbError, MB_OK);
    Result := False;
  end;
end;

function MuteNoiseRunning(): Boolean;
var
  ResultCode: Integer;
begin
  { Full {sys} paths: never resolve tasklist/find via PATH, which a
    writable folder earlier in PATH could hijack. }
  Result := Exec(ExpandConstant('{sys}\cmd.exe'),
    '/C ""' + ExpandConstant('{sys}\tasklist.exe') +
    '" /FI "IMAGENAME eq MuteNoise.exe" /NH | "' +
    ExpandConstant('{sys}\find.exe') + '" /I "MuteNoise.exe" >nul"',
    '', SW_HIDE, ewWaitUntilTerminated, ResultCode) and
    (ResultCode = 0);
end;

function WaitForMuteNoiseExit(MaxWaitMs: Integer): Boolean;
var
  Waited: Integer;
begin
  Waited := 0;
  while MuteNoiseRunning() and (Waited < MaxWaitMs) do
  begin
    Sleep(250);
    Waited := Waited + 250;
  end;
  Result := not MuteNoiseRunning();
end;

procedure StopMuteNoise();
var
  ResultCode: Integer;
  TaskKill: String;
begin
  { Old app running in tray locks MuteNoise.exe -> cannot delete/
    overwrite. Give it every chance to exit cleanly first (during
    an in-app update the app exits itself moments after launching
    Setup, restoring the default mic and saving settings); force
    kill is the last resort only. Note: /IM matches any
    MuteNoise.exe, including a portable copy - it would hold the
    single-instance mutex and block the relaunched app anyway. }
  if not MuteNoiseRunning() then
    Exit;
  Log('MuteNoise is running; waiting for it to exit gracefully');
  if WaitForMuteNoiseExit(8000) then
    Exit;
  TaskKill := ExpandConstant('{sys}\taskkill.exe');
  Log('Asking MuteNoise to close (taskkill without /F)');
  Exec(TaskKill, '/IM MuteNoise.exe', '', SW_HIDE,
    ewWaitUntilTerminated, ResultCode);
  if WaitForMuteNoiseExit(3000) then
    Exit;
  Log('MuteNoise still running; force-killing as last resort');
  Exec(TaskKill, '/IM MuteNoise.exe /F', '', SW_HIDE,
    ewWaitUntilTerminated, ResultCode);
  WaitForMuteNoiseExit(3000);
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  StopMuteNoise();
  Result := '';
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if CurUninstallStep = usUninstall then
  begin
    StopMuteNoise();
    RegDeleteValue(HKEY_CURRENT_USER,
      'Software\Microsoft\Windows\CurrentVersion\Run', 'MuteNoise');
  end;
end;

function VBCableInUninstall(RootKey: Integer): Boolean;
var
  Names: TArrayOfString;
  I: Integer;
  DisplayName: String;
begin
  Result := False;
  if RegGetSubkeyNames(RootKey,
       'Software\Microsoft\Windows\CurrentVersion\Uninstall',
       Names) then
    for I := 0 to GetArrayLength(Names) - 1 do
      if RegQueryStringValue(RootKey,
           'Software\Microsoft\Windows\CurrentVersion\Uninstall\' +
           Names[I], 'DisplayName', DisplayName) then
        { e.g. "VB-CABLE Driver Pack43"; require both words so
          other VB-Audio products (Voicemeeter) do not count. }
        if (Pos('VB-CABLE', Uppercase(DisplayName)) > 0) or
           ((Pos('VB-AUDIO', Uppercase(DisplayName)) > 0) and
            (Pos('CABLE', Uppercase(DisplayName)) > 0)) then
        begin
          Result := True;
          Exit;
        end;
end;

function VBCableInstalled(): Boolean;
begin
  Result :=
    FileExists(ExpandConstant('{sys}\drivers\vbaudio_cable64_win10.sys')) or
    FileExists(ExpandConstant('{sys}\drivers\vbaudio_cable64_win11.sys')) or
    FileExists(ExpandConstant('{sys}\drivers\vbaudio_cable64_win7.sys')) or
    FileExists(ExpandConstant('{sys}\drivers\vbaudio_cable_win10.sys')) or
    FileExists(ExpandConstant('{sys}\drivers\vbaudio_cable_win7.sys')) or
    DirExists(ExpandConstant('{pf}\VB\CABLE')) or
    DirExists(ExpandConstant('{pf32}\VB\CABLE')) or
    RegKeyExists(HKEY_LOCAL_MACHINE, 'SOFTWARE\VB-Audio\CABLE') or
    RegKeyExists(HKEY_LOCAL_MACHINE,
      'SOFTWARE\WOW6432Node\VB-Audio\CABLE') or
    VBCableInUninstall(HKEY_LOCAL_MACHINE) or
    VBCableInUninstall(HKEY_CURRENT_USER);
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
