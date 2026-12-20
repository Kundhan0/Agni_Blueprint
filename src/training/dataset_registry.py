"""Dataset provenance registry, benchmark dataset catalog, and strict source-level splitting rules."""

from dataclasses import asdict, dataclass, field
import hashlib
import json
from pathlib import Path
from typing import Dict, List, Literal, Optional


@dataclass
class DatasetProvenanceRecord:
    dataset_id: str
    name: str
    source: str
    license: str
    permission_status: Literal["verified_public", "permission_required", "internal_synthetic", "human_verified_export"]
    formats: List[str]
    annotation_types: List[str]
    num_drawings: Optional[int]
    num_floors: Optional[int]
    industrial_sector: str
    supported_classes: List[str]
    known_limitations: str
    recommended_role: str
    notes: str = ""


PUBLIC_BENCHMARK_CATALOG: List[DatasetProvenanceRecord] = [
    DatasetProvenanceRecord(
        dataset_id="cubicasa5k",
        name="CubiCasa5K",
        source="https://github.com/CubiCasa/CubiCasa5k",
        license="MIT (images/annotations subject to dataset terms; verify commercial use)",
        permission_status="verified_public",
        formats=["png", "svg"],
        annotation_types=["polygon_segmentation", "icons_doors_windows"],
        num_drawings=5000,
        num_floors=5000,
        industrial_sector="residential",
        supported_classes=["wall", "door", "window", "room", "corridor", "staircase"],
        known_limitations=(
            "Strictly residential Finnish floorplans; zero industrial machinery, boilers, furnaces, "
            "chemical tanks, or industrial fire-safety symbols."
        ),
        recommended_role="Pretraining Model 1 (Walls/Doors) & Model 2 (Room Segmentation)",
    ),
    DatasetProvenanceRecord(
        dataset_id="floorplancad",
        name="FloorPlanCAD",
        source="https://floorplancad.github.io/",
        license="Research / non-commercial verification required",
        permission_status="permission_required",
        formats=["svg", "dxf_derived", "png"],
        annotation_types=["panoptic_vector_cad", "semantic_instance"],
        num_drawings=15000,
        num_floors=15000,
        industrial_sector="residential_and_public_buildings",
        supported_classes=["wall", "door", "window", "staircase", "room"],
        known_limitations=(
            "Vector CAD strokes with high structural fidelity, but commercial/residential mix lacks "
            "process equipment (boilers, transformers, chemical storage) and industrial safety tags."
        ),
        recommended_role="Structural vector/raster pretraining & CAD layer generalization",
    ),
    DatasetProvenanceRecord(
        dataset_id="cvc_fp",
        name="CVC-FP",
        source="http://dag.cvc.uab.es/resources/floorplans/",
        license="Academic research license",
        permission_status="permission_required",
        formats=["png", "svg"],
        annotation_types=["structural_graph", "room_polygons"],
        num_drawings=122,
        num_floors=122,
        industrial_sector="residential",
        supported_classes=["wall", "door", "window", "room"],
        known_limitations="Small sample count (122 drawings) and purely residential.",
        recommended_role="Structural topology & wall-closing validation benchmark",
    ),
    DatasetProvenanceRecord(
        dataset_id="rplan",
        name="RPLAN",
        source="http://staff.ustc.edu.cn/~fuxm/projects/DeepLayout/",
        license="Academic use agreement required",
        permission_status="permission_required",
        formats=["png"],
        annotation_types=["pixel_semantic_mask"],
        num_drawings=80000,
        num_floors=80000,
        industrial_sector="residential_apartments",
        supported_classes=["wall", "door", "room"],
        known_limitations="Low-resolution 256x256 apartment masks; unsuitable for high-DPI equipment/OCR.",
        recommended_role="Room graph priors only; not suitable for industrial blueprint inference",
    ),
    DatasetProvenanceRecord(
        dataset_id="structured3d",
        name="Structured3D",
        source="https://structured3d-dataset.org/",
        license="Research license required",
        permission_status="permission_required",
        formats=["json", "png"],
        annotation_types=["2d_floorplan_junctions", "3d_layout"],
        num_drawings=3500,
        num_floors=3500,
        industrial_sector="residential_interior",
        supported_classes=["wall", "door", "window", "room"],
        known_limitations="Synthetic residential scenes without factory symbols or CAD annotations.",
        recommended_role="Optional room junction benchmark",
    ),
    DatasetProvenanceRecord(
        dataset_id="archcad_400k",
        name="ArchCAD-400K",
        source="Subject to official release availability & license audit",
        license="Pending verification before ingestion",
        permission_status="permission_required",
        formats=["dxf", "svg"],
        annotation_types=["cad_vector_semantics"],
        num_drawings=None,
        num_floors=None,
        industrial_sector="mixed_architectural",
        supported_classes=["wall", "door", "window", "staircase", "room"],
        known_limitations="License & industrial coverage must be audited prior to download or training.",
        recommended_role="Hold pending license sign-off",
    ),
    DatasetProvenanceRecord(
        dataset_id="industrial_custom_verified",
        name="Industrial Blueprint AI Curated Dataset",
        source="Local verified blueprints (Stage 6 human-corrected exports & synthetic factory CAD)",
        license="Internal proprietary / authorized facility permission only",
        permission_status="human_verified_export",
        formats=["png", "dxf", "svg", "pdf"],
        annotation_types=["coco_bbox", "pixel_segmentation_mask", "room_polygons", "ocr_associations"],
        num_drawings=0,
        num_floors=0,
        industrial_sector="manufacturing_chemical_energy_warehouse",
        supported_classes=[
            "wall", "door", "window", "room", "corridor", "staircase", "emergency_exit",
            "electrical_panel", "transformer", "industrial_machine", "boiler", "furnace",
            "chemical_tank", "fuel_tank", "ventilation_unit",
            "fire_extinguisher", "fire_alarm", "smoke_detector", "sprinkler", "fire_hose", "emergency_sign",
        ],
        known_limitations="Must never ingest confidential facility blueprints without explicit authorization.",
        recommended_role="Primary fine-tuning & validation for Models 1-5",
    ),
]


def split_by_source_drawing(
    records: List[Dict],
    train_ratio: float = 0.70,
    val_ratio: float = 0.15,
    group_key: str = "factory_id",
    fallback_key: str = "blueprint_id",
) -> Dict[str, List[Dict]]:
    """
    Deterministic split grouped strictly by source facility / drawing (never random crops
    from the same blueprint) to eliminate train/val/test spatial leakage.
    """
    if train_ratio + val_ratio >= 1.0:
        raise ValueError("train_ratio + val_ratio must be < 1.0 so test split stays non-empty.")

    splits: Dict[str, List[Dict]] = {"train": [], "val": [], "test": []}
    grouped: Dict[str, List[Dict]] = {}
    for rec in records:
        gid = str(rec.get(group_key) or rec.get(fallback_key) or "unknown_source")
        grouped.setdefault(gid, []).append(rec)

    sorted_groups = sorted(grouped.keys())
    if len(sorted_groups) >= 3:
        # Ensure at least 1 group lands in val and test when >= 3 distinct source drawings exist
        ranked = sorted(
            sorted_groups,
            key=lambda g: hashlib.sha256(g.encode("utf-8")).hexdigest(),
        )
        n = len(ranked)
        n_test = max(1, round(n * (1.0 - train_ratio - val_ratio)))
        n_val = max(1, round(n * val_ratio))
        n_train = max(1, n - n_val - n_test)
        for gid in ranked[:n_train]:
            splits["train"].extend(grouped[gid])
        for gid in ranked[n_train:n_train + n_val]:
            splits["val"].extend(grouped[gid])
        for gid in ranked[n_train + n_val:]:
            splits["test"].extend(grouped[gid])
        return splits

    # 1-2 source drawings fallback: assign whole drawings deterministically
    for idx, gid in enumerate(sorted_groups):
        bucket = "train" if idx == 0 else ("val" if idx == 1 else "test")
        splits[bucket].extend(grouped[gid])
    return splits


def write_dataset_registry_manifest(output_dir: Path, extra_stats: Optional[Dict] = None) -> Path:
    """Persist dataset provenance catalog JSON to disk."""
    output_dir.mkdir(parents=True, exist_ok=True)
    payload = {
        "schema_version": "1.0.0",
        "split_policy": "Split strictly by source facility / drawing (never random crops from the same blueprint).",
        "annotation_tools_evaluated": [
            {
                "tool": "CVAT",
                "strengths": "Strong polygon, polyline, skeleton, and rotated bbox support for architectural walls & rooms.",
                "export_formats": ["COCO 1.0", "CVAT XML 1.1", "Segmentation Mask 1.1"],
            },
            {
                "tool": "Label Studio",
                "strengths": "Fast web UI combining PolygonLabels, RectangleLabels, OCR transcription, and ML backend hooks.",
                "export_formats": ["COCO", "YOLO", "Label Studio JSON"],
            },
        ],
        "datasets": [asdict(item) for item in PUBLIC_BENCHMARK_CATALOG],
        "local_verified_stats": extra_stats or {},
    }
    out_path = output_dir / "dataset_registry.json"
    out_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return out_path
