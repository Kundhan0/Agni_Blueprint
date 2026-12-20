"""Dispatcher connecting Blueprint AI to an external Safety Zone Engine service or the local rules-based engine."""

import httpx

from config.settings import Settings, get_settings
from src.safety_zone_interface.engine import evaluate_safety_zones
from src.safety_zone_interface.schemas import (
    SafetyZonePayloadV1,
    SafetyZoneReport,
    SafetyZoneRequest,
)


def dispatch_to_safety_zone_engine(
    payload: SafetyZonePayloadV1,
    request: SafetyZoneRequest | None = None,
    settings: Settings | None = None,
) -> SafetyZoneReport:
    """Send verified geometry + hazards to remote Safety Zone service if configured, else run local rules engine."""
    cfg = settings or get_settings()
    req = request or SafetyZoneRequest()

    remote_url = (cfg.SAFETY_ZONE_SERVICE_URL or "").strip()
    if req.dispatch_remote and remote_url:
        body = {
            "blueprint_payload": payload.model_dump(mode="json"),
            "thresholds": req.thresholds.model_dump(mode="json"),
            "allow_provisional": req.allow_provisional,
        }
        resp = httpx.post(remote_url, json=body, timeout=15.0)
        resp.raise_for_status()
        return SafetyZoneReport(**resp.json())

    return evaluate_safety_zones(payload=payload, request=req)
