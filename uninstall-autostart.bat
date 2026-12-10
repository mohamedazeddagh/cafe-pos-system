@echo off
rem Double-click uninstaller: remove Cafe POS auto-start.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0uninstall-autostart.ps1" %*
pause
