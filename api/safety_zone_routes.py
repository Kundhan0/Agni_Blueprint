"""Stage 9 API routes connecting verified blueprint geometry + Stage 8 hazards to the rules-based Safety Zone Engine."""

import json
from typing import Optional

from fastapi import APIRouter, Body, Depends, HTTPException, status
from sqlalchemy.orm import Session

from api.dependencies import get_pipeline_service, verify_api_key
from src.blueprint_pipeline import BlueprintPipelineService
from src.db.models import AuditLog, Blueprint
from src.db.session import get_db
from src.hazard_interface import (
    HazardAssessmentReport,
    HazardClassificationRequest,
    build_hazard_handoff_payload,
    classify_blueprint_hazards,
)
from src.safety_zone_interface import (
    SafetyZonePayloadV1,
    SafetyZoneReport,
    SafetyZoneRequest,
    build_safety_zone_payload,
    dispatch_to_safety_zone_engine,
)

router = APIRouter(prefix="/api/blueprints", tags=["safety_zones"])


def _get_blueprint_or_404(db: Session, blueprint_id: str) -> Blueprint:
    blueprint = db.query(Blueprint).filter(Blueprint.id == blueprint_id).first()
    if not blueprint:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Blueprint '{blueprint_id}' not found.",
        )
    return blueprint


def _resolve_hazard_report(bp: Blueprint, output) -> HazardAssessmentReport:
    saved = (bp.metadata_json or {}).get("latest_hazard_report")
    if saved:
        return HazardAssessmentReport(**saved)
    hz_payload = build_hazard_handoff_payload(
        blueprint_output=output,
        blueprint_verification_status=bp.verification_status,
    )
    return classify_blueprint_hazards(hz_payload, HazardClassificationRequest())


@router.get("/{blueprint_id}/safety-zone-payload", response_model=SafetyZonePayloadV1)
def get_safety_zone_handoff_payload(
    blueprint_id: str,
    db: Session = Depends(get_db),
    pipeline: BlueprintPipelineService = Depends(get_pipeline_service),
    _actor: str = Depends(verify_api_key),
):
    """Return verified geometry + hazard handoff packet for the external Safety Zone Engine."""
    bp = _get_blueprint_or_404(db, blueprint_id)
    output = pipeline.build_output_schema(bp)
    hazard_report = _resolve_hazard_report(bp, output)
    return build_safety_zone_payload(
        blueprint_output=output,
        hazard_report=hazard_report,
        blueprint_verification_status=bp.verification_status,
    )


@router.post("/{blueprint_id}/safety-zones", response_model=SafetyZoneReport)
def run_safety_zone_evaluation(
    blueprint_id: str,
    request: Optional[SafetyZoneRequest] = Body(default=None),
    db: Session = Depends(get_db),
    pipeline: BlueprintPipelineService = Depends(get_pipeline_service),
    _actor: str = Depends(verify_api_key),
):
    """Send verified geometry & hazards to the rules-based Stage 9 Safety Zone Engine."""
    bp = _get_blueprint_or_404(db, blueprint_id)
    output = pipeline.build_output_schema(bp)
    hazard_report = _resolve_hazard_report(bp, output)
    payload = build_safety_zone_payload(
        blueprint_output=output,
        hazard_report=hazard_report,
        blueprint_verification_status=bp.verification_status,
    )
    req = request or SafetyZoneRequest()
    report = dispatch_to_safety_zone_engine(payload=payload, request=req, settings=pipeline.settings)

    meta = dict(bp.metadata_json or {})
    meta["latest_safety_zone_report"] = report.model_dump(mode="json")
    bp.metadata_json = meta

    reports_dir = pipeline.settings.LOCAL_OUTPUTS_DIR / "validation_reports"
    reports_dir.mkdir(parents=True, exist_ok=True)
    (reports_dir / f"{bp.id}_safety_zones.json").write_text(
        json.dumps(report.model_dump(mode="json"), indent=2),
        encoding="utf-8",
    )

    db.add(
        AuditLog(
            blueprint_id=bp.id,
            actor="safety_zone_engine",
            action="safety_zones_evaluated",
            target_type="blueprint",
            target_id=bp.id,
            after_state={
                "status": report.status,
                "units": report.units,
                "room_count": len(report.room_zones),
                "certified_fire_plan": report.certified_fire_plan,
            },
            reason="Stage 9 Safety Zone Engine screening",
        )
    )
    db.commit()

    pipeline.event_bus.publish(
        "blueprint.safety_zones_evaluated",
        blueprint_id=bp.id,
        payload={
            "status": report.status,
            "units": report.units,
            "certified_fire_plan": report.certified_fire_plan,
            "blocking_reasons": report.blocking_reasons,
        },
    )
    return report


@router.get("/{blueprint_id}/safety-zones", response_model=SafetyZoneReport)
def get_latest_safety_zones(
    blueprint_id: str,
    db: Session = Depends(get_db),
    pipeline: BlueprintPipelineService = Depends(get_pipeline_service),
    _actor: str = Depends(verify_api_key),
):
    """Return latest stored Stage 9 Safety Zone screening report or evaluate current state."""
    bp = _get_blueprint_or_404(db, blueprint_id)
    saved = (bp.metadata_json or {}).get("latest_safety_zone_report")
    if saved:
        return SafetyZoneReport(**saved)
    output = pipeline.build_output_schema(bp)
    hazard_report = _resolve_hazard_report(bp, output)
    payload = build_safety_zone_payload(
        blueprint_output=output,
        hazard_report=hazard_report,
        blueprint_verification_status=bp.verification_status,
    )
    return dispatch_to_safety_zone_engine(payload=payload, request=SafetyZoneRequest(), settings=pipeline.settings)
