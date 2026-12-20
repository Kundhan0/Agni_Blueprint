"""Format identification and structural validation for uploaded blueprints."""

from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
from typing import Optional

from PIL import Image, UnidentifiedImageError

from config.settings import Settings, get_settings


class BlueprintValidationError(ValueError):
    """Raised when an uploaded file fails format, size, or signature validation."""


@dataclass(frozen=True)
class ValidatedBlueprintFile:
    original_filename: str
    file_format: str
    mime_type: str
    size_bytes: int
    image_width: Optional[int] = None
    image_height: Optional[int] = None


MIME_BY_FORMAT = {
    "pdf": "application/pdf",
    "png": "image/png",
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "dxf": "application/dxf",
    "svg": "image/svg+xml",
    "ifc": "application/x-step",
    "dwg": "application/acad",
}


def validate_blueprint_upload(
    filename: str,
    content: bytes,
    settings: Optional[Settings] = None,
) -> ValidatedBlueprintFile:
    """Validate uploaded blueprint size, extension, and header/signature."""
    cfg = settings or get_settings()

    if not filename or not filename.strip():
        raise BlueprintValidationError("Uploaded file must have a valid filename.")

    if not content:
        raise BlueprintValidationError("Uploaded file is empty (0 bytes).")

    if len(content) > cfg.max_upload_bytes:
        raise BlueprintValidationError(
            f"File exceeds maximum allowed size of {cfg.MAX_UPLOAD_MB} MB."
        )

    ext = Path(filename).suffix.lower().lstrip(".")
    if ext not in cfg.allowed_extension_set:
        allowed_sorted = ", ".join(sorted(cfg.allowed_extension_set))
        raise BlueprintValidationError(
            f"Unsupported blueprint format '.{ext or 'none'}'. Allowed: {allowed_sorted}."
        )

    width: Optional[int] = None
    height: Optional[int] = None

    if ext == "pdf":
        if not content.lstrip()[:8].startswith(b"%PDF-"):
            raise BlueprintValidationError("Invalid PDF signature: missing %PDF- header.")
    elif ext in {"png", "jpg", "jpeg"}:
        try:
            with Image.open(BytesIO(content)) as img:
                img.verify()
            with Image.open(BytesIO(content)) as img_meta:
                width, height = img_meta.size
        except (UnidentifiedImageError, OSError, SyntaxError) as exc:
            raise BlueprintValidationError(f"Corrupted or invalid {ext.upper()} image: {exc}") from exc
    elif ext == "svg":
        head = content[:2048].decode("utf-8", errors="ignore").lower()
        if "<svg" not in head:
            raise BlueprintValidationError("Invalid SVG file: missing <svg root tag.")
    elif ext == "dxf":
        head = content[:4096].decode("utf-8", errors="ignore")
        if "SECTION" not in head and "EOF" not in head:
            raise BlueprintValidationError("Invalid DXF file: missing CAD SECTION/EOF markers.")
    elif ext == "ifc":
        head = content[:1024].decode("utf-8", errors="ignore")
        if "ISO-10303-21" not in head:
            raise BlueprintValidationError("Invalid IFC file: missing ISO-10303-21 header.")
    elif ext == "dwg":
        if not content[:6].startswith(b"AC10"):
            raise BlueprintValidationError("Invalid DWG file: missing AutoCAD AC10xx signature.")

    return ValidatedBlueprintFile(
        original_filename=Path(filename).name,
        file_format=ext,
        mime_type=MIME_BY_FORMAT.get(ext, "application/octet-stream"),
        size_bytes=len(content),
        image_width=width,
        image_height=height,
    )
