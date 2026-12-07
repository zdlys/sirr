@echo off
rem Removes SIRR for the current user. Uninstall of SIRR in Windows' "Installed apps" runs
rem this file, from the setup folder of the program folder. It does what install.cmd -Uninstall
rem does, with the install.ps1 of the installed version, which the installer put next to it.
rem The program folder, with this file, is removed: so it runs from a copy in the temporary
rem folder, and the copy removes itself at the end.
setlocal EnableExtensions DisableDelayedExpansion
if "%~1"=="/copied" goto copied
for %%I in ("%~dp0..") do set "SIRR_TARGET=%%~fI"
set "SIRR_COPY=%TEMP%\sirr-uninstall-%RANDOM%%RANDOM%"
mkdir "%SIRR_COPY%" || exit /b 1
copy /y "%~dp0install.ps1" "%SIRR_COPY%\install.ps1" >nul || exit /b 1
copy /y "%~f0" "%SIRR_COPY%\uninstall.cmd" >nul || exit /b 1
cd /d "%TEMP%"
rem Started without "call", the copy goes on, and this file is not read any further.
"%SIRR_COPY%\uninstall.cmd" /copied "%SIRR_TARGET%"

:copied
for %%I in ("%~dp0.") do set "SIRR_HERE=%%~fI"
powershell -NoProfile -ExecutionPolicy Bypass -File "%SIRR_HERE%\install.ps1" -Uninstall -Target "%~2"
set "SIRR_EXIT=%ERRORLEVEL%"
echo.
echo Press any key to close this window.
pause >nul
cd /d "%TEMP%"
rem "(goto)" ends this batch file, and the rest of the line still runs: the folder of the
rem copy goes, and the exit code of install.ps1 is the exit code of this file.
(goto) 2>nul & rd /s /q "%SIRR_HERE%" & cmd /d /c exit %SIRR_EXIT%
