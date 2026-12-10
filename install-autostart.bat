@echo off
rem Double-click installer: Cafe POS auto-start at Windows logon.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0install-autostart.ps1" %*
pause
