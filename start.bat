@echo off
chcp 65001 >nul
setlocal EnableDelayedExpansion

cd /d "%~dp0"
set "USB_ROOT=%~dp0"
set "WHEELS_DIR=%USB_ROOT%wheels"
set "INSTALLERS_DIR=%USB_ROOT%installers"
set "LOG_FILE=%USB_ROOT%server_silent.log"
set "SILENT_MODE=0"
if /i "%~1"=="--silent" set "SILENT_MODE=1"
set "PY_CMD="

call :log "=== USB Offline Auto-Setup & Server Launcher Started ==="

:: 1. Find real Python executable (skipping Windows Store alias)
for %%P in (
    "%LocalAppData%\Python\pythoncore-3.15-64\python.exe"
    "%LocalAppData%\Python\pythoncore-3.14-64\python.exe"
    "%LocalAppData%\Python\pythoncore-3.13-64\python.exe"
    "%LocalAppData%\Python\pythoncore-3.12-64\python.exe"
    "%LocalAppData%\Programs\Python\Python315\python.exe"
    "%LocalAppData%\Programs\Python\Python314\python.exe"
    "%LocalAppData%\Programs\Python\Python313\python.exe"
    "%LocalAppData%\Programs\Python\Python312\python.exe"
    "%LocalAppData%\Programs\Python\Python311\python.exe"
    "%ProgramFiles%\Python315\python.exe"
    "%ProgramFiles%\Python314\python.exe"
    "%ProgramFiles%\Python313\python.exe"
    "%ProgramFiles%\Python312\python.exe"
    "%ProgramFiles%\Python311\python.exe"
    "C:\Python315\python.exe"
    "C:\Python314\python.exe"
    "C:\Python313\python.exe"
    "C:\Python312\python.exe"
    "C:\Python311\python.exe"
) do (
    if not defined PY_CMD (
        if exist %%P (
            %%P --version >nul 2>nul
            if !errorlevel! equ 0 (
                set "PY_CMD=%%P"
            )
        )
    )
)

:: Also search under %LocalAppData%\Python and %LocalAppData%\Programs\Python dynamically
if not defined PY_CMD (
    for /r "%LocalAppData%\Python" %%E in (python.exe) do (
        if not defined PY_CMD (
            "%%E" --version >nul 2>nul
            if !errorlevel! equ 0 set "PY_CMD=%%E"
        )
    )
)
if not defined PY_CMD (
    for /r "%LocalAppData%\Programs\Python" %%E in (python.exe) do (
        if not defined PY_CMD (
            "%%E" --version >nul 2>nul
            if !errorlevel! equ 0 set "PY_CMD=%%E"
        )
    )
)

if not defined PY_CMD (
    python --version >nul 2>nul
    if !errorlevel! equ 0 (
        set "PY_CMD=python"
    ) else (
        py -3 --version >nul 2>nul
        if !errorlevel! equ 0 (
            set "PY_CMD=py -3"
        )
    )
)

:: 2. Install Python offline from installers folder if not found
if not defined PY_CMD (
    set "INSTALLER_EXE="
    if exist "%INSTALLERS_DIR%\python-installer.exe" (
        set "INSTALLER_EXE=%INSTALLERS_DIR%\python-installer.exe"
    ) else (
        for %%F in ("%INSTALLERS_DIR%\*.exe") do (
            if not defined INSTALLER_EXE set "INSTALLER_EXE=%%F"
        )
    )

    if defined INSTALLER_EXE (
        call :log "Python not found. Installing offline from: !INSTALLER_EXE!"
        "!INSTALLER_EXE!" /passive InstallAllUsers=0 PrependPath=1 Include_pip=1 Include_test=0 >>"%LOG_FILE%" 2>&1
        if !errorlevel! neq 0 (
            call :log "[WARN] Extended silent flags returned code !errorlevel!. Retrying basic /passive..."
            "!INSTALLER_EXE!" /passive PrependPath=1 Include_pip=1 >>"%LOG_FILE%" 2>&1
            if !errorlevel! neq 0 (
                call :log "[ERROR] Python offline installation failed."
                goto :fail
            )
        )
        call :log "Python offline installation finished. Locating python.exe..."

        for /r "%LocalAppData%\Python" %%E in (python.exe) do (
            if not defined PY_CMD (
                "%%E" --version >nul 2>nul
                if !errorlevel! equ 0 set "PY_CMD=%%E"
            )
        )
        if not defined PY_CMD (
            for /r "%LocalAppData%\Programs\Python" %%E in (python.exe) do (
                if not defined PY_CMD (
                    "%%E" --version >nul 2>nul
                    if !errorlevel! equ 0 set "PY_CMD=%%E"
                )
            )
        )
        if not defined PY_CMD (
            python --version >nul 2>nul
            if !errorlevel! equ 0 set "PY_CMD=python"
        )

        if not defined PY_CMD (
            call :log "[ERROR] Python installed, but python.exe could not be located."
            goto :fail
        )
    ) else (
        call :log "[ERROR] No installer .exe found in %INSTALLERS_DIR%"
        goto :fail
    )
)

call :log "Using Python: %PY_CMD%"

:: 3. Offline install Flask from wheels folder
%PY_CMD% -c "import flask" >nul 2>nul
if !errorlevel! neq 0 (
    call :log "Flask not found. Installing offline from %WHEELS_DIR%..."
    if exist "%WHEELS_DIR%" (
        %PY_CMD% -m pip install --no-index --find-links="%WHEELS_DIR%" flask >>"%LOG_FILE%" 2>&1
        if !errorlevel! neq 0 (
            call :log "[ERROR] Flask offline pip install failed (check wheel Python version such as markupsafe/cp tag in %LOG_FILE%)."
            goto :fail
        )
    ) else (
        call :log "[ERROR] %WHEELS_DIR% folder not found."
        goto :fail
    )
)

:: 4. Optionally try installing requests offline without blocking server startup
%PY_CMD% -c "import requests" >nul 2>nul
if !errorlevel! neq 0 (
    if exist "%WHEELS_DIR%" (
        call :log "Attempting optional offline install for requests from %WHEELS_DIR%..."
        %PY_CMD% -m pip install --no-index --find-links="%WHEELS_DIR%" requests >>"%LOG_FILE%" 2>&1
        if !errorlevel! neq 0 (
            call :log "[WARN] requests wheel incompatible with this Python build; continuing with flask."
        )
    )
)

call :log "Required server dependencies are ready."

:: 5. Allow inbound TCP port 5000 if elevated privileges are available
netsh advfirewall firewall show rule name="LaptopRemote 5000" >nul 2>nul
if !errorlevel! neq 0 (
    netsh advfirewall firewall add rule name="LaptopRemote 5000" dir=in action=allow protocol=TCP localport=5000 >>"%LOG_FILE%" 2>&1
)

:: 6. Run server.py
if not exist "%USB_ROOT%server.py" (
    call :log "[ERROR] server.py not found in %USB_ROOT%"
    goto :fail
)

call :log "Starting server.py on port 5000..."
%PY_CMD% "%USB_ROOT%server.py" >>"%LOG_FILE%" 2>&1
goto :end

:log
echo [%date% %time%] %~1
if "%SILENT_MODE%"=="1" echo [%date% %time%] %~1>>"%LOG_FILE%"
exit /b

:fail
if "%SILENT_MODE%"=="0" pause
exit /b 1

:end
if "%SILENT_MODE%"=="0" pause
exit /b 0