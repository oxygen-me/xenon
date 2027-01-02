#ifndef AppDisplayName
  #error "AppDisplayName is required; use build_windows.py."
#endif
; Compile with packaging/windows/build_windows.py installer.
#ifndef AppExecutableName
  #error "AppExecutableName is required; use build_windows.py."
#endif
#ifndef AppVersion
  #error "AppVersion is required; use build_windows.py."
#endif
#ifndef ReleaseAssetPrefix
  #error "ReleaseAssetPrefix is required; use build_windows.py."
#endif
#ifndef FileVersion
  #error "FileVersion is required; use build_windows.py."
#endif
#ifndef BundleDir
  #error "BundleDir is required; use build_windows.py."
#endif
#ifndef BundleVerificationFile
  #error "BundleVerificationFile is required; use build_windows.py."
#endif
#ifndef InstallerDir
  #error "InstallerDir is required; use build_windows.py."
#endif

[Setup]
AppId=me.oxygen.xenon-122
AppName={#AppDisplayName}
AppVersion={#AppVersion}
AppPublisher=oxygen-me
AppPublisherURL=https://github.com/oxygen-me/xenon
AppSupportURL=https://github.com/oxygen-me/xenon/issues
AppUpdatesURL=https://github.com/oxygen-me/xenon/releases
VersionInfoVersion={#FileVersion}
VersionInfoTextVersion={#AppVersion}
DefaultDirName={autopf}\Xenon
DefaultGroupName=Xenon
DisableProgramGroupPage=yes
DisableWelcomePage=no
DisableDirPage=no
DisableReadyPage=no
UsePreviousAppDir=yes
; A relocated installation keeps its original ownership log.
UninstallFilesDir={code:GetUninstallFilesDir}
UninstallLogMode=append
UsePreviousTasks=yes
AlwaysShowDirOnReadyPage=yes
PrivilegesRequired=admin
ArchitecturesAllowed=x64os
ArchitecturesInstallIn64BitMode=x64os
MinVersion=10.0.17763
UninstallDisplayIcon={app}\{#AppExecutableName}.exe
OutputDir={#InstallerDir}
OutputBaseFilename={#ReleaseAssetPrefix}-{#AppVersion}-win-x64-setup
Compression=lzma2
SolidCompression=yes
WizardStyle=modern dynamic
WizardImageFile=artwork\wizard-banner.png
WizardImageFileDynamicDark=artwork\wizard-banner.png
WizardSmallImageFile=artwork\wizard-mark.png
WizardSmallImageFileDynamicDark=artwork\wizard-mark.png
CloseApplications=yes
RestartApplications=no
ChangesAssociations=yes
#ifdef AppIcon
SetupIconFile={#AppIcon}
#endif

[Tasks]
Name: "startmenuicon"; Description: "Create a Start menu shortcut"; GroupDescription: "Shortcuts:"
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Shortcuts:"; Flags: unchecked

[Files]
Source: "{#BundleVerificationFile}"; Flags: dontcopy
; Include both executables and their shared _internal runtime.
; The GUI alone receives shortcuts and association registrations.
Source: "{#BundleDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\Xenon"; Filename: "{app}\{#AppExecutableName}.exe"; WorkingDir: "{app}"; Tasks: startmenuicon
Name: "{autodesktop}\Xenon"; Filename: "{app}\{#AppExecutableName}.exe"; WorkingDir: "{app}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#AppExecutableName}.exe"; Description: "Launch {#AppDisplayName}"; WorkingDir: "{app}"; Flags: nowait postinstall skipifsilent unchecked runasoriginaluser; Check: CanLaunchInstalledApp

[Registry]
; Advertise both handlers to Windows Default Apps without setting the shared
; .torrent default, the magnet default, or any user's protected UserChoice.
Root: HKLM; Subkey: "Software\Classes\me.oxygen.Xenon122.Torrent"; ValueType: string; ValueName: ""; ValueData: "Torrent file"; Flags: uninsdeletekey
Root: HKLM; Subkey: "Software\Classes\me.oxygen.Xenon122.Torrent\DefaultIcon"; ValueType: string; ValueName: ""; ValueData: """{app}\{#AppExecutableName}.exe"",0"
Root: HKLM; Subkey: "Software\Classes\me.oxygen.Xenon122.Torrent\shell\open\command"; ValueType: string; ValueName: ""; ValueData: """{app}\{#AppExecutableName}.exe"" --open ""%1"""
Root: HKLM; Subkey: "Software\Classes\.torrent\OpenWithProgids"; ValueType: string; ValueName: "me.oxygen.Xenon122.Torrent"; ValueData: ""; Flags: uninsdeletevalue
Root: HKLM; Subkey: "Software\Classes\me.oxygen.Xenon122.Magnet"; ValueType: string; ValueName: ""; ValueData: "URL:Magnet link"; Flags: uninsdeletekey
Root: HKLM; Subkey: "Software\Classes\me.oxygen.Xenon122.Magnet"; ValueType: string; ValueName: "URL Protocol"; ValueData: ""
Root: HKLM; Subkey: "Software\Classes\me.oxygen.Xenon122.Magnet\DefaultIcon"; ValueType: string; ValueName: ""; ValueData: """{app}\{#AppExecutableName}.exe"",0"
Root: HKLM; Subkey: "Software\Classes\me.oxygen.Xenon122.Magnet\shell\open\command"; ValueType: string; ValueName: ""; ValueData: """{app}\{#AppExecutableName}.exe"" --open ""%1"""
Root: HKLM; Subkey: "Software\oxygen-me\xenon-122\Capabilities"; ValueType: string; ValueName: "ApplicationName"; ValueData: "{#AppDisplayName}"; Flags: uninsdeletekey
Root: HKLM; Subkey: "Software\oxygen-me\xenon-122\Capabilities"; ValueType: string; ValueName: "ApplicationDescription"; ValueData: "Xenon media and torrent manager"
Root: HKLM; Subkey: "Software\oxygen-me\xenon-122\Capabilities\FileAssociations"; ValueType: string; ValueName: ".torrent"; ValueData: "me.oxygen.Xenon122.Torrent"
Root: HKLM; Subkey: "Software\oxygen-me\xenon-122\Capabilities\URLAssociations"; ValueType: string; ValueName: "magnet"; ValueData: "me.oxygen.Xenon122.Magnet"
Root: HKLM; Subkey: "Software\RegisteredApplications"; ValueType: string; ValueName: "xenon-122"; ValueData: "Software\oxygen-me\xenon-122\Capabilities"; Flags: uninsdeletevalue
; Durable retry evidence, written as part of Setup's own installation transaction.
Root: HKLM; Subkey: "Software\oxygen-me\Xenon\InstallerMigration"; ValueType: string; ValueName: "PendingLegacyUninstaller"; ValueData: "{code:GetLegacyUninstaller}"; Flags: uninsdeletekey; Check: HasLegacyMigration
; No deletion of settings, library, torrent state, or managed dependency data.

[Code]
const
  UninstallKey = 'Software\Microsoft\Windows\CurrentVersion\Uninstall\me.oxygen.xenon-122_is1';
  MigrationKey = 'Software\oxygen-me\Xenon\InstallerMigration';
  PendingValue = 'PendingLegacyUninstaller';
  LegacyExecutableName = 'xenon-122.exe';
  CurrentExecutableName = '{#AppExecutableName}.exe';
  LegacyStartLink = '{autoprograms}\xenon-122.lnk';
  LegacyDesktopLink = '{autodesktop}\xenon-122.lnk';
  CurrentStartLink = '{autoprograms}\Xenon.lnk';
  CurrentDesktopLink = '{autodesktop}\Xenon.lnk';
  ReparseAttribute = $400;
  DirectoryAttribute = $10;
  InvalidAttributes = $FFFFFFFF;
  // TFileStream: open existing read/write with no sharing, without truncation.
  ExclusiveReadWrite = $12;

var
  ExistingInstallation, InitialLegacyMigration: Boolean;
  PreviousInstallDir, TargetInstallDir, LegacyInstallDir: String;
  PreviousUninstaller, UninstallOwnerDir: String;
  LegacyExecutableLock: TFileStream;
  MigrationIncomplete: Boolean;

function GetAttributes(const Path: String): LongWord;
  external 'GetFileAttributesW@kernel32.dll stdcall';

function NormalizePath(const Path: String): String;
begin
  Result := RemoveBackslashUnlessRoot(ExpandFileName(Path));
end;

function SamePath(const A, B: String): Boolean;
begin
  Result := (A <> '') and (B <> '') and
    (CompareText(NormalizePath(A), NormalizePath(B)) = 0);
end;

function LegacyDefaultDir: String;
begin
  Result := ExpandConstant('{autopf}\xenon-122');
end;

function CanonicalDefaultDir: String;
begin
  Result := ExpandConstant('{autopf}\Xenon');
end;

// Only absolute local paths, never follow an existing reparse component.
// Missing path elements are permitted for a not-yet-created install target.
function SafePath(const Path: String): Boolean;
var
  Normal, Parent: String;
  Attributes: LongWord;
  ErrorCode: Integer;
begin
  Result := False;
  if (Length(Path) < 3) or (Copy(Path, 2, 2) <> ':\') or
     (Pos(':', Copy(Path, 3, Length(Path))) <> 0) or
     (Pos('*', Path) <> 0) or (Pos('?', Path) <> 0) then
    Exit;
  Normal := NormalizePath(Path);
  Parent := ExtractFileDir(Normal);
  if (Length(Normal) > 3) and not SamePath(Parent, Normal) then
    if not SafePath(Parent) then
      Exit;
  Attributes := GetAttributes(Normal);
  ErrorCode := DLLGetLastError;
  if Attributes = InvalidAttributes then
    Result := (Length(Normal) > 3) and ((ErrorCode = 2) or (ErrorCode = 3))
  else
    Result := (Attributes and ReparseAttribute) = 0;
end;

function SafeTree(const Path: String): Boolean;
var
  Entry: TFindRec;
begin
  Result := False;
  if not SafePath(Path) or not DirExists(Path) then
    Exit;
  if not FindFirst(AddBackslash(Path) + '*', Entry) then
    Exit;
  try
    repeat
      if (Entry.Name <> '.') and (Entry.Name <> '..') then
      begin
        if (Entry.Attributes and ReparseAttribute) <> 0 then
          Exit;
        if (Entry.Attributes and DirectoryAttribute) <> 0 then
          if not SafeTree(AddBackslash(Path) + Entry.Name) then
            Exit;
      end;
    until not FindNext(Entry);
    Result := True;
  finally
    FindClose(Entry);
  end;
end;

function IsEmptyTarget(const Path: String): Boolean;
var
  Entry: TFindRec;
  Attributes: LongWord;
  ErrorCode: Integer;
begin
  Result := False;
  if not SafePath(Path) or (Length(NormalizePath(Path)) <= 3) then
    Exit;
  Attributes := GetAttributes(Path);
  ErrorCode := DLLGetLastError;
  if Attributes = InvalidAttributes then
  begin
    Result := (ErrorCode = 2) or (ErrorCode = 3);
    Exit;
  end;
  if not DirExists(Path) then
    Exit;
  if not FindFirst(AddBackslash(Path) + '*', Entry) then
    Exit;
  try
    repeat
      if (Entry.Name <> '.') and (Entry.Name <> '..') then
        Exit;
    until not FindNext(Entry);
    Result := True;
  finally
    FindClose(Entry);
  end;
end;

function ReadUninstaller(var Path: String): Boolean;
var
  Name: String;
begin
  Result := False;
  if not RegQueryStringValue(HKLM64, UninstallKey, 'UninstallString', Path) then
    Exit;
  // Inno's normal UninstallString is a quoted executable path, not a command
  // to execute. Do not interpret arbitrary registry contents as a command.
  if (Length(Path) >= 2) and (Path[1] = '"') and (Path[Length(Path)] = '"') then
    Path := Copy(Path, 2, Length(Path) - 2);
  if not SafePath(Path) or not FileExists(Path) then
    Exit;
  Name := Lowercase(ExtractFileName(Path));
  if (Length(Name) <> 12) or (Copy(Name, 1, 5) <> 'unins') or
     (Copy(Name, 9, 4) <> '.exe') or
     (StrToIntDef(Copy(Name, 6, 3), -1) < 0) then
    Exit;
  if not SafePath(ChangeFileExt(Path, '.dat')) or
     not FileExists(ChangeFileExt(Path, '.dat')) then
    Exit;
  Path := NormalizePath(Path);
  Result := True;
end;

function GetUninstallFilesDir(Param: String): String;
begin
  // Inno appends to the previous log only in its original directory.
  // This is permanent even after a default-path relocation.
  if UninstallOwnerDir <> '' then
    Result := UninstallOwnerDir
  else
    Result := ExpandConstant('{app}');
end;

function HasLegacyMigration: Boolean;
begin
  Result := LegacyInstallDir <> '';
end;

function GetLegacyUninstaller(Param: String): String;
begin
  Result := PreviousUninstaller;
end;

function RejectInstallation(const Reason: String): Boolean;
begin
  SuppressibleMsgBox(Reason + #13#10 + 'No files were changed. Resolve the conflict before retrying Setup.',
    mbError, MB_OK, IDOK);
  Result := False;
end;

// Detect the installed layout, not a version. A pending record allows later
// installers to retry post-commit cleanup without guessing which files they own.
function InitializeSetup: Boolean;
var
  LegacyPresent, CurrentPresent: Boolean;
  PendingUninstaller: String;
begin
  Result := False;
  ExistingInstallation := RegKeyExists(HKLM64, UninstallKey);
  if not ExistingInstallation then
  begin
    if FileExists(AddBackslash(LegacyDefaultDir) + LegacyExecutableName) or
       RegValueExists(HKLM64, MigrationKey, PendingValue) or
       RegKeyExists(HKLM32, UninstallKey) or RegKeyExists(HKCU, UninstallKey) then
      Result := RejectInstallation('An unregistered, incomplete, or different-scope Xenon installation was found.')
    else
      Result := True;
    Exit;
  end;

  if not RegQueryStringValue(HKLM64, UninstallKey, 'Inno Setup: App Path', PreviousInstallDir) or
     not SafePath(PreviousInstallDir) or not DirExists(PreviousInstallDir) or
     (Length(NormalizePath(PreviousInstallDir)) <= 3) or
     not ReadUninstaller(PreviousUninstaller) then
  begin
    Result := RejectInstallation('The existing Xenon installation record is incomplete or unsafe.');
    Exit;
  end;
  PreviousInstallDir := NormalizePath(PreviousInstallDir);
  UninstallOwnerDir := ExtractFileDir(PreviousUninstaller);
  TargetInstallDir := PreviousInstallDir;

  if not SamePath(UninstallOwnerDir, PreviousInstallDir) and
     not (SamePath(UninstallOwnerDir, LegacyDefaultDir) and
          SamePath(PreviousInstallDir, CanonicalDefaultDir)) then
  begin
    Result := RejectInstallation('The existing Xenon uninstaller is in an unexpected location.');
    Exit;
  end;

  LegacyPresent := FileExists(AddBackslash(PreviousInstallDir) + LegacyExecutableName);
  CurrentPresent := FileExists(AddBackslash(PreviousInstallDir) + CurrentExecutableName);
  if RegValueExists(HKLM64, MigrationKey, PendingValue) then
  begin
    if not RegQueryStringValue(HKLM64, MigrationKey, PendingValue, PendingUninstaller) or
       not CurrentPresent or not SamePath(PendingUninstaller, PreviousUninstaller) then
    begin
      Result := RejectInstallation('An incomplete Xenon migration needs repair.');
      Exit;
    end;
    LegacyInstallDir := UninstallOwnerDir;
  end
  else if LegacyPresent and not CurrentPresent and SamePath(UninstallOwnerDir, PreviousInstallDir) then
  begin
    LegacyInstallDir := PreviousInstallDir;
    InitialLegacyMigration := True;
    if SamePath(PreviousInstallDir, LegacyDefaultDir) then
      TargetInstallDir := CanonicalDefaultDir;
  end
  else if not CurrentPresent or LegacyPresent or
          (not SamePath(UninstallOwnerDir, PreviousInstallDir) and
           FileExists(AddBackslash(UninstallOwnerDir) + LegacyExecutableName)) then
  begin
    Result := RejectInstallation('The existing Xenon executables are missing or ambiguous.');
    Exit;
  end;

  if not SafeTree(PreviousInstallDir) or
     (not SamePath(UninstallOwnerDir, PreviousInstallDir) and not SafeTree(UninstallOwnerDir)) or
     (not SamePath(TargetInstallDir, PreviousInstallDir) and not IsEmptyTarget(TargetInstallDir)) then
  begin
    Result := RejectInstallation('The installation contains unsafe paths or the new destination is occupied.');
    Exit;
  end;
  Result := True;
end;

// Only inspect a link; never save or rewrite a link through COM.
// 0 = absent, 1 = matching managed target, 2 = unrelated, 3 = unsafe/unreadable.
function ShortcutState(const Path, Executable: String): Integer;
var
  Shell, Link: Variant;
  Target, Arguments: String;
  Attributes: LongWord;
  ErrorCode: Integer;
begin
  Result := 3;
  if not SafePath(Path) then
    Exit;
  Attributes := GetAttributes(Path);
  ErrorCode := DLLGetLastError;
  if Attributes = InvalidAttributes then
  begin
    if (ErrorCode = 2) or (ErrorCode = 3) then
      Result := 0;
    Exit;
  end;
  if not FileExists(Path) then
    Exit;
  try
    Shell := CreateOleObject('WScript.Shell');
    Link := Shell.CreateShortcut(Path);
    Target := Link.TargetPath;
    Arguments := Link.Arguments;
    if Target = '' then
      Exit;
    Result := 2;
    if SamePath(Target, Executable) and (Arguments = '') then
      Result := 1;
  except
    Log('Could not verify shortcut: ' + Path);
  end;
end;

function ShortcutMatches(const Path, Executable: String): Boolean;
begin
  Result := ShortcutState(Path, Executable) = 1;
end;

function LegacyExePath: String;
begin
  Result := '';
  if HasLegacyMigration then
    Result := AddBackslash(LegacyInstallDir) + LegacyExecutableName;
end;

function CurrentExePath: String;
begin
  Result := AddBackslash(WizardDirValue) + CurrentExecutableName;
end;

procedure PreserveShortcut(const TaskName, CurrentLink, OldLink: String);
begin
  if ShortcutMatches(ExpandConstant(CurrentLink), CurrentExePath) or
     ShortcutMatches(ExpandConstant(OldLink), LegacyExePath) then
    WizardSelectTasks(TaskName)
  else
    WizardSelectTasks('!' + TaskName);
end;

procedure InitializeWizard;
begin
  if not ExistingInstallation then
    Exit;

  WizardForm.DirEdit.Text := TargetInstallDir;
  PreserveShortcut('startmenuicon', CurrentStartLink, LegacyStartLink);
  PreserveShortcut('desktopicon', CurrentDesktopLink, LegacyDesktopLink);
end;

function ShortcutAvailable(const Path: String): Boolean;
var
  Attributes: LongWord;
  ErrorCode: Integer;
begin
  Result := False;
  if not SafePath(Path) then
    Exit;
  Attributes := GetAttributes(Path);
  ErrorCode := DLLGetLastError;
  if Attributes = InvalidAttributes then
    Result := (ErrorCode = 2) or (ErrorCode = 3)
  else
    Result := ExistingInstallation and ShortcutMatches(Path, CurrentExePath);
end;

procedure ReleaseLegacyLock;
begin
  if LegacyExecutableLock <> nil then
  begin
    LegacyExecutableLock.Free;
    LegacyExecutableLock := nil;
  end;
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  TargetDir, RegisteredDir, RegisteredUninstaller: String;
begin
  Result := '';
  ReleaseLegacyLock;
  TargetDir := WizardDirValue;
  if not SafePath(TargetDir) then
    Result := 'The selected directory is unsafe.'
  else if ExistingInstallation then
  begin
    if not SamePath(TargetDir, TargetInstallDir) or
       not RegQueryStringValue(HKLM64, UninstallKey, 'Inno Setup: App Path', RegisteredDir) or
       not SamePath(RegisteredDir, PreviousInstallDir) or
       not ReadUninstaller(RegisteredUninstaller) or
       not SamePath(RegisteredUninstaller, PreviousUninstaller) or
       not SafeTree(PreviousInstallDir) or
       (not SamePath(UninstallOwnerDir, PreviousInstallDir) and not SafeTree(UninstallOwnerDir)) then
      Result := 'The existing installation changed or contains unsafe paths. Restart Setup.'
    else if not SamePath(TargetDir, PreviousInstallDir) and not IsEmptyTarget(TargetDir) then
      Result := 'The new Xenon installation directory is occupied. No files will be overwritten.'
    else if InitialLegacyMigration then
    begin
      if not FileExists(LegacyExePath) or
         FileExists(AddBackslash(PreviousInstallDir) + CurrentExecutableName) then
        Result := 'The legacy installation changed while Setup was open.';
    end
    else if not FileExists(AddBackslash(PreviousInstallDir) + CurrentExecutableName) then
      Result := 'The registered Xenon executable is missing.';
  end
  else if not IsEmptyTarget(TargetDir) or RegKeyExists(HKLM64, UninstallKey) then
    Result := 'Choose an empty directory. Setup will not overwrite unregistered files.';

  if Result <> '' then
    Exit;
  if (WizardIsTaskSelected('startmenuicon') and
      not ShortcutAvailable(ExpandConstant(CurrentStartLink))) or
     (WizardIsTaskSelected('desktopicon') and
      not ShortcutAvailable(ExpandConstant(CurrentDesktopLink))) then
  begin
    Result := 'A Xenon shortcut name is occupied by an unrelated or unreadable link.';
    Exit;
  end;

  if HasLegacyMigration and
     ((ShortcutState(ExpandConstant(LegacyStartLink), LegacyExePath) = 3) or
      (ShortcutState(ExpandConstant(LegacyDesktopLink), LegacyExePath) = 3)) then
  begin
    Result := 'An existing legacy shortcut could not be safely inspected.';
    Exit;
  end;

  // A write/exclusive open fails while an executable image is mapped or the
  // file is in use, including other Windows sessions. Keep the lock until
  // commit, so the obsolete app cannot start during installation. No writes
  // are made through this stream. Inno handles normal current-file closure.
  if HasLegacyMigration and FileExists(LegacyExePath) then
  begin
    if not SafePath(LegacyExePath) then
    begin
      Result := 'The legacy Xenon executable is unsafe.';
      Exit;
    end;
    try
      LegacyExecutableLock := TFileStream.Create(LegacyExePath, ExclusiveReadWrite);
    except
      Result := 'Close all old Xenon instances (including other Windows sessions) and retry Setup.';
    end;
  end;
end;

function ShouldSkipPage(PageID: Integer): Boolean;
begin
  // Keep Ready to Install, progress and finish, including cancellation.
  Result := ExistingInstallation and
    ((PageID = wpWelcome) or (PageID = wpSelectDir) or (PageID = wpSelectTasks));
end;

function UpdateReadyMemo(Space, NewLine, MemoUserInfoInfo, MemoDirInfo,
  MemoTypeInfo, MemoComponentsInfo, MemoGroupInfo, MemoTasksInfo: String): String;
begin
  if ExistingInstallation then
  begin
    Result := 'Install location:' + NewLine + Space + WizardDirValue + NewLine + NewLine +
      'Existing shortcut choices will be preserved.';
    if not SamePath(PreviousInstallDir, WizardDirValue) then
      Result := Result + NewLine + NewLine +
        'The old installation will be replaced. Its uninstall records and remaining owned files will be retained for safe cleanup.';
  end
  else
  begin
    Result := MemoDirInfo;
    if MemoTasksInfo <> '' then
      Result := Result + NewLine + NewLine + MemoTasksInfo;
  end;
end;

procedure CurPageChanged(CurPageID: Integer);
begin
  if ExistingInstallation and (CurPageID = wpReady) then
  begin
    WizardForm.PageNameLabel.Caption := 'Ready to update Xenon';
    WizardForm.PageDescriptionLabel.Caption := 'Install Xenon {#AppVersion} over your existing installation.';
    WizardForm.ReadyLabel.Caption := 'Click Install to continue. Your settings and library will be retained.';
  end;
end;

function RemoveLegacyShortcut(const LinkConstant: String): Boolean;
var
  Path: String;
  State: Integer;
begin
  Path := ExpandConstant(LinkConstant);
  State := ShortcutState(Path, LegacyExePath);
  Result := State <> 3;
  if State = 1 then
    Result := DeleteFile(Path);
end;

function VerifyInstalledBundle: Boolean;
var
  Lines: TArrayOfString;
  I: Integer;
  RelativeName, Path: String;
begin
  Result := False;
  try
    WizardForm.StatusLabel.Caption := 'Verifying the installed Xenon files...';
    ExtractTemporaryFile('bundle-verification.txt');
    if not LoadStringsFromFile(ExpandConstant('{tmp}\bundle-verification.txt'), Lines) or
       (GetArrayLength(Lines) = 0) then
      Exit;
    for I := 0 to GetArrayLength(Lines) - 1 do
    begin
      if (Length(Lines[I]) <= 65) or (Lines[I][65] <> '|') then
        Exit;
      RelativeName := Copy(Lines[I], 66, Length(Lines[I]));
      StringChangeEx(RelativeName, '/', '\', True);
      Path := AddBackslash(WizardDirValue) + RelativeName;
      // The inventory is compiled from the verified bundle, not from disk.
      if not SafePath(Path) or not FileExists(Path) or
         (CompareText(GetSHA256OfFile(Path), Copy(Lines[I], 1, 64)) <> 0) then
      begin
        Log('Bundle verification failed: ' + RelativeName);
        Exit;
      end;
    end;
    Result := True;
  except
    Log('Bundle verification failed: ' + GetExceptionMessage);
  end;
end;

function VerifyAssociation(const ProgId: String): Boolean;
var
  Command: String;
begin
  Result := RegQueryStringValue(HKLM64, 'Software\Classes\' + ProgId +
    '\shell\open\command', '', Command) and
    (CompareText(Command, '"' + CurrentExePath + '" --open "%1"') = 0);
end;

function VerifyCommittedInstallation: Boolean;
var
  RegisteredDir, RegisteredUninstaller, PendingUninstaller: String;
begin
  // ssPostInstall follows Inno's file/registry/uninstall-log commit. Do not
  // retire the old executable unless the new location is registered and the
  // exact original uninstaller/log were reused.
  Result := SafePath(CurrentExePath) and FileExists(CurrentExePath) and
    RegQueryStringValue(HKLM64, UninstallKey, 'Inno Setup: App Path', RegisteredDir) and
    SamePath(RegisteredDir, WizardDirValue) and ReadUninstaller(RegisteredUninstaller) and
    SamePath(RegisteredUninstaller, PreviousUninstaller) and
    RegQueryStringValue(HKLM64, MigrationKey, PendingValue, PendingUninstaller) and
    SamePath(PendingUninstaller, PreviousUninstaller) and
    VerifyAssociation('me.oxygen.Xenon122.Torrent') and
    VerifyAssociation('me.oxygen.Xenon122.Magnet') and
    (not WizardIsTaskSelected('startmenuicon') or
      ShortcutMatches(ExpandConstant(CurrentStartLink), CurrentExePath)) and
    (not WizardIsTaskSelected('desktopicon') or
      ShortcutMatches(ExpandConstant(CurrentDesktopLink), CurrentExePath)) and
    VerifyInstalledBundle;
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  Retired: Boolean;
begin
  if (CurStep <> ssPostInstall) or not HasLegacyMigration then
    Exit;
  MigrationIncomplete := True;
  if VerifyCommittedInstallation then
  begin
    Retired := RemoveLegacyShortcut(LegacyStartLink);
    if not RemoveLegacyShortcut(LegacyDesktopLink) then
      Retired := False;
    ReleaseLegacyLock;
    if FileExists(LegacyExePath) then
      if not SafePath(LegacyExePath) or not DeleteFile(LegacyExePath) then
        Retired := False;
    if Retired then
      MigrationIncomplete := not RegDeleteValue(HKLM64, MigrationKey, PendingValue);
  end;
  ReleaseLegacyLock;
  if MigrationIncomplete then
    SuppressibleMsgBox('Xenon installation could not finish retiring the old installation. ' +
      'Do not launch the old executable or run the old uninstaller. Close Xenon and retry Setup. ' +
      'Your application data has not been changed.', mbError, MB_OK, IDOK);
end;

function CanLaunchInstalledApp: Boolean;
begin
  Result := not MigrationIncomplete;
end;

function GetCustomSetupExitCode: Integer;
begin
  Result := 0;
  if MigrationIncomplete then
    Result := 20;
end;

procedure DeinitializeSetup;
begin
  // Cancellation/failure before commit leaves the original application intact.
  ReleaseLegacyLock;
end;
