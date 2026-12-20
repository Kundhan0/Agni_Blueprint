"""Extract structural elements (walls, doors, windows, stairs) and room polygons from vector entities."""

from typing import Any, Dict, List, Tuple
import uuid

from shapely.geometry import LineString, Polygon
from shapely.ops import polygonize, unary_union


def _classify_layer_element(layer: str, entity_type: str) -> Tuple[str, bool]:
    """Map CAD/SVG layer name to (element_type, is_emergency_exit)."""
    upper = (layer or "").upper()
    if any(k in upper for k in ("SITE_BOUNDARY", "SITE_LIMIT", "PROPERTY_LINE", "LOT_LINE")):
        return ("site_boundary", False)
    if any(k in upper for k in ("DOOR_FIRE", "FIRE_DOOR", "EXIT", "EGRESS")):
        return ("door", True)
    if "DOOR" in upper:
        return ("door", False)
    if any(k in upper for k in ("WINDOW", "WIN", "GLAZ")):
        return ("window", False)
    if any(k in upper for k in ("STAIR", "楼梯")):
        return ("staircase", False)
    if any(k in upper for k in ("CORRIDOR", "HALL")):
        return ("corridor", False)
    if any(k in upper for k in ("WALL", "ROOM_BOUNDARY", "PART", "BOUNDARY")):
        return ("wall", False)
    # Generic pdf/svg/dxf lines default to structural wall candidate only when clearly linear
    if entity_type in {"LINE", "LWPOLYLINE", "POLYLINE", "line", "rect", "svg_line", "svg_rect"} or entity_type.startswith("svg_path_"):
        return ("wall", False)
    return ("other", False)


def _is_ignored_non_structural_layer(layer: str) -> bool:
    upper = (layer or "").upper()
    return any(
        k in upper
        for k in (
            "DIM",
            "TEXT",
            "LABEL",
            "EQUIP",
            "FIRE_SAFETY",
            "SAFETY",
            "HAZARD",
            "DEFPOINTS",
            "DETL-MECH",
            "ROOF-DRAN",
            "柱",
            "雨水",
        )
    )


def extract_structural_and_rooms_from_vectors(
    blueprint_id: str,
    floor_id: str,
    file_format: str,
    vector_entities: List[Dict[str, Any]],
) -> Dict[str, Any]:
    """
    Convert parsed CAD/PDF/SVG vector entities into StructuralElement records and
    polygonized Room candidates without inventing geometry.
    """
    extraction_method = {
        "dxf": "cad_vector",
        "dwg": "cad_vector",
        "svg": "svg_vector",
        "pdf": "pdf_vector",
    }.get(file_format, "cad_vector")

    structural_elements: List[Dict[str, Any]] = []
    wall_lines: List[LineString] = []
    explicit_room_polys: List[Tuple[Polygon, Dict[str, Any]]] = []
    site_boundary_lines: List[LineString] = []
    open_boundary_warnings: List[str] = []

    for ent in vector_entities:
        layer = str(ent.get("layer") or "0")
        if _is_ignored_non_structural_layer(layer):
            continue

        etype = str(ent.get("entity_type") or "")
        geom = ent.get("geometry_geojson")
        if not geom:
            continue

        element_type, is_emergency = _classify_layer_element(layer, etype)
        if element_type == "other":
            continue

        gtype = geom.get("type")
        coords = geom.get("coordinates")

        pos = None
        if gtype == "Point" and isinstance(coords, list) and len(coords) >= 2:
            pos = [float(coords[0]), float(coords[1])]
        elif gtype == "LineString" and isinstance(coords, list) and len(coords) >= 2:
            xs = [float(p[0]) for p in coords]
            ys = [float(p[1]) for p in coords]
            pos = [round(sum(xs) / len(xs), 3), round(sum(ys) / len(ys), 3)]
        elif gtype == "Polygon" and isinstance(coords, list) and coords and len(coords[0]) >= 3:
            ring = coords[0]
            xs = [float(p[0]) for p in ring]
            ys = [float(p[1]) for p in ring]
            pos = [round(sum(xs) / len(xs), 3), round(sum(ys) / len(ys), 3)]

        el_id = f"str_{uuid.uuid4().hex[:10]}"
        structural_elements.append(
            {
                "id": el_id,
                "floor_id": floor_id,
                "element_type": element_type,
                "name": layer if element_type in {"corridor", "staircase"} or is_emergency else None,
                "is_emergency_exit": is_emergency,
                "geometry_geojson": geom,
                "position_json": pos,
                "confidence": 0.92 if extraction_method == "cad_vector" else 0.82,
                "extraction_method": extraction_method,
                "verification_status": "pending",
                "source_reference": {
                    "blueprint_id": blueprint_id,
                    "page": int(ent.get("page_number", 1)),
                    "layer": layer,
                    "entity_handle": ent.get("handle"),
                },
            }
        )

        # Collect linework for room polygonization
        upper_layer = layer.upper()
        if element_type == "wall":
            if gtype == "LineString" and len(coords) >= 2:
                try:
                    ls = LineString([(float(p[0]), float(p[1])) for p in coords])
                    if ls.length > 1e-4:
                        if "SITE_BOUNDARY" in upper_layer:
                            site_boundary_lines.append(ls)
                        else:
                            wall_lines.append(ls)
                except Exception:
                    pass
            elif gtype == "Polygon" and coords and len(coords[0]) >= 4:
                try:
                    poly = Polygon([(float(p[0]), float(p[1])) for p in coords[0]])
                    if not poly.is_valid:
                        poly = poly.buffer(0)
                    if not poly.is_empty and poly.area > 1e-3:
                        if "ROOM" in upper_layer or "BOUNDARY" in upper_layer or "WALL" in upper_layer:
                            explicit_room_polys.append((poly, ent))
                        # Also contribute boundary ring to wall_lines for subdividing walls
                        wall_lines.append(LineString(poly.exterior.coords))
                except Exception:
                    pass

    # Reconstruct enclosed room polygons from wall segments
    rooms: List[Dict[str, Any]] = []
    candidate_polys: List[Tuple[Polygon, str, str]] = []

    if wall_lines:
        noded = unary_union(wall_lines)
        for poly in polygonize(noded):
            if poly.is_valid and not poly.is_empty and poly.area > 1e-2:
                candidate_polys.append((poly, "geometry_reconstruction", "polygonized_walls"))

    for poly, ent in explicit_room_polys:
        # Avoid duplicate polygon already produced by polygonize
        if not any(existing.equals_exact(poly, tolerance=1e-2) or (existing.intersection(poly).area / max(poly.area, 1e-6) > 0.92)
                   for existing, _, _ in candidate_polys):
            candidate_polys.append((poly, extraction_method, str(ent.get("layer") or "ROOM_BOUNDARY")))

    # Filter out container/envelope polygons that strictly wrap multiple smaller rooms
    filtered_polys: List[Tuple[Polygon, str, str]] = []
    for idx, (poly, method, layer_src) in enumerate(candidate_polys):
        contained_children = sum(
            1
            for j, (other, _, _) in enumerate(candidate_polys)
            if j != idx and other.area < poly.area * 0.9 and poly.contains(other.representative_point())
        )
        if contained_children >= 2:
            continue
        filtered_polys.append((poly, method, layer_src))

    for poly, method, layer_src in filtered_polys:
        minx, miny, maxx, maxy = poly.bounds
        centroid = poly.centroid
        ring_coords = [[round(float(x), 4), round(float(y), 4)] for x, y in poly.exterior.coords]
        rooms.append(
            {
                "id": f"room_{uuid.uuid4().hex[:10]}",
                "floor_id": floor_id,
                "name": None,
                "room_type": "unknown",
                "geometry_geojson": {"type": "Polygon", "coordinates": [ring_coords]},
                "position_json": [round(float(centroid.x), 4), round(float(centroid.y), 4)],
                "area": round(float(poly.area), 4),
                "dimensions_json": {
                    "bbox_width": round(float(maxx - minx), 4),
                    "bbox_height": round(float(maxy - miny), 4),
                },
                "confidence": 0.9 if extraction_method == "cad_vector" else 0.78,
                "extraction_method": method,
                "verification_status": "pending",
                "source_reference": {
                    "blueprint_id": blueprint_id,
                    "page": 1,
                    "layer": layer_src,
                },
            }
        )

    if wall_lines and not rooms:
        open_boundary_warnings.append(
            "Wall segments were extracted from vector geometry, but no closed room polygons could be "
            "reconstructed automatically (open/disconnected boundaries require Stage 5/human review)."
        )

    return {
        "structural_elements": structural_elements,
        "rooms": rooms,
        "warnings": open_boundary_warnings,
    }
