from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import current_user, require_cashier
from ..models import CafeTable, Zone
from ..schemas import TableIn, TableOut, TablePatch
from ..serializers import table_out

router = APIRouter(prefix="/tables", tags=["tables"])


@router.get("", response_model=list[TableOut])
def list_tables(
    zone: Zone | None = None,
    db: Session = Depends(get_db), _: dict = Depends(current_user),
):
    query = db.query(CafeTable)
    if zone:
        query = query.filter(CafeTable.zone == zone)
    return [table_out(db, t) for t in query.order_by(CafeTable.number).all()]


@router.post("", response_model=TableOut, status_code=201)
def create_table(
    body: TableIn, db: Session = Depends(get_db), _: dict = Depends(require_cashier)
):
    if db.query(CafeTable).filter(CafeTable.number == body.number).first():
        raise HTTPException(409, "Numéro de table déjà utilisé")
    table = CafeTable(number=body.number, zone=body.zone, capacity=body.capacity)
    db.add(table)
    db.commit()
    db.refresh(table)
    return table_out(db, table)


@router.patch("/{table_id}", response_model=TableOut)
def update_table(
    table_id: int, body: TablePatch,
    db: Session = Depends(get_db), _: dict = Depends(require_cashier),
):
    table = db.get(CafeTable, table_id)
    if not table:
        raise HTTPException(404, "Table introuvable")
    for field, value in body.model_dump(exclude_unset=True).items():
        setattr(table, field, value)
    db.commit()
    db.refresh(table)
    return table_out(db, table)


@router.delete("/{table_id}", status_code=204)
def delete_table(
    table_id: int, db: Session = Depends(get_db), _: dict = Depends(require_cashier)
):
    table = db.get(CafeTable, table_id)
    if not table:
        raise HTTPException(404, "Table introuvable")
    db.delete(table)
    db.commit()
