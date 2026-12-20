"""Stage 4 Equipment & Fire Safety Symbol Extractor (CAD vectors + OCR anchors + CV cues)."""

import math
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
import uuid

import cv2
import numpy as np
from shapely.geometry import Point, Polygon

from config.taxonomy import EquipmentClass, FireSafetyClass, ObjectCategory
from src.equipment_extraction.taxonomy_matcher import match_equipment_or_safety_taxonomy


def _build_room_polys(rooms: List[Dict[str, Any]]) -> List[Tuple[str, Polygon]]:
    room_polys: List[Tuple[str, Polygon]] = []
    for r in rooms:
        geom = r.get("geometry_geojson")
        if not geom or geom.get("type") != "Polygon":
            continue
        coords = geom.get("coordinates", [])
        if not coords or len(coords[0]) < 3:
            continue
        try:
            poly = Polygon(coords[0])
            if not poly.is_valid:
                poly = poly.buffer(0)
            if not poly.is_empty:
                room_polys.append((r["id"], poly))
        except Exception:
            continue
    return room_polys


def _find_containing_room(position: Optional[List[float]], room_polys: List[Tuple[str, Polygon]]) -> Optional[str]:
    if not position or len(position) < 2 or not room_polys:
        return None
    pt = Point(float(position[0]), float(position[1]))
    containing: List[Tuple[float, str]] = []
    for room_id, poly in room_polys:
        if poly.contains(pt) or poly.touches(pt):
            containing.append((poly.area, room_id))
    if not containing:
        return None
    containing.sort(key=lambda pair: pair[0])
    return containing[0][1]


def _circle_polygon(cx: float, cy: float, radius: float, steps: int = 16) -> Dict[str, Any]:
    ring = [
        [
            round(cx + radius * math.cos(2.0 * math.pi * i / steps), 3),
            round(cy + radius * math.sin(2.0 * math.pi * i / steps), 3),
        ]
        for i in range(steps)
    ]
    ring.append(ring[0])
    return {"type": "Polygon", "coordinates": [ring]}


def _bbox_to_polygon(bbox: List[float]) -> Dict[str, Any]:
    x0, y0, x1, y1 = [round(float(v), 2) for v in bbox]
    return {
        "type": "Polygon",
        "coordinates": [[[x0, y0], [x1, y0], [x1, y1], [x0, y1], [x0, y0]]],
    }


def _extract_vector_symbols(
    blueprint_id: str,
    floor_id: str,
    file_format: str,
    vector_entities: List[Dict[str, Any]],
    text_items: List[Dict[str, Any]],
) -> Tuple[List[Dict[str, Any]], set[int]]:
    """Extract equipment/safety symbols from CAD INSERT blocks, circles, or tagged layers."""
    method = {"dxf": "cad_vector", "dwg": "cad_vector", "svg": "svg_vector", "pdf": "pdf_vector"}.get(
        file_format, "cad_vector"
    )
    items: List[Dict[str, Any]] = []
    consumed_text_indices: set[int] = set()

    for ent in vector_entities:
        layer = str(ent.get("layer") or "")
        layer_lower = layer.lower()
        etype = str(ent.get("entity_type") or "")
        block_name = ent.get("block_name")
        geom = ent.get("geometry_geojson")
        if not geom:
            continue

        is_equip_layer = any(k in layer_lower for k in ("equip", "mach", "mech", "elec", "tank", "boiler"))
        is_safety_layer = any(k in layer_lower for k in ("fire", "safety"))

        if not (block_name or is_equip_layer or is_safety_layer):
            continue

        # Determine center point of vector entity
        gtype = geom.get("type")
        coords = geom.get("coordinates")
        pos: Optional[List[float]] = None
        if gtype == "Point" and isinstance(coords, list) and len(coords) >= 2:
            pos = [float(coords[0]), float(coords[1])]
        elif gtype == "Polygon" and isinstance(coords, list) and coords and len(coords[0]) >= 3:
            xs = [float(p[0]) for p in coords[0]]
            ys = [float(p[1]) for p in coords[0]]
            pos = [round(sum(xs) / len(xs), 3), round(sum(ys) / len(ys), 3)]
        elif gtype == "LineString" and isinstance(coords, list) and len(coords) >= 2:
            xs = [float(p[0]) for p in coords]
            ys = [float(p[1]) for p in coords]
            pos = [round(sum(xs) / len(xs), 3), round(sum(ys) / len(ys), 3)]

        if pos is None:
            continue

        # Look for nearest taxonomy-matching text label within CAD/pixel proximity
        matched_text_idx: Optional[int] = None
        matched_text_str: Optional[str] = None
        best_dist = 12.0 if file_format in {"dxf", "dwg"} else 85.0
        for idx, txt in enumerate(text_items):
            if idx in consumed_text_indices:
                continue
            tpos = txt.get("position")
            if not tpos or len(tpos) < 2:
                continue
            dist = math.hypot(float(tpos[0]) - pos[0], float(tpos[1]) - pos[1])
            if dist <= best_dist:
                best_dist = dist
                matched_text_idx = idx
                matched_text_str = str(txt.get("normalized_text") or txt.get("raw_text") or "").strip()

        sym_match = match_equipment_or_safety_taxonomy(
            text=matched_text_str,
            layer=layer,
            block_name=str(block_name) if block_name else None,
        )
        if sym_match is None and etype in {"CIRCLE", "INSERT"}:
            if is_safety_layer:
                sym_match = match_equipment_or_safety_taxonomy(layer=layer, block_name=block_name or "safety_symbol")
            elif is_equip_layer:
                sym_match = match_equipment_or_safety_taxonomy(layer=layer, block_name=block_name or "equipment")

        if sym_match is None:
            continue

        if matched_text_idx is not None:
            consumed_text_indices.add(matched_text_idx)

        radius = ent.get("radius")
        out_geom = (
            _circle_polygon(pos[0], pos[1], float(radius))
            if radius
            else (geom if gtype in {"Polygon", "Point"} else {"type": "Point", "coordinates": pos})
        )
        dims = {"radius": round(float(radius), 4)} if radius else None
        prefix = "sym" if sym_match.category == ObjectCategory.FIRE_SAFETY.value else "eq"

        items.append(
            {
                "id": f"{prefix}_{uuid.uuid4().hex[:10]}",
                "floor_id": floor_id,
                "room_id": None,
                "category": sym_match.category,
                "object_type": sym_match.object_type,
                "name": matched_text_str or (str(block_name) if block_name else sym_match.object_type.replace("_", " ").title()),
                "label": matched_text_str or (str(block_name) if block_name else None),
                "geometry_geojson": out_geom,
                "position_json": pos,
                "dimensions_json": dims,
                "confidence": round(sym_match.base_confidence, 3),
                "extraction_method": method,
                "verification_status": "pending",
                "source_reference": {
                    "blueprint_id": blueprint_id,
                    "page": int(ent.get("page_number", 1)),
                    "layer": layer,
                    "entity_handle": ent.get("handle"),
                },
            }
        )

    return items, consumed_text_indices


def _detect_circular_equipment_and_ocr(
    rendered_image_path: Optional[Path],
    blueprint_id: str,
    floor_id: str,
    page_number: int,
    existing_positions: List[List[float]],
    rooms: List[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """
    Detect circular tank/boiler/equipment symbols via HoughCircles inside enclosed rooms
    and run cropped upscaled OCR inside each circle to read embedded tags (e.g. 'HW', 'T-1').
    """
    if not rendered_image_path or not rendered_image_path.exists():
        return []
    gray = cv2.imread(str(rendered_image_path), cv2.IMREAD_GRAYSCALE)
    if gray is None:
        return []

    h, w = gray.shape[:2]
    min_r = max(12, int(min(h, w) * 0.013))
    max_r = max(35, int(min(h, w) * 0.055))
    blurred = cv2.medianBlur(gray, 3)
    circles = cv2.HoughCircles(
        blurred,
        cv2.HOUGH_GRADIENT,
        dp=1.2,
        minDist=max(24, min_r * 2),
        param1=100,
        param2=32,
        minRadius=min_r,
        maxRadius=max_r,
    )
    if circles is None:
        return []

    room_polys = _build_room_polys(rooms)
    try:
        from src.ocr import get_available_ocr_engine

        ocr = get_available_ocr_engine()
    except Exception:
        ocr = None

    found: List[Dict[str, Any]] = []
    ocr_attempts = 0
    for c in circles[0]:
        if ocr_attempts >= 25:
            break
        cx, cy, r = float(c[0]), float(c[1]), float(c[2])
        if any(math.hypot(cx - px, cy - py) < 28.0 for px, py in existing_positions):
            continue
        # Must lie inside or abutting an enclosed room (cutouts around tanks can leave the center ~r from the carved wall)
        in_room = _find_containing_room([cx, cy], room_polys)
        if in_room is None and room_polys:
            pt = Point(cx, cy)
            max_border_dist = max(16.0, r * 1.1)
            near_rooms = [(pt.distance(poly), rid) for rid, poly in room_polys if pt.distance(poly) <= max_border_dist]
            if near_rooms:
                near_rooms.sort(key=lambda pair: pair[0])
                in_room = near_rooms[0][1]
        if in_room is None:
            continue

        # Crop circle interior (avoiding outer ring stroke) & read tiny embedded equipment tag
        px = max(8, int(r * 0.68))
        py = max(8, int(r * 0.56))
        x0, y0 = max(0, int(cx - px)), max(0, int(cy - py))
        x1, y1 = min(w, int(cx + px)), min(h, int(cy + py))
        if x1 - x0 < 12 or y1 - y0 < 12:
            continue

        crop = gray[y0:y1, x0:x1]
        # Skip uniform blank/white patches without interior label strokes
        if float(np.std(crop)) < 10.0 or int(np.min(crop)) >= 165:
            continue

        ocr_attempts += 1
        tag_label = None
        if ocr is not None and hasattr(ocr, "_ocr"):
            scale = 4.5 if r < 34 else 3.0
            up = cv2.resize(crop, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
            blur = cv2.GaussianBlur(up, (0, 0), 2.0)
            sharp = cv2.addWeighted(up, 1.8, blur, -0.8, 0)
            padded_crop = cv2.copyMakeBorder(sharp, 20, 20, 20, 20, cv2.BORDER_CONSTANT, value=int(np.median(crop)))
            try:
                res, _ = ocr._ocr(padded_crop)
                if res:
                    texts = [str(item[1]).strip() for item in res if item[2] >= 0.50 and str(item[1]).strip()]
                    if texts:
                        tag_label = " ".join(texts)
            except Exception:
                pass

        if tag_label:
            norm_tag = "HW" if tag_label.strip().upper() == "HIW" else tag_label.strip()
            sym = match_equipment_or_safety_taxonomy(text=norm_tag)
            if sym is not None:
                found.append(
                    {
                        "id": f"eq_{uuid.uuid4().hex[:10]}",
                        "floor_id": floor_id,
                        "room_id": in_room,
                        "category": sym.category,
                        "object_type": sym.object_type,
                        "name": norm_tag,
                        "label": norm_tag,
                        "geometry_geojson": _circle_polygon(cx, cy, r),
                        "position_json": [round(cx, 2), round(cy, 2)],
                        "dimensions_json": {"radius": round(r, 2)},
                        "confidence": 0.84,
                        "extraction_method": "cv_detection",
                        "verification_status": "pending",
                        "source_reference": {
                            "blueprint_id": blueprint_id,
                            "page": page_number,
                            "layer": "cv_circular_equipment",
                        },
                    }
                )
    return found


def _classify_red_marker(cx: float, cy: float, w: int, h: int, area: float, peri: float, text_items: List[Dict[str, Any]]) -> Tuple[str, str]:
    """Classify a red fire-safety symbol using nearby OCR text first, then icon shape cues."""
    for txt in text_items:
        pos = txt.get("position") or []
        if len(pos) < 2:
            continue
        if math.hypot(cx - float(pos[0]), cy - float(pos[1])) <= 95.0:
            low = (txt.get("normalized_text") or txt.get("raw_text") or "").lower()
            if "hydrant" in low:
                return FireSafetyClass.FIRE_HOSE.value, "Fire Hydrant"
            if "hose" in low or "reel" in low:
                return FireSafetyClass.FIRE_HOSE.value, "Fire Hose Reel"
            if "alarm" in low or "call" in low:
                return FireSafetyClass.FIRE_ALARM.value, "Fire Alarm Call Point"
            if "extinguisher" in low:
                return FireSafetyClass.FIRE_EXTINGUISHER.value, "Fire Extinguisher"

    circ = (4.0 * math.pi * area / (peri * peri)) if peri > 0 else 0.0
    if circ >= 0.72:
        return FireSafetyClass.FIRE_HOSE.value, "Fire Hose Reel"
    if h / max(1, w) >= 1.25:
        return FireSafetyClass.FIRE_EXTINGUISHER.value, "Fire Extinguisher"
    return FireSafetyClass.FIRE_ALARM.value, "Fire Alarm / Safety Symbol"


def _detect_red_safety_markers(
    rendered_image_path: Optional[Path],
    blueprint_id: str,
    floor_id: str,
    page_number: int,
    existing_positions: List[List[float]],
    text_items: Optional[List[Dict[str, Any]]] = None,
) -> List[Dict[str, Any]]:
    """
    Detect red fire-safety markers and green emergency-exit / first-aid / assembly symbols.
    Excludes right-hand Legend sidebars when a LEGEND header is present there.
    """
    if not rendered_image_path or not rendered_image_path.exists():
        return []
    bgr = cv2.imread(str(rendered_image_path), cv2.IMREAD_COLOR)
    if bgr is None:
        return []

    img_h, img_w = bgr.shape[:2]
    text_items = text_items or []
    has_right_legend = any(
        "legend" in (t.get("normalized_text") or t.get("raw_text") or "").lower()
        and (t.get("position") or [0])[0] > img_w * 0.80
        for t in text_items
    )

    b, g, r = cv2.split(bgr)
    red_mask = (
        (r > 165)
        & ((r.astype(np.int16) - g.astype(np.int16)) > 65)
        & ((r.astype(np.int16) - b.astype(np.int16)) > 65)
    ).astype(np.uint8) * 255

    candidates: List[Dict[str, Any]] = []
    if cv2.countNonZero(red_mask) <= img_h * img_w * 0.05:
        red_mask = cv2.morphologyEx(red_mask, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_RECT, (5, 5)))
        contours, _ = cv2.findContours(red_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        for cnt in contours:
            area = cv2.contourArea(cnt)
            if area < 45 or area > 3000:
                continue
            x, y, w, h = cv2.boundingRect(cnt)
            if max(w, h) / max(1, min(w, h)) > 3.0:
                continue
            cx, cy = round(x + w / 2.0, 2), round(y + h / 2.0, 2)
            if has_right_legend and cx > img_w * 0.85:
                continue
            if any(math.hypot(cx - px, cy - py) < 28.0 for px, py in existing_positions):
                continue
            peri = cv2.arcLength(cnt, True)
            sym_type, sym_name = _classify_red_marker(cx, cy, w, h, area, peri, text_items)
            candidates.append(
                {
                    "id": f"sym_{uuid.uuid4().hex[:10]}",
                    "floor_id": floor_id,
                    "room_id": None,
                    "category": ObjectCategory.FIRE_SAFETY.value,
                    "object_type": sym_type,
                    "name": sym_name,
                    "label": sym_name,
                    "geometry_geojson": _bbox_to_polygon([x, y, x + w, y + h]),
                    "position_json": [cx, cy],
                    "dimensions_json": {"bbox_width": float(w), "bbox_height": float(h)},
                    "confidence": 0.68,
                    "extraction_method": "cv_detection",
                    "verification_status": "pending",
                    "source_reference": {
                        "blueprint_id": blueprint_id,
                        "page": page_number,
                        "layer": "cv_red_safety_marker",
                        "bbox": [float(x), float(y), float(x + w), float(y + h)],
                    },
                }
            )

    # Green emergency exit / first aid / assembly point markers
    green_mask = (
        (g > 115)
        & ((g.astype(np.int16) - r.astype(np.int16)) > 32)
        & ((g.astype(np.int16) - b.astype(np.int16)) > 12)
    ).astype(np.uint8) * 255
    if cv2.countNonZero(green_mask) <= img_h * img_w * 0.06:
        green_mask = cv2.morphologyEx(green_mask, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_RECT, (5, 5)))
        g_contours, _ = cv2.findContours(green_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        for cnt in g_contours:
            area = cv2.contourArea(cnt)
            if area < 60 or area > 8500:
                continue
            x, y, w, h = cv2.boundingRect(cnt)
            if max(w, h) / max(1, min(w, h)) > 2.5:
                continue
            cx, cy = round(x + w / 2.0, 2), round(y + h / 2.0, 2)
            if has_right_legend and cx > img_w * 0.85:
                continue
            if any(math.hypot(cx - px, cy - py) < 28.0 for px, py in existing_positions):
                continue
            if any(math.hypot(cx - c["position_json"][0], cy - c["position_json"][1]) < 28.0 for c in candidates):
                continue
            sym_type = FireSafetyClass.EMERGENCY_SIGN.value
            sym_name = "Emergency Exit"
            for txt in text_items:
                pos = txt.get("position") or []
                if len(pos) >= 2 and math.hypot(cx - float(pos[0]), cy - float(pos[1])) <= 95.0:
                    low = (txt.get("normalized_text") or txt.get("raw_text") or "").lower()
                    if "assembly" in low:
                        sym_type, sym_name = FireSafetyClass.EMERGENCY_SIGN.value, "Assembly Point"
                        break
                    if "first aid" in low:
                        sym_type, sym_name = FireSafetyClass.EMERGENCY_SIGN.value, "First Aid Kit"
                        break
            if area >= 1500 and sym_name == "Emergency Exit":
                sym_type, sym_name = FireSafetyClass.EMERGENCY_SIGN.value, "Assembly Point"
            candidates.append(
                {
                    "id": f"sym_{uuid.uuid4().hex[:10]}",
                    "floor_id": floor_id,
                    "room_id": None,
                    "category": ObjectCategory.FIRE_SAFETY.value,
                    "object_type": sym_type,
                    "name": sym_name,
                    "label": sym_name,
                    "geometry_geojson": _bbox_to_polygon([x, y, x + w, y + h]),
                    "position_json": [cx, cy],
                    "dimensions_json": {"bbox_width": float(w), "bbox_height": float(h)},
                    "confidence": 0.78,
                    "extraction_method": "cv_detection",
                    "verification_status": "pending",
                    "source_reference": {
                        "blueprint_id": blueprint_id,
                        "page": page_number,
                        "layer": "cv_green_safety_marker",
                        "bbox": [float(x), float(y), float(x + w), float(y + h)],
                    },
                }
            )
    return candidates


def extract_equipment_and_safety_symbols(
    blueprint_id: str,
    floor_id: str,
    file_format: str,
    vector_entities: List[Dict[str, Any]],
    text_items: List[Dict[str, Any]],
    rooms: List[Dict[str, Any]],
    pages: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """
    Stage 4 unified extractor:
    1. Extract CAD/SVG/PDF vector equipment & fire safety symbols.
    2. Promote taxonomy-matched OCR / native text labels (equipment & fire safety) not yet consumed.
    3. Run conservative raster red-safety-symbol CV detection on non-vector pages.
    4. Associate every item to its enclosing Room via Shapely containment.
    """
    room_polys = _build_room_polys(rooms)
    detected_items: List[Dict[str, Any]] = []
    consumed_text_indices: set[int] = set()

    if vector_entities:
        vec_items, consumed_text_indices = _extract_vector_symbols(
            blueprint_id=blueprint_id,
            floor_id=floor_id,
            file_format=file_format,
            vector_entities=vector_entities,
            text_items=text_items,
        )
        detected_items.extend(vec_items)

    # Promote remaining explicit equipment / fire safety labels (OCR or CAD text)
    for idx, txt in enumerate(text_items):
        if idx in consumed_text_indices:
            continue
        label_str = str(txt.get("normalized_text") or txt.get("raw_text") or "").strip()
        if not label_str:
            continue
        sym_match = match_equipment_or_safety_taxonomy(
            text=label_str,
            layer=txt.get("layer"),
            block_name=None,
        )
        if sym_match is None:
            continue

        pos = txt.get("position")
        bbox = txt.get("bbox")
        if (not pos or len(pos) < 2) and bbox and len(bbox) == 4:
            pos = [round((bbox[0] + bbox[2]) / 2.0, 2), round((bbox[1] + bbox[3]) / 2.0, 2)]
        if not pos or len(pos) < 2:
            continue

        txt_conf = float(txt.get("confidence") if txt.get("confidence") is not None else 1.0)
        combined_conf = round(min(txt_conf, sym_match.base_confidence), 3)
        geom = _bbox_to_polygon(bbox) if bbox and len(bbox) == 4 else {"type": "Point", "coordinates": [float(pos[0]), float(pos[1])]}
        prefix = "sym" if sym_match.category == ObjectCategory.FIRE_SAFETY.value else "eq"

        detected_items.append(
            {
                "id": f"{prefix}_{uuid.uuid4().hex[:10]}",
                "floor_id": floor_id,
                "room_id": None,
                "category": sym_match.category,
                "object_type": sym_match.object_type,
                "name": label_str,
                "label": label_str,
                "geometry_geojson": geom,
                "position_json": [float(pos[0]), float(pos[1])],
                "dimensions_json": None,
                "confidence": combined_conf,
                "extraction_method": str(txt.get("extraction_method") or "ocr"),
                "verification_status": "pending",
                "source_reference": {
                    "blueprint_id": blueprint_id,
                    "page": int(txt.get("page_number", 1)),
                    "layer": txt.get("layer"),
                    "entity_handle": txt.get("handle"),
                    "bbox": bbox,
                },
            }
        )

    # Conservative raster CV red fire-safety marker & circular equipment detection on non-vector pages
    if not vector_entities and pages:
        existing_positions = [item["position_json"] for item in detected_items if item.get("position_json")]
        for pg in pages:
            red_items = _detect_red_safety_markers(
                rendered_image_path=pg.get("rendered_image_path"),
                blueprint_id=blueprint_id,
                floor_id=floor_id,
                page_number=int(pg.get("page_number", 1)),
                existing_positions=existing_positions,
                text_items=text_items,
            )
            detected_items.extend(red_items)
            existing_positions.extend([item["position_json"] for item in red_items if item.get("position_json")])

            circ_items = _detect_circular_equipment_and_ocr(
                rendered_image_path=pg.get("rendered_image_path"),
                blueprint_id=blueprint_id,
                floor_id=floor_id,
                page_number=int(pg.get("page_number", 1)),
                existing_positions=existing_positions,
                rooms=rooms,
            )
            detected_items.extend(circ_items)
            existing_positions.extend([item["position_json"] for item in circ_items if item.get("position_json")])

    # Associate every detected equipment/symbol to its enclosing Room
    unassigned_count = 0
    low_conf_count = 0
    for item in detected_items:
        room_id = _find_containing_room(item.get("position_json"), room_polys) or item.get("room_id")
        item["room_id"] = room_id
        if room_id is None:
            unassigned_count += 1
        if (item.get("confidence") or 0.0) < 0.75:
            low_conf_count += 1

    warnings: List[str] = []
    if low_conf_count > 0:
        warnings.append(
            f"{low_conf_count} detected equipment/safety symbol(s) have confidence < 0.75 and require human review."
        )
    if unassigned_count > 0:
        warnings.append(
            f"{unassigned_count} equipment/safety symbol(s) could not be linked to an enclosing room polygon."
        )

    return {
        "items": detected_items,
        "warnings": warnings,
    }
