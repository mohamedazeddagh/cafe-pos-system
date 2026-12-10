"""Run the café POS backend on the local network (offline LAN server).

Safe under Windows auto-start (pythonw.exe, no console):
- logs go to logs/cafe-pos.log next to this file (plus console if any);
- if port 8000 is already taken (POS already running, e.g. the
  scheduled task fired while a manual instance is up), it logs and
  exits cleanly with code 0 instead of crash-looping on restart.
"""
import logging
import socket
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path

HOST = "0.0.0.0"
PORT = 8000
ROOT = Path(__file__).resolve().parent


def setup_logging() -> logging.Logger:
    logger = logging.getLogger("cafe-pos")
    if logger.handlers:
        return logger
    logger.setLevel(logging.INFO)
    formatter = logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s")
    try:
        log_dir = ROOT / "logs"
        log_dir.mkdir(exist_ok=True)
        file_handler = RotatingFileHandler(
            log_dir / "cafe-pos.log", maxBytes=1_000_000, backupCount=3,
            encoding="utf-8")
        file_handler.setFormatter(formatter)
        logger.addHandler(file_handler)
    except OSError:
        pass  # logging to file is best-effort, never block startup
    if sys.stderr is not None:  # absent under pythonw.exe
        console = logging.StreamHandler()
        console.setFormatter(formatter)
        logger.addHandler(console)
    # Uvicorn/app loggers share the same destinations.
    for name in ("uvicorn", "uvicorn.error", "cafe-pos.backup"):
        child = logging.getLogger(name)
        child.handlers = logger.handlers
        child.setLevel(logging.INFO)
        child.propagate = False
    return logger


def port_in_use(host: str = HOST, port: int = PORT) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(1)
        return sock.connect_ex(("127.0.0.1", port)) == 0


if __name__ == "__main__":
    log = setup_logging()
    if port_in_use():
        log.info("Port %d already in use: Café POS is already running, "
                 "exiting cleanly.", PORT)
        raise SystemExit(0)
    import uvicorn

    log.info("Starting Café POS backend on %s:%d", HOST, PORT)
    try:
        uvicorn.run("app.main:app", host=HOST, port=PORT, log_config=None)
    except OSError as exc:
        # Lost the race for the port between the check and bind.
        log.warning("Could not bind %s:%d (%s); another instance is "
                    "probably running. Exiting cleanly.", HOST, PORT, exc)
        raise SystemExit(0)
