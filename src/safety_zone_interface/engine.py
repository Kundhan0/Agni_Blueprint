"""Rules-based Stage 9 Safety Zone Engine.

Strict safety guarantees:
- Never invents units or authoritative distances when `units == "unknown"`.
- Requires human verification unless `allow_provisional=True` (still flagged `provisional_unverified`).
- Always sets `certified_fire_plan = False` (automated output is screening only).
"""

from datetime import datetime, timezone
import math
from typing import Dict, List, Optional, Tuple

import networkx as nx
from shapely.geometry import Point, Polygon

from src.safety_zone_interface.schemas import (
    RoomSafetyZoneResult,
    SafetyZonePayloadV1,
    SafetyZoneReport,
    SafetyZoneRequest,
    UNIT_TO_METRES,
)


def _dist_m(p1: Optional[List[float]], p2: Optional[List[float]], scale_to_m: float) -> Optional[float]:
    if not p1 or not p2 or len(p1) < 2 or len(p2) < 2:
        return None
    return math.hypot(float(p1[0]) - float(p2[0]), float(p1[1]) - float(p2[1])) * scale_to_m


def evaluate_safety_zones(
    payload: SafetyZonePayloadV1,
    request: Optional[SafetyZoneRequest] = None,
) -> SafetyZoneReport:
    """Compute rule-based fire buffer zones and graph-based egress travel distances in metres."""
    req = request or SafetyZoneRequest()
    thresholds = req.thresholds
    unit_key = (payload.units or "unknown").strip().lower()
    scale_to_m = UNIT_TO_METRES.get(unit_key)

    blocking_reasons: List[str] = []
    warnings: List[str] = []

    if scale_to_m is None:
        blocking_reasons.append(
            "Drawing units are 'unknown'; confirm physical scale/units in Stage 6 before computing distances or safety zones."
        )
    if not payload.blueprint_verified and not req.allow_provisional:
        blocking_reasons.append(
            "Blueprint layout has not been verified by a human reviewer; complete Stage 6 verification before Safety Zone evaluation."
        )
    if payload.open_uncertainties_count > 0 and not req.allow_provisional:
        blocking_reasons.append(
            f"{payload.open_uncertainties_count} unresolved blueprint uncertainty(ies) remain."
        )

    if blocking_reasons:
        blocked_zones = [
            RoomSafetyZoneResult(
                room_id=rm.room_id,
                room_name=rm.name,
                hazard_class=rm.hazard_class,
                fire_risk_level=rm.fire_risk_level,
                zone_category="unclassified_blocked",
                rule_findings=["Blocked: requires verified geometry and confirmed drawing units."],
            )
            for rm in payload.rooms
        ]
        return SafetyZoneReport(
            factory_id=payload.factory_id,
            blueprint_id=payload.blueprint_id,
            floor_id=payload.floor_id,
            status="blocked_unverified_or_unknown_units",
            certified_fire_plan=False,
            units=payload.units,
            unit_scale_to_metres=scale_to_m,
            room_zones=blocked_zones,
            blocking_reasons=blocking_reasons,
            warnings=warnings,
            evaluated_at=datetime.now(timezone.utc),
        )

    assert scale_to_m is not None
    if not payload.blueprint_verified:
        warnings.append("Evaluated in provisional mode on unverified geometry; not eligible for engineering sign-off.")
    if payload.open_uncertainties_count > 0:
        warnings.append(f"{payload.open_uncertainties_count} unresolved uncertainties still exist.")

    # Build weighted NetworkX spatial connectivity graph in metres
    graph = nx.Graph()
    room_pos: Dict[str, Optional[List[float]]] = {}
    node_pos: Dict[str, List[float]] = {}
    room_polys: List[Tuple[str, Polygon]] = []
    for rm in payload.rooms:
        graph.add_node(rm.room_id, kind="room")
        room_pos[rm.room_id] = rm.position
        if rm.position and len(rm.position) >= 2:
            node_pos[rm.room_id] = [float(rm.position[0]), float(rm.position[1])]
        coords = (rm.geometry or {}).get("coordinates") or []
        if (rm.geometry or {}).get("type") == "Polygon" and coords and len(coords[0]) >= 3:
            try:
                poly = Polygon(coords[0])
                if not poly.is_valid:
                    poly = poly.buffer(0)
                if not poly.is_empty:
                    room_polys.append((rm.room_id, poly))
            except Exception:
                pass

    for conn in payload.connections:
        u = conn.get("from_room_id")
        v = conn.get("to_room_id")
        if u in room_pos and v in room_pos:
            w_m = _dist_m(room_pos[u], room_pos[v], scale_to_m)
            graph.add_edge(u, v, weight=w_m if w_m is not None else 1.0)

    def _link_exit_node(exit_node: str, pos: Optional[List[float]], explicit_rooms: List[str]) -> None:
        linked = [rid for rid in explicit_rooms if rid in room_pos]
        if not linked and pos and len(pos) >= 2 and room_polys:
            pt = Point(float(pos[0]), float(pos[1]))
            # Attach to any room polygon within 5.0m (converted back to native units)
            max_native = 5.0 / scale_to_m if scale_to_m > 0 else 5.0
            near = [(pt.distance(poly), rid) for rid, poly in room_polys if pt.distance(poly) <= max_native]
            if near:
                near.sort(key=lambda pair: pair[0])
                linked = [rid for _, rid in near[:2] if _ - near[0][0] <= (1.0 / scale_to_m if scale_to_m > 0 else 1.0)]
        for rid in linked:
            w_m = _dist_m(room_pos.get(rid), pos, scale_to_m)
            graph.add_edge(rid, exit_node, weight=w_m if w_m is not None else 0.5)

    exit_nodes: List[str] = []
    for door in payload.doors:
        is_exit = bool(door.get("is_emergency_exit")) or "exit" in str(door.get("name") or "").lower()
        if not is_exit:
            continue
        door_id = str(door.get("door_id") or "")
        if not door_id:
            continue
        exit_node = f"exit::{door_id}"
        graph.add_node(exit_node, kind="emergency_exit", door_id=door_id)
        if door.get("position") and len(door["position"]) >= 2:
            node_pos[exit_node] = [float(door["position"][0]), float(door["position"][1])]
        exit_nodes.append(exit_node)
        _link_exit_node(exit_node, door.get("position"), list(door.get("connected_room_ids") or []))

    for sym in payload.safety_symbols:
        stype = str(sym.get("symbol_type") or "").lower()
        slabel = str(sym.get("label") or "").lower()
        if stype in {"emergency_sign", "emergency_exit"} or "exit" in slabel:
            sym_id = str(sym.get("symbol_id") or "")
            if not sym_id:
                continue
            exit_node = f"exit_sym::{sym_id}"
            graph.add_node(exit_node, kind="emergency_exit", door_id=sym_id)
            if sym.get("position") and len(sym["position"]) >= 2:
                node_pos[exit_node] = [float(sym["position"][0]), float(sym["position"][1])]
            exit_nodes.append(exit_node)
            explicit = [sym["room_id"]] if sym.get("room_id") else []
            _link_exit_node(exit_node, sym.get("position"), explicit)

    if not exit_nodes:
        warnings.append("No emergency_exit doors are marked; egress travel distances cannot be calculated.")

    room_zones: List[RoomSafetyZoneResult] = []
    for rm in payload.rooms:
        hz = (rm.hazard_class or "unknown").lower()
        risk = (rm.fire_risk_level or "unknown").lower()
        findings: List[str] = []

        if hz in {"chemical_flammable", "chemical_toxic_corrosive"}:
            zone_cat = "exclusion_or_containment_zone"
            buf_m = thresholds.chemical_isolation_buffer_m
            max_travel = thresholds.max_egress_travel_high_hazard_m
            findings.append(f"High-hazard chemical zone: minimum {buf_m:.1f}m isolation buffer recommended.")
        elif hz == "fire_thermal":
            zone_cat = "thermal_or_arc_buffer_zone"
            buf_m = thresholds.thermal_equipment_buffer_m
            max_travel = thresholds.max_egress_travel_high_hazard_m
            findings.append(f"Thermal combustion zone: minimum {buf_m:.1f}m clearance buffer recommended.")
        elif hz == "electrical_arc":
            zone_cat = "thermal_or_arc_buffer_zone"
            buf_m = thresholds.electrical_arc_buffer_m
            max_travel = thresholds.max_egress_travel_high_hazard_m
            findings.append(f"Electrical arc-flash buffer: minimum {buf_m:.1f}m clearance recommended.")
        elif hz == "egress_critical" or rm.room_type in {"corridor", "staircase", "vestibule"}:
            zone_cat = "protected_egress_corridor"
            buf_m = 0.0
            max_travel = thresholds.max_egress_travel_standard_m
            findings.append("Protected egress path: keep free of combustible storage and obstructions.")
        elif hz == "unknown":
            zone_cat = "standard_monitoring_zone"
            buf_m = None
            max_travel = thresholds.max_egress_travel_standard_m
            findings.append("Hazard class is 'unknown'; clarify stored contents before assigning containment buffers.")
        else:
            zone_cat = "standard_monitoring_zone"
            buf_m = 1.5
            max_travel = thresholds.max_egress_travel_standard_m

        # Shortest weighted graph distance & safe route path to nearest marked emergency_exit
        best_exit_id: Optional[str] = None
        best_dist_m: Optional[float] = None
        best_route_coords: List[List[float]] = []
        for ex in exit_nodes:
            try:
                d_val = nx.shortest_path_length(graph, source=rm.room_id, target=ex, weight="weight")
                if best_dist_m is None or d_val < best_dist_m:
                    best_dist_m = float(d_val)
                    best_exit_id = ex.replace("exit_sym::", "").replace("exit::", "")
                    path_nodes = nx.shortest_path(graph, source=rm.room_id, target=ex, weight="weight")
                    best_route_coords = [node_pos[n] for n in path_nodes if n in node_pos]
            except (nx.NetworkXNoPath, nx.NodeNotFound):
                continue

        within_limit: Optional[bool] = None
        if best_dist_m is not None:
            best_dist_m = round(best_dist_m, 2)
            within_limit = best_dist_m <= max_travel
            if not within_limit:
                findings.append(
                    f"Estimated graph egress distance ({best_dist_m:.1f}m) exceeds {max_travel:.1f}m rule threshold."
                )
        elif exit_nodes:
            findings.append("Room has no connected graph path to any marked emergency exit.")

        room_zones.append(
            RoomSafetyZoneResult(
                room_id=rm.room_id,
                room_name=rm.name,
                hazard_class=hz,
                fire_risk_level=risk,
                zone_category=zone_cat,  # type: ignore[arg-type]
                recommended_buffer_m=buf_m,
                nearest_emergency_exit_id=best_exit_id,
                egress_distance_m=best_dist_m,
                egress_threshold_m=max_travel,
                egress_within_threshold=within_limit,
                safe_route_coords=best_route_coords,
                rule_findings=findings,
            )
        )

    return SafetyZoneReport(
        factory_id=payload.factory_id,
        blueprint_id=payload.blueprint_id,
        floor_id=payload.floor_id,
        status="evaluated" if payload.blueprint_verified else "provisional_unverified",
        certified_fire_plan=False,
        units=payload.units,
        unit_scale_to_metres=scale_to_m,
        room_zones=room_zones,
        blocking_reasons=[],
        warnings=warnings,
        evaluated_at=datetime.now(timezone.utc),
    )
