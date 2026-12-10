"""Clôture de caisse (rapport Z): end-of-day cash check, cashier only.

The cashier counts the drawer, enters the fond de caisse (opening
float) and the espèces comptées; the system snapshots today's totals,
computes espèces attendues = fond + espèces encaissées and the écart,
saves the closure and prints the Z ticket on the cashier printer.
Closing never blocks orders (the next day just works); a second
closure the same day needs an explicit confirmation so a double-click
can't silently create two Z reports.
"""
from datetime import datetime, time, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from .. import printing
from ..db import get_db
from ..deps import require_cashier
from ..models import CashClosure, Order, OrderStatus, Payment
from ..schemas import ClosureIn, ClosureOut, ClosurePreviewOut

router = APIRouter(
    prefix="/closures", tags=["closures"],
    dependencies=[Depends(require_cashier)],
)


def _today_bounds() -> tuple[datetime, datetime, object]:
    """Local café day [start, end) converted to UTC for stored times."""
    local_today = datetime.now().astimezone().date()
    local_start = datetime.combine(local_today, time.min).astimezone()
    start = local_start.astimezone(timezone.utc)
    return start, start + timedelta(days=1), local_today


def _totals(db: Session) -> dict:
    start, end, business_date = _today_bounds()
    orders = (
        db.query(Order)
        .filter(Order.status == OrderStatus.paid,
                Order.paid_at >= start, Order.paid_at < end)
        .all()
    )
    payments = (
        db.query(Payment)
        .filter(Payment.created_at >= start, Payment.created_at < end)
        .all()
    )
    open_orders = (
        db.query(Order).filter(Order.status == OrderStatus.open).all()
    )

    def net(method: str) -> float:
        # Cash actually kept: amount received minus change given.
        return round(sum(p.amount - p.change_given for p in payments
                         if p.method == method), 2)

    revenue = round(sum(o.total for o in orders), 2)
    return {
        "business_date": business_date,
        "revenue": revenue,
        "orders_paid": len(orders),
        "cash_total": net("cash"),
        "card_total": net("card"),
        "discounts": round(sum(p.discount for p in payments), 2),
        "average_ticket": round(revenue / len(orders), 2) if orders else 0.0,
        "open_orders": len(open_orders),
        "open_orders_total": round(sum(o.total for o in open_orders), 2),
    }


def _out(closure: CashClosure) -> ClosureOut:
    return ClosureOut(
        id=closure.id,
        business_date=closure.business_date,
        closed_at=closure.closed_at,
        revenue=closure.revenue,
        orders_paid=closure.orders_paid,
        cash_total=closure.cash_total,
        card_total=closure.card_total,
        discounts=closure.discounts,
        average_ticket=closure.average_ticket,
        open_orders=closure.open_orders,
        opening_float=closure.opening_float,
        counted_cash=closure.counted_cash,
        expected_cash=closure.expected_cash,
        difference=closure.difference,
    )


@router.get("/today", response_model=ClosurePreviewOut)
def closure_preview(db: Session = Depends(get_db)):
    """Today's totals for the clôture modal (nothing is saved yet)."""
    totals = _totals(db)
    todays = (
        db.query(CashClosure)
        .filter(CashClosure.business_date == totals["business_date"])
        .order_by(CashClosure.id.desc())
        .all()
    )
    return ClosurePreviewOut(
        **totals,
        already_closed_today=len(todays),
        last_closure_at=todays[0].closed_at if todays else None,
    )


@router.post("", response_model=ClosureOut, status_code=201)
def close_register(body: ClosureIn, db: Session = Depends(get_db)):
    totals = _totals(db)
    already = (
        db.query(CashClosure)
        .filter(CashClosure.business_date == totals["business_date"])
        .count()
    )
    if already and not body.confirm_duplicate:
        raise HTTPException(
            409,
            "La caisse a déjà été clôturée aujourd'hui. "
            "Confirmez pour enregistrer une nouvelle clôture.")
    expected = round(body.opening_float + totals["cash_total"], 2)
    closure = CashClosure(
        business_date=totals["business_date"],
        revenue=totals["revenue"],
        orders_paid=totals["orders_paid"],
        cash_total=totals["cash_total"],
        card_total=totals["card_total"],
        discounts=totals["discounts"],
        average_ticket=totals["average_ticket"],
        open_orders=totals["open_orders"],
        opening_float=round(body.opening_float, 2),
        counted_cash=round(body.counted_cash, 2),
        expected_cash=expected,
        difference=round(body.counted_cash - expected, 2),
    )
    db.add(closure)
    db.commit()
    db.refresh(closure)
    # Rapport Z on the cashier printer (background, failure only toasts).
    printing.queue_closure_z(db, closure.id)
    return _out(closure)


@router.get("", response_model=list[ClosureOut])
def closure_history(db: Session = Depends(get_db)):
    """Past clôtures, newest first (shown under Rapports)."""
    rows = (
        db.query(CashClosure)
        .order_by(CashClosure.id.desc())
        .limit(30)
        .all()
    )
    return [_out(row) for row in rows]
