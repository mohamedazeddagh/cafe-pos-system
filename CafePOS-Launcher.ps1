# Cafe POS - launcher for the cashier PC (no terminal needed).
# Checks the backend health; if it is down, starts it hidden
# (.venv\Scripts\pythonw.exe run.py, detached, no console), waits up
# to 30 seconds, then opens Edge (fallback Chrome) in --app mode,
# maximized. Friendly French message box if something fails.
# ASCII only on purpose: Windows PowerShell 5.1 misreads UTF-8
# without BOM, so no accented characters in this file.
# Normally started hidden by CafePOS-Launcher.vbs (desktop shortcut).

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$url = "http://127.0.0.1:8000/"
$healthUrl = "http://127.0.0.1:8000/health"

function Show-Message([string]$text) {
    try {
        Add-Type -AssemblyName System.Windows.Forms
        [System.Windows.Forms.MessageBox]::Show($text, "Cafe POS",
            [System.Windows.Forms.MessageBoxButtons]::OK,
            [System.Windows.Forms.MessageBoxIcon]::Warning) | Out-Null
    } catch {
        Write-Host $text
    }
}

function Test-Backend {
    try {
        $health = Invoke-RestMethod -Uri $healthUrl -TimeoutSec 2
        return [bool]$health.ok
    } catch {
        return $false
    }
}

if (-not (Test-Backend)) {
    $pythonw = Join-Path $root ".venv\Scripts\pythonw.exe"
    $python = Join-Path $root ".venv\Scripts\python.exe"
    $exe = $null
    if (Test-Path $pythonw) { $exe = $pythonw }
    elseif (Test-Path $python) { $exe = $python }

    if (-not $exe) {
        Show-Message ("Cafe POS n'est pas encore installe sur ce PC.`n`n" +
            "Double-cliquez d'abord sur Installer-Cafe-POS.bat " +
            "dans le dossier Cafe POS, puis reessayez.")
        exit 1
    }

    # Start the backend hidden and detached: it keeps running after
    # this launcher (and the browser window) closes.
    Start-Process -FilePath $exe -ArgumentList "run.py" `
        -WorkingDirectory $root -WindowStyle Hidden

    $deadline = (Get-Date).AddSeconds(30)
    while ((Get-Date) -lt $deadline -and -not (Test-Backend)) {
        Start-Sleep -Milliseconds 500
    }

    if (-not (Test-Backend)) {
        Show-Message ("Cafe POS n'a pas pu demarrer.`n`n" +
            "Reessayez dans quelques secondes. Si le probleme " +
            "continue, verifiez le fichier logs\cafe-pos.log " +
            "dans le dossier Cafe POS.")
        exit 1
    }
}

# Backend is up: open the caisse as its own app window.
$candidates = @(
    "${env:ProgramFiles(x86)}\Microsoft\Edge\Application\msedge.exe",
    "$env:ProgramFiles\Microsoft\Edge\Application\msedge.exe",
    "$env:ProgramFiles\Google\Chrome\Application\chrome.exe",
    "${env:ProgramFiles(x86)}\Google\Chrome\Application\chrome.exe",
    "$env:LOCALAPPDATA\Google\Chrome\Application\chrome.exe"
)
$browser = $candidates | Where-Object { $_ -and (Test-Path $_) } |
    Select-Object -First 1

try {
    if ($browser) {
        Start-Process -FilePath $browser `
            -ArgumentList "--app=$url", "--start-maximized"
    } else {
        # No Edge/Chrome found: default browser as a last resort.
        Start-Process $url
    }
} catch {
    Show-Message ("Impossible d'ouvrir la caisse dans le navigateur.`n`n" +
        "Ouvrez manuellement : $url")
    exit 1
}
