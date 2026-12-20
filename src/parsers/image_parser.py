"""Raster image parser (PNG, JPG, JPEG) preserving original source and exporting PNG working copy."""

from pathlib import Path
import cv2

from src.parsers.base import ParsedBlueprintResult, ParsedPage


def parse_image(source_path: Path, blueprint_id: str, output_dir: Path) -> ParsedBlueprintResult:
    """Load raster blueprint image, extract dimensions, and save an uncompressed PNG working copy."""
    img = cv2.imread(str(source_path), cv2.IMREAD_UNCHANGED)
    if img is None:
        raise ValueError(f"OpenCV failed to decode image: {source_path.name}")

    height, width = img.shape[:2]
    channels = 1 if img.ndim == 2 else img.shape[2]

    bp_dir = output_dir / blueprint_id
    bp_dir.mkdir(parents=True, exist_ok=True)
    rendered_path = bp_dir / "page_001.png"

    # Normalize to 3-channel BGR PNG working copy without modifying data/raw
    if img.ndim == 2:
        bgr = cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)
    elif channels == 4:
        # Composite alpha onto white background so blueprint linework stays visible
        alpha = img[:, :, 3:4].astype("float32") / 255.0
        rgb = img[:, :, :3].astype("float32")
        white = 255.0 * (1.0 - alpha)
        bgr = (rgb * alpha + white).clip(0, 255).astype("uint8")
    else:
        bgr = img

    cv2.imwrite(str(rendered_path), bgr)

    page = ParsedPage(
        page_number=1,
        width=int(width),
        height=int(height),
        dpi=None,
        rendered_image_path=rendered_path,
        scale_info={"pixel_width": int(width), "pixel_height": int(height)},
    )

    return ParsedBlueprintResult(
        file_format=source_path.suffix.lower().lstrip("."),
        pages=[page],
        coordinate_system="pixel_image",
        warnings=[
            "Raster image does not contain native CAD units or vector layers; "
            "confirm scale/units from OCR annotations or human review."
        ],
        metadata={"channels": int(channels), "source_format": source_path.suffix.lower().lstrip(".")},
    )
