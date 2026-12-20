"""Stage 8 Industrial Hazard Classification interface package."""

from src.hazard_interface.classifier import classify_blueprint_hazards
from src.hazard_interface.client import dispatch_to_hazard_classifier
from src.hazard_interface.schemas import (
    BlueprintHazardPayloadV1,
    HandoffRoomItem,
    HazardAssessmentReport,
    HazardClassificationRequest,
    OperationalContext,
    RoomHazardAssessment,
    SDSRecord,
    VerifiedHazardOverride,
    build_hazard_handoff_payload,
)

__all__ = [
    "BlueprintHazardPayloadV1",
    "HandoffRoomItem",
    "HazardAssessmentReport",
    "HazardClassificationRequest",
    "OperationalContext",
    "RoomHazardAssessment",
    "SDSRecord",
    "VerifiedHazardOverride",
    "build_hazard_handoff_payload",
    "classify_blueprint_hazards",
    "dispatch_to_hazard_classifier",
]
