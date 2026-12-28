[Setup]
AppId=BoardPhase.Desktop
AppName=BoardPhase
AppVersion=2.0.0
AppPublisher=Gray2006
AppPublisherURL=https://github.com/Gray2006/board-phase
DefaultDirName={localappdata}\Programs\BoardPhase
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\..\dist
OutputBaseFilename=BoardPhase-2.0.0-windows-x64
Compression=lzma2/fast
SolidCompression=yes
UninstallDisplayIcon={app}\BoardPhase.exe
WizardStyle=modern

[Files]
Source: "..\..\dist\BoardPhase\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion

[Icons]
Name: "{autoprograms}\BoardPhase"; Filename: "{app}\BoardPhase.exe"
Name: "{autodesktop}\BoardPhase"; Filename: "{app}\BoardPhase.exe"

[Run]
Filename: "{app}\BoardPhase.exe"; Description: "Open BoardPhase"; Flags: postinstall nowait skipifsilent
