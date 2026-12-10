import uuid
from io import BytesIO
from pathlib import Path

from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from PIL import Image, UnidentifiedImageError

ALLOWED_IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp"}
ALLOWED_PILLOW_FORMATS = {"JPEG", "PNG", "WEBP"}
MAX_IMAGE_SIZE_BYTES = 5 * 1024 * 1024  # 5 MB
MAX_IMAGE_DIMENSION = 1600


def safe_product_image_path(instance, filename: str) -> str:
    """Generate a collision-free, sanitized upload path for product images."""
    ext = Path(filename).suffix.lower()
    if ext not in ALLOWED_IMAGE_EXTENSIONS:
        ext = ".jpg"
    return f"products/{uuid.uuid4().hex}{ext}"


def safe_payment_screenshot_path(instance, filename: str) -> str:
    """Generate a collision-free, sanitized upload path for payment screenshots."""
    ext = Path(filename).suffix.lower()
    if ext not in ALLOWED_IMAGE_EXTENSIONS:
        ext = ".jpg"
    return f"payments/screenshots/{uuid.uuid4().hex}{ext}"


def safe_qr_image_path(instance, filename: str) -> str:
    """Generate a collision-free upload path for merchant UPI QR images."""
    ext = Path(filename).suffix.lower()
    if ext not in ALLOWED_IMAGE_EXTENSIONS:
        ext = ".png"
    return f"payments/qr_codes/{uuid.uuid4().hex}{ext}"


def validate_product_image(file_obj) -> None:
    """Validate uploaded image extension, size, and real binary image header via Pillow."""
    if not file_obj:
        return

    ext = Path(file_obj.name).suffix.lower()
    if ext not in ALLOWED_IMAGE_EXTENSIONS:
        allowed = ", ".join(sorted(ALLOWED_IMAGE_EXTENSIONS))
        raise ValidationError(
            f"Unsupported image format '{ext}'. Allowed formats: {allowed}."
        )

    size = getattr(file_obj, "size", None)
    if size is not None and size > MAX_IMAGE_SIZE_BYTES:
        raise ValidationError("Image file size must not exceed 5 MB.")

    try:
        pos = file_obj.tell() if hasattr(file_obj, "tell") else 0
        if hasattr(file_obj, "seek"):
            file_obj.seek(0)
        with Image.open(file_obj) as img:
            img_format = (img.format or "").upper()
            img.verify()
        if img_format not in ALLOWED_PILLOW_FORMATS:
            raise ValidationError(
                "Uploaded file is not a valid JPG, PNG, or WEBP image."
            )
    except (UnidentifiedImageError, OSError, ValueError) as exc:
        raise ValidationError(
            "Uploaded file could not be verified as a valid image."
        ) from exc
    finally:
        if hasattr(file_obj, "seek"):
            file_obj.seek(pos)


def optimize_image_file(file_obj, max_dimension: int = MAX_IMAGE_DIMENSION) -> ContentFile | None:
    """
    Strip EXIF metadata and downscale oversized images while preserving format.
    Returns a new ContentFile or None if optimization is skipped.
    """
    if not file_obj:
        return None
    try:
        if hasattr(file_obj, "seek"):
            file_obj.seek(0)
        with Image.open(file_obj) as img:
            fmt = (img.format or "JPEG").upper()
            if fmt not in ALLOWED_PILLOW_FORMATS:
                return None

            if img.width > max_dimension or img.height > max_dimension:
                img.thumbnail((max_dimension, max_dimension), Image.Resampling.LANCZOS)

            if fmt == "JPEG" and img.mode in ("RGBA", "P"):
                img = img.convert("RGB")

            buffer = BytesIO()
            save_kwargs = {"optimize": True}
            if fmt == "JPEG":
                save_kwargs["quality"] = 94
                save_kwargs["subsampling"] = 0
            elif fmt == "WEBP":
                save_kwargs["quality"] = 92
            img.save(buffer, format=fmt, **save_kwargs)
            buffer.seek(0)
            return ContentFile(buffer.read(), name=Path(file_obj.name).name)
    except (UnidentifiedImageError, OSError, ValueError):
        return None
