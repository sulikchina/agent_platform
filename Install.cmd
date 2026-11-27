@echo off
rem agent-platform-local: the one-step install. Double-click it, or run it in a terminal (Install.cmd /nopause).
rem It runs install\install.ps1 with Windows PowerShell; nothing is installed outside your own user account.
setlocal
rem This file's own folder, read before any shift (a plain shift moves %0 too).
set "AP_HERE=%~dp0"
set "AP_PAUSE=1"
if /i "%~1"=="/nopause" (set "AP_PAUSE=" & shift /1)
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%AP_HERE%install\install.ps1" %1 %2 %3 %4
set "AP_CODE=%ERRORLEVEL%"
if defined AP_PAUSE (echo. & pause)
exit /b %AP_CODE%
