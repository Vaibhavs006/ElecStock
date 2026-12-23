"""Part photos, kept in MongoDB beside the specifications (collection component_photos)."""
import io
import time

from bson import Binary
from PIL import Image, ImageOps, UnidentifiedImageError
from pymongo.errors import PyMongoError

from db import mongo

MAX_UPLOAD = 10 * 1024 * 1024
SIZE = 640
Image.MAX_IMAGE_PIXELS = 50_000_000  # refuse tiny files that unpack into enormous pictures
_down_until = 0


def save_photo(part_number, stream):
    """Shrinks the picture and stores it as a fresh JPEG, which also removes GPS and other hidden data."""
    try:
        img = Image.open(stream, formats=("JPEG", "PNG", "WEBP"))
        img = ImageOps.exif_transpose(img)
        img.thumbnail((SIZE, SIZE))
        if img.mode in ("RGBA", "LA", "P"):
            img = img.convert("RGBA")
            img = Image.alpha_composite(Image.new("RGBA", img.size, "white"), img)
        out = io.BytesIO()
        img.convert("RGB").save(out, "JPEG", quality=82)
    except (UnidentifiedImageError, Image.DecompressionBombError, OSError, ValueError, SyntaxError):
        return "That file isn't a photo we can read. Use a JPEG, PNG or WebP picture."
    mongo()["component_photos"].replace_one(
        {"_id": part_number}, {"_id": part_number, "v": int(time.time()), "jpeg": Binary(out.getvalue())}, upsert=True)
    return None


def remove_photo(part_number):
    mongo()["component_photos"].delete_one({"_id": part_number})


def get_photo(part_number):
    doc = mongo()["component_photos"].find_one({"_id": part_number})
    return bytes(doc["jpeg"]) if doc else None


def photo_versions():
    """{part_number: version}. Empty if MongoDB is down: stock pages must keep working without pictures."""
    global _down_until
    if time.time() < _down_until:
        return {}
    try:
        return {d["_id"]: d["v"] for d in mongo()["component_photos"].find({}, {"v": 1})}
    except PyMongoError:
        _down_until = time.time() + 30
        return {}
