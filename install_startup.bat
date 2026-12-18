@echo off
set "TARGET=%~dp0run_silent.vbs"
set "STARTUP=%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup"
set "LINK=%STARTUP%\LaptopRemote.lnk"

if not exist "%TARGET%" (
    echo Error: run_silent.vbs not found.
    pause
    exit /b 1
)

powershell -NoProfile -Command "$s=(New-Object -COM WScript.Shell).CreateShortcut('%LINK%');$s.TargetPath='wscript.exe';$s.Arguments='\"%TARGET%\"';$s.WorkingDirectory='%~dp0';$s.Save()"

echo Done! Startup shortcut created.
pause