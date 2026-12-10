from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import require_cashier
from .. import printing
from ..events import hub
from ..models import Order, OrderStatus, Payment, TableStatus
from ..schemas import PaymentIn, PaymentOut

router = APIRouter(prefix="/payments", tags=["payments"])


@router.post("", response_model=PaymentOut, status_code=201)
def pay_order(
    body: PaymentIn,
    db: Session = Depends(get_db), user: dict = Depends(require_cashier),
):
    """Take payment, close the order and free the table.

    Cashier only: the waiter phone app just shows whether the bill is
    paid or not, he never encaisses.
    """
    order = db.get(Order, body.order_id)
    if not order or order.status != OrderStatus.open:
        raise HTTPException(404, "Commande ouverte introuvable")
    due = round(order.total - body.discount, 2)
    if body.amount < due:
        raise HTTPException(400, f"Montant insuffisant : {due} MAD à payer")
    payment = Payment(
        order_id=order.id, amount=body.amount, discount=body.discount,
        change_given=round(body.amount - due, 2), method=body.method,
    )
    order.status = OrderStatus.paid
    order.paid_at = datetime.now(timezone.utc)
    order.table.status = TableStatus.free
    db.add(payment)
    db.commit()
    db.refresh(payment)
    hub.publish("order_paid", {"order_id": order.id, "table_id": order.table_id,
                               "table_number": order.table.number,
                               "waiter_id": order.waiter_id,
                               "total": order.total})
    hub.publish("table_status", {"table_id": order.table_id, "status": "free"})
    # Payment receipt prints by itself on the cashier printer; the popup
    # Imprimer/Télécharger stays as manual fallback.
    printing.queue_payment_receipt(db, payment.id)
    return PaymentOut(
        id=payment.id, order_id=payment.order_id, amount=payment.amount,
        discount=payment.discount, change_given=payment.change_given,
        method=payment.method, created_at=payment.created_at,
    )
