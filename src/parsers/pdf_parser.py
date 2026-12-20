"""PDF blueprint parser using PyMuPDF (fitz) for vector, text, and high-DPI page extraction."""

from pathlib import Path
from typing import Any, Dict, List
import pymupdf

from src.parsers.base import ParsedBlueprintResult, ParsedPage


def parse_pdf(
    source_path: Path,
    blueprint_id: str,
    output_dir: Path,
    render_dpi: int = 200,
) -> ParsedBlueprintResult:
    """
    Extract PDF pages, native vector drawings, and embedded text spans via PyMuPDF,
    while rendering high-DPI PNG images for preprocessing and browser viewing.
    """
    doc = pymupdf.open(str(source_path))
    if doc.page_count == 0:
        doc.close()
        raise ValueError("PDF blueprint contains 0 pages.")

    bp_dir = output_dir / blueprint_id
    bp_dir.mkdir(parents=True, exist_ok=True)

    pages: List[ParsedPage] = []
    vector_entities: List[Dict[str, Any]] = []
    text_entities: List[Dict[str, Any]] = []
    layers_seen: set[str] = set()
    zoom = render_dpi / 72.0
    matrix = pymupdf.Matrix(zoom, zoom)

    try:
        ocgs = doc.get_ocgs() or {}
        for ocg_info in ocgs.values():
            name = ocg_info.get("name")
            if name:
                layers_seen.add(str(name))
    except Exception:
        pass

    for page_idx in range(doc.page_count):
        page_num = page_idx + 1
        pdf_page = doc.load_page(page_idx)
        pix = pdf_page.get_pixmap(matrix=matrix, alpha=False)
        rendered_path = bp_dir / f"page_{page_num:03d}.png"
        pix.save(str(rendered_path))

        # Extract native PDF text blocks in pixel-scaled coordinates
        text_dict = pdf_page.get_text("dict")
        for block in text_dict.get("blocks", []):
            if block.get("type") != 0:
                continue
            for line in block.get("lines", []):
                for span in line.get("spans", []):
                    raw = (span.get("text") or "").strip()
                    if not raw:
                        continue
                    x0, y0, x1, y1 = [round(v * zoom, 2) for v in span["bbox"]]
                    text_entities.append(
                        {
                            "page_number": page_num,
                            "raw_text": raw,
                            "bbox": [x0, y0, x1, y1],
                            "position": [round((x0 + x1) / 2.0, 2), round((y0 + y1) / 2.0, 2)],
                            "layer": span.get("font") or "pdf_text",
                            "confidence": 1.0,
                            "extraction_method": "pdf_vector",
                        }
                    )

        # Extract native PDF vector paths (lines/rects) in pixel-scaled coordinates
        drawings = pdf_page.get_drawings()
        for d_idx, drawing in enumerate(drawings):
            layer_name = str(drawing.get("layer") or "pdf_vector_default")
            layers_seen.add(layer_name)
            for item_idx, item in enumerate(drawing.get("items", [])):
                op = item[0]
                if op == "l":
                    p1, p2 = item[1], item[2]
                    vector_entities.append(
                        {
                            "page_number": page_num,
                            "layer": layer_name,
                            "entity_type": "line",
                            "handle": f"p{page_num}_d{d_idx}_{item_idx}",
                            "geometry_geojson": {
                                "type": "LineString",
                                "coordinates": [
                                    [round(p1.x * zoom, 2), round(p1.y * zoom, 2)],
                                    [round(p2.x * zoom, 2), round(p2.y * zoom, 2)],
                                ],
                            },
                        }
                    )
                elif op == "re":
                    rect = item[1]
                    x0, y0, x1, y1 = rect.x0 * zoom, rect.y0 * zoom, rect.x1 * zoom, rect.y1 * zoom
                    ring = [
                        [round(x0, 2), round(y0, 2)],
                        [round(x1, 2), round(y0, 2)],
                        [round(x1, 2), round(y1, 2)],
                        [round(x0, 2), round(y1, 2)],
                        [round(x0, 2), round(y0, 2)],
                    ]
                    vector_entities.append(
                        {
                            "page_number": page_num,
                            "layer": layer_name,
                            "entity_type": "rect",
                            "handle": f"p{page_num}_d{d_idx}_{item_idx}",
                            "geometry_geojson": {"type": "Polygon", "coordinates": [ring]},
                        }
                    )

        rect_pt = pdf_page.rect
        pages.append(
            ParsedPage(
                page_number=page_num,
                width=int(pix.width),
                height=int(pix.height),
                dpi=render_dpi,
                rendered_image_path=rendered_path,
                scale_info={
                    "pdf_width_pt": round(float(rect_pt.width), 2),
                    "pdf_height_pt": round(float(rect_pt.height), 2),
                    "render_dpi": render_dpi,
                    "pixel_scale_from_pt": round(zoom, 4),
                },
            )
        )

    is_scanned_pdf = len(vector_entities) == 0 and len(text_entities) == 0
    warnings = []
    if is_scanned_pdf:
        warnings.append(
            "PDF contains no native vector paths or embedded text (likely a scanned raster PDF); "
            "Stage 3 CV and OCR will process the rendered PNG pages."
        )
    warnings.append(
        "PDF page size is measured in print points, not physical factory drawing scale; "
        "confirm drawing units from title block or user input."
    )

    meta = {
        "page_count": doc.page_count,
        "vector_entity_count": len(vector_entities),
        "native_text_count": len(text_entities),
        "is_vector_pdf": not is_scanned_pdf,
    }
    doc.close()

    return ParsedBlueprintResult(
        file_format="pdf",
        pages=pages,
        layers=sorted(layers_seen),
        vector_entities=vector_entities,
        text_entities=text_entities,
        coordinate_system="pdf_rendered_pixels",
        warnings=warnings,
        metadata=meta,
    )
