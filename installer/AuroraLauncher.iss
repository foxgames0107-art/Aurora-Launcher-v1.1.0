; Установщик Aurora Launcher (Inno Setup 6). Собирается из build-installer.bat или GitHub Actions.
; Файл сохранён в UTF-8 с BOM: иначе русский текст в установщике превратится в кракозябры.
#ifndef MyAppVersion
  #define MyAppVersion "1.0.0"
#endif
#define MyAppName "Aurora Launcher"
#define MyAppExe "AuroraLauncher.exe"

[Setup]
AppId={{B7D2C9A1-4E3F-4A56-9C18-7F0AE5D2B3C4}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher=Aurora
; Страница «Куда установить» показывается: можно выбрать любой диск и папку (по умолчанию %LOCALAPPDATA%\Programs).
DefaultDirName={autopf}\{#MyAppName}
DisableDirPage=no
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
; Язык спрашивается при каждом запуске установщика.
ShowLanguageDialog=yes
UsePreviousLanguage=no
; Ставится для текущего пользователя без администратора; в диалоге можно выбрать «для всех пользователей».
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
OutputDir=..\installer_out
OutputBaseFilename=AuroraLauncher-Setup-{#MyAppVersion}
SetupIconFile=..\assets\icon.ico
LicenseFile=..\TERMS.txt
UninstallDisplayIcon={app}\{#MyAppExe}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
ArchitecturesInstallIn64BitMode=x64compatible
CloseApplications=yes

[Languages]
Name: "russian"; MessagesFile: "compiler:Languages\Russian.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"

[CustomMessages]
russian.AddTasks=Дополнительно:
russian.DesktopIcon=Создать ярлык на рабочем столе
russian.StartupTask=Запускать вместе с Windows (оверлей будет работать сразу после входа)
russian.RunApp=Запустить Aurora Launcher
english.AddTasks=Additional tasks:
english.DesktopIcon=Create a desktop shortcut
english.StartupTask=Start with Windows (so the overlay works right after sign-in)
english.RunApp=Launch Aurora Launcher

[Tasks]
; ярлык на рабочем столе отмечен по умолчанию
Name: "desktopicon"; Description: "{cm:DesktopIcon}"; GroupDescription: "{cm:AddTasks}"
Name: "startup"; Description: "{cm:StartupTask}"; GroupDescription: "{cm:AddTasks}"; Flags: unchecked

[Files]
Source: "..\dist\AuroraLauncher\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\{#MyAppName}"; Filename: "{app}\{#MyAppExe}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExe}"; Tasks: desktopicon
Name: "{userstartup}\{#MyAppName}"; Filename: "{app}\{#MyAppExe}"; Parameters: "--minimized"; Tasks: startup

; Настройки, скрипты и кэш (%APPDATA%\AuroraLauncher, %TEMP%\AuroraLauncher) при удалении не трогаем.
[Run]
Filename: "{app}\{#MyAppExe}"; Description: "{cm:RunApp}"; Flags: nowait postinstall skipifsilent

[Code]
// Язык, выбранный в установщике, становится языком программы при первом запуске.
procedure CurStepChanged(CurStep: TSetupStep);
var
  Dir: String;
begin
  if CurStep = ssPostInstall then
  begin
    Dir := ExpandConstant('{userappdata}\AuroraLauncher');
    ForceDirectories(Dir);
    SaveStringToFile(Dir + '\lang.txt', ActiveLanguage, False);
  end;
end;
