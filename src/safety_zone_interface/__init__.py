"""Stage 9 Safety Zone Engine interface package."""

from src.safety_zone_interface.client import dispatch_to_safety_zone_engine
from src.safety_zone_interface.engine import evaluate_safety_zones
from src.safety_zone_interface.schemas import (
    RoomSafetyZoneResult,
    SafetyZonePayloadV1,
    SafetyZoneReport,
    SafetyZoneRequest,
    SafetyZoneRoomInput,
    SafetyZoneRuleThresholds,
    UNIT_TO_METRES,
    build_safety_zone_payload,
)

__all__ = [
    "RoomSafetyZoneResult",
    "SafetyZonePayloadV1",
    "SafetyZoneReport",
    "SafetyZoneRequest",
    "SafetyZoneRoomInput",
    "SafetyZoneRuleThresholds",
    "UNIT_TO_METRES",
    "build_safety_zone_payload",
    "dispatch_to_safety_zone_engine",
    "evaluate_safety_zones",
]
