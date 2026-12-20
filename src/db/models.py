"""SQLAlchemy ORM models for blueprints, spatial elements, extracted entities, and audit logs."""

from datetime import datetime, timezone
import uuid

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    JSON,
    String,
    Text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def new_uuid() -> str:
    return str(uuid.uuid4())


class Base(DeclarativeBase):
    pass


class Blueprint(Base):
    __tablename__ = "blueprints"

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=new_uuid)
    factory_id: Mapped[str] = mapped_column(String(128), index=True, nullable=False)
    floor_id: Mapped[str] = mapped_column(String(128), index=True, nullable=False)
    original_filename: Mapped[str] = mapped_column(String(512), nullable=False)
    file_format: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    mime_type: Mapped[str] = mapped_column(String(128), nullable=False, default="application/octet-stream")
    file_size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    storage_backend: Mapped[str] = mapped_column(String(32), nullable=False, default="local")
    storage_path: Mapped[str] = mapped_column(String(1024), nullable=False)

    units: Mapped[str] = mapped_column(String(32), nullable=False, default="unknown")
    unit_confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    unit_source: Mapped[str] = mapped_column(String(64), nullable=False, default="unconfirmed")
    coordinate_system: Mapped[str] = mapped_column(String(64), nullable=False, default="blueprint_local")

    image_width: Mapped[int | None] = mapped_column(Integer, nullable=True)
    image_height: Mapped[int | None] = mapped_column(Integer, nullable=True)
    page_count: Mapped[int] = mapped_column(Integer, nullable=False, default=1)

    status: Mapped[str] = mapped_column(String(32), index=True, nullable=False, default="uploaded")
    processing_stage: Mapped[str] = mapped_column(String(64), nullable=False, default="stage_1_uploaded")
    progress_percent: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    verification_status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending")
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    metadata_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)

    pages: Mapped[list["BlueprintPage"]] = relationship(back_populates="blueprint", cascade="all, delete-orphan")
    rooms: Mapped[list["Room"]] = relationship(back_populates="blueprint", cascade="all, delete-orphan")
    equipment: Mapped[list["Equipment"]] = relationship(back_populates="blueprint", cascade="all, delete-orphan")
    structural_elements: Mapped[list["StructuralElement"]] = relationship(
        back_populates="blueprint", cascade="all, delete-orphan"
    )
    extracted_texts: Mapped[list["ExtractedText"]] = relationship(
        back_populates="blueprint", cascade="all, delete-orphan"
    )
    uncertainties: Mapped[list["Uncertainty"]] = relationship(back_populates="blueprint", cascade="all, delete-orphan")
    connections: Mapped[list["RoomConnection"]] = relationship(back_populates="blueprint", cascade="all, delete-orphan")
    audit_logs: Mapped[list["AuditLog"]] = relationship(back_populates="blueprint", cascade="all, delete-orphan")


class BlueprintPage(Base):
    __tablename__ = "blueprint_pages"

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=new_uuid)
    blueprint_id: Mapped[str] = mapped_column(ForeignKey("blueprints.id", ondelete="CASCADE"), index=True)
    page_number: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    rendered_image_path: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    cleaned_image_path: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    width: Mapped[int | None] = mapped_column(Integer, nullable=True)
    height: Mapped[int | None] = mapped_column(Integer, nullable=True)
    dpi: Mapped[int | None] = mapped_column(Integer, nullable=True)
    scale_info: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)

    blueprint: Mapped["Blueprint"] = relationship(back_populates="pages")


class Room(Base):
    __tablename__ = "rooms"

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=new_uuid)
    blueprint_id: Mapped[str] = mapped_column(ForeignKey("blueprints.id", ondelete="CASCADE"), index=True)
    floor_id: Mapped[str] = mapped_column(String(128), nullable=False)
    name: Mapped[str | None] = mapped_column(String(256), nullable=True)
    room_type: Mapped[str] = mapped_column(String(64), nullable=False, default="unknown")
    stored_material: Mapped[str] = mapped_column(String(256), nullable=False, default="unknown")
    geometry_geojson: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    geometry_wkt: Mapped[str | None] = mapped_column(Text, nullable=True)
    position_json: Mapped[list | None] = mapped_column(JSON, nullable=True)
    area: Mapped[float | None] = mapped_column(Float, nullable=True)
    dimensions_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    extraction_method: Mapped[str] = mapped_column(String(64), nullable=False, default="unprocessed")
    verification_status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending")
    source_reference: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)

    blueprint: Mapped["Blueprint"] = relationship(back_populates="rooms")


class Equipment(Base):
    __tablename__ = "equipment"

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=new_uuid)
    blueprint_id: Mapped[str] = mapped_column(ForeignKey("blueprints.id", ondelete="CASCADE"), index=True)
    floor_id: Mapped[str] = mapped_column(String(128), nullable=False)
    room_id: Mapped[str | None] = mapped_column(String(64), index=True, nullable=True)
    category: Mapped[str] = mapped_column(String(32), nullable=False, default="EQUIPMENT")
    object_type: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str | None] = mapped_column(String(256), nullable=True)
    label: Mapped[str | None] = mapped_column(String(256), nullable=True)
    geometry_geojson: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    geometry_wkt: Mapped[str | None] = mapped_column(Text, nullable=True)
    position_json: Mapped[list | None] = mapped_column(JSON, nullable=True)
    dimensions_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    extraction_method: Mapped[str] = mapped_column(String(64), nullable=False, default="unprocessed")
    verification_status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending")
    source_reference: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)

    blueprint: Mapped["Blueprint"] = relationship(back_populates="equipment")


class StructuralElement(Base):
    __tablename__ = "structural_elements"

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=new_uuid)
    blueprint_id: Mapped[str] = mapped_column(ForeignKey("blueprints.id", ondelete="CASCADE"), index=True)
    floor_id: Mapped[str] = mapped_column(String(128), nullable=False)
    element_type: Mapped[str] = mapped_column(String(64), index=True, nullable=False)  # wall, door, window, staircase, corridor, emergency_exit
    name: Mapped[str | None] = mapped_column(String(256), nullable=True)
    is_emergency_exit: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    connected_room_ids: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    geometry_geojson: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    geometry_wkt: Mapped[str | None] = mapped_column(Text, nullable=True)
    position_json: Mapped[list | None] = mapped_column(JSON, nullable=True)
    width: Mapped[float | None] = mapped_column(Float, nullable=True)
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    extraction_method: Mapped[str] = mapped_column(String(64), nullable=False, default="unprocessed")
    verification_status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending")
    source_reference: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)

    blueprint: Mapped["Blueprint"] = relationship(back_populates="structural_elements")


class ExtractedText(Base):
    __tablename__ = "extracted_texts"

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=new_uuid)
    blueprint_id: Mapped[str] = mapped_column(ForeignKey("blueprints.id", ondelete="CASCADE"), index=True)
    page_number: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    raw_text: Mapped[str] = mapped_column(Text, nullable=False)
    normalized_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    text_class: Mapped[str] = mapped_column(String(64), nullable=False, default="unknown")
    bbox_json: Mapped[list | None] = mapped_column(JSON, nullable=True)
    associated_object_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    extraction_method: Mapped[str] = mapped_column(String(64), nullable=False, default="ocr")
    verification_status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending")
    source_reference: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)

    blueprint: Mapped["Blueprint"] = relationship(back_populates="extracted_texts")


class Uncertainty(Base):
    __tablename__ = "uncertainties"

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=new_uuid)
    blueprint_id: Mapped[str] = mapped_column(ForeignKey("blueprints.id", ondelete="CASCADE"), index=True)
    category: Mapped[str] = mapped_column(String(64), nullable=False)
    severity: Mapped[str] = mapped_column(String(16), nullable=False, default="medium")
    message: Mapped[str] = mapped_column(Text, nullable=False)
    object_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    requires_human_review: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    resolved: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    source_reference: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    blueprint: Mapped["Blueprint"] = relationship(back_populates="uncertainties")


class RoomConnection(Base):
    __tablename__ = "room_connections"

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=new_uuid)
    blueprint_id: Mapped[str] = mapped_column(ForeignKey("blueprints.id", ondelete="CASCADE"), index=True)
    from_room_id: Mapped[str] = mapped_column(String(64), nullable=False)
    to_room_id: Mapped[str] = mapped_column(String(64), nullable=False)
    via_door_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    connection_type: Mapped[str] = mapped_column(String(64), nullable=False, default="door")
    is_emergency_route: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    blueprint: Mapped["Blueprint"] = relationship(back_populates="connections")


class AuditLog(Base):
    __tablename__ = "audit_logs"

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=new_uuid)
    blueprint_id: Mapped[str] = mapped_column(ForeignKey("blueprints.id", ondelete="CASCADE"), index=True)
    actor: Mapped[str] = mapped_column(String(128), nullable=False, default="system")
    action: Mapped[str] = mapped_column(String(64), nullable=False)
    target_type: Mapped[str] = mapped_column(String(64), nullable=False)
    target_id: Mapped[str] = mapped_column(String(64), nullable=False)
    before_state: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    after_state: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    blueprint: Mapped["Blueprint"] = relationship(back_populates="audit_logs")
