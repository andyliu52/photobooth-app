@echo off
rem Double-click to remove the photobooth kiosk. The app and your photos are kept.
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0Install-Kiosk.ps1" -Uninstall %*
echo.
pause
