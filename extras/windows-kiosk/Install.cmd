@echo off
rem Double-click to install or update the photobooth kiosk for the signed-in Windows user.
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0Install-Kiosk.ps1" %*
echo.
pause
