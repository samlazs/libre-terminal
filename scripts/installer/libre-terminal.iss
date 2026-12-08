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
; 64-bit Windows only (x64, or ARM64 with x64 emulation): the data packages have no 32-bit wheels. 64-bit mode makes {cmd}
; the native cmd.exe, so install.ps1 runs in the native PowerShell instead of the 32-bit one.
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
#if Ver >= EncodeVer(6, 7, 0)
; Inno 6.7 turns RedirectionGuard on by default and the install/stop scripts inherit it; it then blocks the junctions
; uv keeps for its Python (uv\python\cpython-3.12-...-none -> cpython-3.12.x-...), failing with os error 448.
; Setup never elevates (lowest privileges), so the guard protects nothing here.
RedirectionGuard=no
#endif
OutputDir={#OutputDir}
OutputBaseFilename=Libre-Terminal-Setup
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
UninstallDisplayName=Libre Terminal
SetupIconFile={#StageDir}\terminal\static\libre-terminal.ico
UninstallDisplayIcon={app}\terminal\static\libre-terminal.ico
CloseApplications=no
RestartApplications=no
#ifdef SignTool
SignTool={#SignTool}
SignedUninstaller=yes
#endif

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Dirs]
Name: "{app}\local"; Flags: uninsneveruninstall

[Files]
Source: "{#StageDir}\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion

[Icons]
Name: "{group}\Libre Terminal"; Filename: "{app}\Start.cmd"; WorkingDir: "{app}"; IconFilename: "{app}\terminal\static\libre-terminal.ico"; Comment: "Start Libre Terminal and open it in your browser"
Name: "{group}\Stop Libre Terminal"; Filename: "{app}\Stop.cmd"; WorkingDir: "{app}"; Comment: "Stop the data backends and the terminal"
Name: "{group}\Open Data Folder"; Filename: "{app}\local"; Comment: "Watchlists, layouts, API keys and logs"
Name: "{autodesktop}\Libre Terminal"; Filename: "{app}\Start.cmd"; WorkingDir: "{app}"; IconFilename: "{app}\terminal\static\libre-terminal.ico"; Comment: "Start Libre Terminal and open it in your browser"; Tasks: desktopicon

[Run]
Filename: "{app}\Start.cmd"; WorkingDir: "{app}"; Description: "Start Libre Terminal now"; Flags: postinstall nowait skipifsilent shellexec; Check: EnvironmentReady

[InstallDelete]
; An update replaces the program folders whole, so files a newer version no longer ships do not linger. Only the
; release's own folders are listed (the folder check in [Code] refuses folders that hold anything else); never local\.
Type: filesandordirs; Name: "{app}\terminal"
Type: filesandordirs; Name: "{app}\scripts"
Type: filesandordirs; Name: "{app}\config"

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
  { Everything the release puts at the top of the install folder (project_check.windows_release_files(), checked by
    scripts\tests\test_installer.py), plus the environments and caches made later. Only these are removed: a file of
    the person's own in the folder is never deleted, and then the folder itself stays. }
  AppDirNames = '|terminal|scripts|config|.venv-v5|.venv-v4|.ruff_cache|__pycache__|';
  AppFileNames = '|BUILD-INFO.json|READ-ME-FIRST.txt|Install.cmd|Start.cmd|Stop.cmd|Setup-Keys.cmd|LICENSE|NOTICE|README.md|install.sh|start.sh|stop.sh|setup-keys.sh|';

var
  ImportPage: TInputQueryWizardPage;
  KeepLocalData: Boolean;
  InstallFailed: Boolean;
  InstallFailCode: Integer;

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

{ True when Dir holds a Libre Terminal (from this Setup or the ZIP): Setup may update it in place. }
function IsAppFolder(const Dir: String): Boolean;
begin
  Result := FileExists(AddBackslash(Dir) + 'Start.cmd') and FileExists(AddBackslash(Dir) + 'terminal\version.py');
end;

{ True when every entry in Dir is something Setup or the uninstaller leaves there (local\, program files, unins*):
  an empty folder, the data kept by an uninstall, or an update interrupted after [InstallDelete]. }
function HoldsOnlyAppFiles(const Dir: String): Boolean;
var
  FindRec: TFindRec;
  Key: String;
begin
  Result := True;
  if FindFirst(AddBackslash(Dir) + '*', FindRec) then
  begin
    try
      repeat
        if (FindRec.Name <> '.') and (FindRec.Name <> '..') then
        begin
          Key := '|' + Lowercase(FindRec.Name) + '|';
          if not ((CompareText(FindRec.Name, 'local') = 0) or (CompareText(Copy(FindRec.Name, 1, 5), 'unins') = 0) or
                  (Pos(Key, Lowercase(AppDirNames)) > 0) or (Pos(Key, Lowercase(AppFileNames)) > 0)) then
          begin
            Result := False;
            Break;
          end;
        end;
      until not FindNext(FindRec);
    finally
      FindClose(FindRec);
    end;
  end;
end;

{ '' when Setup may install into Dir, otherwise why not. Setup replaces the program folders and the uninstaller removes
  them, so it never installs into a folder that holds other files (Documents, the Desktop, a source checkout). }
function FolderProblem(const Dir: String): String;
var
  D: String;
begin
  Result := '';
  D := RemoveBackslashUnlessRoot(Dir);
  if Length(D) <= 3 then
    Result := 'Libre Terminal cannot be installed directly in the root of a drive. Choose a folder such as ' + AddBackslash(D) + 'LibreTerminal.'
  else if DirExists(D + '\.git') or FileExists(D + '\.git') then
    Result := 'This folder is a source checkout (it has a .git folder). Choose another folder for the installed copy.'
  else if DirExists(D) and (not IsAppFolder(D)) and (not HoldsOnlyAppFiles(D)) then
    Result := 'This folder already holds other files:' + #13#10 + D + #13#10#13#10 +
      'Libre Terminal needs a folder of its own. Choose an empty or new folder, such as ' + D + '\LibreTerminal.';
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

// The folder to copy into the app's local folder: the old Libre-Terminal folder (it holds local\) or the local folder itself.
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

procedure ImportBrowseClick(Sender: TObject);
var
  Dir: String;
begin
  Dir := Trim(ImportPage.Values[0]);
  if BrowseForFolder('Select the old Libre-Terminal folder (or the local folder inside it):', Dir, False) then
    ImportPage.Values[0] := Dir;
end;

// A query page, not an input-dir page: Inno's dir page refuses an empty path, and this one is optional.
procedure InitializeWizard;
var
  Browse: TNewButton;
begin
  ImportPage := CreateInputQueryPage(wpSelectDir, 'Import your data (optional)', 'Keep your watchlists, layouts and API keys from the ZIP version',
    'If you used the ZIP version before, select its Libre-Terminal folder (or the local folder inside it). ' +
    'Its local folder is copied into the new installation; nothing is changed or deleted in the old one. ' +
    'Leave this empty to start fresh.');
  ImportPage.Add('', False);
  ImportPage.Values[0] := ExpandConstant('{param:ImportFrom|}');
  Browse := TNewButton.Create(ImportPage);
  Browse.Parent := ImportPage.Surface;
  Browse.Caption := SetupMessage(msgButtonWizardBrowse);
  Browse.Width := ScaleX(75);
  Browse.Height := WizardForm.NextButton.Height;
  Browse.Left := ImportPage.SurfaceWidth - Browse.Width;
  Browse.Top := ImportPage.Edits[0].Top + (ImportPage.Edits[0].Height - Browse.Height) div 2;
  Browse.OnClick := @ImportBrowseClick;
  ImportPage.Edits[0].Width := Browse.Left - ScaleX(10) - ImportPage.Edits[0].Left;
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
    else if FolderProblem(Dir) <> '' then
    begin
      SuppressibleMsgBox(FolderProblem(Dir), mbError, MB_OK, IDOK);
      Result := False;
    end
    else if IsInsideOneDrive(Dir) and (not WizardSilent) then
      Result := MsgBox('This folder is inside OneDrive, which will try to upload about 1 GB of program files and can block the install.' +
        (#13#10#13#10) + 'A folder such as C:\LibreTerminal works better. Install here anyway?', mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES;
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
  Result := FolderProblem(ExpandConstant('{app}'));
  if Result <> '' then
    Exit;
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
  { robocopy: exit codes below 8 are success; files already in the new folder are never overwritten. Only the user's data
    is copied: the top-level run (PID files), upd (update work folders), logs and cache stay behind, and so does the
    top-level dashboards.json, which the new version rebuilds at its first start. Full paths scope the exclusions to the
    top level, so nested folders of the same name (ai\cache, chat\run) are still copied. }
  if Exec(ExpandConstant('{sys}\robocopy.exe'), '"' + Source + '" "' + Dest + '" /E /XC /XN /XO' +
    ' /XD "' + Source + '\run" "' + Source + '\upd" "' + Source + '\logs" "' + Source + '\cache" /XF "' + Source + '\dashboards.json"' +
    ' /R:1 /W:1 /NFL /NDL /NJH /NJS /NP',
    AppDir, SW_HIDE, ewWaitUntilTerminated, ResultCode) and (ResultCode < 8) then
    Log('Imported local data from ' + Source)
  else
    SuppressibleMsgBox('Your old data could not be copied (robocopy code ' + IntToStr(ResultCode) + '). Libre Terminal is installed without it.' +
      (#13#10#13#10) + 'You can copy the old local folder into ' + Dest + ' by hand.', mbInformation, MB_OK, IDOK);
end;

{ The last MaxLines non-empty lines of a log file, for the error dialog ('' when it cannot be read). }
function LogTail(const FileName: String; MaxLines: Integer): String;
var
  Lines: TArrayOfString;
  I, Taken: Integer;
  Line: String;
begin
  Result := '';
  if not LoadStringsFromFile(FileName, Lines) then
    Exit;
  Taken := 0;
  for I := GetArrayLength(Lines) - 1 downto 0 do
  begin
    Line := TrimRight(Lines[I]);
    if Trim(Line) = '' then
      Continue;
    if Length(Line) > 160 then
      Line := Copy(Line, 1, 157) + '...';
    if Result = '' then
      Result := Line
    else
      Result := Line + #13#10 + Result;
    Taken := Taken + 1;
    if Taken >= MaxLines then
      Break;
  end;
end;

// Runs scripts\install.ps1 (the script Install.cmd runs) with its output in the app's local\logs\install.log.
procedure RunInstallScript(const AppDir: String);
var
  LogFile, Script, Params, Msg, Tail: String;
  ResultCode: Integer;
  Started: Boolean;
begin
  ForceDirectories(AppDir + '\local\logs');
  LogFile := AppDir + '\local\logs\install.log';
  Script := AppDir + '\scripts\install.ps1';
  WizardForm.StatusLabel.Caption := 'Installing Python and the data packages (2 to 5 minutes, needs an internet connection)...';
  WizardForm.FilenameLabel.Caption := LogFile;
  { cmd /S /C "..." strips the outer quotes, so every path inside may keep its own quotes. < NUL: a prompt in the hidden
    window reads end-of-input at once instead of waiting forever. }
  Params := '/S /C ""powershell.exe" -NoProfile -ExecutionPolicy Bypass -File "' + Script + '" < NUL > "' + LogFile + '" 2>&1"';
  { The step takes minutes with no per-file progress: a moving bar shows that Setup is still working. }
  WizardForm.ProgressGauge.Style := npbstMarquee;
  try
    Started := Exec(ExpandConstant('{cmd}'), Params, AppDir, SW_HIDE, ewWaitUntilTerminated, ResultCode);
  finally
    WizardForm.ProgressGauge.Style := npbstNormal;
  end;
  if Started and (ResultCode = 0) then
  begin
    Log('install.ps1 finished (exit code 0)');
    Exit;
  end;
  if not Started then
    ResultCode := -1;
  InstallFailed := True;
  InstallFailCode := ResultCode;
  Log('install.ps1 failed (exit code ' + IntToStr(ResultCode) + ')');
  Tail := LogTail(LogFile, 10);
  Msg := 'Installing the Python environment failed (exit code ' + IntToStr(ResultCode) + ').' + #13#10#13#10;
  if Tail <> '' then
    Msg := Msg + 'The last lines of the log:' + #13#10 + Tail + #13#10#13#10;
  Msg := Msg + 'The full log is in:' + #13#10 + LogFile + #13#10#13#10 +
    'The usual causes are a company proxy, firewall, VPN or antivirus blocking the download, or a folder path that is too long. ' +
    'Fix that and run Setup again: it carries on where it stopped.';
  SuppressibleMsgBox(Msg, mbError, MB_OK, IDOK);
  { Abort would do nothing here (ssPostInstall is past the point Setup can stop): the Finished page says what happened,
    "Start now" is not offered, and Setup exits with a non-zero code (GetCustomSetupExitCode), silent or not. }
end;

function EnvironmentReady: Boolean;
begin
  Result := not InstallFailed;
end;

function GetCustomSetupExitCode: Integer;
begin
  if InstallFailed then
    Result := 1
  else
    Result := 0;
end;

procedure CurPageChanged(CurPageID: Integer);
begin
  if (CurPageID = wpFinished) and InstallFailed then
  begin
    WizardForm.FinishedHeadingLabel.Caption := 'Libre Terminal is not ready yet';
    WizardForm.FinishedLabel.Caption := 'The program files were copied, but installing Python and the data packages failed (exit code ' +
      IntToStr(InstallFailCode) + ').' + #13#10#13#10 + 'The log is in ' + ExpandConstant('{app}\local\logs\install.log') + '.' + #13#10#13#10 +
      'Fix the cause (usually the network) and run Setup again, or double-click Install.cmd in ' +
      ExpandConstant('{app}') + '. Your data is kept.';
  end;
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if CurStep = ssPostInstall then
  begin
    ImportLocalData(ExpandConstant('{app}'));
    RunInstallScript(ExpandConstant('{app}'));
  end;
end;

{ Removes the program from the install folder; local\ (and the running uninstaller) stay. }
procedure RemoveProgramFiles(const AppDir: String);
var
  FindRec: TFindRec;
  Path, Key: String;
begin
  if FindFirst(AppDir + '\*', FindRec) then
  begin
    try
      repeat
        Key := '|' + Lowercase(FindRec.Name) + '|';
        Path := AppDir + '\' + FindRec.Name;
        if (FindRec.Attributes and FILE_ATTRIBUTE_DIRECTORY) <> 0 then
        begin
          if Pos(Key, Lowercase(AppDirNames)) > 0 then
            DelTree(Path, True, True, True);
        end
        else if Pos(Key, Lowercase(AppFileNames)) > 0 then
          DeleteFile(Path);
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
