from sqlalchemy.orm import Session

from .deps import active_shift
from .models import (
    CafeTable, MenuItem, Order, OrderStatus, StockItem, Ticket, TicketKind,
    TicketStatus, Waiter,
)
from .schemas import (
    MenuItemOut, OrderItemOut, OrderOut, PaymentOut, StockItemOut, TableOut,
    TicketItemOut, TicketOut, WaiterOut,
)


def waiter_out(db: Session, waiter: Waiter) -> WaiterOut:
    shift = active_shift(db, waiter.id)
    return WaiterOut(
        id=waiter.id, name=waiter.name, photo_url=waiter.photo_url,
        pay_day=waiter.pay_day, active=waiter.active,
        has_password=bool(waiter.password_hash),
        on_shift=shift is not None,
        shift_zone=shift.zone if shift else None,
    )


def table_out(db: Session, table: CafeTable) -> TableOut:
    open_order = (
        db.query(Order)
        .filter(Order.table_id == table.id, Order.status == OrderStatus.open)
        .first()
    )
    ready = 0
    if open_order:
        ready = sum(
            1 for t in open_order.tickets
            if t.status == TicketStatus.ready and t.kind != TicketKind.serveur
        )
    return TableOut(
        id=table.id, number=table.number, zone=table.zone,
        capacity=table.capacity, status=table.status.value,
        open_order_id=open_order.id if open_order else None,
        open_order_total=open_order.total if open_order else None,
        open_order_created_at=open_order.created_at if open_order else None,
        ready_tickets=ready,
    )


def menu_item_out(item: MenuItem) -> MenuItemOut:
    return MenuItemOut(
        id=item.id, name=item.name, price=item.price,
        destination=item.destination, category=item.category,
        photo_url=item.photo_url, active=item.active,
    )


def stock_item_out(item: StockItem) -> StockItemOut:
    ratio = item.quantity / item.low_threshold if item.low_threshold > 0 else 1.0
    return StockItemOut(
        id=item.id, name=item.name, unit=item.unit, quantity=item.quantity,
        low_threshold=item.low_threshold, level=item.level,
        level_ratio=round(ratio, 3),
    )


def ticket_out(ticket: Ticket) -> TicketOut:
    return TicketOut(
        id=ticket.id, order_id=ticket.order_id,
        order_status=ticket.order.status.value, kind=ticket.kind,
        status=ticket.status, table_number=ticket.table_number,
        zone=ticket.zone, waiter_name=ticket.waiter_name,
        created_at=ticket.created_at, printed_at=ticket.printed_at,
        ready_at=ticket.ready_at,
        items=[
            TicketItemOut(id=i.id, order_item_id=i.order_item_id, name=i.name,
                          quantity=i.quantity, note=i.note)
            for i in ticket.items
        ],
    )


def order_out(order: Order) -> OrderOut:
    return OrderOut(
        id=order.id, table_id=order.table_id,
        table_number=order.table.number, zone=order.table.zone,
        waiter_id=order.waiter_id, waiter_name=order.waiter.name,
        status=order.status.value, source=order.source or "serveur",
        total=order.total,
        created_at=order.created_at, paid_at=order.paid_at,
        payment=PaymentOut(
            id=p.id, order_id=p.order_id, amount=p.amount,
            discount=p.discount, change_given=p.change_given,
            method=p.method, created_at=p.created_at,
        ) if (p := order.payments[-1] if order.payments else None) else None,
        items=[
            OrderItemOut(
                id=i.id, menu_item_id=i.menu_item_id, name=i.name, price=i.price,
                quantity=i.quantity, note=i.note, destination=i.destination,
                status=i.status,
            )
            for i in order.items
        ],
        tickets=[ticket_out(t) for t in order.tickets],
    )
