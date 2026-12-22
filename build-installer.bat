@echo off
REM ============================================================
REM  Delaem ustanovshchik: installer_out\AuroraLauncher-Setup-<versiya>.exe
REM  Nuzhen Inno Setup 6:  winget install JRSoftware.InnoSetup
REM  Versiya:  build-installer.bat 1.2.0
REM ============================================================
setlocal
cd /d "%~dp0"
set "VER=%~1"
if "%VER%"=="" set "VER=1.0.0"
set "PY=python"
where py >nul 2>nul && set "PY=py"

echo [1/3] Zavisimosti...
%PY% -m pip install --user -r requirements.txt pyinstaller
set "EXTRA="
%PY% -c "import winsdk" >nul 2>nul && set "EXTRA=--collect-all winsdk"

echo [2/3] Sobiraem papku dist\AuroraLauncher (onedir: zapuskaetsya bystree, chem one-file)...
%PY% -m PyInstaller --noconfirm --clean --onedir --windowed --name AuroraLauncher ^
    --icon assets\icon.ico --add-data "assets;assets" --add-data "examples;examples" --add-data "TERMS.txt;." --hidden-import winreg --hidden-import ctypes.wintypes %EXTRA% launcher.py
if not exist dist\AuroraLauncher\AuroraLauncher.exe ( echo [ERROR] PyInstaller ne sobral exe & pause & exit /b 1 )

echo [3/3] Inno Setup...
set "ISCC=%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe"
if not exist "%ISCC%" set "ISCC=%ProgramFiles%\Inno Setup 6\ISCC.exe"
if not exist "%ISCC%" set "ISCC=%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe"
if not exist "%ISCC%" ( echo [ERROR] Inno Setup 6 ne nayden. Ustanovi: winget install JRSoftware.InnoSetup & pause & exit /b 1 )
"%ISCC%" /DMyAppVersion=%VER% installer\AuroraLauncher.iss

if exist installer_out\AuroraLauncher-Setup-%VER%.exe (
    echo.
    echo GOTOVO: %cd%\installer_out\AuroraLauncher-Setup-%VER%.exe
) else (
    echo [ERROR] Ustanovshchik ne sobralsya.
)
pause
endlocal
