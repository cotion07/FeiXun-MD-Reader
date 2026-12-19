; 飞迅 MD 阅读器 Inno Setup 6 全中文安装脚本（支持安装时勾选文件格式关联）
#define MyAppName "飞迅 MD 阅读器"
#define MyAppVersion "1.2.0"
#define MyAppPublisher "飞迅软件"
#define MyAppExeName "飞迅MD阅读器.exe"
#define MyProgId "FeiXunMDReader.Document"
#define MyRegName "FeiXunMDReader"

[Setup]
AppId={{8F9D4A1C-3E5B-4B7E-9A12-6C5D4E8F1A23}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
DefaultDirName={autopf}\飞迅MD阅读器
DefaultGroupName={#MyAppName}
AllowNoIcons=yes
PrivilegesRequired=lowest
OutputDir=..
OutputBaseFilename=飞迅MD阅读器_安装程序
SetupIconFile=..\assets\app_icon.ico
UninstallDisplayIcon={app}\{#MyAppExeName}
Compression=lzma2/max
SolidCompression=yes
ChangesAssociations=yes
WizardStyle=modern
DisableWelcomePage=no
DisableProgramGroupPage=yes

[Languages]
Name: "chinesesimp"; MessagesFile: "ChineseSimplified.isl"

[Tasks]
Name: "desktopicon"; Description: "创建桌面快捷方式(&D)"; GroupDescription: "快捷方式："
Name: "assoc_md"; Description: "关联 .md 文件（双击直接用飞迅 MD 阅读器打开）"; GroupDescription: "文件格式关联："
Name: "assoc_markdown"; Description: "关联 .markdown 文件"; GroupDescription: "文件格式关联："
Name: "assoc_mdown"; Description: "关联 .mdown 文件"; GroupDescription: "文件格式关联："
Name: "assoc_mkd"; Description: "关联 .mkd 文件"; GroupDescription: "文件格式关联："
Name: "assoc_txt"; Description: "关联 .txt 纯文本文件"; GroupDescription: "文件格式关联："; Flags: unchecked

[Files]
Source: "..\{#MyAppExeName}"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\文件说明与使用指南.md"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\docs\01-欢迎使用飞迅MD阅读器.md"; DestDir: "{app}\docs"; Flags: ignoreversion onlyifdoesntexist

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; IconFilename: "{app}\{#MyAppExeName}"
Name: "{group}\卸载 {#MyAppName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; IconFilename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Registry]
; ProgID 与应用能力注册（支持 Windows 默认应用列表）
Root: HKCU; Subkey: "Software\Classes\{#MyProgId}"; ValueType: string; ValueName: ""; ValueData: "Markdown 文档（飞迅 MD 阅读器）"; Flags: uninsdeletekey
Root: HKCU; Subkey: "Software\Classes\{#MyProgId}\DefaultIcon"; ValueType: string; ValueName: ""; ValueData: """{app}\{#MyAppExeName}"",0"
Root: HKCU; Subkey: "Software\Classes\{#MyProgId}\shell\open"; ValueType: string; ValueName: ""; ValueData: "使用飞迅 MD 阅读器打开"
Root: HKCU; Subkey: "Software\Classes\{#MyProgId}\shell\open\command"; ValueType: string; ValueName: ""; ValueData: """{app}\{#MyAppExeName}"" ""%1"""

Root: HKCU; Subkey: "Software\{#MyRegName}\Capabilities"; ValueType: string; ValueName: "ApplicationName"; ValueData: "{#MyAppName}"; Flags: uninsdeletekey
Root: HKCU; Subkey: "Software\{#MyRegName}\Capabilities"; ValueType: string; ValueName: "ApplicationDescription"; ValueData: "仿飞书云文档风格的轻量 Markdown 阅读与编辑工具"
Root: HKCU; Subkey: "Software\RegisteredApplications"; ValueType: string; ValueName: "{#MyRegName}"; ValueData: "Software\{#MyRegName}\Capabilities"; Flags: uninsdeletevalue

; 按安装向导勾选关联各格式
Root: HKCU; Subkey: "Software\Classes\.md"; ValueType: string; ValueName: ""; ValueData: "{#MyProgId}"; Flags: uninsdeletevalue uninsdeletekeyifempty; Tasks: assoc_md
Root: HKCU; Subkey: "Software\Classes\.md\OpenWithProgids"; ValueType: none; ValueName: "{#MyProgId}"; Flags: uninsdeletevalue uninsdeletekeyifempty; Tasks: assoc_md
Root: HKCU; Subkey: "Software\{#MyRegName}\Capabilities\FileAssociations"; ValueType: string; ValueName: ".md"; ValueData: "{#MyProgId}"; Flags: uninsdeletevalue; Tasks: assoc_md

Root: HKCU; Subkey: "Software\Classes\.markdown"; ValueType: string; ValueName: ""; ValueData: "{#MyProgId}"; Flags: uninsdeletevalue uninsdeletekeyifempty; Tasks: assoc_markdown
Root: HKCU; Subkey: "Software\Classes\.markdown\OpenWithProgids"; ValueType: none; ValueName: "{#MyProgId}"; Flags: uninsdeletevalue uninsdeletekeyifempty; Tasks: assoc_markdown
Root: HKCU; Subkey: "Software\{#MyRegName}\Capabilities\FileAssociations"; ValueType: string; ValueName: ".markdown"; ValueData: "{#MyProgId}"; Flags: uninsdeletevalue; Tasks: assoc_markdown

Root: HKCU; Subkey: "Software\Classes\.mdown"; ValueType: string; ValueName: ""; ValueData: "{#MyProgId}"; Flags: uninsdeletevalue uninsdeletekeyifempty; Tasks: assoc_mdown
Root: HKCU; Subkey: "Software\Classes\.mdown\OpenWithProgids"; ValueType: none; ValueName: "{#MyProgId}"; Flags: uninsdeletevalue uninsdeletekeyifempty; Tasks: assoc_mdown
Root: HKCU; Subkey: "Software\{#MyRegName}\Capabilities\FileAssociations"; ValueType: string; ValueName: ".mdown"; ValueData: "{#MyProgId}"; Flags: uninsdeletevalue; Tasks: assoc_mdown

Root: HKCU; Subkey: "Software\Classes\.mkd"; ValueType: string; ValueName: ""; ValueData: "{#MyProgId}"; Flags: uninsdeletevalue uninsdeletekeyifempty; Tasks: assoc_mkd
Root: HKCU; Subkey: "Software\Classes\.mkd\OpenWithProgids"; ValueType: none; ValueName: "{#MyProgId}"; Flags: uninsdeletevalue uninsdeletekeyifempty; Tasks: assoc_mkd
Root: HKCU; Subkey: "Software\{#MyRegName}\Capabilities\FileAssociations"; ValueType: string; ValueName: ".mkd"; ValueData: "{#MyProgId}"; Flags: uninsdeletevalue; Tasks: assoc_mkd

Root: HKCU; Subkey: "Software\Classes\.txt"; ValueType: string; ValueName: ""; ValueData: "{#MyProgId}"; Flags: uninsdeletevalue uninsdeletekeyifempty; Tasks: assoc_txt
Root: HKCU; Subkey: "Software\Classes\.txt\OpenWithProgids"; ValueType: none; ValueName: "{#MyProgId}"; Flags: uninsdeletevalue uninsdeletekeyifempty; Tasks: assoc_txt
Root: HKCU; Subkey: "Software\{#MyRegName}\Capabilities\FileAssociations"; ValueType: string; ValueName: ".txt"; ValueData: "{#MyProgId}"; Flags: uninsdeletevalue; Tasks: assoc_txt

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "立即运行 {#MyAppName}"; Flags: nowait postinstall skipifsilent
