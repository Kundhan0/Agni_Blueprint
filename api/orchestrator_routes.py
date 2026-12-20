"""Stage 10 Central AI Orchestrator integration routes & domain event stream feed."""

from typing import Optional

from fastapi import APIRouter, Body, Depends, HTTPException, Query, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from api.dependencies import get_pipeline_service, verify_api_key
from src.blueprint_pipeline import BlueprintPipelineService
from src.db.models import Blueprint
from src.db.session import get_db
from src.hazard_interface import (
    HazardClassificationRequest,
    build_hazard_handoff_payload,
    dispatch_to_hazard_classifier,
)
from src.safety_zone_interface import (
    SafetyZoneRequest,
    build_safety_zone_payload,
    dispatch_to_safety_zone_engine,
)

router = APIRouter(prefix="/api/orchestrator", tags=["orchestrator"])


class OrchestratorPipelineRequest(BaseModel):
    force_reprocess: bool = False
    hazard_request: Optional[HazardClassificationRequest] = None
    safety_zone_request: Optional[SafetyZoneRequest] = None


def _get_blueprint_or_404(db: Session, blueprint_id: str) -> Blueprint:
    bp = db.query(Blueprint).filter(Blueprint.id == blueprint_id).first()
    if not bp:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Blueprint '{blueprint_id}' not found.",
        )
    return bp


@router.get("/events")
def get_orchestrator_events(
    limit: int = Query(default=50, ge=1, le=500),
    blueprint_id: Optional[str] = Query(default=None),
    pipeline: BlueprintPipelineService = Depends(get_pipeline_service),
    _actor: str = Depends(verify_api_key),
):
    """Consume recent Blueprint AI domain events (Redis Streams or local memory bus) for the central orchestrator."""
    events = pipeline.event_bus.list_events(limit=limit, blueprint_id=blueprint_id)
    return {
        "stream_name": pipeline.settings.REDIS_STREAM_NAME,
        "count": len(events),
        "events": events,
    }


@router.get("/blueprints/{blueprint_id}/summary")
def get_orchestrator_blueprint_summary(
    blueprint_id: str,
    db: Session = Depends(get_db),
    pipeline: BlueprintPipelineService = Depends(get_pipeline_service),
    _actor: str = Depends(verify_api_key),
):
    """Return consolidated Blueprint + Hazard + Safety Zone status packet for the central fire AI orchestrator."""
    bp = _get_blueprint_or_404(db, blueprint_id)
    output = pipeline.build_output_schema(bp)
    meta = bp.metadata_json or {}
    return {
        "blueprint_id": bp.id,
        "factory_id": bp.factory_id,
        "floor_id": bp.floor_id,
        "status": bp.status,
        "verification_status": bp.verification_status,
        "units": bp.units,
        "room_count": len(output.rooms),
        "equipment_count": len(output.equipment),
        "safety_symbol_count": len(output.safety_symbols),
        "open_uncertainties_count": sum(1 for u in output.uncertainties if not u.resolved),
        "hazard_assessment": meta.get("latest_hazard_report"),
        "safety_zone_assessment": meta.get("latest_safety_zone_report"),
    }


@router.post("/blueprints/{blueprint_id}/run-pipeline")
def run_end_to_end_orchestration(
    blueprint_id: str,
    body: Optional[OrchestratorPipelineRequest] = Body(default=None),
    db: Session = Depends(get_db),
    pipeline: BlueprintPipelineService = Depends(get_pipeline_service),
    _actor: str = Depends(verify_api_key),
):
    """Execute Stages 2-5 -> Stage 8 Hazard -> Stage 9 Safety Zones in a single orchestrator call."""
    req = body or OrchestratorPipelineRequest()
    bp = _get_blueprint_or_404(db, blueprint_id)
    bp = pipeline.queue_or_run_processing(db, bp, force_reprocess=req.force_reprocess)
    output = pipeline.build_output_schema(bp)

    hz_payload = build_hazard_handoff_payload(output, bp.verification_status)
    hz_report = dispatch_to_hazard_classifier(
        payload=hz_payload,
        request=req.hazard_request or HazardClassificationRequest(),
        settings=pipeline.settings,
    )

    sz_payload = build_safety_zone_payload(output, hz_report, bp.verification_status)
    sz_report = dispatch_to_safety_zone_engine(
        payload=sz_payload,
        request=req.safety_zone_request or SafetyZoneRequest(),
        settings=pipeline.settings,
    )

    meta = dict(bp.metadata_json or {})
    meta["latest_hazard_report"] = hz_report.model_dump(mode="json")
    meta["latest_safety_zone_report"] = sz_report.model_dump(mode="json")
    bp.metadata_json = meta
    db.commit()

    pipeline.event_bus.publish(
        "blueprint.orchestration_completed",
        blueprint_id=bp.id,
        payload={
            "overall_fire_risk": hz_report.overall_fire_risk,
            "safety_zone_status": sz_report.status,
            "blueprint_verified": bp.verification_status == "verified",
        },
    )

    return {
        "blueprint": output.model_dump(mode="json"),
        "hazard_assessment": hz_report.model_dump(mode="json"),
        "safety_zone_assessment": sz_report.model_dump(mode="json"),
    }
