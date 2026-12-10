@echo off
rem Double-click installer: "Cafe POS Caisse" desktop app shortcut (Edge/Chrome --app mode).
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0install-desktop-app.ps1" %*
pause
