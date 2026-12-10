from collections import defaultdict

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import active_shift, current_user, require_waiter
from .. import printing
from ..events import hub
from ..models import (
    CafeTable, Destination, MenuItem, Order, OrderItem, OrderStatus,
    TableStatus, Ticket, TicketItem, TicketKind, Waiter,
)
from ..schemas import OrderIn, OrderOut
from ..serializers import order_out

router = APIRouter(prefix="/orders", tags=["orders"])

_KIND_BY_DESTINATION = {
    Destination.bar: TicketKind.bar,
    Destination.cuisine: TicketKind.cuisine,
    # Legacy rows only (migrated at startup): route to the bar, never
    # create a caisse-kind ticket for a new order.
    Destination.caisse: TicketKind.bar,
}


def place_order(db: Session, table: CafeTable, waiter: Waiter,
                lines: list[tuple[int, int, str | None]],
                source: str = "serveur") -> Order:
    """Shared order placement (waiter app + client QR menu).

    Items split into bar / cuisine tickets, plus one serveur ticket with
    everything. Re-ordering on an occupied table appends to its open
    order and prints a new round of tickets. Auto-print routing and the
    realtime events are identical whatever the source.
    """
    # Validate everything before mutating anything.
    resolved: list[tuple[MenuItem, int, str | None]] = []
    for menu_item_id, quantity, note in lines:
        menu_item = db.get(MenuItem, menu_item_id)
        if not menu_item or not menu_item.active:
            raise HTTPException(404, f"Produit {menu_item_id} introuvable")
        resolved.append((menu_item, quantity, note))

    order = (
        db.query(Order)
        .filter(Order.table_id == table.id, Order.status == OrderStatus.open)
        .first()
    )
    if order is None:
        order = Order(table_id=table.id, waiter_id=waiter.id, source=source)
        db.add(order)
        db.flush()
    elif source == "client_qr":
        # The addition now also contains a client QR round: flag it so
        # the caisse badge shows even if a waiter opened the table.
        order.source = "client_qr"
    table.status = TableStatus.occupied

    new_items: list[OrderItem] = []
    for menu_item, quantity, note in resolved:
        item = OrderItem(
            order_id=order.id, menu_item_id=menu_item.id, name=menu_item.name,
            price=menu_item.price, quantity=quantity, note=note,
            destination=menu_item.destination,
        )
        db.add(item)
        new_items.append(item)
    db.flush()

    grouped: dict[TicketKind, list[OrderItem]] = defaultdict(list)
    for item in new_items:
        grouped[_KIND_BY_DESTINATION[item.destination]].append(item)
    grouped[TicketKind.serveur] = list(new_items)

    created_tickets = []
    for kind, items in grouped.items():
        ticket = Ticket(
            order_id=order.id, kind=kind, table_number=table.number,
            zone=table.zone, waiter_name=waiter.name,
        )
        db.add(ticket)
        db.flush()
        for item in items:
            db.add(TicketItem(ticket_id=ticket.id, order_item_id=item.id,
                              name=item.name, quantity=item.quantity, note=item.note))
        created_tickets.append(ticket)
    db.commit()
    db.refresh(order)

    hub.publish("order_created", {
        "order_id": order.id, "table_number": table.number,
        "zone": table.zone.value, "waiter_name": waiter.name,
        "source": source,
        "ticket_ids": [t.id for t in created_tickets],
        "kinds": [t.kind.value for t in created_tickets],
        "items": [
            {"name": i.name, "quantity": i.quantity, "note": i.note,
             "destination": i.destination.value, "price": i.price}
            for i in new_items
        ],
        "total": round(sum(i.price * i.quantity for i in new_items), 2),
    })
    hub.publish("table_status", {"table_id": table.id, "status": "occupied"})
    # Paper comes out by itself: cuisine -> kitchen printer, bar ->
    # cashier printer, nothing else (no client bill until payment).
    # Background thread, never blocks the order.
    printing.queue_order_tickets(db, [t.id for t in created_tickets])
    return order


@router.post("", response_model=OrderOut, status_code=201)
def create_order(
    body: OrderIn,
    db: Session = Depends(get_db),
    waiter: Waiter = Depends(require_waiter),
):
    """Waiter sends an order from his phone app."""
    shift = active_shift(db, waiter.id)
    if not shift:
        raise HTTPException(403, "Pas encore en service")
    table = db.get(CafeTable, body.table_id)
    if not table:
        raise HTTPException(404, "Table introuvable")
    if table.zone != shift.zone:
        raise HTTPException(403, "Table hors de votre zone (salle/terrasse)")
    order = place_order(
        db, table, waiter,
        [(line.menu_item_id, line.quantity, line.note) for line in body.items],
        source="serveur",
    )
    return order_out(order)


@router.get("/open", response_model=list[OrderOut])
def open_orders(db: Session = Depends(get_db), _: dict = Depends(current_user)):
    orders = (
        db.query(Order).filter(Order.status == OrderStatus.open)
        .order_by(Order.id).all()
    )
    return [order_out(o) for o in orders]


@router.get("/{order_id}", response_model=OrderOut)
def get_order(
    order_id: int, db: Session = Depends(get_db), _: dict = Depends(current_user)
):
    order = db.get(Order, order_id)
    if not order:
        raise HTTPException(404, "Commande introuvable")
    return order_out(order)


@router.post("/{order_id}/cancel", response_model=OrderOut)
def cancel_order(
    order_id: int, db: Session = Depends(get_db), _: dict = Depends(current_user)
):
    order = db.get(Order, order_id)
    if not order or order.status != OrderStatus.open:
        raise HTTPException(404, "Commande ouverte introuvable")
    order.status = OrderStatus.cancelled
    order.table.status = TableStatus.free
    db.commit()
    db.refresh(order)
    hub.publish("table_status", {"table_id": order.table_id, "status": "free"})
    return order_out(order)
