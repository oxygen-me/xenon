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
Source: "{#BundleDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\Xenon"; Filename: "{app}\{#AppExecutableName}.exe"; WorkingDir: "{app}"; Tasks: startmenuicon
Name: "{autodesktop}\Xenon"; Filename: "{app}\{#AppExecutableName}.exe"; WorkingDir: "{app}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#AppExecutableName}.exe"; Description: "Launch {#AppDisplayName}"; WorkingDir: "{app}"; Flags: nowait postinstall skipifsilent unchecked runasoriginaluser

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
; No deletion of settings, library, torrent state, or managed dependency data.

[Code]
const
  UninstallKey = 'Software\Microsoft\Windows\CurrentVersion\Uninstall\me.oxygen.xenon-122_is1';
  LegacyExecutableName = 'xenon-122.exe';
  CurrentExecutableName = '{#AppExecutableName}.exe';

var
  ExistingInstallation: Boolean;
  PreviousInstallDir: String;

// INTERMEDIATE DEVELOPMENT GATE: The canonical bundle and fresh-install
// targets are ready, but legacy relocation/retirement is a separate batch.
// Refuse legacy or ambiguous registered installs rather than overwrite them
// or create a parallel installed application.
function InitializeSetup: Boolean;
begin
  Result := False;
  ExistingInstallation := False;
  PreviousInstallDir := '';
  if RegKeyExists(HKLM64, UninstallKey) then
  begin
    if not RegQueryStringValue(HKLM64, UninstallKey, 'Inno Setup: App Path', PreviousInstallDir) then
    begin
      SuppressibleMsgBox('The existing Xenon installation record is incomplete. No files were changed.',
        mbError, MB_OK, IDOK);
      Exit;
    end;
    if (PreviousInstallDir = '') or
       FileExists(AddBackslash(PreviousInstallDir) + LegacyExecutableName) or
       not FileExists(AddBackslash(PreviousInstallDir) + CurrentExecutableName) then
    begin
      SuppressibleMsgBox('This development installer cannot migrate the existing Xenon installation yet. No files were changed.',
        mbError, MB_OK, IDOK);
      Exit;
    end;
    ExistingInstallation := True;
  end
  else if FileExists(ExpandConstant('{autopf}\xenon-122\') + LegacyExecutableName) then
  begin
    SuppressibleMsgBox('An unregistered legacy Xenon installation was found. No files were changed.',
      mbError, MB_OK, IDOK);
    Exit;
  end;
  Result := True;
end;

procedure PreserveShortcut(TaskName, ShortcutPath: String);
begin
  if FileExists(ExpandConstant(ShortcutPath)) then
    WizardSelectTasks(TaskName)
  else
    WizardSelectTasks('!' + TaskName);
end;

procedure InitializeWizard;
begin
  if not ExistingInstallation then
    Exit;

  // Ordinary canonical upgrades retain the selected directory and choices.
  WizardForm.DirEdit.Text := PreviousInstallDir;
  PreserveShortcut('startmenuicon', '{autoprograms}\Xenon.lnk');
  PreserveShortcut('desktopicon', '{autodesktop}\Xenon.lnk');
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  TargetDir: String;
begin
  Result := '';
  TargetDir := AddBackslash(WizardDirValue);
  if ExistingInstallation and
     (CompareText(TargetDir, AddBackslash(PreviousInstallDir)) <> 0) then
    Result := 'An existing installation cannot change location in this development build.'
  else if FileExists(TargetDir + LegacyExecutableName) then
    Result := 'The selected directory contains a legacy Xenon executable. Migration is not enabled in this development build.'
  else if not ExistingInstallation and FileExists(TargetDir + CurrentExecutableName) then
    Result := 'The selected directory contains an unregistered Xenon executable. Choose another directory.';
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
