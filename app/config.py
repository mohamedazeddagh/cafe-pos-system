import os
from pathlib import Path

# Load .env from the backend root (next to run.py) if present.
_env_file = Path(__file__).resolve().parent.parent / ".env"
if _env_file.exists():
    for _line in _env_file.read_text(encoding="utf-8").splitlines():
        _line = _line.strip()
        if _line and not _line.startswith("#") and "=" in _line:
            _k, _v = _line.split("=", 1)
            os.environ.setdefault(_k.strip(), _v.strip())

# Pure-Python SQLAlchemy: some Windows Application Control policies block its C extensions.
os.environ.setdefault("DISABLE_SQLALCHEMY_CEXT_RUNTIME", "1")

DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./cafe_pos.db")
# Local-dev placeholder only; set CAFE_SECRET_KEY in the environment in production.
SECRET_KEY = os.getenv("CAFE_SECRET_KEY", "dev-only-change-me")
TOKEN_TTL_SECONDS = int(os.getenv("CAFE_TOKEN_TTL_SECONDS", str(12 * 3600)))

BACKEND_ROOT = Path(__file__).resolve().parent.parent

# Product photos live next to run.py (persistent, outside app/static so
# frontend syncs never touch them). Override with CAFE_UPLOADS_DIR.
UPLOADS_DIR = Path(os.getenv(
    "CAFE_UPLOADS_DIR", str(BACKEND_ROOT / "uploads")))

# Daily automatic backup (DB + product photos) into backups/ next to
# run.py; keep the last CAFE_BACKUP_KEEP archives (14 by default).
# CAFE_BACKUP_SCHEDULER=0 disables the background daily check (tests).
BACKUP_DIR = Path(os.getenv(
    "CAFE_BACKUP_DIR", str(BACKEND_ROOT / "backups")))
BACKUP_KEEP = max(1, int(os.getenv("CAFE_BACKUP_KEEP", "14")))
BACKUP_SCHEDULER_ENABLED = os.getenv("CAFE_BACKUP_SCHEDULER", "1") != "0"
