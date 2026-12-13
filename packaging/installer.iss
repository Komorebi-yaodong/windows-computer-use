#define AppVersion "0.6.0"
#ifndef AppSource
  #define AppSource "..\dist\WindowsComputerUse"
#endif
[Setup]
AppId={{A4989BCB-7216-4A88-80AC-923ABFD5A573}
AppName=Windows Computer Use
AppVersion={#AppVersion}
DefaultDirName={localappdata}\Programs\WindowsComputerUse
DefaultGroupName=Windows Computer Use
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
OutputDir=..\dist
OutputBaseFilename=WindowsComputerUse-Setup-{#AppVersion}-x64
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
UninstallDisplayIcon={app}\WindowsComputerUse.exe
SetupIconFile=..\build\desktop.ico
LicenseFile=..\LICENSE
CloseApplications=yes
RestartApplications=no
DisableProgramGroupPage=yes

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"
Name: "chinesesimp"; MessagesFile: "languages\ChineseSimplified.isl"

[Types]
Name: "custom"; Description: "Choose clients / 选择接入客户端"; Flags: iscustom

[Components]
Name: "core"; Description: "Desktop service and tray / 桌面服务与系统托盘"; Types: custom; Flags: fixed
Name: "antigravity"; Description: "Connect Antigravity / 接入反重力"
Name: "workbuddy"; Description: "Connect WorkBuddy / 接入 WorkBuddy"
Name: "dsh"; Description: "Connect DeepSeek Harness / 接入 DSH"

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut / 创建桌面快捷方式"
Name: "autostart"; Description: "Start at Windows sign-in / 登录 Windows 后启动"; Flags: unchecked

[Files]
Source: "{#AppSource}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\Windows Computer Use"; Filename: "{app}\WindowsComputerUse.exe"
Name: "{group}\Client settings"; Filename: "{app}\WindowsComputerUse.exe"; Parameters: "--configure"
Name: "{autodesktop}\Windows Computer Use"; Filename: "{app}\WindowsComputerUse.exe"; Tasks: desktopicon
Name: "{userstartup}\Windows Computer Use"; Filename: "{app}\WindowsComputerUse.exe"; Tasks: autostart

[Run]
Filename: "{app}\WindowsComputerUse.exe"; Description: "Start Windows Computer Use / 启动桌面服务"; Flags: nowait postinstall skipifsilent

[UninstallRun]
Filename: "{app}\WinCuMcp.exe"; Parameters: "--browser-remove chrome"; Flags: runhidden waituntilterminated; RunOnceId: "RemoveChromeHost"
Filename: "{app}\WinCuMcp.exe"; Parameters: "--browser-remove edge"; Flags: runhidden waituntilterminated; RunOnceId: "RemoveEdgeHost"
Filename: "{app}\WinCuMcp.exe"; Parameters: "--control shutdown"; Flags: runhidden waituntilterminated; RunOnceId: "StopService"
Filename: "{app}\WinCuMcp.exe"; Parameters: "--remove-integrations"; Flags: runhidden waituntilterminated; RunOnceId: "RemoveIntegrations"

[Code]
procedure InitializeWizard;
var Selections: String;
begin
  Selections := 'core';
  if DirExists(GetEnv('USERPROFILE') + '\.gemini') then Selections := Selections + ',antigravity';
  if DirExists(GetEnv('USERPROFILE') + '\.workbuddy-ai') or DirExists(GetEnv('USERPROFILE') + '\.workbuddy') then Selections := Selections + ',workbuddy';
  if DirExists(GetEnv('USERPROFILE') + '\.dsh') or DirExists(GetEnv('DSH_HOME')) then Selections := Selections + ',dsh';
  { Explicit /COMPONENTS is respected for unattended installation. }
  if (ExpandConstant('{param:COMPONENTS|}') = '') and
     not RegKeyExists(HKCU, 'Software\Microsoft\Windows\CurrentVersion\Uninstall\{A4989BCB-7216-4A88-80AC-923ABFD5A573}_is1') then
    WizardSelectComponents(Selections);
end;

procedure CurStepChanged(CurStep: TSetupStep);
var Clients: String; ResultCode: Integer;
begin
  if CurStep = ssPostInstall then begin
    Clients := '';
    if WizardIsComponentSelected('antigravity') then Clients := Clients + 'antigravity,';
    if WizardIsComponentSelected('workbuddy') then Clients := Clients + 'workbuddy,';
    if WizardIsComponentSelected('dsh') then Clients := Clients + 'dsh,';
    if not Exec(ExpandConstant('{app}\WinCuMcp.exe'), '--install-clients "' + Clients + '"', '', SW_HIDE, ewWaitUntilTerminated, ResultCode) or (ResultCode <> 0) then
      if not WizardSilent then MsgBox('Client configuration was preserved because automatic integration could not complete. Open Client settings from the tray to select the correct paths, or use the exported configs. / 自动接入未完成，原配置已保留。请从托盘打开接入设置，或使用导出的配置。', mbInformation, MB_OK);
  end;
end;
