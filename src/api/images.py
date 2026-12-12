"""What a picture must be, for an entry's avatar and a user's own picture alike."""
from io import BytesIO
from uuid import uuid4

from fastapi import HTTPException
from PIL import Image

MAX_FILE_SIZE = 5 * 1024 * 1024  # 5MB
ALLOWED_TYPES = {"image/jpeg", "image/png", "image/webp"}
MIN_DIMENSION = 500
_EXTENSIONS = ("jpg", "jpeg", "png", "webp")


def check_type(content_type: str | None) -> None:
    """Before the file is read: a wrong type is not worth reading."""
    if content_type not in ALLOWED_TYPES:
        raise HTTPException(status_code=400, detail="File must be JPEG, PNG, or WebP")


def check_image(contents: bytes) -> None:
    if len(contents) > MAX_FILE_SIZE:
        raise HTTPException(status_code=400, detail="File too large (max 5MB)")
    try:
        width, height = Image.open(BytesIO(contents)).size
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid image file")
    if width < MIN_DIMENSION or height < MIN_DIMENSION:
        raise HTTPException(
            status_code=400,
            detail=f"Image must be at least {MIN_DIMENSION}x{MIN_DIMENSION} pixels",
        )


def stored_name(uid: str, filename: str | None) -> str:
    """A distinct name per upload, never a fixed one.

    With a fixed name every replacement wrote to the same path, so the URL the API
    returns stayed identical while the bytes behind it changed: the one combination
    HTTP caching cannot cope with. The uid stays in the name so a file on disk remains
    traceable to its owner."""
    extension = (filename or "avatar.jpg").rsplit(".", 1)[-1].lower()
    if extension not in _EXTENSIONS:
        extension = "jpg"
    return f"{uid}-{uuid4().hex[:8]}.{extension}"
