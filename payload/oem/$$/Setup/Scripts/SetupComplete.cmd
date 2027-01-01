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

rem --- Per-user tweaks: edit the DefaultUser hive so every new profile
rem --- inherits them. The hive must be mounted and always unloaded again.
if exist "%SCRIPTS%30-user-tweaks.reg" (
    echo [%DATE% %TIME%] mount DefaultUser hive>>"%SCRIPTS%setup-complete.log"
    reg.exe load HKU\DefaultUser "%SystemDrive%\Users\Default\NTUSER.DAT" >>"%SCRIPTS%setup-complete.log" 2>&1
    if not errorlevel 1 (
        reg.exe import "%SCRIPTS%30-user-tweaks.reg" >>"%SCRIPTS%setup-complete.log" 2>&1
        reg.exe unload HKU\DefaultUser >>"%SCRIPTS%setup-complete.log" 2>&1
    ) else (
        echo [%DATE% %TIME%] WARN could not mount DefaultUser hive, user tweaks skipped>>"%SCRIPTS%setup-complete.log"
    )
)

rem --- Remove the OneDrive per-user installer stub, so a new profile never
rem --- offers OneDrive and the client cannot install itself afterwards.
if exist "%SystemRoot%\System32\OneDriveSetup.exe" (
    takeown /f "%SystemRoot%\System32\OneDriveSetup.exe" >nul 2>&1
    icacls "%SystemRoot%\System32\OneDriveSetup.exe" /grant "*S-1-5-32-544:F" >nul 2>&1
    del /f /q "%SystemRoot%\System32\OneDriveSetup.exe" >>"%SCRIPTS%setup-complete.log" 2>&1
    echo [%DATE% %TIME%] removed System32\OneDriveSetup.exe>>"%SCRIPTS%setup-complete.log"
)
if exist "%SystemRoot%\SysWOW64\OneDriveSetup.exe" (
    takeown /f "%SystemRoot%\SysWOW64\OneDriveSetup.exe" >nul 2>&1
    icacls "%SystemRoot%\SysWOW64\OneDriveSetup.exe" /grant "*S-1-5-32-544:F" >nul 2>&1
    del /f /q "%SystemRoot%\SysWOW64\OneDriveSetup.exe" >>"%SCRIPTS%setup-complete.log" 2>&1
    echo [%DATE% %TIME%] removed SysWOW64\OneDriveSetup.exe>>"%SCRIPTS%setup-complete.log"
)

rem --- Install drivers shipped in the payload. The folder sources\$OEM$\$1\Drivers
rem --- arrives as C:\Drivers and covers Wi-Fi, chipset and touchpad before logon.
if exist "%SystemDrive%\Drivers" (
    echo [%DATE% %TIME%] pnputil install from C:\Drivers>>"%SCRIPTS%setup-complete.log"
    pnputil.exe /add-driver "%SystemDrive%\Drivers\*.inf" /subdirs /install >>"%SCRIPTS%setup-complete.log" 2>&1
)

echo [%DATE% %TIME%] done>>"%SCRIPTS%setup-complete.log"
endlocal
