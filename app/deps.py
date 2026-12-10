from fastapi import Depends, Header, HTTPException
from sqlalchemy.orm import Session

from .db import get_db
from .models import Settings, Shift, Waiter
from .security import decode_token, verify_password


def current_user(authorization: str | None = Header(default=None)) -> dict:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(401, "Token manquant")
    payload = decode_token(authorization.split(" ", 1)[1].strip())
    if not payload:
        raise HTTPException(401, "Token invalide ou expiré")
    return payload


def require_cashier(user: dict = Depends(current_user)) -> dict:
    """Stock / Rapports / Réglages: cashier session only (opened with the cashier code)."""
    if user.get("role") != "cashier":
        raise HTTPException(403, "Session caissier requise")
    return user


def require_waiter(
    user: dict = Depends(current_user), db: Session = Depends(get_db)
) -> Waiter:
    if user.get("role") != "waiter":
        raise HTTPException(403, "Session serveur requise")
    waiter = db.get(Waiter, int(user["sub"]))
    if not waiter or not waiter.active:
        raise HTTPException(403, "Serveur inactif")
    return waiter


def active_shift(db: Session, waiter_id: int) -> Shift | None:
    return (
        db.query(Shift)
        .filter(Shift.waiter_id == waiter_id, Shift.ended_at.is_(None))
        .order_by(Shift.id.desc())
        .first()
    )


def verify_cashier_code(db: Session, code: str | None) -> None:
    """Extra gate for viewing/changing waiter passwords."""
    settings = db.get(Settings, 1)
    if not settings or not settings.cashier_code_hash:
        raise HTTPException(503, "Code caissier non configuré (lancer seed.py)")
    if not code or not verify_password(code, settings.cashier_code_hash):
        raise HTTPException(403, "Code caissier incorrect")
