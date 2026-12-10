@echo off
rem Double-click: public link (Cloudflare Tunnel) for the client QR menu,
rem so clients can order on 4G without the cafe Wi-Fi.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0install-cloudflare-tunnel.ps1" %*
pause
