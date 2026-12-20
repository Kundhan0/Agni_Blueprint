"""Handoff dispatcher connecting Blueprint AI to either a remote Hazard AI microservice or the decoupled Stage 8 classifier."""

import httpx

from config.settings import Settings, get_settings
from src.hazard_interface.classifier import classify_blueprint_hazards
from src.hazard_interface.schemas import (
    BlueprintHazardPayloadV1,
    HazardAssessmentReport,
    HazardClassificationRequest,
)


def dispatch_to_hazard_classifier(
    payload: BlueprintHazardPayloadV1,
    request: HazardClassificationRequest | None = None,
    settings: Settings | None = None,
) -> HazardAssessmentReport:
    """
    Send structured BlueprintHazardPayloadV1 + SDS/operational context to an external Hazard AI
    endpoint if `dispatch_remote=True` and `HAZARD_SERVICE_URL` is configured, else execute the
    decoupled local Hazard Classification engine.
    """
    cfg = settings or get_settings()
    req = request or HazardClassificationRequest()

    remote_url = (cfg.HAZARD_SERVICE_URL or "").strip()
    if req.dispatch_remote and remote_url:
        body = {
            "blueprint_payload": payload.model_dump(mode="json"),
            "sds_records": [s.model_dump(mode="json") for s in req.sds_records],
            "operational_context": req.operational_context.model_dump(mode="json"),
        }
        resp = httpx.post(remote_url, json=body, timeout=15.0)
        resp.raise_for_status()
        return HazardAssessmentReport(**resp.json())

    return classify_blueprint_hazards(payload=payload, request=req)
