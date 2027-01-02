#define Product "BoardPhase Preview"
[Setup]
AppId=Gray2006.BoardPhase.Runtime11
AppName={#Product}
AppVersion=2.2.0
AppPublisher=Gray2006
DefaultDirName={localappdata}\Programs\{#Product}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=Output
OutputBaseFilename=BoardPhase-2.2.0-preview-windows-x64
Compression=zip/1
SolidCompression=no
UninstallDisplayIcon={app}\project.ico
WizardStyle=modern
SetupIconFile=payload\project.ico
[Languages]
Name: "chinese"; MessagesFile: "compiler:Languages\ChineseSimplified.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"
[InstallDelete]
Type: filesandordirs; Name: "{app}\Lib\site-packages\agh_gestalt-5.14.0.dist-info"
[Files]
Source: "payload\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion
[Icons]
Name: "{autoprograms}\{#Product}"; Filename: "{app}\pythonw.exe"; Parameters: "-IB -X utf8 ""{app}\start.py"""; IconFilename: "{app}\project.ico"; WorkingDir: "{userdocs}"
Name: "{autodesktop}\{#Product}"; Filename: "{app}\pythonw.exe"; Parameters: "-IB -X utf8 ""{app}\start.py"""; IconFilename: "{app}\project.ico"; WorkingDir: "{userdocs}"
[Run]
Filename: "{app}\pythonw.exe"; Parameters: "-IB -X utf8 ""{app}\start.py"""; WorkingDir: "{userdocs}"; Description: "{cm:LaunchProgram,BoardPhase}"; Flags: postinstall nowait skipifsilent
