; Inno Setup script for yoraito-sync
; Build: iscc packaging/yoraito-sync.iss

[Setup]
AppName=Yoraito Sync
AppVersion=0.1.0
AppPublisher=Yoraito
AppURL=https://yoraito.ai
DefaultDirName={autopf}\Yoraito Sync
DefaultGroupName=Yoraito Sync
OutputDir=dist
OutputBaseFilename=yoraito-sync-setup
Compression=lzma2
SolidCompression=yes
ArchitecturesAllowed=x64
ArchitecturesInstallIn64BitMode=x64
PrivilegesRequired=lowest
UninstallDisplayIcon={app}\yoraito-sync.exe

[Files]
Source: "dist\yoraito-sync.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "packaging\README.txt"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{group}\Yoraito Sync"; Filename: "{app}\yoraito-sync.exe"
Name: "{group}\Uninstall Yoraito Sync"; Filename: "{uninstallexe}"
Name: "{autodesktop}\Yoraito Sync"; Filename: "{app}\yoraito-sync.exe"; Tasks: desktopicon

[Tasks]
Name: "desktopicon"; Description: "Create a &desktop shortcut"; GroupDescription: "Additional icons:"
Name: "startup"; Description: "Start Yoraito Sync on Windows boot"; GroupDescription: "Startup:"

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "YoraitoSync"; ValueData: """{app}\yoraito-sync.exe"""; Flags: uninsdeletevalue; Tasks: startup

[Run]
Filename: "{app}\yoraito-sync.exe"; Description: "Launch Yoraito Sync"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
Type: filesandordirs; Name: "{userappdata}\Yoraito"
