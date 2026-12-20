"""Room polygon reconstruction, validation, and open-boundary detection (Stage 5)."""

import math
import re
from typing import Any, Dict, List, Optional, Tuple
import uuid

from shapely.geometry import LineString, Point, Polygon
from shapely.ops import polygonize, unary_union

ROOM_TYPE_RULES: tuple[tuple[tuple[str, ...], str], ...] = (
    (("corridor", "hallway", "passage", "concourse", "vestibule", "连廊", "走廊", "前室"), "corridor"),
    (("stair", "stairwell", "staircase", "elevator", "楼梯", "电梯"), "staircase"),
    (("electrical", "substation", "switchgear", "transformer", "generator", "battery", "low-voltage", "high-voltage", "配电", "强电", "弱电"), "electrical_room"),
    (("chemical", "hazardous", "acid", "solvent", "危化", "化学"), "chemical_storage"),
    (("boiler", "furnace", "锅炉"), "boiler_room"),
    (("fuel", "diesel", "oil", "gas", "燃料"), "fuel_storage"),
    (("warehouse", "storage", "store", "pantry", "shaft", "仓库", "库房", "储藏", "水井"), "storage"),
    (("garage", "loading", "bay", "workshop", "factory", "plant", "production", "compressor", "pump", "车间", "厂房"), "industrial_area"),
    (("control", "server", "lab", "laboratory", "控制", "实验"), "technical_room"),
    (("bath", "restroom", "toilet", "wc", "locker", "厕所", "卫生间"), "restroom"),
    (("kitchen", "dining", "cafeteria", "厨房", "餐厅"), "kitchen_dining"),
    (("office", "meeting", "lobby", "admin", "security", "first aid", "管理", "办公", "门厅"), "office_admin"),
    (("assembly", "restricted"), "safety_zone"),
)


def infer_room_type(name: Optional[str]) -> str:
    """Conservatively infer room_type from an extracted or verified room name."""
    if not name:
        return "unknown"
    lower = name.lower()
    for keywords, rtype in ROOM_TYPE_RULES:
        for kw in keywords:
            if kw.isascii():
                if re.search(rf"\b{re.escape(kw)}", lower):
                    return rtype
            elif kw in lower:
                return rtype
    return "general_room"


def _snap_endpoint_clusters(lines: List[LineString], tolerance: float) -> List[LineString]:
    """
    Snap near-coincident line endpoints within a tiny CAD/pixel tolerance so micro-gaps
    seal cleanly without inventing walls across real doorways or open spaces.
    """
    if not lines or tolerance <= 0:
        return lines

    endpoints: List[Tuple[float, float]] = []
    for ls in lines:
        coords = list(ls.coords)
        if len(coords) >= 2:
            endpoints.append((float(coords[0][0]), float(coords[0][1])))
            endpoints.append((float(coords[-1][0]), float(coords[-1][1])))

    # Greedy centroid clustering of endpoints within tolerance
    clusters: List[List[float]] = []  # [sum_x, sum_y, count]
    assigned: Dict[Tuple[float, float], Tuple[float, float]] = {}

    for pt in endpoints:
        if pt in assigned:
            continue
        matched_idx = None
        for idx, (sx, sy, cnt) in enumerate(clusters):
            cx, cy = sx / cnt, sy / cnt
            if math.hypot(pt[0] - cx, pt[1] - cy) <= tolerance:
                matched_idx = idx
                break
        if matched_idx is not None:
            clusters[matched_idx][0] += pt[0]
            clusters[matched_idx][1] += pt[1]
            clusters[matched_idx][2] += 1
        else:
            clusters.append([pt[0], pt[1], 1])

    cluster_centers = [(sx / cnt, sy / cnt) for sx, sy, cnt in clusters]

    def snap_pt(x: float, y: float) -> Tuple[float, float]:
        best = (x, y)
        best_d = tolerance
        for cx, cy in cluster_centers:
            d = math.hypot(x - cx, y - cy)
            if d <= best_d:
                best_d = d
                best = (round(cx, 5), round(cy, 5))
        return best

    snapped: List[LineString] = []
    for ls in lines:
        coords = [(float(c[0]), float(c[1])) for c in ls.coords]
        if len(coords) < 2:
            continue
        coords[0] = snap_pt(*coords[0])
        coords[-1] = snap_pt(*coords[-1])
        new_ls = LineString(coords)
        if new_ls.length > 1e-5:
            snapped.append(new_ls)
    return snapped


def detect_dangling_wall_endpoints(lines: List[LineString], tolerance: float) -> List[List[float]]:
    """
    Detect wall endpoints that do not connect to any other wall segment (degree 1),
    indicating open/incomplete boundaries that require human confirmation.
    """
    if not lines:
        return []

    raw_pts: List[Tuple[float, float]] = []
    for ls in lines:
        coords = list(ls.coords)
        if len(coords) >= 2:
            raw_pts.append((float(coords[0][0]), float(coords[0][1])))
            raw_pts.append((float(coords[-1][0]), float(coords[-1][1])))

    dangling: List[List[float]] = []
    for idx, pt in enumerate(raw_pts):
        p = Point(pt)
        connected = False
        # Check against other segments (excluding self segment index idx // 2)
        self_seg_idx = idx // 2
        for seg_idx, ls in enumerate(lines):
            if seg_idx == self_seg_idx:
                continue
            if ls.distance(p) <= max(tolerance, 1e-4):
                connected = True
                break
        if not connected:
            dangling.append([round(pt[0], 4), round(pt[1], 4)])
    return dangling


def reconstruct_validated_rooms(
    blueprint_id: str,
    floor_id: str,
    file_format: str,
    structural_elements: List[Dict[str, Any]],
    existing_rooms: List[Dict[str, Any]],
    coordinate_system: str,
) -> Dict[str, Any]:
    """
    Validate existing rooms and reconstruct polygons from snapped wall geometry when vector
    walls exist, flagging dangling/open boundaries without fabricating geometry.
    """
    wall_lines: List[LineString] = []
    for el in structural_elements:
        if el.get("element_type") != "wall":
            continue
        geom = el.get("geometry_geojson")
        if not geom:
            continue
        gtype = geom.get("type")
        coords = geom.get("coordinates")
        if gtype == "LineString" and isinstance(coords, list) and len(coords) >= 2:
            try:
                ls = LineString([(float(p[0]), float(p[1])) for p in coords])
                if ls.length > 1e-4:
                    wall_lines.append(ls)
            except Exception:
                pass
        elif gtype == "Polygon" and isinstance(coords, list) and coords and len(coords[0]) >= 4:
            try:
                ls = LineString([(float(p[0]), float(p[1])) for p in coords[0]])
                if ls.length > 1e-4:
                    wall_lines.append(ls)
            except Exception:
                pass

    is_vector = file_format in {"dxf", "dwg", "svg", "pdf"} and coordinate_system in {
        "cad_world",
        "svg_viewbox",
        "pdf_rendered_pixels",
    }
    snap_tol = 0.25 if coordinate_system == "cad_world" else 4.0

    warnings: List[str] = []
    dangling_endpoints: List[List[float]] = []
    rooms_out: List[Dict[str, Any]] = []

    if is_vector and wall_lines:
        snapped_walls = _snap_endpoint_clusters(wall_lines, snap_tol)
        dangling_endpoints = detect_dangling_wall_endpoints(snapped_walls, snap_tol)

        noded = unary_union(snapped_walls)
        poly_candidates: List[Polygon] = []
        for poly in polygonize(noded):
            if not poly.is_valid:
                poly = poly.buffer(0)
            if not poly.is_empty and poly.area > 1e-2:
                poly_candidates.append(poly)

        # Preserve any already-named/verified rooms if they overlap cleanly, else build validated rooms
        # Filter out outer wrapper polygons containing >= 2 sub-rooms
        filtered: List[Polygon] = []
        for idx, poly in enumerate(poly_candidates):
            children = sum(
                1
                for j, other in enumerate(poly_candidates)
                if j != idx and other.area < poly.area * 0.9 and poly.contains(other.representative_point())
            )
            if children >= 2:
                continue
            filtered.append(poly)

        for poly in filtered:
            minx, miny, maxx, maxy = poly.bounds
            centroid = poly.centroid
            # Match against existing room (to preserve name & human verification)
            matched_existing = None
            for er in existing_rooms:
                eg = er.get("geometry_geojson")
                if not eg or eg.get("type") != "Polygon":
                    continue
                try:
                    ep = Polygon(eg["coordinates"][0])
                    if not ep.is_valid:
                        ep = ep.buffer(0)
                    inter = ep.intersection(poly).area
                    if inter / max(poly.area, ep.area, 1e-6) > 0.75:
                        matched_existing = er
                        break
                except Exception:
                    continue

            name = matched_existing.get("name") if matched_existing else None
            ring = [[round(float(x), 4), round(float(y), 4)] for x, y in poly.exterior.coords]
            rooms_out.append(
                {
                    "id": matched_existing["id"] if matched_existing else f"room_{uuid.uuid4().hex[:10]}",
                    "floor_id": floor_id,
                    "name": name,
                    "room_type": infer_room_type(name),
                    "geometry_geojson": {"type": "Polygon", "coordinates": [ring]},
                    "position_json": [round(float(centroid.x), 4), round(float(centroid.y), 4)],
                    "area": round(float(poly.area), 4),
                    "dimensions_json": {
                        "bbox_width": round(float(maxx - minx), 4),
                        "bbox_height": round(float(maxy - miny), 4),
                    },
                    "confidence": matched_existing.get("confidence", 0.9) if matched_existing else 0.9,
                    "extraction_method": "geometry_reconstruction",
                    "verification_status": matched_existing.get("verification_status", "pending") if matched_existing else "pending",
                    "source_reference": {
                        "blueprint_id": blueprint_id,
                        "page": 1,
                        "layer": "stage5_polygonized_walls",
                    },
                }
            )

        if dangling_endpoints:
            warnings.append(
                f"Detected {len(dangling_endpoints)} open/dangling wall endpoint(s); "
                "incomplete boundaries were NOT closed automatically and require human review."
            )
    else:
        # Validate existing raster CV rooms & infer room_type
        for er in existing_rooms:
            eg = er.get("geometry_geojson")
            if not eg or eg.get("type") != "Polygon":
                continue
            try:
                poly = Polygon(eg["coordinates"][0])
                if not poly.is_valid:
                    poly = poly.buffer(0)
                if poly.is_empty or poly.area <= 1e-2:
                    continue
                if poly.geom_type == "MultiPolygon":
                    poly = max(poly.geoms, key=lambda g: g.area)
                ring = [[round(float(x), 2), round(float(y), 2)] for x, y in poly.exterior.coords]
                name = er.get("name")
                updated = dict(er)
                updated["room_type"] = infer_room_type(name) if er.get("room_type", "unknown") == "unknown" else er["room_type"]
                updated["geometry_geojson"] = {"type": "Polygon", "coordinates": [ring]}
                rooms_out.append(updated)
            except Exception:
                continue

    return {
        "rooms": rooms_out,
        "dangling_endpoints": dangling_endpoints,
        "warnings": warnings,
    }
