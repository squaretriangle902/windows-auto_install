@echo off
rem ===================================================================
rem  Runs once as SYSTEM at the end of Windows Setup, before logon.
rem  Source on USB : sources\$OEM$\$$\Setup\Scripts\
rem  Lands in      : %windir%\Setup\Scripts\
rem  Windows deletes SetupComplete.cmd itself after it finishes.
rem  Add your own steps below; keep them non-interactive.
rem ===================================================================
setlocal
set "SCRIPTS=%~dp0"

if exist "%SCRIPTS%10-tweaks.reg" (
    echo [%DATE% %TIME%] reg import 10-tweaks.reg>>"%SCRIPTS%setup-complete.log"
    reg.exe import "%SCRIPTS%10-tweaks.reg" >>"%SCRIPTS%setup-complete.log" 2>&1
)

if exist "%SCRIPTS%20-remove-appx.ps1" (
    echo [%DATE% %TIME%] powershell 20-remove-appx.ps1>>"%SCRIPTS%setup-complete.log"
    powershell.exe -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "%SCRIPTS%20-remove-appx.ps1" >>"%SCRIPTS%setup-complete.log" 2>&1
)

echo [%DATE% %TIME%] done>>"%SCRIPTS%setup-complete.log"
endlocal
