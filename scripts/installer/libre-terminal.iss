; Libre Terminal - single-file Windows installer (Inno Setup 6, per user, no administrator rights).
;
; Build it with scripts\installer\build_installer.ps1, which stages the release files and then runs ISCC.exe.
; The build script sets these environment variables (a /D define of the same name wins):
;   LT_APP_VERSION   release version, e.g. 1.5.0 (terminal\version.py)
;   LT_STAGE_DIR     folder holding the files to install (the same files as Libre-Terminal-Windows.zip)
;   LT_OUTPUT_DIR    folder that receives Libre-Terminal-Setup.exe
;   LT_SIGNTOOL      optional: name of a sign tool defined with ISCC /S<name>=<command> (see build_installer.ps1)
;
; Setup only copies the program files. The Python environments are created by scripts\install.ps1, run at the end of
; Setup (the same script Install.cmd runs), so the ZIP and the installer install identically.
; The user's data lives in {app}\local and is never removed by an update or, unless asked, by the uninstaller.
; Keep this file pure ASCII: Inno Setup reads it in the ANSI code page.

#ifndef AppVersion
  #define AppVersion GetEnv("LT_APP_VERSION")
#endif
#if AppVersion == ""
  #error Set LT_APP_VERSION (or pass /DAppVersion=...): run scripts\installer\build_installer.ps1
#endif
#ifndef StageDir
  #define StageDir GetEnv("LT_STAGE_DIR")
#endif
#if StageDir == ""
  #error Set LT_STAGE_DIR (or pass /DStageDir=...): run scripts\installer\build_installer.ps1
#endif
#ifndef OutputDir
  #define OutputDir GetEnv("LT_OUTPUT_DIR")
#endif
#if OutputDir == ""
  #define OutputDir "Output"
#endif
#ifndef SignTool
  #if GetEnv("LT_SIGNTOOL") != ""
    #define SignTool GetEnv("LT_SIGNTOOL")
  #endif
#endif

[Setup]
AppId=LibreTerminal
AppName=Libre Terminal
AppVersion={#AppVersion}
AppVerName=Libre Terminal {#AppVersion}
AppPublisher=Libre Terminal
AppPublisherURL=https://github.com/samlazs/libre-terminal
AppSupportURL=https://github.com/samlazs/libre-terminal#updating-and-troubleshooting
AppUpdatesURL=https://github.com/samlazs/libre-terminal/releases/latest
DefaultDirName={code:GetDefaultDir}
DefaultGroupName=Libre Terminal
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir={#OutputDir}
OutputBaseFilename=Libre-Terminal-Setup
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
UninstallDisplayName=Libre Terminal
CloseApplications=no
RestartApplications=no
#ifdef SignTool
SignTool={#SignTool}
SignedUninstaller=yes
#endif

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[Dirs]
Name: "{app}\local"; Flags: uninsneveruninstall

[Files]
Source: "{#StageDir}\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion

[Icons]
Name: "{group}\Libre Terminal"; Filename: "{app}\Start.cmd"; WorkingDir: "{app}"; Comment: "Start Libre Terminal and open it in your browser"
Name: "{group}\Stop Libre Terminal"; Filename: "{app}\Stop.cmd"; WorkingDir: "{app}"; Comment: "Stop the data backends and the terminal"
Name: "{group}\Open Data Folder"; Filename: "{app}\local"; Comment: "Watchlists, layouts, API keys and logs"
Name: "{autodesktop}\Libre Terminal"; Filename: "{app}\Start.cmd"; WorkingDir: "{app}"; Tasks: desktopicon

[Run]
Filename: "{app}\Start.cmd"; WorkingDir: "{app}"; Description: "Start Libre Terminal now"; Flags: postinstall nowait skipifsilent shellexec

[UninstallDelete]
; The environments and the program folders are made or changed outside Setup (install.ps1, in-app updates), so they are
; removed as whole folders. The data folder is deliberately not listed: it is only removed after an explicit confirmation.
Type: filesandordirs; Name: "{app}\.venv-v5"
Type: filesandordirs; Name: "{app}\.venv-v4"
Type: filesandordirs; Name: "{app}\terminal"
Type: filesandordirs; Name: "{app}\scripts"
Type: filesandordirs; Name: "{app}\config"

[Code]
const
  { Same numbers as scripts\install.ps1 ($DeepestVenvPath, $MaxPath); scripts\tests\test_installer.py keeps them in step. }
  DeepestVenvPath = 171;
  MaxPathLimit = 255;
  MaxDirLen = 83;

var
  ImportPage: TInputDirWizardPage;
  KeepLocalData: Boolean;

procedure ExitProcess(uExitCode: Integer); external 'ExitProcess@kernel32.dll stdcall';

function LongPathsEnabled: Boolean;
var
  Value: Cardinal;
begin
  Result := RegQueryDWordValue(HKEY_LOCAL_MACHINE, 'SYSTEM\CurrentControlSet\Control\FileSystem', 'LongPathsEnabled', Value) and (Value = 1);
end;

function DirIsWritable(const Dir: String): Boolean;
var
  Probe: String;
begin
  Probe := AddBackslash(Dir) + '.lt-probe-' + GetDateTimeString('yyyymmddhhnnss', '', '');
  Result := CreateDir(Probe);
  if Result then
    RemoveDir(Probe);
end;

function GetDefaultDir(Param: String): String;
begin
  Result := ExpandConstant('{localappdata}\LibreTerminal');
  { A long user name can leave too little room for the install; use a short folder when the drive root accepts one. }
  if (Length(Result) > MaxDirLen) and (not LongPathsEnabled) then
    if DirIsWritable(ExpandConstant('{sd}\')) then
      Result := ExpandConstant('{sd}\LibreTerminal');
end;

function PathTooLong(const Dir: String): Boolean;
begin
  Result := (Length(RemoveBackslashUnlessRoot(Dir)) > MaxDirLen) and (not LongPathsEnabled);
end;

function PathTooLongMessage(const Dir: String): String;
begin
  Result := 'This folder path is too long to install Libre Terminal here (' + IntToStr(Length(RemoveBackslashUnlessRoot(Dir))) +
    ' characters; at most ' + IntToStr(MaxDirLen) + ' fit).' + #13#10#13#10 +
    'Windows limits file paths to 260 characters, and the install writes files up to ' + IntToStr(DeepestVenvPath) +
    ' characters deep inside this folder.' + #13#10#13#10 +
    'Choose a shorter folder such as C:\LibreTerminal.';
end;

function IsInsideOneDrive(const Dir: String): Boolean;
var
  Roots: array[0..2] of String;
  I: Integer;
  Lower: String;
begin
  Result := False;
  Roots[0] := GetEnv('OneDrive');
  Roots[1] := GetEnv('OneDriveCommercial');
  Roots[2] := GetEnv('OneDriveConsumer');
  Lower := Lowercase(RemoveBackslashUnlessRoot(Dir));
  for I := 0 to 2 do
    if (Roots[I] <> '') and (Pos(AddBackslash(Lowercase(RemoveBackslashUnlessRoot(Roots[I]))), AddBackslash(Lower)) = 1) then
      Result := True;
end;

{ The folder to copy into {app}\local: the old Libre-Terminal folder (it holds local\) or the local folder itself. }
function ResolveImportSource(const Picked: String): String;
var
  Dir: String;
begin
  Result := '';
  Dir := RemoveBackslashUnlessRoot(Trim(Picked));
  if Dir = '' then
    Exit;
  if DirExists(Dir + '\local') then
    Result := Dir + '\local'
  else if (CompareText(ExtractFileName(Dir), 'local') = 0) and DirExists(Dir) then
    Result := Dir;
end;

procedure InitializeWizard;
begin
  ImportPage := CreateInputDirPage(wpSelectDir, 'Import your data (optional)', 'Keep your watchlists, layouts and API keys from the ZIP version',
    'If you used the ZIP version before, select its Libre-Terminal folder (or the local folder inside it). ' +
    'Its local folder is copied into the new installation; nothing is changed or deleted in the old one. ' +
    'Leave this empty to start fresh.', False, '');
  ImportPage.Add('');
  ImportPage.Values[0] := ExpandConstant('{param:ImportFrom|}');
end;

function ShouldSkipPage(PageID: Integer): Boolean;
begin
  Result := (ImportPage <> nil) and (PageID = ImportPage.ID) and WizardSilent;
end;

function NextButtonClick(CurPageID: Integer): Boolean;
var
  Dir: String;
begin
  Result := True;
  if CurPageID = wpSelectDir then
  begin
    Dir := WizardDirValue;
    if PathTooLong(Dir) then
    begin
      SuppressibleMsgBox(PathTooLongMessage(Dir), mbError, MB_OK, IDOK);
      Result := False;
    end
    else if IsInsideOneDrive(Dir) and (not WizardSilent) then
      Result := MsgBox('This folder is inside OneDrive, which will try to upload about 1 GB of program files and can block the install.' +
        #13#10#13#10 + 'A folder such as C:\LibreTerminal works better. Install here anyway?', mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES;
  end
  else if (ImportPage <> nil) and (CurPageID = ImportPage.ID) then
  begin
    if (Trim(ImportPage.Values[0]) <> '') and (ResolveImportSource(ImportPage.Values[0]) = '') then
    begin
      SuppressibleMsgBox('That folder has no local folder in it. Select the old Libre-Terminal folder (the one with Start.cmd) or its local folder, or leave this empty.',
        mbError, MB_OK, IDOK);
      Result := False;
    end;
  end;
end;

procedure StopServices(const AppDir: String);
var
  Py: String;
  ResultCode: Integer;
begin
  Py := AppDir + '\.venv-v5\Scripts\python.exe';
  if FileExists(Py) and FileExists(AppDir + '\scripts\launcher.py') then
    Exec(Py, 'scripts\launcher.py stop', AppDir, SW_HIDE, ewWaitUntilTerminated, ResultCode);
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  Result := '';
  { Silent installs skip the directory page, so check the folder here as well. }
  if PathTooLong(ExpandConstant('{app}')) then
  begin
    Result := PathTooLongMessage(ExpandConstant('{app}'));
    Exit;
  end;
  { An update over a running install: its files are in use until the services stop. }
  StopServices(ExpandConstant('{app}'));
end;

procedure ImportLocalData(const AppDir: String);
var
  Source, Dest: String;
  ResultCode: Integer;
begin
  if ImportPage = nil then
    Exit;
  Source := ResolveImportSource(ImportPage.Values[0]);
  if Source = '' then
    Exit;
  Dest := AppDir + '\local';
  if CompareText(RemoveBackslashUnlessRoot(Source), Dest) = 0 then
    Exit;
  ForceDirectories(Dest);
  WizardForm.StatusLabel.Caption := 'Copying your data...';
  { robocopy: exit codes below 8 are success; files already in the new folder are never overwritten. }
  if Exec(ExpandConstant('{sys}\robocopy.exe'), '"' + Source + '" "' + Dest + '" /E /XC /XN /XO /R:1 /W:1 /NFL /NDL /NJH /NJS /NP',
    AppDir, SW_HIDE, ewWaitUntilTerminated, ResultCode) and (ResultCode < 8) then
    Log('Imported local data from ' + Source)
  else
    SuppressibleMsgBox('Your old data could not be copied (robocopy code ' + IntToStr(ResultCode) + '). Libre Terminal is installed without it.' +
      #13#10#13#10 + 'You can copy the old local folder into ' + Dest + ' by hand.', mbInformation, MB_OK, IDOK);
end;

{ Runs scripts\install.ps1 (the script Install.cmd runs) with its output in {app}\local\logs\install.log. }
procedure RunInstallScript(const AppDir: String);
var
  LogFile, Script, Params, Msg: String;
  ResultCode: Integer;
  Started: Boolean;
begin
  ForceDirectories(AppDir + '\local\logs');
  LogFile := AppDir + '\local\logs\install.log';
  Script := AppDir + '\scripts\install.ps1';
  WizardForm.StatusLabel.Caption := 'Installing Python and the data packages (2 to 5 minutes, needs an internet connection)...';
  WizardForm.FilenameLabel.Caption := LogFile;
  { cmd /S /C "..." strips the outer quotes, so every path inside may keep its own quotes. }
  Params := '/S /C ""powershell.exe" -NoProfile -ExecutionPolicy Bypass -File "' + Script + '" > "' + LogFile + '" 2>&1"';
  Started := Exec(ExpandConstant('{cmd}'), Params, AppDir, SW_HIDE, ewWaitUntilTerminated, ResultCode);
  if Started and (ResultCode = 0) then
  begin
    Log('install.ps1 finished (exit code 0)');
    Exit;
  end;
  if not Started then
    ResultCode := -1;
  Log('install.ps1 failed (exit code ' + IntToStr(ResultCode) + ')');
  Msg := 'Installing the Python environment failed (exit code ' + IntToStr(ResultCode) + ').' + #13#10#13#10 +
    'The lines that say why are in:' + #13#10 + LogFile + #13#10#13#10 +
    'The usual causes are a company proxy, firewall, VPN or antivirus blocking the download, or a folder path that is too long. ' +
    'Fix that and run Setup again: it carries on where it stopped.';
  SuppressibleMsgBox(Msg, mbError, MB_OK, IDOK);
  { Abort ends Setup with a non-zero exit code in interactive mode; ExitProcess ensures silent installs fail cleanly. }
  if WizardSilent then
    ExitProcess(1)
  else
    Abort;
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if CurStep = ssPostInstall then
  begin
    ImportLocalData(ExpandConstant('{app}'));
    RunInstallScript(ExpandConstant('{app}'));
  end;
end;

{ Removes everything in the install folder except local\ (and the running uninstaller). }
procedure RemoveProgramFiles(const AppDir: String);
var
  FindRec: TFindRec;
  Path: String;
begin
  if FindFirst(AppDir + '\*', FindRec) then
  begin
    try
      repeat
        if (FindRec.Name <> '.') and (FindRec.Name <> '..') and (CompareText(FindRec.Name, 'local') <> 0) and
           (CompareText(Copy(FindRec.Name, 1, 5), 'unins') <> 0) then
        begin
          Path := AppDir + '\' + FindRec.Name;
          if (FindRec.Attributes and FILE_ATTRIBUTE_DIRECTORY) <> 0 then
            DelTree(Path, True, True, True)
          else
            DeleteFile(Path);
        end;
      until not FindNext(FindRec);
    finally
      FindClose(FindRec);
    end;
  end;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  AppDir: String;
begin
  AppDir := ExpandConstant('{app}');
  if CurUninstallStep = usUninstall then
  begin
    { Stop the backends and the UI first: running programs hold the files. }
    StopServices(AppDir);
    { local\ (watchlists, layouts, API keys, chat keys) is kept unless a person says otherwise; silent uninstalls never delete it. }
    KeepLocalData := True;
    if (not UninstallSilent) and DirExists(AppDir + '\local') then
      if MsgBox('Also delete your data folder?' + #13#10#13#10 + AppDir + '\local' + #13#10#13#10 +
        'It holds your watchlists, layouts, saved API keys and logs. Choose No to keep it (recommended if you may reinstall).',
        mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES then
        KeepLocalData := False;
  end
  else if CurUninstallStep = usPostUninstall then
  begin
    RemoveProgramFiles(AppDir);
    if not KeepLocalData then
      DelTree(AppDir + '\local', True, True, True);
    RemoveDir(AppDir);
  end;
end;
