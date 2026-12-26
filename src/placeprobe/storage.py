"""Local image storage.

Every upload is decoded and re-encoded with Pillow before it touches disk. Only the
pixels are written back, so EXIF (including GPS), XMP, IPTC and other metadata are
dropped. The model never sees the original file's metadata either: it would be a
shortcut that hides how well (or badly) the visual guess works, and it is exactly the
kind of data people forget is in their photos.
"""

from __future__ import annotations

import io
import uuid
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageOps, UnidentifiedImageError

Image.MAX_IMAGE_PIXELS = 80_000_000  # refuse decompression bombs


class InvalidImageError(ValueError):
    pass


@dataclass
class StoredImage:
    image_id: str
    path: Path
    width: int
    height: int


def sanitize_image(data: bytes, max_side: int) -> tuple[bytes, int, int]:
    """Decode, drop metadata, apply EXIF orientation, downscale, and re-encode as JPEG."""
    if not data:
        raise InvalidImageError("Empty upload")
    try:
        with Image.open(io.BytesIO(data)) as img:
            img.load()
            img = ImageOps.exif_transpose(img)
            if img.has_transparency_data:
                img = img.convert("RGBA")
                background = Image.new("RGB", img.size, (255, 255, 255))
                background.paste(img, mask=img.getchannel("A"))
                img = background
            elif img.mode == "I" or img.mode.startswith("I;16"):
                # Use the full 16-bit scale, or a wider scale for larger integer samples.
                levels = 65_536
                if img.mode == "I":
                    levels = max(levels, img.getextrema()[1] + 1)
                scale = 256 / levels
                img = img.convert("I").point(lambda value: value * scale).convert("L")
            elif img.mode not in ("RGB", "L"):
                img = img.convert("RGB")
            img.thumbnail((max_side, max_side))
            # Build a fresh image from raw pixels so no info/metadata is carried over.
            clean = Image.frombytes(img.mode, img.size, img.tobytes())
            out = io.BytesIO()
            clean.save(out, format="JPEG", quality=90)
            return out.getvalue(), clean.width, clean.height
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as exc:
        raise InvalidImageError("File is not a supported image") from exc


class ImageStore:
    def __init__(self, root: Path, max_side: int = 2048):
        self.root = root
        self.max_side = max_side
        self.root.mkdir(parents=True, exist_ok=True)

    def path_for(self, image_id: str) -> Path:
        # image_id is always a uuid4 hex we generated; validate anyway.
        uuid.UUID(hex=image_id)
        return self.root / f"{image_id}.jpg"

    def save(self, data: bytes) -> StoredImage:
        clean, width, height = sanitize_image(data, self.max_side)
        image_id = uuid.uuid4().hex
        path = self.path_for(image_id)
        path.write_bytes(clean)
        return StoredImage(image_id=image_id, path=path, width=width, height=height)

    def read(self, image_id: str) -> bytes | None:
        path = self.path_for(image_id)
        return path.read_bytes() if path.exists() else None

    def delete(self, image_id: str) -> None:
        self.path_for(image_id).unlink(missing_ok=True)
