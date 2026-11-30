[Setup]
AppId={{8F3A1D42-9C7B-4E12-A540-9B2D3E7C1A11}
AppName=Prism Player
AppVersion=1.3
AppPublisher=Rypeh
DefaultDirName={autopf}\Prism Player
DefaultGroupName=Prism Player
DisableProgramGroupPage=no
AllowNoIcons=yes
OutputDir=Output
OutputBaseFilename=PrismPlayer_Setup_v1.3
SetupIconFile=icon.ico
UninstallDisplayIcon={app}\PrismPlayer.exe
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
PrivilegesRequired=lowest

[Languages]
Name: "russian"; MessagesFile: "compiler:Languages\Russian.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
Source: "dist\PrismPlayer\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\Prism Player"; Filename: "{app}\PrismPlayer.exe"
Name: "{group}\{cm:UninstallProgram,Prism Player}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\Prism Player"; Filename: "{app}\PrismPlayer.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\PrismPlayer.exe"; Description: "{cm:LaunchProgram,Prism Player}"; Flags: nowait postinstall skipifsilent