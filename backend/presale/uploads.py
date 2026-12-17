"""Pictures and papers people upload. The type is read from the file itself, never from its name."""
import io

from bson import Binary, ObjectId
from bson.errors import InvalidId
from fastapi import HTTPException, UploadFile
from PIL import Image, UnidentifiedImageError

from presale.store import file_store

IMAGES = {"JPEG": ("image/jpeg", "jpg"), "PNG": ("image/png", "png"), "WEBP": ("image/webp", "webp")}
MAX_PIXELS = 60_000_000


async def read_limited(file: UploadFile, megabytes: int) -> bytes:
    raw = await file.read(megabytes * 1024 * 1024 + 1)
    if len(raw) > megabytes * 1024 * 1024:
        raise HTTPException(status_code=413, detail=f"The file is larger than {megabytes} MB")
    if not raw:
        raise HTTPException(status_code=400, detail="The file is empty")
    return raw


def open_image(raw: bytes) -> Image.Image:
    try:
        image = Image.open(io.BytesIO(raw))
        if image.format not in IMAGES or image.width * image.height > MAX_PIXELS:
            raise HTTPException(status_code=400, detail="Use a JPG, PNG or WebP picture")
        return image
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError):
        raise HTTPException(status_code=400, detail="This file is not a picture we can read")


def small_png(raw: bytes) -> Binary:
    image = open_image(raw)
    try:
        image = image.convert("RGBA")
        image.thumbnail((600, 300))
        out = io.BytesIO()
        image.save(out, "PNG", optimize=True)
    except OSError:
        raise HTTPException(status_code=400, detail="This picture is damaged")
    return Binary(out.getvalue())


def photo_jpeg(raw: bytes) -> bytes:
    """The photo again as a clean JPG: smaller, and without hidden data such as GPS."""
    from PIL import ImageOps
    image = open_image(raw)
    try:
        image = ImageOps.exif_transpose(image).convert("RGB")
        image.thumbnail((2000, 2000))
        out = io.BytesIO()
        image.save(out, "JPEG", quality=82)
    except OSError:
        raise HTTPException(status_code=400, detail="This picture is damaged")
    return out.getvalue()


async def keep_file(db, raw: bytes, name: str, kind: str, lead_id: str) -> str:
    return str(await file_store(db).upload_from_stream(name, raw, metadata={"kind": kind, "lead_id": lead_id}))


async def read_file(db, file_id: str):
    """(bytes, metadata) from this company's own files, or 404."""
    try:
        stream = await file_store(db).open_download_stream(ObjectId(file_id))
    except (InvalidId, Exception) as e:
        if isinstance(e, InvalidId) or type(e).__name__ == "NoFile":
            raise HTTPException(status_code=404, detail="File not found")
        raise
    return await stream.read(), stream.metadata or {}


async def drop_file(db, file_id: str):
    from gridfs.errors import NoFile
    try:
        await file_store(db).delete(ObjectId(file_id))
    except NoFile:
        pass
