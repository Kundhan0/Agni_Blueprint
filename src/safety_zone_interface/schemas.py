"""Strict Stage 9 contract sending verified blueprint geometry + Stage 8 hazards to the rules-based Safety Zone Engine."""

from datetime import datetime
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.hazard_interface.schemas import HazardAssessmentReport
from src.schemas.blueprint import BlueprintOutputV1

UNIT_TO_METRES: Dict[str, float] = {
    "metres": 1.0,
    "meters": 1.0,
    "m": 1.0,
    "centimetres": 0.01,
    "centimeters": 0.01,
    "cm": 0.01,
    "millimetres": 0.001,
    "millimeters": 0.001,
    "mm": 0.001,
    "feet": 0.3048,
    "ft": 0.3048,
    "inches": 0.0254,
    "in": 0.0254,
}


class SafetyZoneRoomInput(BaseModel):
    room_id: str
    name: Optional[str] = None
    room_type: str = "unknown"
    stored_material: str = "unknown"
    geometry: Optional[Dict[str, Any]] = None
    position: Optional[List[float]] = None
    area: Optional[float] = None
    verification_status: str = "pending"
    hazard_class: str = "unknown"
    fire_risk_level: str = "unknown"


class SafetyZonePayloadV1(BaseModel):
    """Verified geometry + hazard handoff packet for the external/rules-based Safety Zone Engine."""

    schema_version: str = "1.0.0"
    factory_id: str
    blueprint_id: str
    floor_id: str
    units: str = "unknown"
    unit_source: str = "unconfirmed"
    coordinate_system: str = "blueprint_local"
    blueprint_verified: bool = False
    open_uncertainties_count: int = 0
    rooms: List[SafetyZoneRoomInput] = Field(default_factory=list)
    doors: List[Dict[str, Any]] = Field(default_factory=list)
    connections: List[Dict[str, Any]] = Field(default_factory=list)
    equipment: List[Dict[str, Any]] = Field(default_factory=list)
    safety_symbols: List[Dict[str, Any]] = Field(default_factory=list)
    generated_at: datetime


class SafetyZoneRuleThresholds(BaseModel):
    """Configurable engineering rule thresholds (all distances in metres)."""

    max_egress_travel_high_hazard_m: float = Field(default=23.0, gt=0.0)
    max_egress_travel_standard_m: float = Field(default=45.0, gt=0.0)
    chemical_isolation_buffer_m: float = Field(default=6.0, ge=0.0)
    thermal_equipment_buffer_m: float = Field(default=4.5, ge=0.0)
    electrical_arc_buffer_m: float = Field(default=3.0, ge=0.0)


class SafetyZoneRequest(BaseModel):
    thresholds: SafetyZoneRuleThresholds = Field(default_factory=SafetyZoneRuleThresholds)
    allow_provisional: bool = False
    dispatch_remote: bool = False


class RoomSafetyZoneResult(BaseModel):
    room_id: str
    room_name: Optional[str] = None
    hazard_class: str = "unknown"
    fire_risk_level: str = "unknown"
    zone_category: Literal[
        "exclusion_or_containment_zone",
        "thermal_or_arc_buffer_zone",
        "protected_egress_corridor",
        "standard_monitoring_zone",
        "unclassified_blocked",
    ]
    recommended_buffer_m: Optional[float] = None
    nearest_emergency_exit_id: Optional[str] = None
    egress_distance_m: Optional[float] = None
    egress_threshold_m: Optional[float] = None
    egress_within_threshold: Optional[bool] = None
    safe_route_coords: List[List[float]] = Field(default_factory=list)
    rule_findings: List[str] = Field(default_factory=list)


class SafetyZoneReport(BaseModel):
    schema_version: str = "1.0.0"
    factory_id: str
    blueprint_id: str
    floor_id: str
    engine: str = "rules_based_safety_zone_engine_v1"
    status: Literal["evaluated", "blocked_unverified_or_unknown_units", "provisional_unverified"]
    certified_fire_plan: bool = False  # Always False: automated tools never issue certified fire plans
    units: str = "unknown"
    unit_scale_to_metres: Optional[float] = None
    room_zones: List[RoomSafetyZoneResult] = Field(default_factory=list)
    blocking_reasons: List[str] = Field(default_factory=list)
    warnings: List[str] = Field(default_factory=list)
    disclaimer: str = (
        "Rules-based engineering screening only. Does NOT constitute a certified fire safety plan; "
        "all distances and safety zones require licensed fire-protection engineer sign-off."
    )
    evaluated_at: datetime


def build_safety_zone_payload(
    blueprint_output: BlueprintOutputV1,
    hazard_report: Optional[HazardAssessmentReport] = None,
    blueprint_verification_status: str = "pending",
) -> SafetyZonePayloadV1:
    """Assemble Stage 9 Safety Zone handoff payload from BlueprintOutputV1 + Stage 8 HazardAssessmentReport."""
    hazard_by_room = {
        ra.room_id: ra for ra in (hazard_report.room_assessments if hazard_report else [])
    }

    rooms_in: List[SafetyZoneRoomInput] = []
    for rm in blueprint_output.rooms:
        hz = hazard_by_room.get(rm.room_id)
        rooms_in.append(
            SafetyZoneRoomInput(
                room_id=rm.room_id,
                name=rm.name,
                room_type=rm.room_type,
                stored_material=rm.stored_material or "unknown",
                geometry=rm.geometry.model_dump() if rm.geometry else None,
                position=rm.position,
                area=rm.area,
                verification_status=rm.verification_status,
                hazard_class=hz.hazard_class if hz else "unknown",
                fire_risk_level=hz.fire_risk_level if hz else "unknown",
            )
        )

    open_unc = sum(1 for u in blueprint_output.uncertainties if not u.resolved)
    return SafetyZonePayloadV1(
        factory_id=blueprint_output.factory_id,
        blueprint_id=blueprint_output.blueprint_id,
        floor_id=blueprint_output.floor_id,
        units=blueprint_output.units,
        unit_source=blueprint_output.unit_source,
        coordinate_system=blueprint_output.coordinate_system,
        blueprint_verified=blueprint_verification_status == "verified",
        open_uncertainties_count=open_unc,
        rooms=rooms_in,
        doors=[d.model_dump() for d in blueprint_output.doors],
        connections=[c.model_dump() for c in blueprint_output.connections],
        equipment=[e.model_dump() for e in blueprint_output.equipment],
        safety_symbols=[s.model_dump() for s in blueprint_output.safety_symbols],
        generated_at=blueprint_output.generated_at,
    )
