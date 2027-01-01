#ifdef RoutingPreview
#define Product "BoardPhase Design Studio Preview"
#define Identity "BoardPhase.Desktop.DesignStudioPreview"
#define Version "2.2.0-preview"
#else
#define Product "BoardPhase"
#define Identity "BoardPhase.Desktop"
#define Version "2.2.0"
#endif
[Setup]
AppId={#Identity}
AppName={#Product}
AppVersion={#Version}
AppPublisher=Gray2006
AppPublisherURL=https://github.com/Gray2006/board-phase
DefaultDirName={localappdata}\Programs\{#Product}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\..\dist
OutputBaseFilename=BoardPhase-{#Version}-windows-x64
Compression=lzma2/fast
SolidCompression=yes
UninstallDisplayIcon={app}\BoardPhase.exe
WizardStyle=modern
SetupIconFile=..\..\assets\brand\project-icon.ico

[Files]
Source: "..\..\dist\BoardPhase\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion

[Icons]
Name: "{autoprograms}\{#Product}"; Filename: "{app}\BoardPhase.exe"; IconFilename: "{app}\BoardPhase.exe"
Name: "{autodesktop}\{#Product}"; Filename: "{app}\BoardPhase.exe"; IconFilename: "{app}\BoardPhase.exe"

[Run]
Filename: "{app}\BoardPhase.exe"; Description: "Open BoardPhase"; Flags: postinstall nowait skipifsilent
