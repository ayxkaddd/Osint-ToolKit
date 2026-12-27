"""Case pictures and images added to notes: checked, resized and stored as WebP."""
import io

from .constants import (IMAGE_MAX_PIXELS, NOTE_IMAGE_FORMATS, NOTE_IMAGE_MAX_SIDE, NOTE_IMAGE_MAX_UPLOAD, PICTURE_FORMATS,
                        PICTURE_MAX_SIDE, PICTURE_MAX_UPLOAD)


def _open_image(data: bytes, formats: tuple[str, ...], refusal: str):
    """The decoded image, turned the way its EXIF says. Its size is checked before it is
    decoded: a small file can hold a picture that takes gigabytes of memory."""
    from PIL import Image, ImageOps

    too_many = f"Image has too many pixels (max {IMAGE_MAX_PIXELS // 1_000_000} megapixels)"
    try:
        img = Image.open(io.BytesIO(data), formats=formats)
    except Image.DecompressionBombError as e:
        raise ValueError(too_many) from e
    except (OSError, SyntaxError, ValueError) as e:
        raise ValueError(refusal) from e
    if img.width * img.height > IMAGE_MAX_PIXELS:
        raise ValueError(too_many)
    try:
        img.load()
        return ImageOps.exif_transpose(img)
    except (OSError, SyntaxError, ValueError) as e:
        raise ValueError(refusal) from e


def _as_webp(img, max_side: int, quality: int) -> bytes:
    if img.mode not in ("RGB", "RGBA"):
        img = img.convert("RGBA" if "A" in img.getbands() or "transparency" in img.info else "RGB")
    img.thumbnail((max_side, max_side))
    out = io.BytesIO()
    img.save(out, format="WEBP", quality=quality, method=4)
    return out.getvalue()


def process_picture(data: bytes) -> bytes:
    """Validate an uploaded image and return a resized WebP version."""
    if len(data) > PICTURE_MAX_UPLOAD:
        raise ValueError("Picture is too large (max 10 MB)")
    img = _open_image(data, PICTURE_FORMATS, "Only PNG, JPEG, WebP, GIF, BMP and AVIF pictures can be used")
    return _as_webp(img, PICTURE_MAX_SIDE, 82)


def process_note_image(data: bytes) -> bytes:
    """Decode an uploaded image and encode it again as WebP, so only pixels are ever
    stored: scripts, trailing data and metadata (EXIF, GPS) in the upload are dropped."""
    if len(data) > NOTE_IMAGE_MAX_UPLOAD:
        raise ValueError("Image is too large (max 20 MB)")
    img = _open_image(data, NOTE_IMAGE_FORMATS, "Only PNG, JPEG, WebP, GIF and BMP images can be added")
    return _as_webp(img, NOTE_IMAGE_MAX_SIDE, 90)
