"""Client QR menu: public endpoints behind the QR code on each table.

No login: the client scans the table QR, sees the exact same menu as
the caisse (same menu_items rows, photos, prices, barman/cuisinier
destinations) and orders from the table. Orders go through the shared
place_order() so tickets split bar/cuisine, auto-print routing, the
caisse Commande panel and the waiter app all behave as usual.

Waiter assignment for a client order, in order:
1. the waiter of the table's already-open order (addition continues);
2. a waiter currently in service in the table's zone (latest shift);
3. any waiter currently in service (other zone);
4. the first active waiter, then any waiter at all — the order is
   still accepted so the client is never blocked; only a database
   with zero waiters returns 503.
"""
import time
from collections import defaultdict, deque

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import Response
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import (
    CafeTable, MenuItem, Order, OrderStatus, Settings, Shift, TicketKind,
    TicketStatus, Waiter,
)
from ..qr import qr_svg
from ..schemas import ClientAdditionOut, ClientMenuOut, ClientOrderIn
from ..serializers import menu_item_out, order_out
from .orders import place_order

router = APIRouter(prefix="/client", tags=["client-menu"])

# Rate sanity for the public endpoint: max orders per (IP, table)
# inside a sliding window. In-memory is fine for one café PC process.
_RATE_MAX = 10
_RATE_WINDOW = 300.0  # seconds
_rate_hits: dict[tuple[str, int], deque] = defaultdict(deque)


def _check_rate(request: Request, table_number: int) -> None:
    # Via the public tunnel every client would share cloudflared's
    # 127.0.0.1; Cloudflare's cf-connecting-ip keeps them distinct.
    ip = (request.headers.get("cf-connecting-ip")
          or (request.client.host if request.client else "?"))
    hits = _rate_hits[(ip, table_number)]
    now = time.monotonic()
    while hits and now - hits[0] > _RATE_WINDOW:
        hits.popleft()
    if len(hits) >= _RATE_MAX:
        raise HTTPException(
            429, "Trop de commandes envoyées, veuillez patienter un instant")
    hits.append(now)


def _table_by_number(db: Session, number: int) -> CafeTable:
    table = db.query(CafeTable).filter(CafeTable.number == number).first()
    if not table:
        raise HTTPException(404, "Table introuvable")
    return table


def _open_order(db: Session, table: CafeTable) -> Order | None:
    return (
        db.query(Order)
        .filter(Order.table_id == table.id, Order.status == OrderStatus.open)
        .first()
    )


def _preparation(order: Order) -> str:
    """Client-facing state of the latest bar/cuisine round."""
    if order.status == OrderStatus.paid:
        return "payee"
    station = [t for t in order.tickets if t.kind != TicketKind.serveur]
    if not station:
        return "en_preparation"
    latest_id = max(t.id for t in station)
    # Tickets of one round are created together; take the newest group
    # sharing the latest creation batch (ids within the round).
    latest = [t for t in station if t.id > latest_id - 3
              and t.created_at == max(s.created_at for s in station)]
    if all(t.status == TicketStatus.served for t in latest):
        return "servi"
    if all(t.status in (TicketStatus.ready, TicketStatus.served)
           for t in latest):
        return "pret"
    return "en_preparation"


def _addition_out(order: Order) -> ClientAdditionOut:
    full = order_out(order)
    return ClientAdditionOut(
        order_id=order.id, status=order.status.value,
        source=order.source or "serveur", total=order.total,
        items=full.items, preparation=_preparation(order),
    )


def _assign_waiter(db: Session, table: CafeTable) -> Waiter:
    open_order = _open_order(db, table)
    if open_order:
        return open_order.waiter
    shifts = (
        db.query(Shift)
        .filter(Shift.ended_at.is_(None))
        .order_by(Shift.id.desc())
        .all()
    )
    for shift in shifts:  # waiter in service in this table's zone
        if shift.zone == table.zone and shift.waiter.active:
            return shift.waiter
    for shift in shifts:  # any waiter in service
        if shift.waiter.active:
            return shift.waiter
    waiter = (
        db.query(Waiter).filter(Waiter.active.is_(True))
        .order_by(Waiter.id).first()
        or db.query(Waiter).order_by(Waiter.id).first()
    )
    if not waiter:
        raise HTTPException(503, "Aucun serveur configuré pour le moment")
    return waiter


@router.get("/menu", response_model=ClientMenuOut)
def client_menu(table: int = Query(ge=1), db: Session = Depends(get_db)):
    """Menu + current addition for one table (QR code target data)."""
    cafe_table = _table_by_number(db, table)
    settings = db.get(Settings, 1)
    items = (
        db.query(MenuItem).filter(MenuItem.active.is_(True))
        .order_by(MenuItem.destination, MenuItem.category, MenuItem.name)
        .all()
    )
    open_order = _open_order(db, cafe_table)
    return ClientMenuOut(
        cafe_name=settings.cafe_name if settings else "Café",
        table_id=cafe_table.id, table_number=cafe_table.number,
        zone=cafe_table.zone, table_status=cafe_table.status.value,
        menu=[menu_item_out(i) for i in items],
        addition=_addition_out(open_order) if open_order else None,
    )


@router.post("/orders", response_model=ClientAdditionOut, status_code=201)
def client_order(body: ClientOrderIn, request: Request,
                 db: Session = Depends(get_db)):
    """Client sends an order from the table QR menu."""
    table = _table_by_number(db, body.table)
    if sum(line.quantity for line in body.items) > 60:
        raise HTTPException(422, "Commande trop grande")
    _check_rate(request, body.table)
    waiter = _assign_waiter(db, table)
    lines = []
    for line in body.items:
        note = line.note
        if body.note:
            note = f"{body.note} — {note}" if note else body.note
        lines.append((line.menu_item_id, line.quantity, note))
    order = place_order(db, table, waiter, lines, source="client_qr")
    return _addition_out(order)


@router.get("/orders/{order_id}", response_model=ClientAdditionOut)
def client_order_status(order_id: int, table: int = Query(ge=1),
                        db: Session = Depends(get_db)):
    """Polling for the confirmation screen (en préparation / prêt)."""
    cafe_table = _table_by_number(db, table)
    order = db.get(Order, order_id)
    if not order or order.table_id != cafe_table.id:
        raise HTTPException(404, "Commande introuvable")
    return _addition_out(order)


@router.get("/qr.svg", include_in_schema=False)
def client_qr_svg(url: str = Query(min_length=1, max_length=213)):
    """QR image (SVG) for a table menu URL, generated locally.

    Used by Réglages → Tables & Zones to show/print the QR cards; the
    caisse passes the LAN URL built from its own location.host.
    """
    try:
        svg = qr_svg(url)
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    return Response(svg, media_type="image/svg+xml",
                    headers={"Cache-Control": "no-cache"})
