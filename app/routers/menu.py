from pathlib import Path

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import current_user, require_cashier
from ..models import Destination, MenuItem
from ..schemas import MenuItemIn, MenuItemOut, MenuItemPatch
from ..serializers import menu_item_out
from ..uploads import MAX_PHOTO_BYTES, delete_product_photo, save_product_photo

router = APIRouter(prefix="/menu", tags=["menu"])


def _get_item(db: Session, item_id: int) -> MenuItem:
    item = db.get(MenuItem, item_id)
    if not item:
        raise HTTPException(404, "Produit introuvable")
    return item


@router.get("", response_model=None)
def list_menu(
    request: Request,
    destination: Destination | None = None,
    db: Session = Depends(get_db),
    authorization: str | None = Header(default=None),
):
    """Menu items API (authenticated) — and, with ?table=N, the public
    client QR menu page. The QR code on each table points at
    /menu?table=N; the caisse/waiter apps call plain /menu with a token.
    """
    if "table" in request.query_params:
        return FileResponse(
            Path(__file__).parent.parent / "static" / "menu.html")
    current_user(authorization)
    query = db.query(MenuItem).filter(MenuItem.active.is_(True))
    if destination:
        query = query.filter(MenuItem.destination == destination)
    return [menu_item_out(i).model_dump(mode="json")
            for i in query.order_by(MenuItem.name).all()]


@router.post("", response_model=MenuItemOut, status_code=201)
def create_item(
    body: MenuItemIn, db: Session = Depends(get_db), _: dict = Depends(require_cashier)
):
    item = MenuItem(**body.model_dump())
    db.add(item)
    db.commit()
    db.refresh(item)
    return menu_item_out(item)


@router.patch("/{item_id}", response_model=MenuItemOut)
def update_item(
    item_id: int, body: MenuItemPatch,
    db: Session = Depends(get_db), _: dict = Depends(require_cashier),
):
    item = _get_item(db, item_id)
    fields = body.model_dump(exclude_unset=True)
    old_photo = item.photo_url
    for field, value in fields.items():
        setattr(item, field, value)
    db.commit()
    db.refresh(item)
    # Clearing/replacing the photo via PATCH removes the old local file.
    if "photo_url" in fields and fields["photo_url"] != old_photo:
        delete_product_photo(old_photo)
    return menu_item_out(item)


@router.post("/{item_id}/photo", response_model=MenuItemOut)
async def upload_photo(
    item_id: int, request: Request,
    db: Session = Depends(get_db), _: dict = Depends(require_cashier),
):
    """Upload/replace a product photo. Raw image bytes as the request body
    with Content-Type image/jpeg|png|webp (no multipart dependency)."""
    item = _get_item(db, item_id)
    length = request.headers.get("content-length")
    if length and length.isdigit() and int(length) > MAX_PHOTO_BYTES:
        raise HTTPException(413, "Image trop lourde (5 Mo maximum)")
    data = await request.body()
    url = save_product_photo(data, request.headers.get("content-type"))
    old_photo = item.photo_url
    item.photo_url = url
    db.commit()
    db.refresh(item)
    if old_photo != url:
        delete_product_photo(old_photo)
    return menu_item_out(item)


@router.delete("/{item_id}/photo", response_model=MenuItemOut)
def remove_photo(
    item_id: int, db: Session = Depends(get_db), _: dict = Depends(require_cashier),
):
    item = _get_item(db, item_id)
    old_photo = item.photo_url
    item.photo_url = None
    db.commit()
    db.refresh(item)
    delete_product_photo(old_photo)
    return menu_item_out(item)


@router.delete("/{item_id}", status_code=204)
def delete_item(
    item_id: int, db: Session = Depends(get_db), _: dict = Depends(require_cashier)
):
    item = _get_item(db, item_id)
    photo_url = item.photo_url
    db.delete(item)
    db.commit()
    delete_product_photo(photo_url)
