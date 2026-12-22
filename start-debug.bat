@echo off
REM ============================================================
REM  Aurora Launcher (Python+Qt) - avtoustenovka i zapusk
REM  Vse soobshcheniya ASCII, chtoby cmd.exe nelomalsya v lyuboy kodirowke
REM ============================================================
setlocal enabledelayedexpansion
cd /d "%~dp0"

set "PY="
for %%C in (py python python3) do (
    if not defined PY (
        where %%C >nul 2>nul
        if not errorlevel 1 (
            %%C -c "import sys" >nul 2>nul
            if not errorlevel 1 set "PY=%%C"
        )
    )
)

if not defined PY (
    echo [ERROR] Python ne naiden v PATH.
    echo         Skachai s python.org i POSTAV GALOCHKU "Add python.exe to PATH".
    echo         Posle etogo zakroy i otkroy etot fail zanovo.
    pause
    exit /b 1
)

for /f "delims=" %%V in ('%PY% -c "import sys;print(sys.version.split()[0])"') do set "PV=%%V"
echo [OK] Python %PV%  ^(%PY%^)

if not exist launcher.py (
    echo [ERROR] launcher.py ne ryadom s etim failom. Raspakuy VES arhiv, a ne otdelnyy fail.
    pause
    exit /b 1
)

%PY% -c "import PySide6" >nul 2>nul
if errorlevel 1 (
    echo [SETUP] Stavlyu PySide6 - odna biblioteka, ~1 minuta...
    %PY% -m pip install --user --upgrade PySide6
    if errorlevel 1 (
        echo [ERROR] pip ne smog. Poprobuy vruchnuyu:
        echo         %PY% -m pip install PySide6
        echo         Esli vyilelo "pip is not installed":  %PY% -m ensurepip --upgrade
        pause
        exit /b 1
    )
) else (
    echo [OK] PySide6 uzhe ustanovlen
)

%PY% -c "import winsdk" >nul 2>nul
if errorlevel 1 (
    echo [SETUP] Stavlyu winsdk dlya pleera v overlee ^(neobyazatelno^)...
    %PY% -m pip install --user winsdk >nul 2>nul
)

echo [RUN] Zapuskayu launcher...
%PY% launcher.py
if errorlevel 1 (
    echo.
    echo [ERROR] Launcher upalsya. Skopiruy syuda ves text vyshe i prishli mne.
    pause
)
endlocal
