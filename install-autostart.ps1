<#
.SYNOPSIS
  Install Cafe POS auto-start on the cafe PC (no admin required).

.DESCRIPTION
  Registers a Scheduled Task "CafePOS" that runs the backend
  (.venv\Scripts\pythonw.exe run.py, no console window) at every
  logon of the current user, from the backend folder, restarting
  on failure. Idempotent: safe to run again (the task is replaced).
  If Scheduled Tasks are unavailable/blocked, falls back to a
  shortcut in the user's Startup folder.

  After registering, the task is started immediately (unless
  -NoStart) so the POS is up right away; run.py exits cleanly if
  an instance is already running on port 8000.

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File .\install-autostart.ps1
#>
[CmdletBinding()]
param(
    [switch]$NoStart
)

$ErrorActionPreference = "Stop"
$TaskName = "CafePOS"
$BackendDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$RunPy = Join-Path $BackendDir "run.py"

# Prefer the venv's pythonw (no console), then venv python, then py launcher.
$Candidates = @(
    (Join-Path $BackendDir ".venv\Scripts\pythonw.exe"),
    (Join-Path $BackendDir ".venv\Scripts\python.exe")
)
$Python = $Candidates | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $Python) {
    throw "Python introuvable dans $BackendDir\.venv - creez le venv et installez requirements.txt d'abord."
}
if (-not (Test-Path $RunPy)) {
    throw "run.py introuvable dans $BackendDir"
}

Write-Host "Cafe POS auto-start"
Write-Host "  Dossier : $BackendDir"
Write-Host "  Python  : $Python"

$installed = $false
try {
    $Action = New-ScheduledTaskAction -Execute $Python `
        -Argument "`"$RunPy`"" -WorkingDirectory $BackendDir
    $Trigger = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
    $Settings = New-ScheduledTaskSettingsSet `
        -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
        -StartWhenAvailable `
        -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1) `
        -ExecutionTimeLimit (New-TimeSpan -Seconds 0) `
        -MultipleInstances IgnoreNew
    $Principal = New-ScheduledTaskPrincipal -UserId $env:USERNAME `
        -LogonType Interactive -RunLevel Limited
    Register-ScheduledTask -TaskName $TaskName -Action $Action `
        -Trigger $Trigger -Settings $Settings -Principal $Principal `
        -Description "Cafe POS backend (caisse + serveur) - demarrage automatique" `
        -Force | Out-Null
    $installed = $true
    Write-Host "Tache planifiee '$TaskName' installee (demarrage a l'ouverture de session)."
} catch {
    Write-Warning "Tache planifiee impossible ($($_.Exception.Message)); raccourci Startup en secours."
}

if (-not $installed) {
    $StartupDir = [Environment]::GetFolderPath("Startup")
    $ShortcutPath = Join-Path $StartupDir "CafePOS.lnk"
    $Shell = New-Object -ComObject WScript.Shell
    $Shortcut = $Shell.CreateShortcut($ShortcutPath)
    $Shortcut.TargetPath = $Python
    $Shortcut.Arguments = "`"$RunPy`""
    $Shortcut.WorkingDirectory = $BackendDir
    $Shortcut.Description = "Cafe POS backend - demarrage automatique"
    $Shortcut.Save()
    Write-Host "Raccourci Startup installe : $ShortcutPath"
}

if (-not $NoStart) {
    if ($installed) {
        try {
            Start-ScheduledTask -TaskName $TaskName
            Write-Host "Tache '$TaskName' demarree."
        } catch {
            Write-Warning "Demarrage immediat impossible : $($_.Exception.Message)"
        }
    } else {
        Start-Process -FilePath $Python -ArgumentList "`"$RunPy`"" `
            -WorkingDirectory $BackendDir
        Write-Host "Backend demarre."
    }
    Start-Sleep -Seconds 3
    try {
        $health = Invoke-RestMethod -Uri "http://127.0.0.1:8000/health" -TimeoutSec 5
        if ($health.ok) {
            Write-Host "OK : Cafe POS repond sur http://127.0.0.1:8000/ (caisse) et /serveur (serveurs)."
        }
    } catch {
        Write-Warning "Le backend ne repond pas encore sur le port 8000 - verifiez logs\cafe-pos.log"
    }
}
