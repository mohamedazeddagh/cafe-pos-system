from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import current_user
from ..events import hub
from ..models import OrderItem, Ticket, TicketKind, TicketStatus, utcnow
from ..schemas import TicketOut, TicketPrintedIn, TicketStatusIn
from ..serializers import ticket_out

router = APIRouter(prefix="/tickets", tags=["tickets"])


@router.get("", response_model=list[TicketOut])
def list_tickets(
    kind: TicketKind | None = None,
    status: TicketStatus | None = None,
    db: Session = Depends(get_db), _: dict = Depends(current_user),
):
    """Kitchen / bar screens poll or subscribe (WebSocket) for their tickets."""
    query = db.query(Ticket)
    if kind:
        query = query.filter(Ticket.kind == kind)
    if status:
        query = query.filter(Ticket.status == status)
    return [ticket_out(t) for t in query.order_by(Ticket.id.desc()).limit(200).all()]


@router.post("/printed", response_model=list[TicketOut])
def mark_tickets_printed(
    body: TicketPrintedIn,
    db: Session = Depends(get_db), _: dict = Depends(current_user),
):
    """Cashier printed these billets: stamp printed_at so the UI switches
    the button to « Réimprimer » and the new-order banner clears."""
    tickets = (
        db.query(Ticket).filter(Ticket.id.in_(body.ticket_ids)).all()
    )
    if len(tickets) != len(set(body.ticket_ids)):
        raise HTTPException(404, "Ticket introuvable")
    now = utcnow()
    for ticket in tickets:
        ticket.printed_at = now
    db.commit()
    for ticket in tickets:
        db.refresh(ticket)
    hub.publish("tickets_printed", {"ticket_ids": [t.id for t in tickets]})
    return [ticket_out(t) for t in tickets]


@router.get("/{ticket_id}", response_model=TicketOut)
def get_ticket(
    ticket_id: int, db: Session = Depends(get_db), _: dict = Depends(current_user)
):
    ticket = db.get(Ticket, ticket_id)
    if not ticket:
        raise HTTPException(404, "Ticket introuvable")
    return ticket_out(ticket)


@router.patch("/{ticket_id}/status", response_model=TicketOut)
def update_ticket_status(
    ticket_id: int, body: TicketStatusIn,
    db: Session = Depends(get_db), _: dict = Depends(current_user),
):
    ticket = db.get(Ticket, ticket_id)
    if not ticket:
        raise HTTPException(404, "Ticket introuvable")
    ticket.status = body.status
    if body.status == TicketStatus.ready:
        ticket.ready_at = utcnow()
    if ticket.kind != TicketKind.serveur:
        for line in ticket.items:
            item = db.get(OrderItem, line.order_item_id)
            if item:
                item.status = body.status
    db.commit()
    db.refresh(ticket)
    event = "ticket_ready" if body.status == TicketStatus.ready else "ticket_status"
    hub.publish(event, {
        "ticket_id": ticket.id, "order_id": ticket.order_id,
        "kind": ticket.kind.value,
        "status": ticket.status.value, "table_number": ticket.table_number,
        "zone": ticket.zone.value, "waiter_name": ticket.waiter_name,
    })
    return ticket_out(ticket)


@router.get("/{ticket_id}/text")
def ticket_text(
    ticket_id: int, db: Session = Depends(get_db), _: dict = Depends(current_user)
):
    """Plain-text rendering of the paper ticket (80mm preview / ESC-POS later)."""
    ticket = db.get(Ticket, ticket_id)
    if not ticket:
        raise HTTPException(404, "Ticket introuvable")
    lines = [
        f"*** {ticket.kind.value.upper()} ***",
        f"TABLE N° {ticket.table_number}",
        ticket.zone.value.capitalize(),
        f"Serveur : {ticket.waiter_name}",
        "-" * 32,
    ]
    total = 0.0
    for item in ticket.items:
        order_item = db.get(OrderItem, item.order_item_id)
        price = order_item.price if order_item else 0
        total += price * item.quantity
        if ticket.kind in (TicketKind.serveur, TicketKind.caisse):
            lines.append(f"{item.quantity} x {item.name}  {price * item.quantity:.2f} DH")
        else:
            lines.append(f"{item.quantity} x {item.name}")
        if item.note:
            lines.append(f"    ({item.note})")
    lines.append("-" * 32)
    if ticket.kind in (TicketKind.serveur, TicketKind.caisse):
        lines.append(f"TOTAL : {total:.2f} DH")
    lines.append(ticket.created_at.strftime("%d/%m/%Y %H:%M"))
    return {"ticket_id": ticket.id, "text": "\n".join(lines)}
