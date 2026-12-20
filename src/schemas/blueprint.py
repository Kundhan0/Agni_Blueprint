"""Versioned JSON output schemas and FastAPI request/response models."""

from datetime import datetime
from typing import Any, Dict, List, Literal, Optional
from pydantic import BaseModel, Field


class SourceReferenceSchema(BaseModel):
    blueprint_id: str
    page: int = 1
    layer: Optional[str] = None
    entity_handle: Optional[str] = None
    bbox: Optional[List[float]] = None


class GeoJSONGeometry(BaseModel):
    type: Literal["Point", "LineString", "Polygon", "MultiPolygon"]
    coordinates: Any


class RoomSchema(BaseModel):
    room_id: str
    name: Optional[str] = None
    room_type: str = "unknown"
    floor_id: str
    geometry: Optional[GeoJSONGeometry] = None
    position: Optional[List[float]] = None
    area: Optional[float] = None
    dimensions: Optional[Dict[str, Any]] = None
    equipment_ids: List[str] = Field(default_factory=list)
    stored_material: str = "unknown"
    confidence: Optional[float] = Field(default=None, ge=0.0, le=1.0)
    extraction_method: str = "unprocessed"
    verification_status: str = "pending"
    source_reference: SourceReferenceSchema


class EquipmentSchema(BaseModel):
    equipment_id: str
    object_type: str
    name: Optional[str] = None
    label: Optional[str] = None
    floor_id: str
    room_id: Optional[str] = None
    geometry: Optional[GeoJSONGeometry] = None
    position: Optional[List[float]] = None
    dimensions: Optional[Dict[str, Any]] = None
    confidence: Optional[float] = Field(default=None, ge=0.0, le=1.0)
    extraction_method: str = "unprocessed"
    verification_status: str = "pending"
    source_reference: SourceReferenceSchema


class DoorSchema(BaseModel):
    door_id: str
    name: Optional[str] = None
    is_emergency_exit: bool = False
    floor_id: str
    connected_room_ids: List[str] = Field(default_factory=list)
    geometry: Optional[GeoJSONGeometry] = None
    position: Optional[List[float]] = None
    width: Optional[float] = None
    confidence: Optional[float] = Field(default=None, ge=0.0, le=1.0)
    extraction_method: str = "unprocessed"
    verification_status: str = "pending"
    source_reference: SourceReferenceSchema


class WindowSchema(BaseModel):
    window_id: str
    floor_id: str
    room_id: Optional[str] = None
    geometry: Optional[GeoJSONGeometry] = None
    position: Optional[List[float]] = None
    width: Optional[float] = None
    confidence: Optional[float] = Field(default=None, ge=0.0, le=1.0)
    extraction_method: str = "unprocessed"
    verification_status: str = "pending"
    source_reference: SourceReferenceSchema


class SafetySymbolSchema(BaseModel):
    symbol_id: str
    symbol_type: str
    label: Optional[str] = None
    floor_id: str
    room_id: Optional[str] = None
    geometry: Optional[GeoJSONGeometry] = None
    position: Optional[List[float]] = None
    confidence: Optional[float] = Field(default=None, ge=0.0, le=1.0)
    extraction_method: str = "unprocessed"
    verification_status: str = "pending"
    source_reference: SourceReferenceSchema


class StructuralElementSchema(BaseModel):
    element_id: str
    element_type: str  # wall, corridor, staircase, partition
    floor_id: str
    geometry: Optional[GeoJSONGeometry] = None
    confidence: Optional[float] = Field(default=None, ge=0.0, le=1.0)
    extraction_method: str = "unprocessed"
    verification_status: str = "pending"
    source_reference: SourceReferenceSchema


class ConnectionSchema(BaseModel):
    connection_id: str
    from_room_id: str
    to_room_id: str
    via_door_id: Optional[str] = None
    connection_type: str = "door"
    is_emergency_route: bool = False


class UncertaintySchema(BaseModel):
    uncertainty_id: str
    category: str
    severity: Literal["low", "medium", "high", "critical"] = "medium"
    message: str
    object_id: Optional[str] = None
    requires_human_review: bool = True
    resolved: bool = False
    source_reference: Optional[SourceReferenceSchema] = None


class BlueprintOutputV1(BaseModel):
    schema_version: str = "1.0.0"
    factory_id: str
    blueprint_id: str
    floor_id: str
    units: str = "unknown"
    unit_confidence: Optional[float] = None
    unit_source: str = "unconfirmed"
    coordinate_system: str = "blueprint_local"
    rooms: List[RoomSchema] = Field(default_factory=list)
    equipment: List[EquipmentSchema] = Field(default_factory=list)
    doors: List[DoorSchema] = Field(default_factory=list)
    windows: List[WindowSchema] = Field(default_factory=list)
    safety_symbols: List[SafetySymbolSchema] = Field(default_factory=list)
    structural_elements: List[StructuralElementSchema] = Field(default_factory=list)
    connections: List[ConnectionSchema] = Field(default_factory=list)
    uncertainties: List[UncertaintySchema] = Field(default_factory=list)
    generated_at: datetime


class BlueprintUploadResponse(BaseModel):
    blueprint_id: str
    factory_id: str
    floor_id: str
    original_filename: str
    file_format: str
    file_size_bytes: int
    sha256: str
    storage_path: str
    units: str
    unit_source: str
    status: str
    image_width: Optional[int] = None
    image_height: Optional[int] = None
    created_at: datetime


class BlueprintListItem(BaseModel):
    blueprint_id: str
    factory_id: str
    floor_id: str
    original_filename: str
    file_format: str
    file_size_bytes: int
    sha256: str
    status: str
    verification_status: str
    units: str
    created_at: datetime


class BlueprintListResponse(BaseModel):
    total: int
    items: List[BlueprintListItem]


class BlueprintDetailResponse(BlueprintUploadResponse):
    verification_status: str
    coordinate_system: str
    page_count: int
    processing_stage: str
    error_message: Optional[str] = None
    updated_at: datetime


class ProcessRequest(BaseModel):
    stages: Optional[List[str]] = None
    force_reprocess: bool = False


class BlueprintStatusResponse(BaseModel):
    blueprint_id: str
    status: str
    processing_stage: str
    verification_status: str
    progress_percent: int = 0
    error_message: Optional[str] = None
    updated_at: datetime


class BlueprintGeometryResponse(BaseModel):
    blueprint_id: str
    units: str
    coordinate_system: str
    structural_elements: List[StructuralElementSchema] = Field(default_factory=list)
    rooms: List[RoomSchema] = Field(default_factory=list)
    doors: List[DoorSchema] = Field(default_factory=list)
    windows: List[WindowSchema] = Field(default_factory=list)


class CorrectionItem(BaseModel):
    target_type: Literal[
        "blueprint",
        "room",
        "equipment",
        "door",
        "window",
        "safety_symbol",
        "structural_element",
        "uncertainty",
        "text",
    ]
    target_id: str
    action: Literal["create", "update", "delete", "verify"]
    payload: Dict[str, Any] = Field(default_factory=dict)
    reason: Optional[str] = None


class CorrectionPatchRequest(BaseModel):
    editor_id: str = "human_reviewer"
    corrections: List[CorrectionItem]
    mark_blueprint_verified: Optional[bool] = None


class CorrectionResponse(BaseModel):
    blueprint_id: str
    applied_count: int
    verification_status: str
    audit_log_ids: List[str]
    updated_at: datetime


class BlueprintExportResponse(BaseModel):
    exported_at: datetime
    export_format: str = "blueprint_output_v1"
    data: BlueprintOutputV1
