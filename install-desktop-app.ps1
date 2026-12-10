# Cafe POS - desktop app shortcut for the cashier PC.
# Creates "Cafe POS Caisse" on Desktop + Start Menu. The shortcut runs
# CafePOS-Launcher.pyw with pythonw: it starts the backend if needed,
# then opens Edge in app mode. Hidden PowerShell/wscript launchers are
# blocked as phishing by some antivirus, so they are never used here.
# Without a .venv it falls back to pointing straight at Edge (backend
# then relies on the Startup auto-start shortcut). ASCII only.
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$icon = Join-Path $root "app\static\icons\cafe-pos.ico"
$pythonw = Join-Path $root ".venv\Scripts\pythonw.exe"
$launcher = Join-Path $root "CafePOS-Launcher.pyw"
$edge = "C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
if (-not (Test-Path $edge)) { $edge = "C:\Program Files\Microsoft\Edge\Application\msedge.exe" }
$useLauncher = (Test-Path $pythonw) -and (Test-Path $launcher)
if (-not $useLauncher -and -not (Test-Path $edge)) { Write-Host "ERREUR : Microsoft Edge introuvable"; exit 1 }
$shell = New-Object -ComObject WScript.Shell
$targets = @(
    (Join-Path ([Environment]::GetFolderPath("Desktop")) "Cafe POS Caisse.lnk"),
    (Join-Path ([Environment]::GetFolderPath("Programs")) "Cafe POS Caisse.lnk")
)
foreach ($lnkPath in $targets) {
    $lnk = $shell.CreateShortcut($lnkPath)
    if ($useLauncher) {
        $lnk.TargetPath = $pythonw
        $lnk.Arguments = "`"$launcher`""
    } else {
        $lnk.TargetPath = $edge
        $lnk.Arguments = "--app=http://127.0.0.1:8000/ --start-maximized"
    }
    $lnk.WorkingDirectory = $root
    $lnk.Description = "Cafe POS - Caisse"
    if (Test-Path $icon) { $lnk.IconLocation = "$icon,0" }
    $lnk.Save()
    Write-Host "Raccourci installe : $lnkPath"
}
Write-Host "OK : double-cliquez 'Cafe POS Caisse' sur le Bureau."
