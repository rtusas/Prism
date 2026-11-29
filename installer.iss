[Setup]
AppName=Prism Player
AppVersion=1.0
AppPublisher=Rypeh
DefaultDirName={autopf}\Prism Player
DefaultGroupName=Prism Player
OutputBaseFilename=PrismPlayer_Setup
SetupIconFile=icon.ico
UninstallDisplayIcon={app}\PrismPlayer.exe
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
PrivilegesRequired=lowest

[Languages]
Name: "russian"; MessagesFile: "compiler:Languages\Russian.isl"

[Files]
Source: "dist\PrismPlayer\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\Prism Player"; Filename: "{app}\PrismPlayer.exe"
Name: "{autodesktop}\Prism Player"; Filename: "{app}\PrismPlayer.exe"

[Run]
Filename: "{app}\PrismPlayer.exe"; Description: "Запустить Prism Player"; Flags: nowait postinstall skipifsilent