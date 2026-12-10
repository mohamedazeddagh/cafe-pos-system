@echo off
rem Cafe POS - installation en un double-clic (aucun terminal a taper).
rem ASCII only.
title Installation Cafe POS
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0install-cafe-pos.ps1"
if errorlevel 1 (
    echo.
    echo L'installation a rencontre un probleme, voir le message ci-dessus.
    pause
)
