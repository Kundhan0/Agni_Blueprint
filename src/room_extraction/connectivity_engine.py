"""Door-to-room association and NetworkX spatial connectivity graph builder (Stage 5)."""

from typing import Any, Dict, List, Optional, Tuple
import uuid

import networkx as nx
from shapely.geometry import LineString, Point, Polygon


def _to_shapely_geom(geojson: Optional[Dict[str, Any]]):
    if not geojson:
        return None
    gtype = geojson.get("type")
    coords = geojson.get("coordinates")
    try:
        if gtype == "Point" and isinstance(coords, list) and len(coords) >= 2:
            return Point(float(coords[0]), float(coords[1]))
        if gtype == "LineString" and isinstance(coords, list) and len(coords) >= 2:
            return LineString([(float(p[0]), float(p[1])) for p in coords])
        if gtype == "Polygon" and isinstance(coords, list) and coords and len(coords[0]) >= 3:
            poly = Polygon([(float(p[0]), float(p[1])) for p in coords[0]])
            return poly if poly.is_valid else poly.buffer(0)
    except Exception:
        return None
    return None


def associate_doors_and_build_graph(
    blueprint_id: str,
    rooms: List[Dict[str, Any]],
    structural_elements: List[Dict[str, Any]],
    coordinate_system: str,
) -> Dict[str, Any]:
    """
    1. Associate every door to adjacent/intersecting room polygons (`connected_room_ids`).
    2. Construct a NetworkX connectivity graph across rooms via doors and corridor/shared openings.
    3. Emit `connections` (`ConnectionSchema`), graph summary metrics, and isolation/unlinked-door warnings.
    """
    room_polys: List[Tuple[Dict[str, Any], Polygon]] = []
    for rm in rooms:
        poly = _to_shapely_geom(rm.get("geometry_geojson"))
        if isinstance(poly, Polygon) and not poly.is_empty:
            room_polys.append((rm, poly))

    graph = nx.Graph()
    for rm, _ in room_polys:
        graph.add_node(
            rm["id"],
            name=rm.get("name") or "Unnamed Room",
            room_type=rm.get("room_type", "unknown"),
            is_corridor=rm.get("room_type") == "corridor",
            is_staircase=rm.get("room_type") == "staircase",
            has_emergency_exit=False,
        )

    # Search distance for door touching/bridging rooms (CAD units vs pixel coords)
    door_tol = 1.5 if coordinate_system == "cad_world" else 18.0
    connections: List[Dict[str, Any]] = []
    seen_pairs: set[Tuple[str, str, Optional[str]]] = set()
    unlinked_doors = 0

    for el in structural_elements:
        if el.get("element_type") != "door":
            continue
        door_geom = _to_shapely_geom(el.get("geometry_geojson"))
        if door_geom is None and el.get("position_json"):
            door_geom = Point(float(el["position_json"][0]), float(el["position_json"][1]))
        if door_geom is None:
            el["connected_room_ids"] = []
            unlinked_doors += 1
            continue

        near_rooms: List[Tuple[float, str]] = []
        for rm, poly in room_polys:
            dist = poly.distance(door_geom)
            if dist <= door_tol:
                near_rooms.append((dist, rm["id"]))

        near_rooms.sort(key=lambda x: x[0])
        connected_ids = [rid for _, rid in near_rooms[:2]]
        el["connected_room_ids"] = connected_ids

        is_emergency = bool(el.get("is_emergency_exit"))
        if is_emergency:
            for rid in connected_ids:
                if rid in graph.nodes:
                    graph.nodes[rid]["has_emergency_exit"] = True

        if len(connected_ids) == 0:
            unlinked_doors += 1
        elif len(connected_ids) >= 2:
            r1, r2 = connected_ids[0], connected_ids[1]
            pair_key = (min(r1, r2), max(r1, r2), el["id"])
            if pair_key not in seen_pairs:
                seen_pairs.add(pair_key)
                conn_id = f"conn_{uuid.uuid4().hex[:10]}"
                conn_type = "emergency_exit" if is_emergency else "door"
                connections.append(
                    {
                        "id": conn_id,
                        "from_room_id": r1,
                        "to_room_id": r2,
                        "via_door_id": el["id"],
                        "connection_type": conn_type,
                        "is_emergency_route": is_emergency,
                    }
                )
                graph.add_edge(r1, r2, via_door_id=el["id"], connection_type=conn_type, is_emergency_route=is_emergency)
        elif len(connected_ids) == 1 and is_emergency:
            # Exterior emergency exit from a single room
            r1 = connected_ids[0]
            conn_id = f"conn_{uuid.uuid4().hex[:10]}"
            connections.append(
                {
                    "id": conn_id,
                    "from_room_id": r1,
                    "to_room_id": "EXTERIOR_EGRESS",
                    "via_door_id": el["id"],
                    "connection_type": "exterior_emergency_exit",
                    "is_emergency_route": True,
                }
            )

    # Corridor/shared-boundary adjacency for rooms with no explicit door edge (e.g. open-plan or raster)
    adj_tol = 2.0 if coordinate_system == "cad_world" else 22.0
    for i in range(len(room_polys)):
        rm_a, poly_a = room_polys[i]
        for j in range(i + 1, len(room_polys)):
            rm_b, poly_b = room_polys[j]
            if graph.has_edge(rm_a["id"], rm_b["id"]):
                continue
            # Only infer corridor adjacency when one side is a corridor/staircase or raster CV room with no doors
            has_corridor = rm_a.get("room_type") == "corridor" or rm_b.get("room_type") == "corridor"
            no_doors_in_drawing = not any(e.get("element_type") == "door" for e in structural_elements)
            if not (has_corridor or no_doors_in_drawing):
                continue
            if poly_a.distance(poly_b) <= adj_tol:
                # Check shared boundary length is non-trivial (not just a diagonal corner point touch)
                inter = poly_a.buffer(adj_tol * 0.5).intersection(poly_b.buffer(adj_tol * 0.5))
                if inter.area > (1.0 if coordinate_system == "cad_world" else 150.0):
                    conn_id = f"conn_{uuid.uuid4().hex[:10]}"
                    connections.append(
                        {
                            "id": conn_id,
                            "from_room_id": rm_a["id"],
                            "to_room_id": rm_b["id"],
                            "via_door_id": None,
                            "connection_type": "corridor_adjacency" if has_corridor else "wall_adjacency",
                            "is_emergency_route": False,
                        }
                    )
                    graph.add_edge(
                        rm_a["id"],
                        rm_b["id"],
                        via_door_id=None,
                        connection_type="corridor_adjacency" if has_corridor else "wall_adjacency",
                        is_emergency_route=False,
                    )

    isolated_rooms = [nid for nid, deg in graph.degree() if deg == 0]
    warnings: List[str] = []
    if isolated_rooms and len(room_polys) > 1:
        warnings.append(
            f"{len(isolated_rooms)} room(s) have no detected door or corridor connection "
            "(isolated room requires human review)."
        )
    if unlinked_doors > 0:
        warnings.append(
            f"{unlinked_doors} door(s) could not be associated with an adjacent room polygon."
        )

    components = [list(c) for c in nx.connected_components(graph)] if graph.number_of_nodes() > 0 else []

    graph_summary = {
        "blueprint_id": blueprint_id,
        "node_count": graph.number_of_nodes(),
        "edge_count": graph.number_of_edges(),
        "connected_components": len(components),
        "isolated_room_ids": isolated_rooms,
        "nodes": [{"room_id": nid, **attrs} for nid, attrs in graph.nodes(data=True)],
        "edges": [
            {"from_room_id": u, "to_room_id": v, **attrs}
            for u, v, attrs in graph.edges(data=True)
        ],
    }

    return {
        "connections": connections,
        "graph_summary": graph_summary,
        "warnings": warnings,
    }
