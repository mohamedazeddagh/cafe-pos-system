from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Query, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from . import backup
from .db import Base, engine, ensure_schema_columns
from .events import hub
from .routers import (
    auth, client_menu, closures, menu, orders, payments, printers, reports,
    shifts, stock, system, tables, tickets, waiters,
)
from .config import BACKUP_SCHEDULER_ENABLED, UPLOADS_DIR
from .security import decode_token
from .tunnel_guard import TunnelGuardMiddleware, is_tunnel_request
from .uploads import ensure_upload_dirs

# create_all also adds new tables (e.g. cash_closures) to existing DBs.
Base.metadata.create_all(bind=engine)
ensure_schema_columns()


@asynccontextmanager
async def lifespan(_app):
    # Daily automatic backup (DB + photos): today's archive on startup,
    # then an hourly check so a PC left on overnight still backs up.
    if BACKUP_SCHEDULER_ENABLED:
        backup.start_backup_scheduler()
    yield


app = FastAPI(title="Café POS API", version="0.1.0", lifespan=lifespan)

# LAN frontends (cashier web app, waiter phone app) run on other devices.
app.add_middleware(
    CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"],
)

# Public Cloudflare Tunnel (QR menu for clients on 4G, no café Wi-Fi):
# tunnel requests may only reach the client menu surface, never the
# caisse / waiter app / admin APIs. See app/tunnel_guard.py.
app.add_middleware(TunnelGuardMiddleware)

for module in (auth, waiters, shifts, tables, menu, stock, orders, tickets,
               payments, printers, reports, closures, system, client_menu):
    app.include_router(module.router)


@app.get("/health")
def health():
    return {"ok": True, "service": "cafe-pos-backend"}


# --- Frontend (vanilla HTML/CSS/JS, no CDN: works offline on the café LAN) ---
STATIC_DIR = Path(__file__).parent / "static"
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

# Product photos (uploads/products/, outside static: syncs never touch them).
ensure_upload_dirs()
app.mount("/uploads", StaticFiles(directory=UPLOADS_DIR), name="uploads")


@app.get("/", include_in_schema=False)
@app.get("/caisse", include_in_schema=False)
def cashier_app():
    """Cashier web app: Caisse / Cuisine / Bar / Stock / Rapports / Réglages."""
    return FileResponse(STATIC_DIR / "caisse.html")


@app.get("/serveur", include_in_schema=False)
def waiter_app():
    """Standalone waiter phone app (login, tables, menu, ready, bill)."""
    return FileResponse(STATIC_DIR / "serveur.html")


@app.get("/sw.js", include_in_schema=False)
def service_worker():
    """PWA service worker, served from root so its scope covers / and
    /serveur (a worker under /static/ could only control /static/)."""
    return FileResponse(
        STATIC_DIR / "sw.js",
        media_type="application/javascript",
        headers={"Service-Worker-Allowed": "/", "Cache-Control": "no-cache"},
    )


@app.websocket("/ws")
async def websocket_events(websocket: WebSocket, token: str = Query(default="")):
    """Realtime events: order_created, ticket_ready, ticket_status,
    table_status, order_paid, shift_started/ended, stock_low,
    print_done, print_failed."""
    if is_tunnel_request(websocket.headers):
        await websocket.close(code=4403)  # never exposed via the tunnel
        return
    if not decode_token(token):
        await websocket.close(code=4401)
        return
    await hub.connect(websocket)
    try:
        while True:
            await websocket.receive_text()  # ping/keepalive from clients
    except WebSocketDisconnect:
        hub.disconnect(websocket)
