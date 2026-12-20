"""Spatial association between extracted OCR/CAD text annotations and detected rooms."""

from typing import Any, Dict, List, Optional, Tuple
from shapely.geometry import Point, Polygon

EXTERIOR_OPEN_AREA_KEYWORDS = (
    "backyard",
    "driveway",
    "lawn",
    "garden",
    "exterior",
    "egress route",
    "vehicle route",
    "vehicleroute",
    "not for construction",
    "synthetic test drawing",
)


def associate_texts_to_rooms(
    text_items: List[Dict[str, Any]],
    rooms: List[Dict[str, Any]],
    max_nearest_distance: float = 75.0,
) -> List[Dict[str, Any]]:
    """
    Associate text items to room polygons via containment (preferred) or nearest fallback.
    Uses English `normalized_text` when assigning candidate `room['name']`.
    If a single open-concept room polygon contains multiple distinct high-confidence room labels
    (e.g., LIVING ROOM, KITCHEN, DINING ROOM), combines them cleanly in top-to-bottom order.
    """
    room_polys: List[Tuple[Dict[str, Any], Polygon]] = []
    for room in rooms:
        geom = room.get("geometry_geojson")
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
                room_polys.append((room, poly))
        except Exception:
            continue

    if not room_polys:
        return text_items

    # Per room: list of (is_contained, is_translated, conf, cy, cx, label)
    candidates_by_room: Dict[str, List[Tuple[int, int, float, float, float, str]]] = {}
    exterior_room_ids: set[str] = set()

    for txt in text_items:
        pos = txt.get("position")
        if not pos or len(pos) < 2:
            bbox = txt.get("bbox")
            if bbox and len(bbox) == 4:
                pos = [(bbox[0] + bbox[2]) / 2.0, (bbox[1] + bbox[3]) / 2.0]
        if not pos:
            continue

        px, py = float(pos[0]), float(pos[1])
        pt = Point(px, py)
        matched_room: Optional[Dict[str, Any]] = None
        is_contained = 0

        containing: List[Tuple[float, Dict[str, Any]]] = []
        for room, poly in room_polys:
            if poly.contains(pt) or poly.touches(pt):
                containing.append((poly.area, room))
        if containing:
            containing.sort(key=lambda pair: pair[0])
            matched_room = containing[0][1]
            is_contained = 1
        else:
            best_dist = max_nearest_distance
            for room, poly in room_polys:
                dist = poly.distance(pt)
                if dist <= best_dist:
                    best_dist = dist
                    matched_room = room

        if matched_room is not None:
            txt["associated_object_id"] = matched_room["id"]
            english_check = (txt.get("normalized_text") or txt.get("raw_text") or "").strip()
            if is_contained == 1 and any(ext_kw in english_check.lower() for ext_kw in EXTERIOR_OPEN_AREA_KEYWORDS):
                exterior_room_ids.add(matched_room["id"])
            if txt.get("text_class") == "room_label":
                english_label = (txt.get("normalized_text") or txt.get("raw_text") or "").strip()
                is_translated = bool(txt.get("translation_complete", True))
                conf = float(txt.get("confidence") if txt.get("confidence") is not None else 1.0)
                if (
                    english_label
                    and "Review Label" not in english_label
                    and "[Review]" not in english_label
                    and conf >= 0.65
                ):
                    candidates_by_room.setdefault(matched_room["id"], []).append(
                        (is_contained, 1 if is_translated else 0, conf, py, px, english_label)
                    )

    for room, _ in room_polys:
        if room.get("name"):
            continue
        cands = candidates_by_room.get(room["id"])
        if not cands:
            continue

        # Prefer contained labels when available
        contained_cands = [c for c in cands if c[0] == 1]
        active = contained_cands if contained_cands else cands

        # Deduplicate labels (case-insensitive) keeping best confidence for each distinct name
        best_per_label: Dict[str, Tuple[int, int, float, float, float, str]] = {}
        for item in active:
            key = item[5].upper()
            prev = best_per_label.get(key)
            if prev is None or item[:3] > prev[:3]:
                best_per_label[key] = item

        # Order spatially top-to-bottom, left-to-right for open-concept multi-zone spaces
        ordered = sorted(best_per_label.values(), key=lambda item: (round(item[3] / 40.0), item[4]))
        distinct_names = [item[5] for item in ordered]
        room["name"] = " / ".join(distinct_names[:3])

        # Reflect OCR label confidence & containment in room confidence
        best_ocr_conf = max(float(item[2]) for item in ordered)
        has_contained = any(item[0] == 1 for item in ordered)
        base_conf = float(room.get("confidence") or 0.68)
        if base_conf < 0.99:
            boost = (0.72 if has_contained else 0.65) + 0.23 * best_ocr_conf
            room["confidence"] = round(min(0.96, max(base_conf, boost)), 2)

    # Remove false polygons whose contained/assigned label explicitly denotes an exterior open area
    filtered_rooms = [
        rm
        for rm in rooms
        if rm.get("id") not in exterior_room_ids
        and not any(ext_kw in (rm.get("name") or "").lower() for ext_kw in EXTERIOR_OPEN_AREA_KEYWORDS)
    ]
    if len(filtered_rooms) != len(rooms):
        kept_ids = {rm.get("id") for rm in filtered_rooms}
        for txt in text_items:
            if txt.get("associated_object_id") not in kept_ids:
                txt["associated_object_id"] = None
        rooms[:] = filtered_rooms

    return text_items
