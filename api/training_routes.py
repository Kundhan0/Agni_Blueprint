"""Stage 7 API routes for dataset provenance, verified dataset export, TensorFlow/sklearn training, and model reports."""

from dataclasses import asdict
import json
from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from api.dependencies import get_pipeline_service, verify_api_key
from config.settings import PROJECT_ROOT
from src.blueprint_pipeline import BlueprintPipelineService
from src.db.session import get_db
from src.training import (
    PUBLIC_BENCHMARK_CATALOG,
    export_verified_blueprints_dataset,
    run_stage7_training,
    write_annotation_configs,
)

router = APIRouter(prefix="/api/training", tags=["training"])


class TrainRequest(BaseModel):
    task: Literal[
        "all",
        "segmentation",
        "wall_detection",
        "room_segmentation",
        "symbol_classifier",
        "equipment_detection",
        "safety_symbol_detection",
        "text_baseline",
        "ocr",
    ] = "all"
    epochs: int = Field(default=3, ge=1, le=50)
    num_drawings: int = Field(default=12, ge=6, le=200)


class ExportVerifiedRequest(BaseModel):
    include_pending: bool = False


@router.get("/datasets")
def get_training_datasets(_actor: str = Depends(verify_api_key)):
    """Return benchmark dataset catalog, annotation configs, and strict source-split policy."""
    annotations_dir = PROJECT_ROOT / "data" / "annotations"
    configs = write_annotation_configs(annotations_dir)
    return {
        "split_policy": "Split strictly by source facility / drawing (never random crops from the same blueprint).",
        "annotation_configs": configs,
        "datasets": [asdict(item) for item in PUBLIC_BENCHMARK_CATALOG],
    }


@router.post("/export-verified")
def export_verified_dataset(
    body: ExportVerifiedRequest = ExportVerifiedRequest(),
    db: Session = Depends(get_db),
    pipeline: BlueprintPipelineService = Depends(get_pipeline_service),
    _actor: str = Depends(verify_api_key),
):
    """Export verified Stage 6 blueprints into COCO bounding boxes, segmentation masks, and source-split manifests."""
    settings = pipeline.settings
    return export_verified_blueprints_dataset(
        db=db,
        processed_dir=settings.LOCAL_PROCESSED_DIR,
        datasets_dir=PROJECT_ROOT / "data" / "datasets",
        annotations_dir=PROJECT_ROOT / "data" / "annotations",
        include_pending=body.include_pending,
    )


@router.post("/train")
def trigger_stage7_training(
    body: TrainRequest = TrainRequest(),
    pipeline: BlueprintPipelineService = Depends(get_pipeline_service),
    _actor: str = Depends(verify_api_key),
):
    """Train requested Stage 7 TensorFlow/Keras and/or scikit-learn baseline models and emit evaluation reports."""
    settings = pipeline.settings
    return run_stage7_training(
        task=body.task,
        models_dir=PROJECT_ROOT / "models",
        reports_dir=settings.LOCAL_OUTPUTS_DIR / "validation_reports",
        epochs=body.epochs,
        num_drawings=body.num_drawings,
    )


@router.get("/models")
def list_trained_models_and_reports(
    pipeline: BlueprintPipelineService = Depends(get_pipeline_service),
    _actor: str = Depends(verify_api_key),
):
    """List saved model checkpoints and latest evaluation metric reports."""
    settings = pipeline.settings
    models_root = PROJECT_ROOT / "models"
    reports_root = settings.LOCAL_OUTPUTS_DIR / "validation_reports"

    saved_models = []
    if models_root.exists():
        for ext in ("*.keras", "*.pkl"):
            for path in sorted(models_root.rglob(ext)):
                saved_models.append(
                    {
                        "name": path.name,
                        "task_dir": path.parent.name,
                        "size_bytes": path.stat().st_size,
                    }
                )

    reports = []
    if reports_root.exists():
        for rpath in sorted(reports_root.glob("*.json")):
            try:
                reports.append(json.loads(rpath.read_text(encoding="utf-8")))
            except Exception:
                continue

    return {"models": saved_models, "evaluation_reports": reports}
