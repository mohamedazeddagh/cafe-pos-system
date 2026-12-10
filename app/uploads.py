"""Product photo storage: local files under <backend>/uploads/products/.

Served offline on the café LAN via the /uploads static mount. Uploads are
raw request bodies (no multipart / python-multipart dependency): the
frontend sends the image bytes with its image/* Content-Type.
"""
import uuid
from pathlib import Path

from fastapi import HTTPException

from .config import UPLOADS_DIR

PRODUCTS_DIR = UPLOADS_DIR / "products"
MAX_PHOTO_BYTES = 5 * 1024 * 1024  # 5 MB

# content-type -> (extension, magic-byte check)
_IMAGE_TYPES = {
    "image/jpeg": ("jpg", lambda b: b[:3] == b"\xff\xd8\xff"),
    "image/png": ("png", lambda b: b[:8] == b"\x89PNG\r\n\x1a\n"),
    "image/webp": ("webp", lambda b: b[:4] == b"RIFF" and b[8:12] == b"WEBP"),
}


def ensure_upload_dirs() -> None:
    PRODUCTS_DIR.mkdir(parents=True, exist_ok=True)


def save_product_photo(data: bytes, content_type: str | None) -> str:
    """Validate and store an image; returns its /uploads/... URL."""
    ctype = (content_type or "").split(";")[0].strip().lower()
    if ctype == "image/jpg":
        ctype = "image/jpeg"
    spec = _IMAGE_TYPES.get(ctype)
    if spec is None:
        raise HTTPException(
            415, "Format non accepté : utilisez une image JPG, PNG ou WebP")
    if not data:
        raise HTTPException(422, "Image vide")
    if len(data) > MAX_PHOTO_BYTES:
        raise HTTPException(413, "Image trop lourde (5 Mo maximum)")
    ext, magic_ok = spec
    if not magic_ok(data):
        raise HTTPException(
            422, "Le fichier n'est pas une image JPG, PNG ou WebP valide")
    ensure_upload_dirs()
    filename = f"{uuid.uuid4().hex}.{ext}"
    (PRODUCTS_DIR / filename).write_bytes(data)
    return f"/uploads/products/{filename}"


def delete_product_photo(photo_url: str | None) -> None:
    """Remove a locally stored product photo (external URLs are left alone)."""
    if not photo_url or not photo_url.startswith("/uploads/products/"):
        return
    filename = Path(photo_url).name  # basename only: no path traversal
    try:
        (PRODUCTS_DIR / filename).unlink(missing_ok=True)
    except OSError:
        pass
