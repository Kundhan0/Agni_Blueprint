"""Dataset export from verified Stage 6 blueprints and synthetic industrial blueprint generator."""

import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import cv2
import numpy as np
from sqlalchemy.orm import Session

from config.taxonomy import EquipmentClass, FireSafetyClass
from src.db.models import Blueprint
from src.training.annotation_pipeline import write_annotation_configs
from src.training.dataset_registry import split_by_source_drawing, write_dataset_registry_manifest


DETECTION_CLASSES: List[str] = [c.value for c in EquipmentClass] + [c.value for c in FireSafetyClass]
DETECTION_CLASS_TO_ID: Dict[str, int] = {cls_name: idx for idx, cls_name in enumerate(DETECTION_CLASSES)}


def _map_xy_to_px(pt: List[float], coord_system: str, scale_info: Dict[str, Any]) -> Tuple[int, int]:
    x, y = float(pt[0]), float(pt[1])
    if coord_system == "cad_world" and scale_info.get("preview_scale"):
        s = float(scale_info["preview_scale"])
        pad = float(scale_info.get("preview_padding", 0.0))
        px = (x - float(scale_info["cad_min_x"])) * s + pad
        py = float(scale_info["preview_height_px"]) - ((y - float(scale_info["cad_min_y"])) * s + pad)
        return int(round(px)), int(round(py))
    if coord_system == "svg_viewbox" and scale_info.get("render_scale") and isinstance(scale_info.get("viewBox"), list):
        vb_x, vb_y = float(scale_info["viewBox"][0]), float(scale_info["viewBox"][1])
        s = float(scale_info["render_scale"])
        pad = float(scale_info.get("padding", 0.0))
        return int(round((x - vb_x) * s + pad)), int(round((y - vb_y) * s + pad))
    return int(round(x)), int(round(y))


def export_verified_blueprints_dataset(
    db: Session,
    processed_dir: Path,
    datasets_dir: Path,
    annotations_dir: Path,
    include_pending: bool = False,
) -> Dict[str, Any]:
    """
    Export verified blueprints into segmentation masks, COCO bboxes, and strict
    source-drawing train/val/test splits without modifying original blueprints.
    """
    write_annotation_configs(annotations_dir)

    out_ds = datasets_dir / "industrial_blueprints"
    img_out = out_ds / "images"
    mask_out = annotations_dir / "wall_annotations"
    bbox_out = annotations_dir / "bounding_boxes"
    for d in (out_ds, img_out, mask_out, bbox_out):
        d.mkdir(parents=True, exist_ok=True)

    query = db.query(Blueprint)
    if not include_pending:
        query = query.filter(Blueprint.verification_status == "verified")
    blueprints = query.all()

    coco_images: List[Dict[str, Any]] = []
    coco_annotations: List[Dict[str, Any]] = []
    split_records: List[Dict[str, Any]] = []
    ann_id = 1
    img_id = 1

    for bp in blueprints:
        page = sorted(bp.pages, key=lambda p: p.page_number)[0] if bp.pages else None
        if not page or not page.rendered_image_path:
            continue
        src_img_path = processed_dir / page.rendered_image_path
        if not src_img_path.exists():
            continue
        img = cv2.imread(str(src_img_path), cv2.IMREAD_COLOR)
        if img is None:
            continue

        h, w = img.shape[:2]
        scale_info = page.scale_info or {}
        coord_sys = bp.coordinate_system or "blueprint_local"

        img_filename = f"{bp.id}_p{page.page_number}.png"
        mask_filename = f"{bp.id}_p{page.page_number}_mask.png"
        cv2.imwrite(str(img_out / img_filename), img)

        # Build 4-class mask: 0=bg, 1=wall, 2=room, 3=door
        mask = np.zeros((h, w), dtype=np.uint8)
        for rm in bp.rooms:
            coords = (rm.geometry_geojson or {}).get("coordinates") or []
            if coords and len(coords[0]) >= 3:
                poly_pts = np.array([_map_xy_to_px(p, coord_sys, scale_info) for p in coords[0]], dtype=np.int32)
                cv2.fillPoly(mask, [poly_pts], 2)

        for el in bp.structural_elements:
            geom = el.geometry_geojson or {}
            gtype = geom.get("type")
            coords = geom.get("coordinates") or []
            val = 3 if el.element_type == "door" else (1 if el.element_type == "wall" else 0)
            if val == 0:
                continue
            if gtype == "LineString" and len(coords) >= 2:
                pts = [_map_xy_to_px(p, coord_sys, scale_info) for p in coords]
                for i in range(len(pts) - 1):
                    cv2.line(mask, pts[i], pts[i + 1], val, thickness=3)
            elif gtype == "Point" and len(coords) >= 2:
                cv2.circle(mask, _map_xy_to_px(coords, coord_sys, scale_info), 6, val, -1)

        cv2.imwrite(str(mask_out / mask_filename), mask)

        coco_images.append({"id": img_id, "file_name": img_filename, "width": w, "height": h, "blueprint_id": bp.id})
        eq_count = 0
        for eq in bp.equipment:
            if eq.object_type not in DETECTION_CLASS_TO_ID or not eq.position_json:
                continue
            cx, cy = _map_xy_to_px(eq.position_json, coord_sys, scale_info)
            bw, bh = 28, 28
            x0 = max(0, cx - bw // 2)
            y0 = max(0, cy - bh // 2)
            coco_annotations.append(
                {
                    "id": ann_id,
                    "image_id": img_id,
                    "category_id": DETECTION_CLASS_TO_ID[eq.object_type] + 1,
                    "bbox": [x0, y0, min(bw, w - x0), min(bh, h - y0)],
                    "area": float(bw * bh),
                    "iscrowd": 0,
                }
            )
            ann_id += 1
            eq_count += 1

        split_records.append(
            {
                "blueprint_id": bp.id,
                "factory_id": bp.factory_id,
                "image_path": str(img_out / img_filename),
                "mask_path": str(mask_out / mask_filename),
                "num_rooms": len(bp.rooms),
                "num_equipment": eq_count,
            }
        )
        img_id += 1

    coco_payload = {
        "info": {"description": "Industrial Blueprint AI Verified Dataset", "version": "1.0.0"},
        "images": coco_images,
        "annotations": coco_annotations,
        "categories": [{"id": idx + 1, "name": cls_name} for idx, cls_name in enumerate(DETECTION_CLASSES)],
    }
    coco_path = bbox_out / "instances_industrial.json"
    coco_path.write_text(json.dumps(coco_payload, indent=2), encoding="utf-8")

    splits = split_by_source_drawing(split_records, group_key="factory_id", fallback_key="blueprint_id")
    for split_name, recs in splits.items():
        (out_ds / f"{split_name}.json").write_text(json.dumps(recs, indent=2), encoding="utf-8")

    reg_path = write_dataset_registry_manifest(
        datasets_dir,
        extra_stats={
            "exported_drawings": len(split_records),
            "coco_annotations": len(coco_annotations),
            "splits": {k: len(v) for k, v in splits.items()},
        },
    )

    return {
        "exported_drawings": len(split_records),
        "coco_annotations": len(coco_annotations),
        "splits": {k: len(v) for k, v in splits.items()},
        "coco_json_path": str(coco_path),
        "registry_manifest_path": str(reg_path),
    }


def generate_synthetic_industrial_training_samples(
    num_drawings: int = 12,
    img_size: int = 128,
    seed: int = 42,
) -> Dict[str, Any]:
    """
    Generate deterministic synthetic industrial floorplans with ground-truth:
    - 3-class segmentation masks (0=background, 1=wall, 2=room)
    - Equipment & fire-safety 32x32 crops with taxonomy labels
    - Source-facility-grouped metadata (`factory_id`) so train/val/test never leak crops
    """
    rng = np.random.default_rng(seed)
    seg_records: List[Dict[str, Any]] = []
    symbol_crops: List[Dict[str, Any]] = []

    symbol_specs: List[Tuple[str, Tuple[int, int, int], str]] = [
        ("boiler", (40, 120, 220), "circle_tag"),
        ("electrical_panel", (30, 180, 240), "rect_cross"),
        ("chemical_tank", (60, 200, 120), "double_circle"),
        ("fire_extinguisher", (40, 40, 230), "triangle"),
        ("smoke_detector", (60, 80, 240), "diamond"),
        ("sprinkler", (50, 50, 210), "star"),
    ]

    for i in range(num_drawings):
        factory_id = f"synth_factory_{i:03d}"
        img = np.full((img_size, img_size, 3), 248, dtype=np.uint8)
        mask = np.zeros((img_size, img_size), dtype=np.uint8)

        # Draw 2 adjacent factory rooms inside margins
        x0 = int(rng.integers(12, 24))
        y0 = int(rng.integers(14, 28))
        xm = int(rng.integers(img_size // 2 - 8, img_size // 2 + 8))
        x1 = int(rng.integers(img_size - 24, img_size - 12))
        y1 = int(rng.integers(img_size - 24, img_size - 14))

        cv2.rectangle(mask, (x0, y0), (xm, y1), 2, -1)
        cv2.rectangle(mask, (xm, y0), (x1, y1), 2, -1)
        cv2.rectangle(mask, (x0, y0), (x1, y1), 1, 3)
        cv2.line(mask, (xm, y0), (xm, y1), 1, 3)

        cv2.rectangle(img, (x0, y0), (x1, y1), (25, 25, 25), 3)
        cv2.line(img, (xm, y0), (xm, y1), (25, 25, 25), 3)

        # Place equipment/safety symbols cleanly inside rooms and extract 32x32 crops
        placements = [(x0 + 18, y0 + 22), (xm + 18, y0 + 22), (x0 + 22, y1 - 20), (xm + 20, y1 - 20)]
        for p_idx, (cx, cy) in enumerate(placements):
            cls_name, bgr, glyph = symbol_specs[(i + p_idx) % len(symbol_specs)]
            cx = max(18, min(img_size - 18, cx))
            cy = max(18, min(img_size - 18, cy))
            if glyph == "circle_tag":
                cv2.circle(img, (cx, cy), 9, bgr, 2)
                cv2.line(img, (cx - 5, cy), (cx + 5, cy), bgr, 2)
            elif glyph == "rect_cross":
                cv2.rectangle(img, (cx - 9, cy - 7), (cx + 9, cy + 7), bgr, 2)
                cv2.line(img, (cx - 9, cy - 7), (cx + 9, cy + 7), bgr, 1)
            elif glyph == "double_circle":
                cv2.circle(img, (cx, cy), 10, bgr, 2)
                cv2.circle(img, (cx, cy), 5, bgr, 1)
            elif glyph == "triangle":
                pts = np.array([[cx, cy - 9], [cx - 8, cy + 7], [cx + 8, cy + 7]], dtype=np.int32)
                cv2.polylines(img, [pts], True, bgr, 2)
            elif glyph == "diamond":
                pts = np.array([[cx, cy - 9], [cx + 9, cy], [cx, cy + 9], [cx - 9, cy]], dtype=np.int32)
                cv2.polylines(img, [pts], True, bgr, 2)
            else:
                cv2.line(img, (cx - 8, cy), (cx + 8, cy), bgr, 2)
                cv2.line(img, (cx, cy - 8), (cx, cy + 8), bgr, 2)
                cv2.circle(img, (cx, cy), 4, bgr, -1)

            crop = img[cy - 16:cy + 16, cx - 16:cx + 16]
            if crop.shape[:2] == (32, 32):
                symbol_crops.append(
                    {
                        "factory_id": factory_id,
                        "blueprint_id": factory_id,
                        "crop": crop.astype(np.float32) / 255.0,
                        "label": cls_name,
                    }
                )

        seg_records.append(
            {
                "factory_id": factory_id,
                "blueprint_id": factory_id,
                "image": img.astype(np.float32) / 255.0,
                "mask": mask.astype(np.int32),
            }
        )

    return {
        "segmentation_samples": seg_records,
        "symbol_crops": symbol_crops,
        "symbol_classes": [s[0] for s in symbol_specs],
    }
