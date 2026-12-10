from fastapi import APIRouter, Depends, Header, HTTPException
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import require_cashier, verify_cashier_code
from ..models import Order, Shift, Waiter, utcnow
from ..schemas import PasswordIn, WaiterIn, WaiterOut, WaiterPatch
from ..security import decrypt_secret, encrypt_secret, hash_password
from ..serializers import waiter_out

router = APIRouter(prefix="/waiters", tags=["waiters"])


@router.get("", response_model=list[WaiterOut])
def list_waiters(db: Session = Depends(get_db)):
    """Public list for the waiter login screen (name picker). No passwords.

    Soft-deleted waiters (active=False, kept only so their order history
    keeps its name in reports/tickets) are excluded everywhere: login
    picker, cashier roster and Réglages.
    """
    waiters = (
        db.query(Waiter).filter(Waiter.active.is_(True)).order_by(Waiter.id).all()
    )
    return [waiter_out(db, w) for w in waiters]


@router.post("", response_model=WaiterOut, status_code=201)
def create_waiter(
    body: WaiterIn, db: Session = Depends(get_db), _: dict = Depends(require_cashier)
):
    existing = db.query(Waiter).filter(Waiter.name == body.name).first()
    if existing and existing.active:
        raise HTTPException(409, "Un serveur avec ce nom existe déjà")
    if existing:
        # Re-adding a previously deleted waiter (soft-deleted for history):
        # reactivate the same row instead of hitting the unique-name clash.
        waiter = existing
        waiter.active = True
        waiter.photo_url = body.photo_url
        waiter.pay_day = body.pay_day
        waiter.password_hash = None
        waiter.password_enc = None
    else:
        waiter = Waiter(name=body.name, photo_url=body.photo_url,
                        pay_day=body.pay_day)
        db.add(waiter)
    if body.password:
        waiter.password_hash = hash_password(body.password)
        waiter.password_enc = encrypt_secret(body.password)
    db.commit()
    db.refresh(waiter)
    return waiter_out(db, waiter)


@router.patch("/{waiter_id}", response_model=WaiterOut)
def update_waiter(
    waiter_id: int, body: WaiterPatch,
    db: Session = Depends(get_db), _: dict = Depends(require_cashier),
):
    waiter = db.get(Waiter, waiter_id)
    if not waiter:
        raise HTTPException(404, "Serveur introuvable")
    for field, value in body.model_dump(exclude_unset=True).items():
        setattr(waiter, field, value)
    db.commit()
    db.refresh(waiter)
    return waiter_out(db, waiter)


@router.delete("/{waiter_id}", status_code=204)
def delete_waiter(
    waiter_id: int, db: Session = Depends(get_db), _: dict = Depends(require_cashier)
):
    waiter = db.get(Waiter, waiter_id)
    if not waiter:
        raise HTTPException(404, "Serveur introuvable")
    has_orders = (
        db.query(Order.id).filter(Order.waiter_id == waiter.id).first()
        is not None
    )
    if has_orders:
        # orders.waiter_id is NOT NULL and history must keep his name in
        # reports/tickets: soft-delete. He disappears from the login list,
        # roster and Réglages (list filters active), can no longer log in
        # or start a shift, and any open shift is ended now.
        waiter.active = False
        for shift in waiter.shifts:
            if shift.ended_at is None:
                shift.ended_at = utcnow()
    else:
        # No order history: hard delete, removing his shifts first
        # (shifts.waiter_id is NOT NULL — deleting the waiter alone 500s).
        db.query(Shift).filter(Shift.waiter_id == waiter.id).delete(
            synchronize_session=False
        )
        db.delete(waiter)
    db.commit()


@router.get("/{waiter_id}/password")
def view_password(
    waiter_id: int,
    db: Session = Depends(get_db),
    _: dict = Depends(require_cashier),
    x_cashier_code: str | None = Header(default=None),
):
    """Viewing a waiter's password requires re-entering the cashier code."""
    verify_cashier_code(db, x_cashier_code)
    waiter = db.get(Waiter, waiter_id)
    if not waiter:
        raise HTTPException(404, "Serveur introuvable")
    return {"waiter_id": waiter.id, "password": decrypt_secret(waiter.password_enc)}


@router.put("/{waiter_id}/password")
def change_password(
    waiter_id: int, body: PasswordIn,
    db: Session = Depends(get_db),
    _: dict = Depends(require_cashier),
    x_cashier_code: str | None = Header(default=None),
):
    verify_cashier_code(db, x_cashier_code)
    waiter = db.get(Waiter, waiter_id)
    if not waiter:
        raise HTTPException(404, "Serveur introuvable")
    waiter.password_hash = hash_password(body.password)
    waiter.password_enc = encrypt_secret(body.password)
    db.commit()
    return {"ok": True}
