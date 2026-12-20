"""OpenCV baseline structural wall, door-arc, & room region detector for raster blueprints."""

from pathlib import Path
from typing import Any, Dict, List, Optional
import uuid

import cv2
import numpy as np
from shapely.geometry import Polygon


def _detect_door_swing_arcs(
    arch: np.ndarray,
    thick_dil: np.ndarray,
    blueprint_id: str,
    floor_id: str,
    page_number: int,
    img_h: int,
    img_w: int,
) -> List[Dict[str, Any]]:
    """
    Detect quarter-circle door swing arcs attached to wall junctions on raster blueprints.
    Returns pending Door structural elements with conservative confidence (0.70).
    """
    # Thin contours touching walls
    thin_only = cv2.bitwise_and(arch, cv2.bitwise_not(cv2.erode(thick_dil, np.ones((3, 3), np.uint8))))
    contours, _ = cv2.findContours(thin_only, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    min_sz = max(20, int(min(img_h, img_w) * 0.022))
    max_sz = max(65, int(min(img_h, img_w) * 0.09))

    doors: List[Dict[str, Any]] = []
    seen_centers: List[tuple[float, float]] = []

    for cnt in contours:
        x, y, bw, bh = cv2.boundingRect(cnt)
        if not (min_sz <= bw <= max_sz and min_sz <= bh <= max_sz):
            continue
        aspect = max(bw, bh) / max(1, min(bw, bh))
        if aspect > 1.45:
            continue
        # Quarter-circle swing arc has an L-like/curved perimeter with moderate area fill
        peri = cv2.arcLength(cnt, True)
        if peri < 2.2 * min(bw, bh):
            continue
        approx = cv2.approxPolyDP(cnt, 0.03 * peri, True)
        if len(approx) < 5:
            continue
        # Must touch structural wall on at least one edge
        roi_wall = thick_dil[max(0, y - 3):min(img_h, y + bh + 3), max(0, x - 3):min(img_w, x + bw + 3)]
        if cv2.countNonZero(roi_wall) == 0:
            continue

        cx, cy = round(x + bw / 2.0, 2), round(y + bh / 2.0, 2)
        if any(abs(cx - sx) < min_sz and abs(cy - sy) < min_sz for sx, sy in seen_centers):
            continue
        seen_centers.append((cx, cy))

        ring = [[float(x), float(y)], [float(x + bw), float(y)], [float(x + bw), float(y + bh)], [float(x), float(y + bh)], [float(x), float(y)]]
        doors.append(
            {
                "id": f"str_{uuid.uuid4().hex[:10]}",
                "floor_id": floor_id,
                "element_type": "door",
                "name": "Door",
                "is_emergency_exit": False,
                "geometry_geojson": {"type": "Polygon", "coordinates": [ring]},
                "position_json": [cx, cy],
                "width": float(max(bw, bh)),
                "confidence": 0.70,
                "extraction_method": "cv_detection",
                "verification_status": "pending",
                "source_reference": {
                    "blueprint_id": blueprint_id,
                    "page": page_number,
                    "layer": "cv_door_swing",
                    "bbox": [float(x), float(y), float(x + bw), float(y + bh)],
                },
            }
        )
    return doors


def detect_structure_and_rooms_cv(
    cleaned_image_path: Path,
    blueprint_id: str,
    floor_id: str,
    page_number: int = 1,
    rendered_image_path: Optional[Path] = None,
) -> Dict[str, Any]:
    """
    Non-AI CV baseline for raster blueprints:
    1. Extract thick structural walls and thin window/door frames connected to them (dropping interior furniture).
    2. Bridge collinear doorway gaps directionally without closing large exterior porches/yards.
    3. Extract wall lines, door swing arcs, and interior enclosed room polygons (rejecting border-touching open areas).
    """
    gray = cv2.imread(str(cleaned_image_path), cv2.IMREAD_GRAYSCALE)
    if gray is None:
        return {"structural_elements": [], "rooms": [], "warnings": ["Could not load cleaned image for CV detection."]}

    img_h, img_w = gray.shape[:2]
    total_area = float(img_h * img_w)

    # Suppress only pale blue dimension hairlines on light-background drawings; keep medium/dark blue CAD structural walls
    non_blue_mask = np.ones((img_h, img_w), dtype=bool)
    if rendered_image_path and rendered_image_path.exists():
        bgr = cv2.imread(str(rendered_image_path), cv2.IMREAD_COLOR)
        if bgr is not None and bgr.shape[:2] == (img_h, img_w) and float(np.mean(bgr)) >= 120.0:
            b, _g, r = cv2.split(bgr)
            bgr_gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
            pale_blue_hairline = ((b.astype(np.int16) - r.astype(np.int16)) >= 18) & (bgr_gray > 195)
            non_blue_mask = ~pale_blue_hairline

    arch = ((gray < 195) & non_blue_mask).astype(np.uint8) * 255

    # Build thick wall skeleton (solidifies hatched double-walls via 4x4 close, then removes 1-2px furniture via 4x4 open)
    hatched_solid = cv2.morphologyEx(arch, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_RECT, (4, 4)))
    thick = cv2.morphologyEx(hatched_solid, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (4, 4)))
    thick_ratio = cv2.countNonZero(thick) / max(1.0, total_area)
    thick_dil = cv2.dilate(thick, cv2.getStructuringElement(cv2.MORPH_RECT, (7, 7)))

    if thick_ratio >= 0.012:
        # Keep thick walls + thin window/door components connected to thick walls (drops isolated beds/rugs/cars)
        num_c, lbl_c, st_c, _ = cv2.connectedComponentsWithStats(arch, connectivity=8)
        wall_base = thick.copy()
        min_span = max(14, int(min(img_h, img_w) * 0.015))
        for i in range(1, num_c):
            bw, bh = st_c[i, cv2.CC_STAT_WIDTH], st_c[i, cv2.CC_STAT_HEIGHT]
            if bw < min_span and bh < min_span:
                continue
            x, y = st_c[i, cv2.CC_STAT_LEFT], st_c[i, cv2.CC_STAT_TOP]
            comp = lbl_c[y:y + bh, x:x + bw] == i
            if np.any(comp & (thick_dil[y:y + bh, x:x + bw] > 0)):
                wall_base[y:y + bh, x:x + bw][comp] = 255
    else:
        # Thin-line CAD scan fallback
        num_c, lbl_c, st_c, _ = cv2.connectedComponentsWithStats(arch, connectivity=8)
        wall_base = np.zeros_like(arch)
        min_span = max(12, int(min(img_h, img_w) * 0.015))
        for i in range(1, num_c):
            if st_c[i, cv2.CC_STAT_WIDTH] >= min_span or st_c[i, cv2.CC_STAT_HEIGHT] >= min_span:
                wall_base[lbl_c == i] = 255

    min_line_k = max(12, int(min(img_h, img_w) * 0.014))
    horiz_walls = cv2.morphologyEx(
        wall_base, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (min_line_k, 1))
    )
    vert_walls = cv2.morphologyEx(
        wall_base, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (1, min_line_k))
    )

    # Bridge collinear single/double doorway gaps (~8.8% of min dim) without closing wide open bays/porches
    door_gap = max(25, min(88, int(min(img_h, img_w) * 0.088)))
    horiz_sealed = cv2.morphologyEx(
        horiz_walls,
        cv2.MORPH_CLOSE,
        cv2.getStructuringElement(cv2.MORPH_RECT, (door_gap, 1)),
    )
    vert_sealed = cv2.morphologyEx(
        vert_walls,
        cv2.MORPH_CLOSE,
        cv2.getStructuringElement(cv2.MORPH_RECT, (1, door_gap)),
    )
    wall_sealed = cv2.bitwise_or(wall_base, cv2.bitwise_or(horiz_sealed, vert_sealed))
    wall_sealed = cv2.morphologyEx(
        wall_sealed,
        cv2.MORPH_CLOSE,
        cv2.getStructuringElement(cv2.MORPH_RECT, (5, 5)),
        iterations=2,
    )

    lines = cv2.HoughLinesP(
        cv2.bitwise_or(horiz_walls, vert_walls),
        rho=1,
        theta=np.pi / 180.0,
        threshold=40,
        minLineLength=max(25, int(min(img_h, img_w) * 0.04)),
        maxLineGap=12,
    )

    structural_elements: List[Dict[str, Any]] = []
    if lines is not None:
        for line in lines.reshape(-1, 4):
            x1, y1, x2, y2 = [int(v) for v in line]
            structural_elements.append(
                {
                    "id": f"str_{uuid.uuid4().hex[:10]}",
                    "floor_id": floor_id,
                    "element_type": "wall",
                    "name": None,
                    "is_emergency_exit": False,
                    "geometry_geojson": {"type": "LineString", "coordinates": [[x1, y1], [x2, y2]]},
                    "position_json": [round((x1 + x2) / 2.0, 2), round((y1 + y2) / 2.0, 2)],
                    "confidence": 0.72,
                    "extraction_method": "cv_detection",
                    "verification_status": "pending",
                    "source_reference": {
                        "blueprint_id": blueprint_id,
                        "page": page_number,
                        "layer": "cv_wall_mask",
                    },
                }
            )

    door_wall_mask = thick_dil if thick_ratio >= 0.012 else cv2.dilate(wall_base, np.ones((5, 5), np.uint8))
    structural_elements.extend(
        _detect_door_swing_arcs(arch, door_wall_mask, blueprint_id, floor_id, page_number, img_h, img_w)
    )

    # Segment enclosed room regions from inverted sealed wall mask
    padded = cv2.copyMakeBorder(wall_sealed, 2, 2, 2, 2, cv2.BORDER_CONSTANT, value=0)
    free_space = cv2.bitwise_not(padded)
    num_labels, labels, stats, _centroids = cv2.connectedComponentsWithStats(free_space, connectivity=4)

    exterior_label = int(labels[0, 0])
    min_room_area = total_area * (0.0028 if thick_ratio < 0.012 else 0.005)
    max_room_area = total_area * 0.85

    raw_polys: List[Polygon] = []
    for label_id in range(1, num_labels):
        if label_id == exterior_label:
            continue
        area_px = float(stats[label_id, cv2.CC_STAT_AREA])
        if area_px < min_room_area or area_px > max_room_area:
            continue

        rx = int(stats[label_id, cv2.CC_STAT_LEFT]) - 2
        ry = int(stats[label_id, cv2.CC_STAT_TOP]) - 2
        bw = int(stats[label_id, cv2.CC_STAT_WIDTH])
        bh = int(stats[label_id, cv2.CC_STAT_HEIGHT])

        # Reject open exterior pockets touching the image frame
        if rx <= 3 or ry <= 3 or rx + bw >= img_w - 3 or ry + bh >= img_h - 3:
            continue
        if min(bw, bh) < 22 or (max(bw, bh) / max(1, min(bw, bh)) > 11 and area_px < total_area * 0.015):
            continue

        comp_mask = np.uint8(labels[2:-2, 2:-2] == label_id) * 255
        contours, _ = cv2.findContours(comp_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        if not contours:
            continue
        largest = max(contours, key=cv2.contourArea)
        peri = cv2.arcLength(largest, True)
        approx = cv2.approxPolyDP(largest, 0.015 * peri, True)
        if len(approx) < 3:
            continue

        pts = [[float(pt[0][0]), float(pt[0][1])] for pt in approx]
        if pts[0] != pts[-1]:
            pts.append(pts[0])
        try:
            poly = Polygon(pts)
            if not poly.is_valid:
                poly = poly.buffer(0)
            if poly.geom_type == "MultiPolygon":
                poly = max(poly.geoms, key=lambda g: g.area)
            poly = Polygon(poly.exterior)
            if not poly.is_valid:
                poly = poly.buffer(0)
            if poly.is_empty or poly.area < min_room_area:
                continue
            # Reject sprawling irregular open-courtyard polygons with very low solidity
            hull_area = max(poly.convex_hull.area, 1.0)
            if poly.area / hull_area < 0.42:
                continue
            raw_polys.append(poly)
        except Exception:
            continue

    raw_polys.sort(key=lambda p: p.area, reverse=True)
    kept_polys: List[Polygon] = []
    for poly in raw_polys:
        is_nested_furniture = any(
            (parent.intersection(poly).area / max(poly.area, 1e-6)) >= 0.80
            for parent in kept_polys
        )
        if not is_nested_furniture:
            kept_polys.append(poly)

    rooms: List[Dict[str, Any]] = []
    for poly in kept_polys:
        minx, miny, maxx, maxy = poly.bounds
        centroid = poly.centroid
        ring = [[round(float(x), 2), round(float(y), 2)] for x, y in poly.exterior.coords]
        hull_area = max(poly.convex_hull.area, 1.0)
        solidity = min(1.0, poly.area / hull_area)
        mrr_area = max(poly.minimum_rotated_rectangle.area, 1.0)
        rectangularity = min(1.0, poly.area / mrr_area)
        geom_conf = round(max(0.52, min(0.86, 0.42 + 0.24 * solidity + 0.20 * rectangularity)), 2)
        rooms.append(
            {
                "id": f"room_{uuid.uuid4().hex[:10]}",
                "floor_id": floor_id,
                "name": None,
                "room_type": "unknown",
                "geometry_geojson": {"type": "Polygon", "coordinates": [ring]},
                "position_json": [round(float(centroid.x), 2), round(float(centroid.y), 2)],
                "area": round(float(poly.area), 2),
                "dimensions_json": {
                    "bbox_width": round(float(maxx - minx), 2),
                    "bbox_height": round(float(maxy - miny), 2),
                },
                "confidence": geom_conf,
                "extraction_method": "cv_segmentation",
                "verification_status": "pending",
                "source_reference": {
                    "blueprint_id": blueprint_id,
                    "page": page_number,
                    "layer": "cv_room_segmentation",
                },
            }
        )

    warnings: List[str] = []
    if not rooms:
        warnings.append(
            "Raster CV segmentation did not detect enclosed rooms cleanly (walls may have large doorway gaps; "
            "Stage 5 room reconstruction or manual boundary review recommended)."
        )

    return {
        "structural_elements": structural_elements,
        "rooms": rooms,
        "warnings": warnings,
    }
