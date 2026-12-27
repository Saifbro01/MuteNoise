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
; VB-CABLE bundling: VB-Audio (Vincent Burel, 2026-12-27) permits
; distributing VB-CABLE embedded in this installer, including
; silent installation, under its donationware model. Conditions
; honoured here: VB-CABLE credited as a VB-Audio product with
; www.vb-cable.com and the donationware/support note, clearly
; shown on the info page (VB-CABLE-CREDIT.txt), in the app Donate
; dialog and in README. Driver pack is fetched at build time by
; fetch_vbcable.py (official URL, SHA-256 pinned) into vbcable/.
; Uninstall keeps user settings in %APPDATA%\MuteNoise on purpose
; (reinstall/update keeps mic choice etc.); delete that folder by
; hand for a completely clean removal. See README.

#define MyAppName "MuteNoise"
#define MyAppVersion "2.1.0"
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
ArchitecturesAllowed=x64
ArchitecturesInstallIn64BitMode=x64
MinVersion=10.0.10240
OutputDir=dist-installer
OutputBaseFilename=MuteNoise-Setup
SetupIconFile=mutenoise.ico
UninstallDisplayIcon={app}\{#MyAppExeName}
UninstallDisplayName={#MyAppName}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
InfoBeforeFile=VB-CABLE-CREDIT.txt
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
Source: "VB-CABLE-CREDIT.txt"; DestDir: "{app}"; Flags: ignoreversion
; VB-CABLE driver package (VB-Audio donationware, see credit page).
; Kept in the app folder so it can be reinstalled by hand if ever
; needed; uninstalling MuteNoise does not remove the driver.
Source: "vbcable\*"; DestDir: "{app}\vbcable"; Flags: ignoreversion recursesubdirs createallsubdirs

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
// NOTE: keep this section plain and conservative for Inno Setup
// compatibility. Use only // comments here. Never put brace
// constants inside a brace comment: the first closing brace ends
// the comment and the rest is parsed as code (that caused the
// "Unknown identifier paths" CI failure). Also never start a
// line with a hash character literal: the preprocessor claims it.

function NewLine(): String;
begin
  Result := Chr(13) + Chr(10);
end;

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
  if not RegQueryStringValue(HKEY_CURRENT_USER,
       'Software\Microsoft\Windows\CurrentVersion\Uninstall\{#MyAppId}_is1',
       'DisplayVersion', Result) then
    RegQueryStringValue(HKEY_LOCAL_MACHINE,
      'Software\Microsoft\Windows\CurrentVersion\Uninstall\{#MyAppId}_is1',
      'DisplayVersion', Result);
end;

function IsUpdate(): Boolean;
begin
  Result := InstalledVersion() <> '';
end;

// Compare dotted versions numerically: -1, 0 or 1.
// Non-numeric parts count as 0.
function CompareVersions(A, B: String): Integer;
var
  PartA, PartB, P: Integer;
begin
  Result := 0;
  while (A <> '') or (B <> '') do
  begin
    P := Pos('.', A);
    if P > 0 then
    begin
      PartA := StrToIntDef(Copy(A, 1, P - 1), 0);
      Delete(A, 1, P);
    end
    else
    begin
      PartA := StrToIntDef(A, 0);
      A := '';
    end;
    P := Pos('.', B);
    if P > 0 then
    begin
      PartB := StrToIntDef(Copy(B, 1, P - 1), 0);
      Delete(B, 1, P);
    end
    else
    begin
      PartB := StrToIntDef(B, 0);
      B := '';
    end;
    if PartA <> PartB then
    begin
      if PartA < PartB then
        Result := -1
      else
        Result := 1;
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
    Log('Refusing downgrade: installed ' + Installed);
    if not WizardSilent() then
      MsgBox('MuteNoise ' + Installed + ' is already installed, ' +
        'which is newer than this Setup ({#MyAppVersion}).' +
        NewLine() + NewLine() +
        'Setup will now exit. Uninstall MuteNoise first ' +
        'if you really want the older version.',
        mbError, MB_OK);
    Result := False;
  end;
end;

function MuteNoiseRunning(): Boolean;
var
  ResultCode: Integer;
  CmdExe, TasklistExe, FindExe, CmdLine: String;
begin
  // Full system paths only, never PATH lookup.
  CmdExe := ExpandConstant('{sys}\cmd.exe');
  TasklistExe := ExpandConstant('{sys}\tasklist.exe');
  FindExe := ExpandConstant('{sys}\find.exe');
  CmdLine := '/C ""' + TasklistExe +
    '" /FI "IMAGENAME eq MuteNoise.exe" /NH | "' +
    FindExe + '" /I "MuteNoise.exe" >nul"';
  Result := Exec(CmdExe, CmdLine, '', SW_HIDE,
    ewWaitUntilTerminated, ResultCode) and (ResultCode = 0);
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
  TaskKillExe: String;
begin
  // The running app locks its exe. During an in-app update it
  // exits by itself, so wait first; force kill is last resort.
  if not MuteNoiseRunning() then
    Exit;
  Log('MuteNoise is running; waiting for it to exit');
  if WaitForMuteNoiseExit(8000) then
    Exit;
  TaskKillExe := ExpandConstant('{sys}\taskkill.exe');
  Exec(TaskKillExe, '/IM MuteNoise.exe', '', SW_HIDE,
    ewWaitUntilTerminated, ResultCode);
  if WaitForMuteNoiseExit(3000) then
    Exit;
  Log('MuteNoise still running; force-killing');
  Exec(TaskKillExe, '/IM MuteNoise.exe /F', '', SW_HIDE,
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
  DisplayName, UpperName: String;
begin
  Result := False;
  if RegGetSubkeyNames(RootKey,
       'Software\Microsoft\Windows\CurrentVersion\Uninstall',
       Names) then
  begin
    for I := 0 to GetArrayLength(Names) - 1 do
    begin
      if RegQueryStringValue(RootKey,
           'Software\Microsoft\Windows\CurrentVersion\Uninstall\' + Names[I],
           'DisplayName', DisplayName) then
      begin
        UpperName := Uppercase(DisplayName);
        if Pos('VB-CABLE', UpperName) > 0 then
        begin
          Result := True;
          Exit;
        end;
      end;
    end;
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
    RegKeyExists(HKEY_LOCAL_MACHINE, 'SOFTWARE\WOW6432Node\VB-Audio\CABLE') or
    VBCableInUninstall(HKEY_LOCAL_MACHINE) or
    VBCableInUninstall(HKEY_CURRENT_USER);
end;

procedure InstallVBCable();
var
  ErrorCode: Integer;
  SetupExe, Msg: String;
begin
  SetupExe := ExpandConstant('{app}\vbcable\VBCABLE_Setup_x64.exe');
  if not FileExists(SetupExe) then
  begin
    Log('VB-CABLE setup missing from bundle: ' + SetupExe);
    Exit;
  end;
  Msg := 'MuteNoise will now install VB-CABLE, the virtual ' +
    'microphone driver developed by VB-Audio ' +
    '(www.vb-cable.com, donationware).' + NewLine() + NewLine() +
    'Windows will ask for administrator permission - click Yes. ' +
    'After it finishes, restart your PC once so Windows sees ' +
    'the new microphone.' + NewLine() + NewLine() +
    'Bangla: Ekhon VB-CABLE install hobe (VB-Audio-r driver). ' +
    'Windows admin permission chaile Yes dao, sesh hole PC ' +
    'ekbar restart dao.';
  MsgBox(Msg, mbInformation, MB_OK);
  // Silent driver install, elevated (driver install needs admin).
  // VB-Audio command line: -h hide GUI, -i install, -H hidden.
  if ShellExec('runas', SetupExe, '-h -i -H',
       ExpandConstant('{app}\vbcable'), SW_HIDE,
       ewWaitUntilTerminated, ErrorCode) then
  begin
    Log('VB-CABLE silent install finished, code ' +
      IntToStr(ErrorCode));
    if VBCableInstalled() then
    begin
      Msg := 'VB-CABLE installed successfully.' + NewLine() +
        NewLine() +
        'Please restart your PC now so Windows sees the new ' +
        '"Mute Noise Microphone" (CABLE Output).' + NewLine() +
        NewLine() + 'Restart now?';
      if MsgBox(Msg, mbConfirmation, MB_YESNO) = IDYES then
        Exec(ExpandConstant('{sys}\shutdown.exe'),
          '/r /t 5 /c "MuteNoise: restarting to finish VB-CABLE setup"',
          '', SW_HIDE, ewNoWait, ErrorCode);
    end
    else
      MsgBox('VB-CABLE may not have installed correctly.' +
        NewLine() + NewLine() +
        'Restart your PC and open MuteNoise. If the microphone ' +
        'is still missing, run VBCABLE_Setup_x64.exe as ' +
        'administrator from the vbcable folder inside the ' +
        'MuteNoise install folder, or download VB-CABLE from ' +
        'www.vb-cable.com (VB-Audio, donationware).',
        mbError, MB_OK);
  end
  else
  begin
    Log('VB-CABLE install not started (UAC declined?), code ' +
      IntToStr(ErrorCode));
    MsgBox('VB-CABLE was not installed (administrator ' +
      'permission was not given).' + NewLine() + NewLine() +
      'MuteNoise needs VB-CABLE (developed by VB-Audio, ' +
      'www.vb-cable.com, donationware) to work. Run this ' +
      'installer again and click Yes, or run ' +
      'VBCABLE_Setup_x64.exe as administrator from the vbcable ' +
      'folder inside the MuteNoise install folder, then ' +
      'restart your PC.', mbError, MB_OK);
  end;
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  // Fresh interactive install only: silent in-app updates must
  // never pop a UAC prompt or a reboot question. On update
  // VB-CABLE is already installed from the first install.
  if (CurStep = ssPostInstall) and (not WizardSilent()) and
     (not VBCableInstalled()) then
    InstallVBCable();
end;
