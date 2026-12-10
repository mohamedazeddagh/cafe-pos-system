from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import require_cashier
from ..events import hub
from ..models import StockItem, StockMovement
from ..schemas import (
    StockAdjustIn, StockItemIn, StockItemOut, StockItemPatch, StockMovementOut,
)
from ..serializers import stock_item_out

# Whole stock section is cashier-only (cashier code session).
router = APIRouter(
    prefix="/stock", tags=["stock"], dependencies=[Depends(require_cashier)]
)


@router.get("", response_model=list[StockItemOut])
def list_stock(db: Session = Depends(get_db)):
    items = db.query(StockItem).order_by(StockItem.name).all()
    return [stock_item_out(i) for i in items]


@router.get("/low", response_model=list[StockItemOut])
def low_stock(db: Session = Depends(get_db)):
    items = db.query(StockItem).all()
    return [stock_item_out(i) for i in items if i.level == "low"]


@router.post("", response_model=StockItemOut, status_code=201)
def create_stock_item(body: StockItemIn, db: Session = Depends(get_db)):
    if db.query(StockItem).filter(StockItem.name == body.name).first():
        raise HTTPException(409, "Article de stock déjà existant")
    item = StockItem(**body.model_dump())
    db.add(item)
    db.flush()
    if item.quantity:
        db.add(StockMovement(stock_item_id=item.id, delta=item.quantity,
                             reason="Stock initial"))
    db.commit()
    db.refresh(item)
    return stock_item_out(item)


@router.patch("/{item_id}", response_model=StockItemOut)
def update_stock_item(item_id: int, body: StockItemPatch, db: Session = Depends(get_db)):
    item = db.get(StockItem, item_id)
    if not item:
        raise HTTPException(404, "Article introuvable")
    data = body.model_dump(exclude_unset=True)
    if "quantity" in data and data["quantity"] is not None:
        delta = data["quantity"] - item.quantity
        if delta:
            db.add(StockMovement(stock_item_id=item.id, delta=delta,
                                 reason="Inventaire / correction"))
    for field, value in data.items():
        setattr(item, field, value)
    db.commit()
    db.refresh(item)
    return stock_item_out(item)


@router.delete("/{item_id}", status_code=204)
def delete_stock_item(item_id: int, db: Session = Depends(get_db)):
    item = db.get(StockItem, item_id)
    if not item:
        raise HTTPException(404, "Article introuvable")
    db.query(StockMovement).filter(StockMovement.stock_item_id == item.id).delete()
    db.delete(item)
    db.commit()


@router.post("/{item_id}/adjust", response_model=StockItemOut)
def adjust_stock(item_id: int, body: StockAdjustIn, db: Session = Depends(get_db)):
    """Entrée / sortie de stock (+24 bouteilles, -1 kg café, perte...)."""
    item = db.get(StockItem, item_id)
    if not item:
        raise HTTPException(404, "Article introuvable")
    item.quantity = round(item.quantity + body.delta, 3)
    db.add(StockMovement(stock_item_id=item.id, delta=body.delta, reason=body.reason))
    db.commit()
    db.refresh(item)
    if item.level == "low":
        hub.publish("stock_low", {"id": item.id, "name": item.name,
                                  "quantity": item.quantity, "unit": item.unit})
    return stock_item_out(item)


@router.get("/{item_id}/movements", response_model=list[StockMovementOut])
def movements(item_id: int, db: Session = Depends(get_db)):
    rows = (
        db.query(StockMovement)
        .filter(StockMovement.stock_item_id == item_id)
        .order_by(StockMovement.id.desc())
        .all()
    )
    return [
        StockMovementOut(id=r.id, stock_item_id=r.stock_item_id, delta=r.delta,
                         reason=r.reason, created_at=r.created_at)
        for r in rows
    ]
