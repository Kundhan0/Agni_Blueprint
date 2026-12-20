"""Stage 8 API routes connecting Blueprint AI outputs to the decoupled Hazard Classification module."""

import json
from typing import Optional

from fastapi import APIRouter, Body, Depends, HTTPException, status
from sqlalchemy.orm import Session

from api.dependencies import get_pipeline_service, verify_api_key
from src.blueprint_pipeline import BlueprintPipelineService
from src.db.models import AuditLog, Blueprint
from src.db.session import get_db
from src.hazard_interface import (
    BlueprintHazardPayloadV1,
    HazardAssessmentReport,
    HazardClassificationRequest,
    build_hazard_handoff_payload,
    dispatch_to_hazard_classifier,
)

router = APIRouter(prefix="/api/blueprints", tags=["hazard_classification"])


def _get_blueprint_or_404(db: Session, blueprint_id: str) -> Blueprint:
    blueprint = db.query(Blueprint).filter(Blueprint.id == blueprint_id).first()
    if not blueprint:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Blueprint '{blueprint_id}' not found.",
        )
    return blueprint


@router.get("/{blueprint_id}/hazard-payload", response_model=BlueprintHazardPayloadV1)
def get_hazard_handoff_payload(
    blueprint_id: str,
    db: Session = Depends(get_db),
    pipeline: BlueprintPipelineService = Depends(get_pipeline_service),
    _actor: str = Depends(verify_api_key),
):
    """Return standardized handoff payload sent from Blueprint AI to the Hazard Classification module."""
    bp = _get_blueprint_or_404(db, blueprint_id)
    output = pipeline.build_output_schema(bp)
    return build_hazard_handoff_payload(
        blueprint_output=output,
        blueprint_verification_status=bp.verification_status,
    )


@router.post("/{blueprint_id}/hazard-classification", response_model=HazardAssessmentReport)
def run_hazard_classification(
    blueprint_id: str,
    request: Optional[HazardClassificationRequest] = Body(default=None),
    db: Session = Depends(get_db),
    pipeline: BlueprintPipelineService = Depends(get_pipeline_service),
    _actor: str = Depends(verify_api_key),
):
    """Dispatch structured blueprint data (+ optional SDS/operational context) to the Stage 8 Hazard Classifier."""
    bp = _get_blueprint_or_404(db, blueprint_id)
    output = pipeline.build_output_schema(bp)
    payload = build_hazard_handoff_payload(
        blueprint_output=output,
        blueprint_verification_status=bp.verification_status,
    )
    req = request or HazardClassificationRequest()
    report = dispatch_to_hazard_classifier(payload=payload, request=req, settings=pipeline.settings)

    # Persist latest assessment snapshot alongside outputs + audit log
    meta = dict(bp.metadata_json or {})
    meta["latest_hazard_report"] = report.model_dump(mode="json")
    bp.metadata_json = meta

    reports_dir = pipeline.settings.LOCAL_OUTPUTS_DIR / "validation_reports"
    reports_dir.mkdir(parents=True, exist_ok=True)
    (reports_dir / f"{bp.id}_hazard_assessment.json").write_text(
        json.dumps(report.model_dump(mode="json"), indent=2),
        encoding="utf-8",
    )

    db.add(
        AuditLog(
            blueprint_id=bp.id,
            actor="hazard_classifier",
            action="hazard_classification_run",
            target_type="blueprint",
            target_id=bp.id,
            after_state={
                "overall_fire_risk": report.overall_fire_risk,
                "rooms_requiring_clarification": report.rooms_requiring_clarification,
                "room_count": len(report.room_assessments),
            },
            reason="Stage 8 Hazard Classification evaluation",
        )
    )
    db.commit()

    pipeline.event_bus.publish(
        "blueprint.hazard_classified",
        blueprint_id=bp.id,
        payload={
            "overall_fire_risk": report.overall_fire_risk,
            "rooms_requiring_clarification": report.rooms_requiring_clarification,
        },
    )
    if report.rooms_requiring_clarification > 0:
        pipeline.event_bus.publish(
            "blueprint.hazard_clarification_required",
            blueprint_id=bp.id,
            payload={"clarification_requests": report.clarification_requests},
        )
    return report


@router.get("/{blueprint_id}/hazard-classification", response_model=HazardAssessmentReport)
def get_latest_hazard_classification(
    blueprint_id: str,
    db: Session = Depends(get_db),
    pipeline: BlueprintPipelineService = Depends(get_pipeline_service),
    _actor: str = Depends(verify_api_key),
):
    """Return latest stored Hazard Classification report or evaluate current blueprint state."""
    bp = _get_blueprint_or_404(db, blueprint_id)
    saved = (bp.metadata_json or {}).get("latest_hazard_report")
    if saved:
        return HazardAssessmentReport(**saved)
    output = pipeline.build_output_schema(bp)
    payload = build_hazard_handoff_payload(
        blueprint_output=output,
        blueprint_verification_status=bp.verification_status,
    )
    return dispatch_to_hazard_classifier(payload=payload, request=HazardClassificationRequest(), settings=pipeline.settings)
