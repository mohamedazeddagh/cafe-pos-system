# Cafe POS - one-click installer for a Windows PC (no admin needed).
# Double-click Installer-Cafe-POS.bat; this script does the rest:
#   1. finds Python (py launcher, then python)
#   2. creates .venv if missing, installs requirements if needed
#      (pure-Python SQLAlchemy: --no-binary sqlalchemy)
#   3. first install only (no cafe_pos.db yet): asks for the cashier
#      code once and seeds starter data (serveurs, tables, menu, stock)
#   4. creates "Cafe POS Caisse" on the Desktop + Start Menu, pointing
#      at CafePOS-Launcher.pyw via pythonw (starts the backend itself
#      if needed; no hidden PowerShell/wscript, which some antivirus
#      products flag as phishing)
#   5. creates a Startup shortcut so the backend starts at logon
#   6. starts the backend and opens the caisse
# Idempotent: safe to run again. Existing data/code are never reset.
# ASCII only on purpose: Windows PowerShell 5.1 misreads UTF-8
# without BOM, so no accented characters in this file.

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$venvPython = Join-Path $root ".venv\Scripts\python.exe"
$venvPythonw = Join-Path $root ".venv\Scripts\pythonw.exe"
$icon = Join-Path $root "app\static\icons\cafe-pos.ico"
$launcherPyw = Join-Path $root "CafePOS-Launcher.pyw"

function Write-Step([string]$text) {
    Write-Host ""
    Write-Host "== $text" -ForegroundColor Cyan
}

function Test-Backend {
    try {
        $health = Invoke-RestMethod -Uri "http://127.0.0.1:8000/health" `
            -TimeoutSec 2
        return [bool]$health.ok
    } catch {
        return $false
    }
}

try {
    Write-Host "Installation de Cafe POS..." -ForegroundColor Green
    Write-Host "Dossier : $root"

    # --- 1. Find Python -------------------------------------------------
    Write-Step "Recherche de Python"
    $pythonCmd = $null
    $pythonArgs = @()
    # Native commands writing to stderr must not abort the script
    # under $ErrorActionPreference = "Stop" (PowerShell 5.1 quirk).
    $ErrorActionPreference = "Continue"
    if (Get-Command py -ErrorAction SilentlyContinue) {
        & py -3 --version 2>$null | Out-Null
        if ($LASTEXITCODE -eq 0) {
            $pythonCmd = "py"
            $pythonArgs = @("-3")
        }
    }
    if (-not $pythonCmd -and
        (Get-Command python -ErrorAction SilentlyContinue)) {
        & python --version 2>$null | Out-Null
        if ($LASTEXITCODE -eq 0) { $pythonCmd = "python" }
    }
    $ErrorActionPreference = "Stop"
    if (-not $pythonCmd) {
        throw ("Python introuvable sur ce PC. Installez Python 3 " +
            "depuis https://www.python.org/downloads/ (cochez " +
            "'Add python.exe to PATH'), puis relancez " +
            "Installer-Cafe-POS.bat.")
    }
    Write-Host "Python trouve : $pythonCmd $($pythonArgs -join ' ')"

    # --- 2. Virtual environment + dependencies --------------------------
    if (-not (Test-Path $venvPython)) {
        Write-Step "Creation de l'environnement (.venv)"
        & $pythonCmd @pythonArgs -m venv (Join-Path $root ".venv")
        if ($LASTEXITCODE -ne 0 -or -not (Test-Path $venvPython)) {
            throw "La creation de .venv a echoue."
        }
    } else {
        Write-Host "Environnement .venv deja present."
    }

    $ErrorActionPreference = "Continue"
    & $venvPython -c "import fastapi, uvicorn, sqlalchemy, pydantic" 2>$null
    $depsOk = ($LASTEXITCODE -eq 0)
    $ErrorActionPreference = "Stop"
    if (-not $depsOk) {
        Write-Step "Installation des dependances (peut prendre 1 minute)"
        & $venvPython -m pip install --no-binary sqlalchemy `
            -r (Join-Path $root "requirements.txt")
        if ($LASTEXITCODE -ne 0) {
            throw ("L'installation des dependances a echoue. " +
                "Verifiez la connexion internet puis relancez " +
                "Installer-Cafe-POS.bat.")
        }
    } else {
        Write-Host "Dependances deja installees."
    }

    # --- 3. First install: seed starter data ----------------------------
    # Only when there is no database yet: seed.py would otherwise reset
    # the cashier code. Existing installs keep their data untouched.
    $dbFile = Join-Path $root "cafe_pos.db"
    if (-not (Test-Path $dbFile)) {
        Write-Step "Premiere installation : donnees de depart"
        $code = ""
        while (-not $code) {
            $code = Read-Host ("Choisissez le code caissier " +
                "(pour Stock, Rapports et Reglages)")
            $code = $code.Trim()
        }
        $env:CAFE_CASHIER_CODE = $code
        Push-Location $root
        try {
            & $venvPython seed.py
            if ($LASTEXITCODE -ne 0) {
                throw "La creation des donnees de depart a echoue."
            }
        } finally {
            Pop-Location
            Remove-Item Env:CAFE_CASHIER_CODE -ErrorAction SilentlyContinue
        }
    } else {
        Write-Host "Base de donnees existante conservee (cafe_pos.db)."
    }

    # --- 4. Desktop + Start Menu shortcut (pythonw launcher) ------------
    # Never point the icon at hidden PowerShell/wscript: antivirus
    # products flag that as phishing and block the caisse.
    Write-Step "Creation du raccourci 'Cafe POS Caisse'"
    if (-not (Test-Path $launcherPyw)) {
        throw "CafePOS-Launcher.pyw introuvable dans $root"
    }
    $launcherExe = $venvPython
    if (Test-Path $venvPythonw) { $launcherExe = $venvPythonw }
    $shell = New-Object -ComObject WScript.Shell
    $targets = @(
        (Join-Path ([Environment]::GetFolderPath("Desktop")) `
            "Cafe POS Caisse.lnk"),
        (Join-Path ([Environment]::GetFolderPath("Programs")) `
            "Cafe POS Caisse.lnk")
    )
    foreach ($lnkPath in $targets) {
        $lnk = $shell.CreateShortcut($lnkPath)
        $lnk.TargetPath = $launcherExe
        $lnk.Arguments = "`"$launcherPyw`""
        $lnk.WorkingDirectory = $root
        $lnk.Description = "Cafe POS - Caisse"
        if (Test-Path $icon) { $lnk.IconLocation = "$icon,0" }
        $lnk.Save()
        Write-Host "Raccourci installe : $lnkPath"
    }

    # --- 5. Auto-start at logon (Startup shortcut) ----------------------
    Write-Step "Demarrage automatique a l'ouverture de session"
    $backendExe = $venvPython
    if (Test-Path $venvPythonw) { $backendExe = $venvPythonw }
    $startupLnk = Join-Path ([Environment]::GetFolderPath("Startup")) `
        "CafePOS.lnk"
    $lnk = $shell.CreateShortcut($startupLnk)
    $lnk.TargetPath = $backendExe
    $lnk.Arguments = "`"$(Join-Path $root 'run.py')`""
    $lnk.WorkingDirectory = $root
    $lnk.Description = "Cafe POS backend - demarrage automatique"
    if (Test-Path $icon) { $lnk.IconLocation = "$icon,0" }
    $lnk.Save()
    Write-Host "Raccourci Startup installe : $startupLnk"

    # --- 6. Start backend + open the caisse -----------------------------
    Write-Step "Demarrage de Cafe POS"
    if (-not (Test-Backend)) {
        Start-Process -FilePath $backendExe -ArgumentList "run.py" `
            -WorkingDirectory $root -WindowStyle Hidden
        $deadline = (Get-Date).AddSeconds(30)
        while ((Get-Date) -lt $deadline -and -not (Test-Backend)) {
            Start-Sleep -Milliseconds 500
        }
    }
    if (Test-Backend) {
        Write-Host "Cafe POS repond sur http://127.0.0.1:8000/"
        # Open the caisse through the launcher (same path as the icon).
        Start-Process -FilePath $launcherExe -ArgumentList "`"$launcherPyw`"" -WorkingDirectory $root -WindowStyle Hidden
    } else {
        Write-Host ("Attention : le backend ne repond pas encore. " +
            "Essayez l'icone 'Cafe POS Caisse' dans quelques " +
            "secondes, ou verifiez logs\cafe-pos.log.") `
            -ForegroundColor Yellow
    }

    Write-Host ""
    
# Firewall: allow phones on the cafe Wi-Fi to reach the waiter app (port 8000).
try {
    if (-not (Get-NetFirewallRule -DisplayName 'Cafe POS 8000' -ErrorAction SilentlyContinue)) {
        New-NetFirewallRule -DisplayName 'Cafe POS 8000' -Direction Inbound -Protocol TCP -LocalPort 8000 -Action Allow -Profile Any | Out-Null
        Write-Host "Pare-feu: port 8000 ouvert pour les telephones du reseau local."
    }
} catch {
    Write-Host "Pare-feu: impossible d'ouvrir le port 8000 automatiquement (droits admin?)."
}

Write-Host "Installation terminee." -ForegroundColor Green
    Write-Host ("Desormais, double-cliquez simplement sur l'icone " +
        "'Cafe POS Caisse' du Bureau : aucun terminal, aucune " +
        "commande Python.")
    exit 0
} catch {
    Write-Host ""
    Write-Host "ERREUR : $($_.Exception.Message)" -ForegroundColor Red
    exit 1
}
