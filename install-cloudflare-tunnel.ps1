# Cafe POS - public link for the client QR menu (Cloudflare Tunnel).
#
# Lets clients scan the table QR and order on 4G, WITHOUT the cafe
# Wi-Fi. Downloads cloudflared (official Cloudflare binary), opens a
# tunnel to the local backend http://127.0.0.1:8000, captures the
# public https URL and saves it to tunnel-url.txt next to run.py.
# The caisse QR modal reads that file (GET /system/tunnel-url), so
# reprinted QR cards use the public link automatically. You can also
# paste the URL in the QR modal field "Lien public (tunnel)".
#
# SECURITY: a quick tunnel technically forwards to the whole backend.
# The backend guard (app/tunnel_guard.py) limits tunnel requests to
# the client menu only (/menu?table=N, /client/*, /static/*,
# /uploads/*); caisse, waiter app and admin APIs return 403 from the
# internet. Still, treat the public URL as semi-public: anyone with
# it can see the menu and place a table order (rate-limited).
#
# Quick tunnel (default, no account): the URL is random and CHANGES
# every time cloudflared restarts -> reprint the QR cards after each
# restart. For a stable URL, create a named tunnel with your own
# Cloudflare account/domain, then run:
#   .\install-cloudflare-tunnel.ps1 -TunnelName cafe-pos -PublicUrl https://menu.example.com
#
# Stop the tunnel:  .\install-cloudflare-tunnel.ps1 -Stop
# ASCII only on purpose (Windows PowerShell 5.1 encoding).
param(
    [string]$TunnelName = "",
    [string]$PublicUrl = "",
    [switch]$Stop
)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$toolsDir = Join-Path $root "tools"
$cloudflared = Join-Path $toolsDir "cloudflared.exe"
$urlFile = Join-Path $root "tunnel-url.txt"
$logFile = Join-Path $root "logs\cloudflared.log"

if ($Stop) {
    Get-Process cloudflared -ErrorAction SilentlyContinue |
        Stop-Process -Force -ErrorAction SilentlyContinue
    if (Test-Path $urlFile) { Remove-Item $urlFile -Force }
    Write-Host "Tunnel arrete. Les QR imprimes avec le lien public ne marchent plus."
    Write-Host "Reimprimez les QR (Wi-Fi du cafe) ou relancez le tunnel."
    exit 0
}

# --- 1. Download cloudflared if missing -------------------------------
if (-not (Test-Path $cloudflared)) {
    Write-Host "Telechargement de cloudflared (Cloudflare officiel)..."
    New-Item -ItemType Directory -Force -Path $toolsDir | Out-Null
    [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
    $dl = "https://github.com/cloudflare/cloudflared/releases/" +
          "latest/download/cloudflared-windows-amd64.exe"
    Invoke-WebRequest -UseBasicParsing -Uri $dl -OutFile $cloudflared
}
Write-Host "cloudflared : $cloudflared"

# --- 2. Backend must be running ---------------------------------------
try {
    Invoke-RestMethod -Uri "http://127.0.0.1:8000/health" -TimeoutSec 5 | Out-Null
    Write-Host "Backend OK sur http://127.0.0.1:8000"
} catch {
    Write-Host "ATTENTION : le backend ne repond pas sur le port 8000."
    Write-Host "Ouvrez d'abord l'icone 'Cafe POS Caisse', puis relancez ce script."
    exit 1
}

# --- 3. Start the tunnel ----------------------------------------------
Get-Process cloudflared -ErrorAction SilentlyContinue |
    Stop-Process -Force -ErrorAction SilentlyContinue
New-Item -ItemType Directory -Force -Path (Split-Path $logFile) | Out-Null
if (Test-Path $logFile) { Remove-Item $logFile -Force }

if ($TunnelName) {
    $args = @("tunnel", "--no-autoupdate", "run", $TunnelName)
} else {
    $args = @("tunnel", "--no-autoupdate", "--url", "http://127.0.0.1:8000")
}
Start-Process -FilePath $cloudflared -ArgumentList $args `
    -RedirectStandardOutput $logFile `
    -RedirectStandardError "$logFile.err" -WindowStyle Hidden
Write-Host "Tunnel demarre, recherche de l'URL publique..."

# --- 4. Capture the public URL ----------------------------------------
$url = $PublicUrl.TrimEnd("/")
$deadline = (Get-Date).AddSeconds(60)
while (-not $url -and (Get-Date) -lt $deadline) {
    Start-Sleep -Seconds 2
    foreach ($f in @($logFile, "$logFile.err")) {
        if (Test-Path $f) {
            $m = Select-String -Path $f `
                -Pattern "https://[a-z0-9-]+\.trycloudflare\.com" |
                Select-Object -First 1
            if ($m) { $url = $m.Matches[0].Value; break }
        }
    }
}
if (-not $url) {
    Write-Host "URL publique introuvable apres 60s. Verifiez logs\cloudflared.log"
    Write-Host "et la connexion internet du PC, puis relancez ce script."
    exit 1
}

# --- 5. Save for the caisse QR modal ----------------------------------
Set-Content -Path $urlFile -Value $url -Encoding Ascii
Write-Host ""
Write-Host "Lien public du menu client : $url"
Write-Host "Exemple table 1 : $url/menu?table=1"
Write-Host ""
Write-Host "Etapes suivantes :"
Write-Host "1. Ouvrez la caisse, Reglages -> Tables & Zones -> QR menus."
Write-Host "   Les QR utilisent maintenant le lien public (4G, sans Wi-Fi)."
Write-Host "2. Reimprimez les QR des tables."
Write-Host "3. Testez avec un telephone en 4G (Wi-Fi coupe)."
Write-Host ""
Write-Host "ATTENTION : en tunnel rapide (sans compte), l'URL change a"
Write-Host "chaque redemarrage de cloudflared : relancez ce script puis"
Write-Host "reimprimez les QR. Pour une URL stable, tunnel nomme avec un"
Write-Host "compte Cloudflare et un domaine (voir README)."
Write-Host "Arreter le tunnel : .\install-cloudflare-tunnel.ps1 -Stop"
