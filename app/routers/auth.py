from datetime import datetime, time, timezone

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import active_shift, current_user, require_waiter
from ..models import Order, Settings, Waiter
from ..schemas import (
    CashierLoginIn, TokenOut, WaiterLoginIn, WaiterProfileOut,
)
from ..security import create_token, encrypt_secret, hash_password, verify_password

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/waiter/login", response_model=TokenOut)
def waiter_login(body: WaiterLoginIn, db: Session = Depends(get_db)):
    """Waiter picks his name from the list, then enters his password.

    First login (no password set yet) defines the password. The waiter must
    be on shift (cashier started his service with a zone) to log in.
    """
    waiter = db.get(Waiter, body.waiter_id)
    if not waiter or not waiter.active:
        raise HTTPException(404, "Serveur introuvable")
    if not active_shift(db, waiter.id):
        raise HTTPException(403, "Pas encore en service")
    if waiter.password_hash is None:
        waiter.password_hash = hash_password(body.password)
        waiter.password_enc = encrypt_secret(body.password)
        db.commit()
    elif not verify_password(body.password, waiter.password_hash):
        raise HTTPException(401, "Nom ou mot de passe incorrect")
    return TokenOut(
        token=create_token(str(waiter.id), "waiter"),
        role="waiter", waiter_id=waiter.id, waiter_name=waiter.name,
    )


@router.post("/cashier/login", response_model=TokenOut)
def cashier_login(body: CashierLoginIn, db: Session = Depends(get_db)):
    settings = db.get(Settings, 1)
    if not settings or not settings.cashier_code_hash:
        raise HTTPException(503, "Code caissier non configuré (lancer seed.py)")
    if not verify_password(body.code, settings.cashier_code_hash):
        raise HTTPException(401, "Code caissier incorrect")
    return TokenOut(token=create_token("cashier", "cashier"), role="cashier")


@router.get("/me")
def me(user: dict = Depends(current_user)):
    return {"role": user.get("role"), "subject": user.get("sub")}


@router.get("/waiter/profile", response_model=WaiterProfileOut)
def waiter_profile(
    waiter: Waiter = Depends(require_waiter), db: Session = Depends(get_db)
):
    """Real shift summary for the Profil screen (no placeholder numbers)."""
    shift = active_shift(db, waiter.id)
    # Orders taken this shift; without an active shift, today's (UTC).
    since = shift.started_at if shift else datetime.combine(
        datetime.now(timezone.utc).date(), time.min, tzinfo=timezone.utc
    )
    orders_taken = (
        db.query(func.count(Order.id))
        .filter(Order.waiter_id == waiter.id, Order.created_at >= since)
        .scalar()
    )
    return WaiterProfileOut(
        waiter_id=waiter.id,
        name=waiter.name,
        zone=shift.zone if shift else None,
        shift_started_at=shift.started_at if shift else None,
        orders_taken=orders_taken,
    )


