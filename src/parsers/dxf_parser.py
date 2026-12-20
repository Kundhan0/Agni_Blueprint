"""DXF CAD parser using ezdxf to extract native layers, vector entities, text, and CAD units."""

import math
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
import cv2
import ezdxf
import numpy as np

from src.parsers.base import ParsedBlueprintResult, ParsedPage

# AutoCAD $INSUNITS mapping (DXF specification)
INSUNITS_MAP: Dict[int, str] = {
    1: "inches",
    2: "feet",
    4: "millimetres",
    5: "centimetres",
    6: "metres",
}


def _extract_dxf_text_content(entity) -> str:
    if entity.dxftype() == "TEXT":
        return str(entity.dxf.text or "").strip()
    if entity.dxftype() == "MTEXT":
        try:
            return str(entity.plain_text() or "").strip()
        except Exception:
            return str(entity.text or "").strip()
    return ""


def _render_dxf_preview(
    polylines: List[List[Tuple[float, float]]],
    output_path: Path,
    canvas_size: int = 1600,
    padding: int = 60,
) -> Tuple[int, int, Dict[str, Any]]:
    """Render CAD vector linework into a clean white-background PNG preview without altering CAD coordinates."""
    pts = [p for line in polylines for p in line]
    if not pts:
        blank = np.full((800, 1200, 3), 255, dtype=np.uint8)
        cv2.putText(blank, "DXF contains no renderable linework", (60, 400), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (80, 80, 80), 2)
        cv2.imwrite(str(output_path), blank)
        return 1200, 800, {"transform": "empty"}

    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    min_x, max_x = min(xs), max(xs)
    min_y, max_y = min(ys), max(ys)
    span_x = max(max_x - min_x, 1e-6)
    span_y = max(max_y - min_y, 1e-6)

    usable = canvas_size - 2 * padding
    scale = usable / max(span_x, span_y)
    img_w = max(400, int(math.ceil(span_x * scale)) + 2 * padding)
    img_h = max(400, int(math.ceil(span_y * scale)) + 2 * padding)

    img = np.full((img_h, img_w, 3), 255, dtype=np.uint8)

    def to_px(x: float, y: float) -> Tuple[int, int]:
        px = int(round((x - min_x) * scale + padding))
        # Flip Y from CAD bottom-up to image top-down
        py = int(round(img_h - ((y - min_y) * scale + padding)))
        return px, py

    for line in polylines:
        if len(line) < 2:
            continue
        for i in range(len(line) - 1):
            p1 = to_px(line[i][0], line[i][1])
            p2 = to_px(line[i + 1][0], line[i + 1][1])
            cv2.line(img, p1, p2, (20, 30, 50), 2, lineType=cv2.LINE_AA)

    cv2.imwrite(str(output_path), img)
    transform_info = {
        "cad_min_x": min_x,
        "cad_min_y": min_y,
        "cad_max_x": max_x,
        "cad_max_y": max_y,
        "preview_scale": scale,
        "preview_padding": padding,
        "preview_width_px": img_w,
        "preview_height_px": img_h,
    }
    return img_w, img_h, transform_info


def parse_dxf(source_path: Path, blueprint_id: str, output_dir: Path) -> ParsedBlueprintResult:
    """Parse native DXF layers, entities, blocks, text, and $INSUNITS metadata via ezdxf."""
    doc = ezdxf.readfile(str(source_path))
    msp = doc.modelspace()

    insunits_code = int(doc.header.get("$INSUNITS", 0) or 0)
    detected_units = INSUNITS_MAP.get(insunits_code)

    layers = sorted({layer.dxf.name for layer in doc.layers})
    vector_entities: List[Dict[str, Any]] = []
    text_entities: List[Dict[str, Any]] = []
    render_polylines: List[List[Tuple[float, float]]] = []
    warnings: List[str] = []

    if detected_units is None:
        warnings.append(
            f"DXF $INSUNITS is '{insunits_code}' (unitless/unspecified); "
            "units remain 'unknown' until verified from dimension annotations or user confirmation."
        )

    for entity in msp:
        etype = entity.dxftype()
        layer_name = str(getattr(entity.dxf, "layer", "0"))
        handle = str(getattr(entity.dxf, "handle", ""))

        if etype == "LINE":
            start = entity.dxf.start
            end = entity.dxf.end
            coords = [[float(start.x), float(start.y)], [float(end.x), float(end.y)]]
            render_polylines.append([(float(start.x), float(start.y)), (float(end.x), float(end.y))])
            vector_entities.append(
                {
                    "page_number": 1,
                    "layer": layer_name,
                    "entity_type": "LINE",
                    "handle": handle,
                    "geometry_geojson": {"type": "LineString", "coordinates": coords},
                }
            )

        elif etype == "LWPOLYLINE":
            pts = [(float(p[0]), float(p[1])) for p in entity.get_points("xy")]
            if len(pts) >= 2:
                if entity.closed and pts[0] != pts[-1]:
                    pts.append(pts[0])
                render_polylines.append(pts)
                coords = [[x, y] for x, y in pts]
                geom = (
                    {"type": "Polygon", "coordinates": [coords]}
                    if entity.closed and len(coords) >= 4
                    else {"type": "LineString", "coordinates": coords}
                )
                vector_entities.append(
                    {
                        "page_number": 1,
                        "layer": layer_name,
                        "entity_type": "LWPOLYLINE",
                        "handle": handle,
                        "is_closed": bool(entity.closed),
                        "geometry_geojson": geom,
                    }
                )

        elif etype == "POLYLINE":
            pts = [(float(v.dxf.location.x), float(v.dxf.location.y)) for v in entity.vertices]
            if len(pts) >= 2:
                if entity.is_closed and pts[0] != pts[-1]:
                    pts.append(pts[0])
                render_polylines.append(pts)
                coords = [[x, y] for x, y in pts]
                vector_entities.append(
                    {
                        "page_number": 1,
                        "layer": layer_name,
                        "entity_type": "POLYLINE",
                        "handle": handle,
                        "is_closed": bool(entity.is_closed),
                        "geometry_geojson": {"type": "LineString", "coordinates": coords},
                    }
                )

        elif etype == "CIRCLE":
            cx, cy = float(entity.dxf.center.x), float(entity.dxf.center.y)
            r = float(entity.dxf.radius)
            approx = [
                (cx + r * math.cos(2 * math.pi * i / 32), cy + r * math.sin(2 * math.pi * i / 32))
                for i in range(33)
            ]
            render_polylines.append(approx)
            vector_entities.append(
                {
                    "page_number": 1,
                    "layer": layer_name,
                    "entity_type": "CIRCLE",
                    "handle": handle,
                    "radius": r,
                    "geometry_geojson": {"type": "Point", "coordinates": [cx, cy]},
                }
            )

        elif etype == "ARC":
            cx, cy = float(entity.dxf.center.x), float(entity.dxf.center.y)
            r = float(entity.dxf.radius)
            start_a = math.radians(float(entity.dxf.start_angle))
            end_a = math.radians(float(entity.dxf.end_angle))
            if end_a < start_a:
                end_a += 2 * math.pi
            steps = 16
            arc_pts = [
                (cx + r * math.cos(start_a + (end_a - start_a) * i / steps),
                 cy + r * math.sin(start_a + (end_a - start_a) * i / steps))
                for i in range(steps + 1)
            ]
            render_polylines.append(arc_pts)
            vector_entities.append(
                {
                    "page_number": 1,
                    "layer": layer_name,
                    "entity_type": "ARC",
                    "handle": handle,
                    "radius": r,
                    "geometry_geojson": {
                        "type": "LineString",
                        "coordinates": [[x, y] for x, y in arc_pts],
                    },
                }
            )

        elif etype == "INSERT":
            ins = entity.dxf.insert
            vector_entities.append(
                {
                    "page_number": 1,
                    "layer": layer_name,
                    "entity_type": "INSERT",
                    "block_name": str(entity.dxf.name),
                    "handle": handle,
                    "geometry_geojson": {"type": "Point", "coordinates": [float(ins.x), float(ins.y)]},
                }
            )

        elif etype in {"TEXT", "MTEXT"}:
            raw_text = _extract_dxf_text_content(entity)
            if raw_text:
                ins = entity.dxf.insert
                text_entities.append(
                    {
                        "page_number": 1,
                        "raw_text": raw_text,
                        "position": [float(ins.x), float(ins.y)],
                        "bbox": None,
                        "layer": layer_name,
                        "handle": handle,
                        "confidence": 1.0,
                        "extraction_method": "cad_vector",
                    }
                )

        elif etype == "DIMENSION":
            measurement = None
            try:
                measurement = float(entity.get_measurement())
            except Exception:
                pass
            dim_text = str(getattr(entity.dxf, "text", "") or "").strip()
            label = dim_text if dim_text and dim_text != "<>" else (f"{measurement:.3f}" if measurement is not None else "")
            if label:
                text_entities.append(
                    {
                        "page_number": 1,
                        "raw_text": label,
                        "position": None,
                        "bbox": None,
                        "layer": layer_name,
                        "handle": handle,
                        "text_class": "dimension",
                        "confidence": 1.0,
                        "extraction_method": "cad_vector",
                    }
                )

    bp_dir = output_dir / blueprint_id
    bp_dir.mkdir(parents=True, exist_ok=True)
    rendered_path = bp_dir / "page_001.png"
    img_w, img_h, transform_info = _render_dxf_preview(render_polylines, rendered_path)

    all_layers = sorted(
        set(layers)
        | {str(e.get("layer")) for e in vector_entities if e.get("layer")}
        | {str(t.get("layer")) for t in text_entities if t.get("layer")}
    )

    page = ParsedPage(
        page_number=1,
        width=img_w,
        height=img_h,
        dpi=None,
        rendered_image_path=rendered_path,
        scale_info={"insunits_code": insunits_code, **transform_info},
    )

    return ParsedBlueprintResult(
        file_format="dxf",
        pages=[page],
        layers=all_layers,
        vector_entities=vector_entities,
        text_entities=text_entities,
        detected_units=detected_units,
        unit_source="cad_metadata" if detected_units else None,
        unit_confidence=1.0 if detected_units else None,
        coordinate_system="cad_world",
        warnings=warnings,
        metadata={
            "dxf_version": doc.dxfversion,
            "insunits_code": insunits_code,
            "layer_count": len(all_layers),
            "vector_entity_count": len(vector_entities),
            "text_entity_count": len(text_entities),
        },
    )
