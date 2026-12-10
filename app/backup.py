"""Automatic daily backup: SQLite DB + product photos, one zip per day.

The café PC can die / the DB can corrupt; a dated archive in backups/
(next to run.py) means at most one day of sales is lost. The DB copy is
made with the sqlite3 online-backup API, so it is consistent even while
the POS is running and taking orders. Product photos (uploads/) ride
along in the same zip. Only the last CAFE_BACKUP_KEEP archives (14)
are kept; older ones are pruned.

A daemon thread checks on startup and then hourly: if today's archive
is missing it is created. That covers a PC left on for weeks (midnight
rollover) as well as the usual morning switch-on. Failures are logged
and never break the POS.
"""
import logging
import os
import sqlite3
import tempfile
import threading
import zipfile
from datetime import datetime
from pathlib import Path

from sqlalchemy.engine import make_url

from .config import BACKEND_ROOT, BACKUP_DIR, BACKUP_KEEP, DATABASE_URL, UPLOADS_DIR

logger = logging.getLogger("cafe-pos.backup")

_LOCK = threading.Lock()
_scheduler_started = False


def backup_dir() -> Path:
    """Read env at call time so tests/ops can relocate backups."""
    return Path(os.getenv("CAFE_BACKUP_DIR", str(BACKUP_DIR)))


def keep_count() -> int:
    try:
        return max(1, int(os.getenv("CAFE_BACKUP_KEEP", str(BACKUP_KEEP))))
    except ValueError:
        return BACKUP_KEEP


def database_path() -> Path | None:
    """Filesystem path of the SQLite DB, or None for non-file databases."""
    url = make_url(os.getenv("DATABASE_URL", DATABASE_URL))
    if not url.drivername.startswith("sqlite") or not url.database \
            or url.database == ":memory:":
        return None
    path = Path(url.database)
    if path.is_absolute():
        return path
    # Relative sqlite URLs resolve against the process cwd (the backend
    # folder under auto-start). Prefer the cwd copy when it exists.
    cwd_path = Path.cwd() / path
    return cwd_path if cwd_path.exists() else BACKEND_ROOT / path


def _archive_name(day: datetime | None = None) -> str:
    return f"cafe-pos-{(day or datetime.now()).strftime('%Y-%m-%d')}.zip"


def _archives(directory: Path) -> list[Path]:
    if not directory.exists():
        return []
    return sorted(directory.glob("cafe-pos-*.zip"))


def prune_backups(directory: Path | None = None,
                  keep: int | None = None) -> list[Path]:
    """Delete all but the newest `keep` archives. Returns deleted paths."""
    directory = directory or backup_dir()
    keep = keep_count() if keep is None else max(1, keep)
    archives = _archives(directory)
    deleted = []
    for old in archives[:-keep] if len(archives) > keep else []:
        try:
            old.unlink()
            deleted.append(old)
        except OSError:
            logger.exception("Backup prune failed for %s", old)
    return deleted


def create_backup(db_path: Path | None = None,
                  directory: Path | None = None,
                  uploads_dir: Path | None = None,
                  keep: int | None = None) -> Path:
    """Create (or refresh) today's archive: DB snapshot + uploads/.

    Atomic: the zip is written to a temp file in the same folder and
    renamed over today's archive, so a crash mid-backup never leaves a
    truncated archive behind.
    """
    db_path = db_path or database_path()
    if db_path is None or not db_path.exists():
        raise FileNotFoundError(
            f"Base de données introuvable pour la sauvegarde : {db_path}")
    directory = directory or backup_dir()
    uploads_dir = uploads_dir if uploads_dir is not None else UPLOADS_DIR
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / _archive_name()

    with _LOCK:
        with tempfile.TemporaryDirectory(prefix="cafe-pos-backup-") as tmp:
            snapshot = Path(tmp) / db_path.name
            # Online backup API: consistent copy while the POS is running.
            source = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
            try:
                dest = sqlite3.connect(snapshot)
                try:
                    source.backup(dest)
                finally:
                    dest.close()
            finally:
                source.close()

            fd, tmp_zip = tempfile.mkstemp(
                dir=directory, prefix=".cafe-pos-", suffix=".tmp")
            os.close(fd)
            try:
                with zipfile.ZipFile(tmp_zip, "w",
                                     zipfile.ZIP_DEFLATED) as archive:
                    archive.write(snapshot, arcname=db_path.name)
                    if uploads_dir.exists():
                        for file in sorted(uploads_dir.rglob("*")):
                            if file.is_file():
                                archive.write(
                                    file,
                                    arcname=str(Path("uploads") /
                                                file.relative_to(uploads_dir)))
                os.replace(tmp_zip, target)
            except BaseException:
                Path(tmp_zip).unlink(missing_ok=True)
                raise
        prune_backups(directory, keep)
    logger.info("Backup created: %s (%d bytes)", target, target.stat().st_size)
    return target


def ensure_daily_backup() -> Path | None:
    """Create today's archive if missing. Never raises (logs instead)."""
    try:
        target = backup_dir() / _archive_name()
        if target.exists():
            return target
        return create_backup()
    except Exception:
        logger.exception("Automatic daily backup failed")
        return None


def backup_status() -> dict:
    directory = backup_dir()
    archives = _archives(directory)
    last = archives[-1] if archives else None
    return {
        "backup_dir": str(directory),
        "keep": keep_count(),
        "count": len(archives),
        "last_backup": last.name if last else None,
        "last_backup_at": (
            datetime.fromtimestamp(last.stat().st_mtime).astimezone()
            .isoformat(timespec="seconds") if last else None),
        "last_backup_size": last.stat().st_size if last else None,
        "today_done": (directory / _archive_name()).exists(),
    }


def start_backup_scheduler(interval_seconds: int = 3600) -> threading.Thread | None:
    """Background thread: today's backup now, then re-check hourly."""
    global _scheduler_started
    if _scheduler_started:
        return None
    _scheduler_started = True

    def loop():
        while True:
            ensure_daily_backup()
            threading.Event().wait(interval_seconds)

    thread = threading.Thread(target=loop, daemon=True,
                              name="cafe-pos-backup")
    thread.start()
    return thread
