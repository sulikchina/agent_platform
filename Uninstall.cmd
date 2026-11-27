@echo off
rem agent-platform-local: takes ap away (its launcher, its PATH entry, the installed release). Your chats and sign-ins
rem are kept unless you say otherwise. Double-click it, or run it in a terminal (Uninstall.cmd /nopause).
setlocal
rem This file's own folder, read before any shift (a plain shift moves %0 too).
set "AP_HERE=%~dp0"
set "AP_PAUSE=1"
if /i "%~1"=="/nopause" (set "AP_PAUSE=" & shift /1)
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%AP_HERE%install\uninstall.ps1" %1 %2 %3 %4 & if defined AP_PAUSE (echo. & pause)
