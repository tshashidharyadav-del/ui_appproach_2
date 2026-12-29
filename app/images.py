"""Secure image verification, sanitization, thumbnailing, and watermarking."""

from __future__ import annotations

import io
import re
import uuid
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps, UnidentifiedImageError
from werkzeug.datastructures import FileStorage

# Protect against image decompression bombs
Image.MAX_IMAGE_PIXELS = 25_000_000
MAX_DIMENSION = 10_000

FORMAT_MAP: dict[str, tuple[str, str]] = {
    "JPEG": (".jpg", "image/jpeg"),
    "PNG": (".png", "image/png"),
    "WEBP": (".webp", "image/webp"),
    "GIF": (".gif", "image/gif"),
}

SAFE_FILENAME_RE = re.compile(r"^[a-f0-9]{32}\.(jpg|png|webp|gif)$")


class InvalidImageError(ValueError):
    """Raised when an uploaded file fails image verification."""


@dataclass(frozen=True)
class ProcessedImage:
    filename: str
    thumbnail_filename: str
    mime_type: str
    width: int
    height: int
    file_size: int


def is_safe_media_filename(filename: str) -> bool:
    """Strictly validate server-generated media filenames to block path traversal."""
    return bool(SAFE_FILENAME_RE.match(filename))


def _apply_watermark(image: Image.Image, text: str) -> Image.Image:
    """Overlay a subtle watermark label in the bottom-right corner."""
    base = image.convert("RGBA")
    overlay = Image.new("RGBA", base.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)

    font_size = max(14, min(36, base.width // 32))
    font: ImageFont.FreeTypeFont | ImageFont.ImageFont
    try:
        font = ImageFont.truetype("DejaVuSans.ttf", font_size)
    except OSError:
        font = ImageFont.load_default()

    bbox = draw.textbbox((0, 0), text, font=font)
    text_w = bbox[2] - bbox[0]
    text_h = bbox[3] - bbox[1]
    pad_x = max(8, font_size // 2)
    pad_y = max(5, font_size // 3)
    margin = max(10, base.width // 50)

    x1 = base.width - text_w - (pad_x * 2) - margin
    y1 = base.height - text_h - (pad_y * 2) - margin
    x2 = base.width - margin
    y2 = base.height - margin

    draw.rounded_rectangle(
        (x1, y1, x2, y2),
        radius=max(4, font_size // 4),
        fill=(15, 23, 42, 145),
    )
    draw.text(
        (x1 + pad_x, y1 + pad_y - bbox[1]),
        text,
        fill=(255, 255, 255, 225),
        font=font,
    )
    return Image.alpha_composite(base, overlay)


def _save_image(image: Image.Image, path: Path, fmt: str, quality: int = 88) -> None:
    """Save image cleanly without forwarding original EXIF metadata."""
    if fmt == "JPEG":
        if image.mode in ("RGBA", "LA", "P"):
            bg = Image.new("RGB", image.size, (255, 255, 255))
            rgba = image.convert("RGBA")
            bg.paste(rgba, mask=rgba.split()[-1])
            image = bg
        elif image.mode != "RGB":
            image = image.convert("RGB")
        image.save(path, format="JPEG", quality=quality, optimize=True)
    elif fmt == "PNG":
        image.save(path, format="PNG", optimize=True)
    elif fmt == "WEBP":
        image.save(path, format="WEBP", quality=quality, method=4)
    elif fmt == "GIF":
        image.convert("P", palette=Image.Palette.ADAPTIVE).save(path, format="GIF")
    else:
        raise InvalidImageError("Unsupported image format.")


def process_and_save_upload(
    file_storage: FileStorage,
    upload_folder: Path,
    thumbnail_folder: Path,
    max_bytes: int,
    thumbnail_size: tuple[int, int] = (600, 600),
    watermark_text: str | None = None,
) -> ProcessedImage:
    """Verify, sanitize, rename, optionally watermark, thumbnail, and store an image."""
    raw = file_storage.read(max_bytes + 1)
    if not raw:
        raise InvalidImageError("Uploaded file is empty.")
    if len(raw) > max_bytes:
        raise InvalidImageError("File exceeds the maximum allowed upload size.")

    # Step 1: Verify file is actually a valid image using Pillow
    try:
        with Image.open(io.BytesIO(raw)) as probe:
            img_format = (probe.format or "").upper()
            probe.verify()
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as exc:
        raise InvalidImageError("Uploaded file is not a valid image.") from exc

    if img_format not in FORMAT_MAP:
        raise InvalidImageError("Only JPEG, PNG, WEBP, and GIF images are supported.")

    ext, mime_type = FORMAT_MAP[img_format]

    # Step 2: Re-open to decode pixels, apply EXIF orientation, and strip metadata
    try:
        with Image.open(io.BytesIO(raw)) as src:
            src.load()
            width, height = src.size
            if width <= 0 or height <= 0 or width > MAX_DIMENSION or height > MAX_DIMENSION:
                raise InvalidImageError("Image dimensions are outside allowed limits.")
            oriented = ImageOps.exif_transpose(src)
            clean_img = oriented.copy()
    except InvalidImageError:
        raise
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as exc:
        raise InvalidImageError("Could not safely decode the uploaded image.") from exc

    if watermark_text:
        clean_img = _apply_watermark(clean_img, watermark_text)

    width, height = clean_img.size

    # Step 3: Rename with unpredictable server-side UUID
    upload_folder.mkdir(parents=True, exist_ok=True)
    thumbnail_folder.mkdir(parents=True, exist_ok=True)

    image_filename = f"{uuid.uuid4().hex}{ext}"
    thumb_filename = f"{uuid.uuid4().hex}{ext}"
    image_path = upload_folder / image_filename
    thumb_path = thumbnail_folder / thumb_filename

    try:
        _save_image(clean_img, image_path, img_format)
        thumb = clean_img.copy()
        thumb.thumbnail(thumbnail_size, Image.Resampling.LANCZOS)
        _save_image(thumb, thumb_path, img_format, quality=84)
        saved_size = image_path.stat().st_size
    except Exception:
        image_path.unlink(missing_ok=True)
        thumb_path.unlink(missing_ok=True)
        raise

    return ProcessedImage(
        filename=image_filename,
        thumbnail_filename=thumb_filename,
        mime_type=mime_type,
        width=width,
        height=height,
        file_size=saved_size,
    )


def remove_image_files(
    upload_folder: Path,
    thumbnail_folder: Path,
    filename: str,
    thumbnail_filename: str,
) -> None:
    """Safely delete stored image and thumbnail files from disk."""
    if is_safe_media_filename(filename):
        (upload_folder / filename).unlink(missing_ok=True)
    if is_safe_media_filename(thumbnail_filename):
        (thumbnail_folder / thumbnail_filename).unlink(missing_ok=True)
