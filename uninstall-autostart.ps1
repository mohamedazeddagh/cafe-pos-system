<#
.SYNOPSIS
  Remove Cafe POS auto-start (Scheduled Task + Startup shortcut).
  Idempotent. Does not stop a running backend unless -Stop is given.

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File .\uninstall-autostart.ps1
  powershell -ExecutionPolicy Bypass -File .\uninstall-autostart.ps1 -Stop
#>
[CmdletBinding()]
param(
    [switch]$Stop
)

$TaskName = "CafePOS"

$task = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
if ($task) {
    if ($Stop) { Stop-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue }
    Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
    Write-Host "Tache planifiee '$TaskName' supprimee."
} else {
    Write-Host "Aucune tache planifiee '$TaskName'."
}

$ShortcutPath = Join-Path ([Environment]::GetFolderPath("Startup")) "CafePOS.lnk"
if (Test-Path $ShortcutPath) {
    Remove-Item $ShortcutPath -Force
    Write-Host "Raccourci Startup supprime : $ShortcutPath"
}

if ($Stop) {
    # Stop only this backend's python (command line contains run.py
    # from a cafe-pos folder), never other Python programs.
    Get-CimInstance Win32_Process -Filter "Name LIKE 'python%'" |
        Where-Object { $_.CommandLine -match 'cafe-pos.*run\.py' } |
        ForEach-Object {
            Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue
            Write-Host "Backend arrete (PID $($_.ProcessId))."
        }
}
Write-Host "Auto-start Cafe POS desinstalle."
