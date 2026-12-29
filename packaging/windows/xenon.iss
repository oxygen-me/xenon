#ifndef AppDisplayName
  #error "AppDisplayName is required; use build_windows.py."
#endif
; Compile with packaging/windows/build_windows.py installer.
#ifndef AppVersion
  #error "AppVersion is required; use build_windows.py."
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
AppPublisherURL=https://github.com/oxygen-me/xenon-122
AppSupportURL=https://github.com/oxygen-me/xenon-122/issues
AppUpdatesURL=https://github.com/oxygen-me/xenon-122/releases
VersionInfoVersion={#FileVersion}
VersionInfoTextVersion={#AppVersion}
DefaultDirName={autopf}\xenon-122
DefaultGroupName=xenon-122
DisableProgramGroupPage=yes
PrivilegesRequired=admin
ArchitecturesAllowed=x64os
ArchitecturesInstallIn64BitMode=x64os
MinVersion=10.0.17763
UninstallDisplayIcon={app}\xenon-122.exe
OutputDir={#InstallerDir}
OutputBaseFilename=xenon-122-{#AppVersion}-win-x64-setup
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes
RestartApplications=no
ChangesAssociations=yes
#ifdef AppIcon
SetupIconFile={#AppIcon}
#endif

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Additional shortcuts:"; Flags: unchecked

[Files]
Source: "{#BundleDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
; Keep existing shortcut paths until the tested executable/shortcut migration.
Name: "{autoprograms}\xenon-122"; Filename: "{app}\xenon-122.exe"; WorkingDir: "{app}"
Name: "{autodesktop}\xenon-122"; Filename: "{app}\xenon-122.exe"; WorkingDir: "{app}"; Tasks: desktopicon

[Run]
Filename: "{app}\xenon-122.exe"; Description: "Launch {#AppDisplayName}"; WorkingDir: "{app}"; Flags: nowait postinstall skipifsilent unchecked runasoriginaluser

[Registry]
; Advertise both handlers to Windows Default Apps without setting the shared
; .torrent default, the magnet default, or any user's protected UserChoice.
Root: HKLM; Subkey: "Software\Classes\me.oxygen.Xenon122.Torrent"; ValueType: string; ValueName: ""; ValueData: "Torrent file"; Flags: uninsdeletekey
Root: HKLM; Subkey: "Software\Classes\me.oxygen.Xenon122.Torrent\DefaultIcon"; ValueType: string; ValueName: ""; ValueData: """{app}\xenon-122.exe"",0"
Root: HKLM; Subkey: "Software\Classes\me.oxygen.Xenon122.Torrent\shell\open\command"; ValueType: string; ValueName: ""; ValueData: """{app}\xenon-122.exe"" --open ""%1"""
Root: HKLM; Subkey: "Software\Classes\.torrent\OpenWithProgids"; ValueType: string; ValueName: "me.oxygen.Xenon122.Torrent"; ValueData: ""; Flags: uninsdeletevalue
Root: HKLM; Subkey: "Software\Classes\me.oxygen.Xenon122.Magnet"; ValueType: string; ValueName: ""; ValueData: "URL:Magnet link"; Flags: uninsdeletekey
Root: HKLM; Subkey: "Software\Classes\me.oxygen.Xenon122.Magnet"; ValueType: string; ValueName: "URL Protocol"; ValueData: ""
Root: HKLM; Subkey: "Software\Classes\me.oxygen.Xenon122.Magnet\DefaultIcon"; ValueType: string; ValueName: ""; ValueData: """{app}\xenon-122.exe"",0"
Root: HKLM; Subkey: "Software\Classes\me.oxygen.Xenon122.Magnet\shell\open\command"; ValueType: string; ValueName: ""; ValueData: """{app}\xenon-122.exe"" --open ""%1"""
Root: HKLM; Subkey: "Software\oxygen-me\xenon-122\Capabilities"; ValueType: string; ValueName: "ApplicationName"; ValueData: "{#AppDisplayName}"; Flags: uninsdeletekey
Root: HKLM; Subkey: "Software\oxygen-me\xenon-122\Capabilities"; ValueType: string; ValueName: "ApplicationDescription"; ValueData: "Xenon media and torrent manager"
Root: HKLM; Subkey: "Software\oxygen-me\xenon-122\Capabilities\FileAssociations"; ValueType: string; ValueName: ".torrent"; ValueData: "me.oxygen.Xenon122.Torrent"
Root: HKLM; Subkey: "Software\oxygen-me\xenon-122\Capabilities\URLAssociations"; ValueType: string; ValueName: "magnet"; ValueData: "me.oxygen.Xenon122.Magnet"
Root: HKLM; Subkey: "Software\RegisteredApplications"; ValueType: string; ValueName: "xenon-122"; ValueData: "Software\oxygen-me\xenon-122\Capabilities"; Flags: uninsdeletevalue
; No deletion of settings, library, torrent state, or managed dependency data.
