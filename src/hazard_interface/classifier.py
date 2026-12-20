"""Decoupled Stage 8 Hazard Classification Engine (rules + Safety Data Sheets + operational context).

This module deliberately operates ONLY on the BlueprintHazardPayloadV1 contract and optional
SDS / plant operational inputs, never raw pixels or CAD geometry, keeping Blueprint Recognition
cleanly separated from Industrial Fire Hazard Classification.
"""

from datetime import datetime, timezone
from typing import Dict, List, Optional, Tuple

from src.hazard_interface.schemas import (
    BlueprintHazardPayloadV1,
    HazardAssessmentReport,
    HazardClassificationRequest,
    HandoffRoomItem,
    OperationalContext,
    RoomHazardAssessment,
    SDSRecord,
    VerifiedHazardOverride,
)

# Built-in reference profiles for explicit non-unknown materials when no custom SDS is attached
KNOWN_MATERIAL_HAZARDS: Dict[str, Tuple[str, str, int, int, int]] = {
    "diesel": ("chemical_flammable", "high", 1, 2, 0),
    "fuel": ("chemical_flammable", "high", 1, 3, 0),
    "gasoline": ("chemical_flammable", "critical", 1, 3, 0),
    "solvent": ("chemical_flammable", "critical", 2, 3, 0),
    "acetone": ("chemical_flammable", "critical", 1, 3, 0),
    "ethanol": ("chemical_flammable", "high", 2, 3, 0),
    "lpg": ("chemical_flammable", "critical", 1, 4, 0),
    "hydrogen": ("chemical_flammable", "critical", 0, 4, 0),
    "acid": ("chemical_toxic_corrosive", "high", 3, 0, 1),
    "caustic": ("chemical_toxic_corrosive", "high", 3, 0, 1),
    "ammonia": ("chemical_toxic_corrosive", "critical", 3, 1, 0),
    "chlorine": ("chemical_toxic_corrosive", "critical", 4, 0, 0),
    "paper": ("combustible_storage", "moderate", 0, 2, 0),
    "packaging": ("combustible_storage", "moderate", 0, 2, 0),
    "wood": ("combustible_storage", "moderate", 0, 2, 0),
}

RISK_ORDER = {"unknown": 0, "low": 1, "moderate": 2, "high": 3, "critical": 4}


RISK_BASE_PCT = {"unknown": 35, "low": 18, "moderate": 48, "high": 74, "critical": 88}


def _compute_risk_percentage(
    risk_level: str,
    ignition_sources: List[str],
    protection_present: List[str],
    protection_gaps: List[str],
) -> int:
    base = RISK_BASE_PCT.get(risk_level, 35)
    adj = min(10, len(ignition_sources) * 4) + min(8, len(protection_gaps) * 4) - min(10, len(protection_present) * 5)
    return max(5, min(98, base + adj))


def _max_risk(a: str, b: str) -> str:
    return a if RISK_ORDER.get(a, 0) >= RISK_ORDER.get(b, 0) else b


def _match_sds(stored_material: str, sds_records: List[SDSRecord]) -> Optional[SDSRecord]:
    mat_lower = (stored_material or "").strip().lower()
    if not mat_lower or mat_lower == "unknown":
        return None
    for sds in sds_records:
        if sds.material_name.strip().lower() in mat_lower or mat_lower in sds.material_name.strip().lower():
            return sds
    return None


def _assess_single_room(
    room: HandoffRoomItem,
    sds_records: List[SDSRecord],
    op_ctx: OperationalContext,
    overrides_by_room: Dict[str, VerifiedHazardOverride],
) -> RoomHazardAssessment:
    eq_types = {str(e.get("object_type", "")).lower() for e in room.equipment}
    sym_types = {str(s.get("symbol_type", "")).lower() for s in room.fire_safety_symbols}
    room_type = (room.room_type or "unknown").lower()
    room_name_lower = (room.name or "").lower()
    mat = (room.stored_material or "unknown").strip()
    mat_lower = mat.lower()

    evidence: List[str] = []
    ignition_sources: List[str] = []
    protection_present = sorted({t for t in sym_types if t})
    protection_gaps: List[str] = []
    clarifications: List[str] = []

    # 1. Explicit Safety Officer Override always takes authoritative precedence
    if room.room_id in overrides_by_room:
        ov = overrides_by_room[room.room_id]
        hazard_class = ov.hazard_class if ov.hazard_class in {
            "fire_thermal", "electrical_arc", "chemical_flammable",
            "chemical_toxic_corrosive", "combustible_storage", "egress_critical",
            "low_hazard", "unknown",
        } else "unknown"
        return RoomHazardAssessment(
            room_id=room.room_id,
            room_name=room.name,
            room_type=room.room_type,
            stored_material=mat,
            hazard_class=hazard_class,  # type: ignore[arg-type]
            fire_risk_level=ov.fire_risk_level,
            risk_percentage=RISK_BASE_PCT.get(ov.fire_risk_level, 50),
            risk_details=f"Verified override ({ov.hazard_class}): {ov.notes or ov.fire_risk_level}",
            ignition_sources=["Verified by safety override"],
            fire_protection_present=protection_present,
            fire_protection_gaps=[],
            requires_clarification=False,
            clarification_questions=[],
            evidence=[f"Verified hazard override by {ov.verified_by}: {ov.notes or ov.hazard_class}"],
            verification_status="verified",
        )

    hazard_class = "unknown"
    risk_level = "unknown"
    nfpa_summary: Optional[Dict] = None

    # 2. Evaluate stored material via attached SDS first, then reference material profiles
    matched_sds = _match_sds(mat, sds_records)
    if matched_sds is not None:
        nfpa_summary = {
            "material": matched_sds.material_name,
            "cas_number": matched_sds.cas_number,
            "health": matched_sds.nfpa_health,
            "flammability": matched_sds.nfpa_flammability,
            "instability": matched_sds.nfpa_instability,
            "special_hazards": matched_sds.special_hazards,
        }
        evidence.append(
            f"Matched SDS '{matched_sds.material_name}' (NFPA H={matched_sds.nfpa_health}/F={matched_sds.nfpa_flammability}/I={matched_sds.nfpa_instability})."
        )
        if matched_sds.nfpa_flammability >= 3 or (matched_sds.flash_point_c is not None and matched_sds.flash_point_c < 37.8):
            hazard_class = "chemical_flammable"
            risk_level = "critical" if matched_sds.nfpa_flammability >= 4 or (matched_sds.flash_point_c is not None and matched_sds.flash_point_c < 23.0) else "high"
        elif matched_sds.nfpa_health >= 3 or any(h in matched_sds.special_hazards for h in ("CORROSIVE", "OX", "W")):
            hazard_class = "chemical_toxic_corrosive"
            risk_level = "high" if matched_sds.nfpa_health == 3 else "critical"
        elif matched_sds.nfpa_flammability == 2:
            hazard_class = "combustible_storage"
            risk_level = "moderate"
        else:
            hazard_class = "low_hazard"
            risk_level = "low"
    elif mat_lower != "unknown":
        matched_profile = next((v for k, v in KNOWN_MATERIAL_HAZARDS.items() if k in mat_lower), None)
        if matched_profile:
            h_cls, r_lvl, h_n, f_n, i_n = matched_profile
            hazard_class = h_cls
            risk_level = r_lvl
            nfpa_summary = {"material": mat, "health": h_n, "flammability": f_n, "instability": i_n, "source": "reference_profile_attach_sds"}
            evidence.append(f"Stored material '{mat}' matched reference profile ({h_cls}); attach exact facility SDS to confirm.")
            clarifications.append(f"Attach plant Safety Data Sheet (SDS) for stored material '{mat}' in '{room.name or room.room_id}'.")
        else:
            clarifications.append(f"No SDS found for stored material '{mat}' in '{room.name or room.room_id}'. Upload SDS to determine NFPA/GHS hazard.")

    # 3. Evaluate thermal, electrical, chemical-tank, and egress evidence from room_type & equipment
    if eq_types & {"boiler", "furnace"} or room_type == "boiler_room" or any(k in room_name_lower for k in ("boiler", "furnace", "kiln")):
        ignition_sources.append("high_temperature_thermal_equipment")
        evidence.append("Thermal/combustion equipment or boiler/furnace room detected.")
        if hazard_class == "unknown":
            hazard_class = "fire_thermal"
        risk_level = _max_risk(risk_level, "high")

    if eq_types & {"electrical_panel", "transformer"} or room_type == "electrical_room" or any(k in room_name_lower for k in ("electrical", "substation", "switchgear", "high-voltage")):
        ignition_sources.append("high_voltage_electrical_arc")
        evidence.append("Electrical distribution/transformer asset detected.")
        if hazard_class == "unknown":
            hazard_class = "electrical_arc"
        risk_level = _max_risk(risk_level, "high")

    if "chemical_tank" in eq_types or room_type == "chemical_storage" or "chemical" in room_name_lower:
        evidence.append("Chemical storage tank or chemical room detected.")
        if hazard_class == "unknown":
            hazard_class = "chemical_flammable" if "flammable" in room_name_lower else "unknown"
        risk_level = _max_risk(risk_level, "high")
        if mat_lower == "unknown":
            clarifications.append(
                f"Stored chemical identity in '{room.name or room.room_id}' is unknown. Specify chemical name and SDS before assigning safety zones."
            )

    if "fuel_tank" in eq_types or room_type == "fuel_storage" or any(k in room_name_lower for k in ("fuel", "diesel", "gas")):
        evidence.append("Fuel storage tank/area detected.")
        if hazard_class == "unknown":
            hazard_class = "chemical_flammable"
        risk_level = _max_risk(risk_level, "high")

    if "industrial_machine" in eq_types or room_type == "industrial_area":
        ignition_sources.append("mechanical_friction_or_motor_heat")
        evidence.append("Industrial machinery or process bay detected.")
        if hazard_class == "unknown":
            hazard_class = "fire_thermal"
        risk_level = _max_risk(risk_level, "moderate")

    if room_type in {"corridor", "staircase", "vestibule", "elevator"}:
        evidence.append(f"Egress/circulation space ({room_type}).")
        if hazard_class == "unknown":
            hazard_class = "egress_critical"
            risk_level = "moderate"

    if room_type == "kitchen_dining" or any(k in room_name_lower for k in ("kitchen", "pantry", "canteen", "break room")):
        ignition_sources.append("cooking_or_heating_appliances")
        evidence.append("Kitchen / food-preparation space with cooking heat/electrical load.")
        if hazard_class == "unknown":
            hazard_class = "fire_thermal"
        risk_level = _max_risk(risk_level, "moderate")

    if room_type == "technical_room" or any(k in room_name_lower for k in ("control room", "server", "low-voltage", "high-voltage")):
        ignition_sources.append("control_panels_and_instrumentation")
        evidence.append("Technical / control room housing energized instrumentation and racks.")
        if hazard_class == "unknown":
            hazard_class = "electrical_arc"
        risk_level = _max_risk(risk_level, "moderate")

    if room_type == "shaft":
        evidence.append("Vertical service / pipe shaft (potential smoke/fire spread riser).")
        if hazard_class == "unknown":
            hazard_class = "egress_critical"
        risk_level = _max_risk(risk_level, "moderate")

    if room_type in {"storage", "unknown"} and hazard_class == "unknown":
        # Strictly NEVER guess what is stored in generic/unnamed/storage rooms
        clarifications.append(
            f"Room '{room.name or room.room_id}' has unknown contents/stored materials; clarify operational use & stored items."
        )

    if (
        room_type in {"office", "restroom", "pantry", "general_room"}
        and not eq_types
        and hazard_class == "unknown"
    ):
        is_explicit_low = room_type in {"office", "restroom", "pantry"} or any(
            k in room_name_lower
            for k in ("bedroom", "living", "dining", "hall", "lobby", "terrace", "balcony", "platform", "deck", "office", "meeting")
        )
        if is_explicit_low:
            hazard_class = "low_hazard"
            risk_level = "low"
            evidence.append(f"Low-hazard occupancy ({room.name or room_type}) with no hazardous equipment detected.")
        else:
            clarifications.append(
                f"Room '{room.name or room.room_id}' occupancy/stored contents are unspecified; confirm use."
            )

    # 4. Operational context modifiers (hot work / failed ventilation)
    if op_ctx.hot_work_permitted and risk_level in {"moderate", "high"}:
        ignition_sources.append("permitted_hot_work")
        risk_level = _max_risk(risk_level, "high" if hazard_class != "chemical_flammable" else "critical")
        evidence.append("Operational context: hot-work operations permitted.")

    if op_ctx.ventilation_operational is False and hazard_class in {"chemical_flammable", "chemical_toxic_corrosive", "fire_thermal"}:
        risk_level = "critical"
        protection_gaps.append("ventilation_system_offline")
        evidence.append("Operational context: ventilation reported non-operational.")

    # 5. Fire-protection coverage gap checks
    if risk_level in {"moderate", "high", "critical"}:
        if not (sym_types & {"fire_extinguisher", "sprinkler", "fire_hose"}):
            protection_gaps.append("no_suppression_or_extinguisher_detected_in_room")
        if not (sym_types & {"smoke_detector", "fire_alarm"}):
            protection_gaps.append("no_detection_or_alarm_detected_in_room")

    if room.verification_status != "verified":
        clarifications.append(f"Room '{room.name or room.room_id}' geometry/label is still unverified (Stage 6 review pending).")

    risk_pct = _compute_risk_percentage(risk_level, ignition_sources, protection_present, protection_gaps)
    details_parts = [f"Class: {hazard_class.replace('_', ' ')} ({risk_pct}% risk)"]
    if ignition_sources:
        details_parts.append(f"Ignition: {', '.join(ignition_sources[:2])}")
    if protection_present:
        details_parts.append(f"Protection: {', '.join(protection_present[:2])}")
    if protection_gaps:
        details_parts.append(f"Gaps: {protection_gaps[0]}")
    elif evidence:
        details_parts.append(evidence[0])

    return RoomHazardAssessment(
        room_id=room.room_id,
        room_name=room.name,
        room_type=room.room_type,
        stored_material=mat,
        hazard_class=hazard_class,  # type: ignore[arg-type]
        fire_risk_level=risk_level,  # type: ignore[arg-type]
        risk_percentage=risk_pct,
        risk_details=" | ".join(details_parts),
        nfpa_rating_summary=nfpa_summary,
        ignition_sources=ignition_sources,
        fire_protection_present=protection_present,
        fire_protection_gaps=protection_gaps,
        requires_clarification=bool(clarifications),
        clarification_questions=clarifications,
        evidence=evidence,
        verification_status="verified" if room.verification_status == "verified" and not clarifications else "provisional_unverified",
    )


def classify_blueprint_hazards(
    payload: BlueprintHazardPayloadV1,
    request: Optional[HazardClassificationRequest] = None,
) -> HazardAssessmentReport:
    """
    Classify industrial fire hazards per room strictly from structured blueprint entities,
    optional Safety Data Sheets (SDS), and operational context. Never invents missing storage contents.
    """
    req = request or HazardClassificationRequest()
    overrides = {ov.room_id: ov for ov in req.operational_context.verified_hazard_overrides}

    assessments: List[RoomHazardAssessment] = [
        _assess_single_room(room, req.sds_records, req.operational_context, overrides)
        for room in payload.rooms
    ]

    overall_risk = "unknown"
    clarification_requests: List[Dict] = []
    for item in assessments:
        overall_risk = _max_risk(overall_risk, item.fire_risk_level)
        if item.requires_clarification:
            clarification_requests.append(
                {
                    "room_id": item.room_id,
                    "room_name": item.room_name,
                    "questions": item.clarification_questions,
                }
            )

    warnings: List[str] = []
    if payload.blueprint_verification_status != "verified":
        warnings.append(
            "Blueprint layout has not completed human verification; hazard classifications are provisional."
        )
    if payload.open_uncertainties_count > 0:
        warnings.append(
            f"{payload.open_uncertainties_count} unresolved blueprint uncertainties remain; resolve in Stage 6 before certifying fire zones."
        )
    if payload.unassigned_equipment:
        warnings.append(
            f"{len(payload.unassigned_equipment)} equipment item(s) are not linked to an enclosing room and were excluded from room risk scoring."
        )

    return HazardAssessmentReport(
        factory_id=payload.factory_id,
        blueprint_id=payload.blueprint_id,
        floor_id=payload.floor_id,
        blueprint_verified=payload.blueprint_verification_status == "verified",
        overall_fire_risk=overall_risk,  # type: ignore[arg-type]
        rooms_requiring_clarification=len(clarification_requests),
        room_assessments=assessments,
        clarification_requests=clarification_requests,
        warnings=warnings,
        classified_at=datetime.now(timezone.utc),
    )
