"""API routes for blueprint ingestion, status, structured results, corrections, and export."""

from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from api.dependencies import get_pipeline_service, verify_api_key
from src.blueprint_pipeline import BlueprintPipelineService
from src.db.models import Blueprint
from src.db.session import get_db
from src.schemas.blueprint import (
    BlueprintDetailResponse,
    BlueprintExportResponse,
    BlueprintGeometryResponse,
    BlueprintListItem,
    BlueprintListResponse,
    BlueprintOutputV1,
    BlueprintStatusResponse,
    BlueprintUploadResponse,
    CorrectionPatchRequest,
    CorrectionResponse,
    ProcessRequest,
)
from src.validation.file_validator import BlueprintValidationError

router = APIRouter(prefix="/api/blueprints", tags=["blueprints"])


def _get_blueprint_or_404(db: Session, blueprint_id: str) -> Blueprint:
    blueprint = db.query(Blueprint).filter(Blueprint.id == blueprint_id).first()
    if not blueprint:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Blueprint '{blueprint_id}' not found.",
        )
    return blueprint


@router.get("", response_model=BlueprintListResponse)
def list_blueprints(
    factory_id: Optional[str] = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    _actor: str = Depends(verify_api_key),
):
    """List uploaded blueprints ordered newest first."""
    query = db.query(Blueprint)
    if factory_id:
        query = query.filter(Blueprint.factory_id == factory_id)
    total = query.count()
    rows = query.order_by(Blueprint.created_at.desc()).offset(offset).limit(limit).all()
    return BlueprintListResponse(
        total=total,
        items=[
            BlueprintListItem(
                blueprint_id=b.id,
                factory_id=b.factory_id,
                floor_id=b.floor_id,
                original_filename=b.original_filename,
                file_format=b.file_format,
                file_size_bytes=b.file_size_bytes,
                sha256=b.sha256,
                status=b.status,
                verification_status=b.verification_status,
                units=b.units,
                created_at=b.created_at,
            )
            for b in rows
        ],
    )


@router.post("/upload", response_model=BlueprintUploadResponse, status_code=status.HTTP_201_CREATED)
async def upload_blueprint(
    file: UploadFile = File(...),
    factory_id: str = Form("factory_001"),
    floor_id: str = Form("floor_01"),
    units: str = Form("unknown"),
    db: Session = Depends(get_db),
    pipeline: BlueprintPipelineService = Depends(get_pipeline_service),
    actor: str = Depends(verify_api_key),
):
    """Upload a raw industrial blueprint and store it immutably with SHA-256 verification."""
    content = await file.read()
    try:
        blueprint = pipeline.ingest_blueprint(
            db=db,
            filename=file.filename or "",
            content=content,
            factory_id=factory_id,
            floor_id=floor_id,
            units=units,
            actor=actor,
        )
    except BlueprintValidationError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    return BlueprintUploadResponse(
        blueprint_id=blueprint.id,
        factory_id=blueprint.factory_id,
        floor_id=blueprint.floor_id,
        original_filename=blueprint.original_filename,
        file_format=blueprint.file_format,
        file_size_bytes=blueprint.file_size_bytes,
        sha256=blueprint.sha256,
        storage_path=blueprint.storage_path,
        units=blueprint.units,
        unit_source=blueprint.unit_source,
        status=blueprint.status,
        image_width=blueprint.image_width,
        image_height=blueprint.image_height,
        created_at=blueprint.created_at,
    )


@router.get("/{blueprint_id}", response_model=BlueprintDetailResponse)
def get_blueprint_detail(
    blueprint_id: str,
    db: Session = Depends(get_db),
    _actor: str = Depends(verify_api_key),
):
    """Return full metadata for a single blueprint."""
    b = _get_blueprint_or_404(db, blueprint_id)
    return BlueprintDetailResponse(
        blueprint_id=b.id,
        factory_id=b.factory_id,
        floor_id=b.floor_id,
        original_filename=b.original_filename,
        file_format=b.file_format,
        file_size_bytes=b.file_size_bytes,
        sha256=b.sha256,
        storage_path=b.storage_path,
        units=b.units,
        unit_source=b.unit_source,
        status=b.status,
        image_width=b.image_width,
        image_height=b.image_height,
        created_at=b.created_at,
        verification_status=b.verification_status,
        coordinate_system=b.coordinate_system,
        page_count=b.page_count,
        processing_stage=b.processing_stage,
        error_message=b.error_message,
        updated_at=b.updated_at,
    )


@router.get("/{blueprint_id}/file")
def get_blueprint_raw_file(
    blueprint_id: str,
    db: Session = Depends(get_db),
    pipeline: BlueprintPipelineService = Depends(get_pipeline_service),
    _actor: str = Depends(verify_api_key),
):
    """Serve the preserved original uploaded blueprint file for frontend viewing or download."""
    b = _get_blueprint_or_404(db, blueprint_id)
    file_path = pipeline.store.resolve_raw_path(b.storage_path)
    if not file_path.exists():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Stored blueprint file not found.")
    return FileResponse(path=str(file_path), media_type=b.mime_type, filename=b.original_filename)


@router.get("/{blueprint_id}/pages")
def get_blueprint_pages(
    blueprint_id: str,
    db: Session = Depends(get_db),
    _actor: str = Depends(verify_api_key),
):
    """List extracted pages, rendered/cleaned image paths, and OpenCV preprocessing metrics."""
    b = _get_blueprint_or_404(db, blueprint_id)
    pages = sorted(b.pages, key=lambda p: p.page_number)
    return {
        "blueprint_id": b.id,
        "page_count": len(pages),
        "pages": [
            {
                "page_number": p.page_number,
                "width": p.width,
                "height": p.height,
                "dpi": p.dpi,
                "has_rendered_image": bool(p.rendered_image_path),
                "has_cleaned_image": bool(p.cleaned_image_path),
                "scale_info": p.scale_info or {},
            }
            for p in pages
        ],
    }


@router.get("/{blueprint_id}/pages/{page_number}/image")
def get_blueprint_page_image(
    blueprint_id: str,
    page_number: int,
    kind: str = Query(default="rendered", pattern="^(rendered|cleaned)$"),
    db: Session = Depends(get_db),
    pipeline: BlueprintPipelineService = Depends(get_pipeline_service),
    _actor: str = Depends(verify_api_key),
):
    """Serve the rendered or preprocessed PNG image for a parsed blueprint page."""
    b = _get_blueprint_or_404(db, blueprint_id)
    page = next((p for p in b.pages if p.page_number == page_number), None)
    if not page:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Page {page_number} not found.")
    rel = page.cleaned_image_path if kind == "cleaned" else page.rendered_image_path
    if not rel:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"No {kind} image available for page {page_number}. Run /process first.",
        )
    img_path = pipeline.store.resolve_processed_path(rel)
    if not img_path.exists():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Processed page image missing on disk.")
    return FileResponse(path=str(img_path), media_type="image/png", filename=f"{b.id}_p{page_number}_{kind}.png")


@router.get("/{blueprint_id}/parsed")
def get_blueprint_parsed_summary(
    blueprint_id: str,
    db: Session = Depends(get_db),
    pipeline: BlueprintPipelineService = Depends(get_pipeline_service),
    _actor: str = Depends(verify_api_key),
):
    """Return Stage 2 parsed layers, vector counts, native text entities, and warnings."""
    b = _get_blueprint_or_404(db, blueprint_id)
    summary = pipeline.get_parsed_summary(b)
    return {
        "blueprint_id": b.id,
        "parsed": summary.get("parsed", False),
        "file_format": b.file_format,
        "coordinate_system": b.coordinate_system,
        "layers": summary.get("layers", []),
        "vector_entity_count": len(summary.get("vector_entities", [])),
        "text_entity_count": len(summary.get("text_entities", [])),
        "warnings": summary.get("warnings", []),
        "metadata": summary.get("metadata", {}),
    }


@router.post("/{blueprint_id}/process", response_model=BlueprintStatusResponse)
def process_blueprint(
    blueprint_id: str,
    payload: Optional[ProcessRequest] = None,
    db: Session = Depends(get_db),
    pipeline: BlueprintPipelineService = Depends(get_pipeline_service),
    _actor: str = Depends(verify_api_key),
):
    """Trigger blueprint processing pipeline (Stage 1 queues/records readiness for Stage 2+ parsers)."""
    b = _get_blueprint_or_404(db, blueprint_id)
    force = payload.force_reprocess if payload else False
    updated = pipeline.queue_or_run_processing(db=db, blueprint=b, force_reprocess=force)
    return BlueprintStatusResponse(
        blueprint_id=updated.id,
        status=updated.status,
        processing_stage=updated.processing_stage,
        verification_status=updated.verification_status,
        progress_percent=updated.progress_percent,
        error_message=updated.error_message,
        updated_at=updated.updated_at,
    )


@router.get("/{blueprint_id}/status", response_model=BlueprintStatusResponse)
def get_blueprint_status(
    blueprint_id: str,
    db: Session = Depends(get_db),
    _actor: str = Depends(verify_api_key),
):
    """Get processing and verification status of a blueprint."""
    b = _get_blueprint_or_404(db, blueprint_id)
    return BlueprintStatusResponse(
        blueprint_id=b.id,
        status=b.status,
        processing_stage=b.processing_stage,
        verification_status=b.verification_status,
        progress_percent=b.progress_percent,
        error_message=b.error_message,
        updated_at=b.updated_at,
    )


@router.get("/{blueprint_id}/results", response_model=BlueprintOutputV1)
def get_blueprint_results(
    blueprint_id: str,
    db: Session = Depends(get_db),
    pipeline: BlueprintPipelineService = Depends(get_pipeline_service),
    _actor: str = Depends(verify_api_key),
):
    """Get full versioned structured extraction output for a blueprint."""
    b = _get_blueprint_or_404(db, blueprint_id)
    return pipeline.build_output_schema(b)


@router.get("/{blueprint_id}/rooms")
def get_blueprint_rooms(
    blueprint_id: str,
    db: Session = Depends(get_db),
    pipeline: BlueprintPipelineService = Depends(get_pipeline_service),
    _actor: str = Depends(verify_api_key),
):
    """Get extracted rooms for a blueprint."""
    b = _get_blueprint_or_404(db, blueprint_id)
    output = pipeline.build_output_schema(b)
    return {"blueprint_id": b.id, "units": b.units, "rooms": output.rooms}


@router.get("/{blueprint_id}/equipment")
def get_blueprint_equipment(
    blueprint_id: str,
    db: Session = Depends(get_db),
    pipeline: BlueprintPipelineService = Depends(get_pipeline_service),
    _actor: str = Depends(verify_api_key),
):
    """Get extracted equipment and fire safety symbols for a blueprint."""
    b = _get_blueprint_or_404(db, blueprint_id)
    output = pipeline.build_output_schema(b)
    return {
        "blueprint_id": b.id,
        "equipment": output.equipment,
        "safety_symbols": output.safety_symbols,
    }


@router.get("/{blueprint_id}/geometry", response_model=BlueprintGeometryResponse)
def get_blueprint_geometry(
    blueprint_id: str,
    db: Session = Depends(get_db),
    pipeline: BlueprintPipelineService = Depends(get_pipeline_service),
    _actor: str = Depends(verify_api_key),
):
    """Get structural geometry (walls, rooms, doors, windows) for a blueprint."""
    b = _get_blueprint_or_404(db, blueprint_id)
    output = pipeline.build_output_schema(b)
    return BlueprintGeometryResponse(
        blueprint_id=b.id,
        units=b.units,
        coordinate_system=b.coordinate_system,
        structural_elements=output.structural_elements,
        rooms=output.rooms,
        doors=output.doors,
        windows=output.windows,
    )


@router.get("/{blueprint_id}/connectivity")
def get_blueprint_connectivity(
    blueprint_id: str,
    db: Session = Depends(get_db),
    pipeline: BlueprintPipelineService = Depends(get_pipeline_service),
    _actor: str = Depends(verify_api_key),
):
    """Return Stage 5 room-to-room connectivity graph, door links, and dangling wall endpoints."""
    b = _get_blueprint_or_404(db, blueprint_id)
    output = pipeline.build_output_schema(b)
    meta = b.metadata_json or {}
    return {
        "blueprint_id": b.id,
        "connections": output.connections,
        "dangling_endpoint_count": meta.get("dangling_endpoint_count", 0),
        "graph_summary": meta.get("connectivity_graph", {}),
    }


@router.get("/{blueprint_id}/texts")
def get_blueprint_texts(
    blueprint_id: str,
    db: Session = Depends(get_db),
    _actor: str = Depends(verify_api_key),
):
    """Return extracted OCR and native CAD/PDF/SVG texts with classifications and spatial associations."""
    b = _get_blueprint_or_404(db, blueprint_id)
    return {
        "blueprint_id": b.id,
        "count": len(b.extracted_texts),
        "texts": [
            {
                "text_id": t.id,
                "page_number": t.page_number,
                "raw_text": t.raw_text,
                "normalized_text": t.normalized_text,
                "text_class": t.text_class,
                "bbox": t.bbox_json,
                "position": (t.source_reference or {}).get("position"),
                "associated_object_id": t.associated_object_id,
                "confidence": t.confidence,
                "extraction_method": t.extraction_method,
                "verification_status": t.verification_status,
                "source_reference": t.source_reference or {},
            }
            for t in b.extracted_texts
        ],
    }


@router.patch("/{blueprint_id}/corrections", response_model=CorrectionResponse)
def patch_blueprint_corrections(
    blueprint_id: str,
    request: CorrectionPatchRequest,
    db: Session = Depends(get_db),
    pipeline: BlueprintPipelineService = Depends(get_pipeline_service),
    _actor: str = Depends(verify_api_key),
):
    """Save human corrections and/or verification status with immutable audit logging."""
    b = _get_blueprint_or_404(db, blueprint_id)
    audit_ids = pipeline.apply_corrections(db=db, blueprint=b, request=request)
    return CorrectionResponse(
        blueprint_id=b.id,
        applied_count=len(request.corrections),
        verification_status=b.verification_status,
        audit_log_ids=audit_ids,
        updated_at=b.updated_at,
    )


@router.get("/{blueprint_id}/export", response_model=BlueprintExportResponse)
def export_blueprint_json(
    blueprint_id: str,
    db: Session = Depends(get_db),
    pipeline: BlueprintPipelineService = Depends(get_pipeline_service),
    _actor: str = Depends(verify_api_key),
):
    """Export standardized machine-readable blueprint JSON for downstream AI modules."""
    b = _get_blueprint_or_404(db, blueprint_id)
    output = pipeline.build_output_schema(b)
    return BlueprintExportResponse(
        exported_at=datetime.now(timezone.utc),
        data=output,
    )


@router.get("/{blueprint_id}/audit")
def get_blueprint_audit_logs(
    blueprint_id: str,
    db: Session = Depends(get_db),
    _actor: str = Depends(verify_api_key),
):
    """Return full chronological audit log for a blueprint."""
    b = _get_blueprint_or_404(db, blueprint_id)
    logs = sorted(b.audit_logs, key=lambda x: x.created_at, reverse=True)
    return {
        "blueprint_id": b.id,
        "audit_logs": [
            {
                "id": log.id,
                "actor": log.actor,
                "action": log.action,
                "target_type": log.target_type,
                "target_id": log.target_id,
                "before_state": log.before_state,
                "after_state": log.after_state,
                "reason": log.reason,
                "created_at": log.created_at,
            }
            for log in logs
        ],
    }
