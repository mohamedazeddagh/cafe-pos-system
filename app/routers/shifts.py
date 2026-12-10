from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import active_shift, require_cashier
from ..events import hub
from ..models import Shift, Waiter
from ..schemas import ShiftOut, ShiftStartIn

router = APIRouter(prefix="/shifts", tags=["shifts"])


def _out(shift: Shift) -> ShiftOut:
    return ShiftOut(
        id=shift.id, waiter_id=shift.waiter_id, waiter_name=shift.waiter.name,
        zone=shift.zone, started_at=shift.started_at, ended_at=shift.ended_at,
    )


@router.get("/active", response_model=list[ShiftOut])
def list_active(db: Session = Depends(get_db)):
    shifts = db.query(Shift).filter(Shift.ended_at.is_(None)).all()
    return [_out(s) for s in shifts]


@router.post("/start", response_model=ShiftOut, status_code=201)
def start_shift(
    body: ShiftStartIn,
    db: Session = Depends(get_db), _: dict = Depends(require_cashier),
):
    """Cashier records that a waiter started work and his zone (salle/terrasse).

    The two replacement waiters simply get started in the zone they cover.
    """
    waiter = db.get(Waiter, body.waiter_id)
    if not waiter or not waiter.active:
        raise HTTPException(404, "Serveur introuvable")
    if active_shift(db, waiter.id):
        raise HTTPException(409, "Serveur déjà en service")
    shift = Shift(waiter_id=waiter.id, zone=body.zone)
    db.add(shift)
    db.commit()
    db.refresh(shift)
    hub.publish("shift_started", {"waiter_id": waiter.id, "zone": body.zone.value})
    return _out(shift)


@router.post("/{shift_id}/end", response_model=ShiftOut)
def end_shift(
    shift_id: int, db: Session = Depends(get_db), _: dict = Depends(require_cashier)
):
    shift = db.get(Shift, shift_id)
    if not shift or shift.ended_at is not None:
        raise HTTPException(404, "Service introuvable ou déjà terminé")
    shift.ended_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(shift)
    hub.publish("shift_ended", {"waiter_id": shift.waiter_id})
    return _out(shift)
