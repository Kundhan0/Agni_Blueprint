"""Strict interface schemas decoupling Blueprint Understanding (Stages 1-6) from Hazard Classification (Stage 8)."""

from datetime import datetime
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.schemas.blueprint import BlueprintOutputV1


class HandoffRoomItem(BaseModel):
    room_id: str
    name: Optional[str] = None
    room_type: str = "unknown"
    stored_material: str = "unknown"
    area: Optional[float] = None
    verification_status: str = "pending"
    confidence: Optional[float] = None
    equipment: List[Dict[str, Any]] = Field(default_factory=list)
    fire_safety_symbols: List[Dict[str, Any]] = Field(default_factory=list)


class BlueprintHazardPayloadV1(BaseModel):
    """Standardized handoff packet sent from Blueprint AI to the separate Hazard Classification module."""

    schema_version: str = "1.0.0"
    factory_id: str
    blueprint_id: str
    floor_id: str
    units: str = "unknown"
    blueprint_verification_status: str = "pending"
    rooms: List[HandoffRoomItem] = Field(default_factory=list)
    unassigned_equipment: List[Dict[str, Any]] = Field(default_factory=list)
    unassigned_fire_safety: List[Dict[str, Any]] = Field(default_factory=list)
    connections: List[Dict[str, Any]] = Field(default_factory=list)
    open_uncertainties_count: int = 0
    generated_at: datetime


class SDSRecord(BaseModel):
    """Safety Data Sheet / chemical metadata provided by plant safety systems or operators."""

    material_name: str
    cas_number: Optional[str] = None
    un_number: Optional[str] = None
    nfpa_health: int = Field(default=0, ge=0, le=4)
    nfpa_flammability: int = Field(default=0, ge=0, le=4)
    nfpa_instability: int = Field(default=0, ge=0, le=4)
    special_hazards: List[str] = Field(default_factory=list)  # e.g. ["OX", "W", "CORROSIVE"]
    flash_point_c: Optional[float] = None
    ghs_statements: List[str] = Field(default_factory=list)


class VerifiedHazardOverride(BaseModel):
    """Explicit human/safety-officer verified hazard classification for a specific room."""

    room_id: str
    hazard_class: str
    fire_risk_level: Literal["critical", "high", "moderate", "low"]
    notes: Optional[str] = None
    verified_by: str = "safety_officer"


class OperationalContext(BaseModel):
    """Optional operational parameters from facility management systems."""

    facility_sector: Optional[str] = None
    hot_work_permitted: bool = False
    ventilation_operational: Optional[bool] = None
    shift_occupancy: Optional[int] = None
    verified_hazard_overrides: List[VerifiedHazardOverride] = Field(default_factory=list)


class HazardClassificationRequest(BaseModel):
    sds_records: List[SDSRecord] = Field(default_factory=list)
    operational_context: OperationalContext = Field(default_factory=OperationalContext)
    dispatch_remote: bool = False


class RoomHazardAssessment(BaseModel):
    room_id: str
    room_name: Optional[str] = None
    room_type: str = "unknown"
    stored_material: str = "unknown"
    hazard_class: Literal[
        "fire_thermal",
        "electrical_arc",
        "chemical_flammable",
        "chemical_toxic_corrosive",
        "combustible_storage",
        "egress_critical",
        "low_hazard",
        "unknown",
    ]
    fire_risk_level: Literal["critical", "high", "moderate", "low", "unknown"]
    risk_percentage: int = Field(default=0, ge=0, le=100)
    risk_details: str = ""
    nfpa_rating_summary: Optional[Dict[str, Any]] = None
    ignition_sources: List[str] = Field(default_factory=list)
    fire_protection_present: List[str] = Field(default_factory=list)
    fire_protection_gaps: List[str] = Field(default_factory=list)
    requires_clarification: bool = False
    clarification_questions: List[str] = Field(default_factory=list)
    evidence: List[str] = Field(default_factory=list)
    verification_status: Literal["verified", "provisional_unverified"] = "provisional_unverified"


class HazardAssessmentReport(BaseModel):
    schema_version: str = "1.0.0"
    factory_id: str
    blueprint_id: str
    floor_id: str
    classifier_engine: str = "rule_sds_hazard_classifier_v1"
    blueprint_verified: bool = False
    overall_fire_risk: Literal["critical", "high", "moderate", "low", "unknown"]
    rooms_requiring_clarification: int = 0
    room_assessments: List[RoomHazardAssessment] = Field(default_factory=list)
    clarification_requests: List[Dict[str, Any]] = Field(default_factory=list)
    warnings: List[str] = Field(default_factory=list)
    classified_at: datetime


def build_hazard_handoff_payload(
    blueprint_output: BlueprintOutputV1,
    blueprint_verification_status: str = "pending",
) -> BlueprintHazardPayloadV1:
    """Transform Stage 6 BlueprintOutputV1 into the decoupled Stage 8 Hazard Handoff contract."""
    eq_by_room: Dict[str, List[Dict[str, Any]]] = {}
    unassigned_eq: List[Dict[str, Any]] = []
    for eq in blueprint_output.equipment:
        item = {
            "equipment_id": eq.equipment_id,
            "object_type": eq.object_type,
            "name": eq.name,
            "label": eq.label,
            "confidence": eq.confidence,
            "verification_status": eq.verification_status,
        }
        if eq.room_id:
            eq_by_room.setdefault(eq.room_id, []).append(item)
        else:
            unassigned_eq.append(item)

    sym_by_room: Dict[str, List[Dict[str, Any]]] = {}
    unassigned_sym: List[Dict[str, Any]] = []
    for sym in blueprint_output.safety_symbols:
        item = {
            "symbol_id": sym.symbol_id,
            "symbol_type": sym.symbol_type,
            "label": sym.label,
            "confidence": sym.confidence,
            "verification_status": sym.verification_status,
        }
        if sym.room_id:
            sym_by_room.setdefault(sym.room_id, []).append(item)
        else:
            unassigned_sym.append(item)

    handoff_rooms = [
        HandoffRoomItem(
            room_id=rm.room_id,
            name=rm.name,
            room_type=rm.room_type,
            stored_material=rm.stored_material or "unknown",
            area=rm.area,
            verification_status=rm.verification_status,
            confidence=rm.confidence,
            equipment=eq_by_room.get(rm.room_id, []),
            fire_safety_symbols=sym_by_room.get(rm.room_id, []),
        )
        for rm in blueprint_output.rooms
    ]

    open_unc = sum(1 for u in blueprint_output.uncertainties if not u.resolved)
    return BlueprintHazardPayloadV1(
        factory_id=blueprint_output.factory_id,
        blueprint_id=blueprint_output.blueprint_id,
        floor_id=blueprint_output.floor_id,
        units=blueprint_output.units,
        blueprint_verification_status=blueprint_verification_status,
        rooms=handoff_rooms,
        unassigned_equipment=unassigned_eq,
        unassigned_fire_safety=unassigned_sym,
        connections=[c.model_dump() for c in blueprint_output.connections],
        open_uncertainties_count=open_unc,
        generated_at=blueprint_output.generated_at,
    )
