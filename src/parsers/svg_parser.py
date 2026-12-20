"""SVG vector blueprint parser extracting <path>, primitives, group layers, text, and viewBox."""

from pathlib import Path
import re
from typing import Any, Dict, List, Optional, Tuple
import xml.etree.ElementTree as ET

import cv2
import numpy as np
from svgpathtools import Line as SvgLine, parse_path

from src.parsers.base import ParsedBlueprintResult, ParsedPage


def _strip_ns(tag: str) -> str:
    return tag.split("}", 1)[-1] if "}" in tag else tag


def _parse_number_and_unit(value: Optional[str]) -> Tuple[Optional[float], Optional[str]]:
    if not value:
        return None, None
    m = re.match(r"^\s*([0-9]+(?:\.[0-9]+)?)\s*([a-zA-Z%]*)\s*$", value)
    if not m:
        return None, None
    num = float(m.group(1))
    unit_raw = m.group(2).lower()
    unit_map = {"mm": "millimetres", "cm": "centimetres", "m": "metres", "in": "inches", "ft": "feet"}
    return num, unit_map.get(unit_raw)


def _group_layer_name(elem: ET.Element, fallback: str) -> str:
    return (
        elem.attrib.get("{http://www.inkscape.org/namespaces/inkscape}label")
        or elem.attrib.get("inkscape:label")
        or elem.attrib.get("data-layer")
        or elem.attrib.get("id")
        or fallback
    )


def parse_svg(source_path: Path, blueprint_id: str, output_dir: Path) -> ParsedBlueprintResult:
    """Parse SVG elements (<path>, <line>, <rect>, <circle>, <polyline>, <polygon>, <text>) and render PNG."""
    tree = ET.parse(str(source_path))
    root = tree.getroot()

    width_val, unit_w = _parse_number_and_unit(root.attrib.get("width"))
    height_val, unit_h = _parse_number_and_unit(root.attrib.get("height"))
    viewbox_raw = root.attrib.get("viewBox")

    vb_x, vb_y, vb_w, vb_h = 0.0, 0.0, width_val or 1200.0, height_val or 800.0
    if viewbox_raw:
        parts = [float(p) for p in re.split(r"[\s,]+", viewbox_raw.strip()) if p]
        if len(parts) == 4:
            vb_x, vb_y, vb_w, vb_h = parts

    vb_w = max(vb_w, 1e-3)
    vb_h = max(vb_h, 1e-3)

    # Normalize small (e.g. 100x100) or huge viewBoxes cleanly to a ~1400px longest side
    target_long_side = 1400.0
    padding = 40
    scale = (target_long_side - 2 * padding) / max(vb_w, vb_h)
    px_w = max(400, int(round(vb_w * scale)) + 2 * padding)
    px_h = max(400, int(round(vb_h * scale)) + 2 * padding)

    canvas = np.full((px_h, px_w, 3), 255, dtype=np.uint8)
    vector_entities: List[Dict[str, Any]] = []
    text_entities: List[Dict[str, Any]] = []
    layers: set[str] = set()

    def to_px(x: float, y: float) -> Tuple[int, int]:
        return (
            int(round((x - vb_x) * scale + padding)),
            int(round((y - vb_y) * scale + padding)),
        )

    def walk(elem: ET.Element, current_layer: str) -> None:
        tag = _strip_ns(elem.tag)
        elem_id = elem.attrib.get("id", "")
        if tag == "g":
            current_layer = _group_layer_name(elem, current_layer)
            layers.add(current_layer)

        if tag == "path":
            d_attr = elem.attrib.get("d", "").strip()
            if d_attr:
                try:
                    parsed_path = parse_path(d_attr)
                    for seg_idx, seg in enumerate(parsed_path):
                        handle = f"{elem_id}_{seg_idx}" if elem_id else f"path_{len(vector_entities)}"
                        if isinstance(seg, SvgLine):
                            p1 = [float(seg.start.real), float(seg.start.imag)]
                            p2 = [float(seg.end.real), float(seg.end.imag)]
                            cv2.line(canvas, to_px(*p1), to_px(*p2), (20, 30, 50), 2, lineType=cv2.LINE_AA)
                            coords = [p1, p2]
                        else:
                            # Sample curves/arcs smoothly into polyline segments
                            steps = 12
                            coords = [
                                [float(seg.point(i / steps).real), float(seg.point(i / steps).imag)]
                                for i in range(steps + 1)
                            ]
                            for i in range(len(coords) - 1):
                                cv2.line(
                                    canvas,
                                    to_px(coords[i][0], coords[i][1]),
                                    to_px(coords[i + 1][0], coords[i + 1][1]),
                                    (20, 30, 50),
                                    2,
                                    lineType=cv2.LINE_AA,
                                )
                        vector_entities.append(
                            {
                                "page_number": 1,
                                "layer": current_layer,
                                "entity_type": f"svg_path_{type(seg).__name__.lower()}",
                                "handle": handle,
                                "semantic_id": elem.attrib.get("semantic-id"),
                                "instance_id": elem.attrib.get("instance-id"),
                                "geometry_geojson": {"type": "LineString", "coordinates": coords},
                            }
                        )
                except Exception:
                    pass

        elif tag == "line":
            x1 = float(elem.attrib.get("x1", 0))
            y1 = float(elem.attrib.get("y1", 0))
            x2 = float(elem.attrib.get("x2", 0))
            y2 = float(elem.attrib.get("y2", 0))
            cv2.line(canvas, to_px(x1, y1), to_px(x2, y2), (20, 30, 50), 2, lineType=cv2.LINE_AA)
            vector_entities.append(
                {
                    "page_number": 1,
                    "layer": current_layer,
                    "entity_type": "svg_line",
                    "handle": elem_id,
                    "geometry_geojson": {"type": "LineString", "coordinates": [[x1, y1], [x2, y2]]},
                }
            )

        elif tag == "rect":
            x = float(elem.attrib.get("x", 0))
            y = float(elem.attrib.get("y", 0))
            w = float(elem.attrib.get("width", 0))
            h = float(elem.attrib.get("height", 0))
            cv2.rectangle(canvas, to_px(x, y), to_px(x + w, y + h), (20, 30, 50), 2)
            ring = [[x, y], [x + w, y], [x + w, y + h], [x, y + h], [x, y]]
            vector_entities.append(
                {
                    "page_number": 1,
                    "layer": current_layer,
                    "entity_type": "svg_rect",
                    "handle": elem_id,
                    "geometry_geojson": {"type": "Polygon", "coordinates": [ring]},
                }
            )

        elif tag == "circle":
            cx = float(elem.attrib.get("cx", 0))
            cy = float(elem.attrib.get("cy", 0))
            r = float(elem.attrib.get("r", 0))
            cv2.circle(canvas, to_px(cx, cy), max(1, int(round(r * scale))), (20, 30, 50), 2)
            vector_entities.append(
                {
                    "page_number": 1,
                    "layer": current_layer,
                    "entity_type": "svg_circle",
                    "handle": elem_id,
                    "radius": r,
                    "geometry_geojson": {"type": "Point", "coordinates": [cx, cy]},
                }
            )

        elif tag in {"polyline", "polygon"}:
            pts_str = elem.attrib.get("points", "").strip()
            nums = [float(n) for n in re.split(r"[\s,]+", pts_str) if n]
            pts = [[nums[i], nums[i + 1]] for i in range(0, len(nums) - 1, 2)]
            if len(pts) >= 2:
                if tag == "polygon" and pts[0] != pts[-1]:
                    pts.append(pts[0])
                for i in range(len(pts) - 1):
                    cv2.line(canvas, to_px(pts[i][0], pts[i][1]), to_px(pts[i + 1][0], pts[i + 1][1]), (20, 30, 50), 2)
                vector_entities.append(
                    {
                        "page_number": 1,
                        "layer": current_layer,
                        "entity_type": f"svg_{tag}",
                        "handle": elem_id,
                        "geometry_geojson": (
                            {"type": "Polygon", "coordinates": [pts]}
                            if tag == "polygon" and len(pts) >= 4
                            else {"type": "LineString", "coordinates": pts}
                        ),
                    }
                )

        elif tag == "text":
            txt = "".join(elem.itertext()).strip()
            if txt:
                tx = float(elem.attrib.get("x", 0))
                ty = float(elem.attrib.get("y", 0))
                text_entities.append(
                    {
                        "page_number": 1,
                        "raw_text": txt,
                        "position": [tx, ty],
                        "bbox": None,
                        "layer": current_layer,
                        "confidence": 1.0,
                        "extraction_method": "svg_vector",
                    }
                )

        for child in elem:
            walk(child, current_layer)

    walk(root, "svg_default")

    bp_dir = output_dir / blueprint_id
    bp_dir.mkdir(parents=True, exist_ok=True)
    rendered_path = bp_dir / "page_001.png"
    cv2.imwrite(str(rendered_path), canvas)

    detected_units = unit_w if unit_w and (unit_h is None or unit_w == unit_h) else None
    warnings = []
    if not detected_units:
        warnings.append("SVG uses unitless or pixel viewBox coordinates; confirm physical drawing scale.")

    return ParsedBlueprintResult(
        file_format="svg",
        pages=[
            ParsedPage(
                page_number=1,
                width=px_w,
                height=px_h,
                rendered_image_path=rendered_path,
                scale_info={"viewBox": [vb_x, vb_y, vb_w, vb_h], "render_scale": scale, "padding": padding},
            )
        ],
        layers=sorted(layers) or ["svg_default"],
        vector_entities=vector_entities,
        text_entities=text_entities,
        detected_units=detected_units,
        unit_source="svg_metadata" if detected_units else None,
        unit_confidence=0.9 if detected_units else None,
        coordinate_system="svg_viewbox",
        warnings=warnings,
        metadata={"vector_entity_count": len(vector_entities), "text_entity_count": len(text_entities)},
    )
