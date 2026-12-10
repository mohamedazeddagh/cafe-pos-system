"""Cafe POS desktop launcher (no terminal, no PowerShell/wscript).

The "Cafe POS Caisse" shortcut runs this file with
.venv\\Scripts\\pythonw.exe. Hidden PowerShell/wscript launchers are
flagged as phishing by some antivirus products, so the daily launch
path avoids them entirely:

1. if the backend is not answering on 127.0.0.1:8000, start it
   detached (pythonw run.py, no console) and wait for /health;
2. open the caisse in Edge (fallback Chrome) in --app mode,
   maximized, as its own window with no address bar.
"""
import json
import os
import subprocess
import sys
import time
import urllib.request
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent
URL = "http://127.0.0.1:8000/"
HEALTH_URL = "http://127.0.0.1:8000/health"


def backend_up() -> bool:
    try:
        with urllib.request.urlopen(HEALTH_URL, timeout=2) as resp:
            return bool(json.loads(resp.read().decode("utf-8")).get("ok"))
    except Exception:
        return False


def show_message(text: str) -> None:
    if sys.platform == "win32":
        try:
            import ctypes

            ctypes.windll.user32.MessageBoxW(0, text, "Cafe POS", 0x30)
            return
        except Exception:
            pass
    print(text)


def start_backend() -> bool:
    candidates = [ROOT / ".venv" / "Scripts" / "pythonw.exe",
                  ROOT / ".venv" / "Scripts" / "python.exe"]
    exe = next((str(p) for p in candidates if p.exists()), None)
    if not exe:
        show_message(
            "Cafe POS n'est pas encore installe sur ce PC.\n\n"
            "Double-cliquez d'abord sur Installer-Cafe-POS.bat "
            "dans le dossier Cafe POS, puis reessayez.")
        return False
    kwargs = {"cwd": str(ROOT)}
    if sys.platform == "win32":
        # Detached, no console: keeps running after this launcher
        # and the browser window close.
        kwargs["creationflags"] = (
            subprocess.DETACHED_PROCESS | subprocess.CREATE_NO_WINDOW)
    subprocess.Popen([exe, "run.py"], **kwargs)
    deadline = time.time() + 30
    while time.time() < deadline:
        if backend_up():
            return True
        time.sleep(0.5)
    show_message(
        "Cafe POS n'a pas pu demarrer.\n\n"
        "Reessayez dans quelques secondes. Si le probleme continue, "
        "verifiez le fichier logs\\cafe-pos.log dans le dossier Cafe POS.")
    return False


def find_browser():
    env = os.environ
    candidates = [
        Path(env.get("ProgramFiles(x86)", "")) /
        "Microsoft/Edge/Application/msedge.exe",
        Path(env.get("ProgramFiles", "")) /
        "Microsoft/Edge/Application/msedge.exe",
        Path(env.get("ProgramFiles", "")) /
        "Google/Chrome/Application/chrome.exe",
        Path(env.get("ProgramFiles(x86)", "")) /
        "Google/Chrome/Application/chrome.exe",
        Path(env.get("LOCALAPPDATA", "")) /
        "Google/Chrome/Application/chrome.exe",
    ]
    return next((str(p) for p in candidates if str(p) and p.exists()), None)


def main() -> int:
    if not backend_up() and not start_backend():
        return 1
    browser = find_browser()
    try:
        if browser:
            subprocess.Popen([browser, f"--app={URL}", "--start-maximized"])
        else:
            webbrowser.open(URL)
    except Exception:
        show_message(f"Impossible d'ouvrir la caisse.\n\nOuvrez : {URL}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
