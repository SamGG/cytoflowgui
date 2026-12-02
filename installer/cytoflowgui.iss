; Inno Setup script of the cytoflowgui installer. Compiled by build_installer.ps1, which defines
;   AppVersion  version of the application (0.12.0)
;   StageDir    folder holding python\ : the embeddable Python with the application installed in it
;   OutDir      folder that receives cytoflowgui-<version>-setup.exe
; The installation is per user (no administrator rights), so the in-app updater, which runs
; "python -m pip install --upgrade <wheel>" in this folder, can write to it.

#ifndef AppVersion
  #error AppVersion is not defined: compile with build_installer.ps1
#endif

[Setup]
AppId={{B6E3F2A4-7C1D-4E58-9A32-5D0C8F41E7A9}
AppName=cytoflowgui
AppVersion={#AppVersion}
AppPublisher=SamGG
AppPublisherURL=https://github.com/SamGG/cytoflowgui
DefaultDirName={localappdata}\Programs\cytoflowgui
DefaultGroupName=cytoflowgui
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
LicenseFile=..\LICENSE
OutputDir={#OutDir}
OutputBaseFilename=cytoflowgui-{#AppVersion}-setup
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
UninstallDisplayName=cytoflowgui
CloseApplications=yes
RestartApplications=no

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; Flags: unchecked

[InstallDelete]
; a reinstall replaces the whole environment, so that no file of an older version stays behind
Type: filesandordirs; Name: "{app}\python"

[Files]
Source: "{#StageDir}\python\*"; DestDir: "{app}\python"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\cytoflowgui"; Filename: "{app}\python\pythonw.exe"; Parameters: "-m cytoflowgui"; WorkingDir: "{userdocs}"; Comment: "Flow cytometry analysis tools"
Name: "{autodesktop}\cytoflowgui"; Filename: "{app}\python\pythonw.exe"; Parameters: "-m cytoflowgui"; WorkingDir: "{userdocs}"; Tasks: desktopicon

[Run]
Filename: "{app}\python\pythonw.exe"; Parameters: "-m cytoflowgui"; WorkingDir: "{userdocs}"; Description: "Start cytoflowgui"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
; files added by pip (updates) and __pycache__ are not known to the uninstaller
; the data of the user (%LOCALAPPDATA%\cytoflowgui: settings, plugins) and the workspaces are kept
Type: filesandordirs; Name: "{app}"
