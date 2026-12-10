"""System status for Réglages: automatic backup (cashier only)."""
import os
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException

from .. import backup
from ..config import BACKEND_ROOT
from ..deps import require_cashier
from ..schemas import BackupStatusOut

router = APIRouter(
    prefix="/system", tags=["system"],
    dependencies=[Depends(require_cashier)],
)


@router.get("/backup", response_model=BackupStatusOut)
def backup_status():
    return BackupStatusOut(**backup.backup_status())


@router.post("/backup", response_model=BackupStatusOut)
def backup_now():
    """Force today's backup now (refreshes the archive if it exists)."""
    try:
        backup.create_backup()
    except Exception as exc:
        raise HTTPException(500, f"Sauvegarde échouée : {exc}") from exc
    return BackupStatusOut(**backup.backup_status())


@router.get("/tunnel-url")
def tunnel_url():
    """Public QR-menu URL written by install-cloudflare-tunnel.ps1
    into tunnel-url.txt next to run.py (null when no tunnel runs).
    The caisse QR modal reads this so printed QR codes use the
    public https URL clients can open on 4G, without café Wi-Fi."""
    path = Path(os.getenv(
        "CAFE_TUNNEL_URL_FILE", str(BACKEND_ROOT / "tunnel-url.txt")))
    url = None
    try:
        text = path.read_text(encoding="utf-8").strip()
    except OSError:
        text = ""
    if text.startswith(("https://", "http://")):
        url = text.rstrip("/")
    return {"url": url}
