"""Orchestrated Stage 7 training & evaluation pipeline for TF/Keras models and sklearn baselines."""

from datetime import datetime, timezone
import json
from pathlib import Path
from typing import Any, Dict, List

import numpy as np

from src.training.baseline_sklearn import train_text_classifier_baseline
from src.training.dataset_exporter import generate_synthetic_industrial_training_samples
from src.training.dataset_registry import split_by_source_drawing
from src.training.evaluator import (
    compute_classification_metrics,
    compute_detection_map,
    compute_segmentation_iou,
)
from src.training.tf_models import build_blueprint_unet, build_symbol_classifier_cnn


def train_structural_and_room_unet(
    models_dir: Path,
    reports_dir: Path,
    epochs: int = 3,
    num_drawings: int = 12,
    batch_size: int = 4,
) -> Dict[str, Any]:
    """Train & evaluate Model 1/2 (Wall + Room U-Net segmentation) with strict source-drawing split."""
    synth = generate_synthetic_industrial_training_samples(num_drawings=num_drawings, img_size=128)
    splits = split_by_source_drawing(synth["segmentation_samples"], group_key="factory_id", fallback_key="blueprint_id")

    train_items = splits["train"]
    val_items = splits["val"] or splits["test"]
    test_items = splits["test"] or val_items

    x_train = np.stack([item["image"] for item in train_items], axis=0)
    y_train = np.stack([item["mask"] for item in train_items], axis=0)
    x_val = np.stack([item["image"] for item in val_items], axis=0)
    y_val = np.stack([item["mask"] for item in val_items], axis=0)
    x_test = np.stack([item["image"] for item in test_items], axis=0)
    y_test = np.stack([item["mask"] for item in test_items], axis=0)

    model = build_blueprint_unet(input_shape=(128, 128, 3), num_classes=3, base_filters=16)
    history = model.fit(
        x_train,
        y_train,
        validation_data=(x_val, y_val),
        epochs=epochs,
        batch_size=batch_size,
        verbose=0,
    )

    probs = model.predict(x_test, verbose=0)
    preds = np.argmax(probs, axis=-1)
    seg_metrics = compute_segmentation_iou(y_test, preds, class_names=("background", "wall", "room"))

    room_model_dir = models_dir / "room_segmentation"
    ckpt_dir = models_dir / "checkpoints"
    room_model_dir.mkdir(parents=True, exist_ok=True)
    ckpt_dir.mkdir(parents=True, exist_ok=True)
    reports_dir.mkdir(parents=True, exist_ok=True)

    model_path = room_model_dir / "blueprint_unet_v1.keras"
    model.save(model_path)
    (ckpt_dir / "room_segmentation_latest.json").write_text(
        json.dumps({"model_path": str(model_path), "classes": ["background", "wall", "room"]}, indent=2),
        encoding="utf-8",
    )

    report = {
        "model_name": "tf_keras_blueprint_unet",
        "framework": "tensorflow/keras",
        "tasks": ["Model 1: Structural Element Detection", "Model 2: Room Segmentation"],
        "train_drawings": len(train_items),
        "val_drawings": len(val_items),
        "test_drawings": len(test_items),
        "epochs": epochs,
        "final_loss": round(float(history.history["loss"][-1]), 4),
        "metrics": seg_metrics,
        "checkpoint_path": str(model_path),
        "trained_at": datetime.now(timezone.utc).isoformat(),
    }
    (reports_dir / "unet_segmentation_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


def train_symbol_classifier_model(
    models_dir: Path,
    reports_dir: Path,
    epochs: int = 4,
    num_drawings: int = 12,
    batch_size: int = 8,
    backbone: str = "compact_cnn",
) -> Dict[str, Any]:
    """Train & evaluate Model 3/4 (Industrial Equipment & Fire Safety Symbol Classifier + synthetic mAP)."""
    synth = generate_synthetic_industrial_training_samples(num_drawings=num_drawings, img_size=128)
    classes: List[str] = synth["symbol_classes"]
    cls_to_id = {c: idx for idx, c in enumerate(classes)}

    splits = split_by_source_drawing(synth["symbol_crops"], group_key="factory_id", fallback_key="blueprint_id")
    train_items = splits["train"]
    val_items = splits["val"] or splits["test"]
    test_items = splits["test"] or val_items

    x_train = np.stack([item["crop"] for item in train_items], axis=0)
    y_train = np.asarray([cls_to_id[item["label"]] for item in train_items], dtype=np.int32)
    x_val = np.stack([item["crop"] for item in val_items], axis=0)
    y_val = np.asarray([cls_to_id[item["label"]] for item in val_items], dtype=np.int32)
    x_test = np.stack([item["crop"] for item in test_items], axis=0)
    y_test = np.asarray([cls_to_id[item["label"]] for item in test_items], dtype=np.int32)

    model = build_symbol_classifier_cnn(input_shape=(32, 32, 3), num_classes=len(classes), backbone=backbone)
    history = model.fit(
        x_train,
        y_train,
        validation_data=(x_val, y_val),
        epochs=epochs,
        batch_size=batch_size,
        verbose=0,
    )

    probs = model.predict(x_test, verbose=0)
    preds = np.argmax(probs, axis=-1)
    cls_metrics = compute_classification_metrics(y_test, preds, classes)

    # Compute mAP@0.5 over test symbol crops (1 box per localized region)
    gt_boxes = [
        {"image_id": f"crop_{idx}", "class": classes[int(y_test[idx])], "bbox": [0, 0, 32, 32]}
        for idx in range(len(y_test))
    ]
    pred_boxes = [
        {
            "image_id": f"crop_{idx}",
            "class": classes[int(preds[idx])],
            "bbox": [0, 0, 32, 32],
            "score": float(np.max(probs[idx])),
        }
        for idx in range(len(preds))
    ]
    map_metrics = compute_detection_map(pred_boxes, gt_boxes, iou_threshold=0.50)

    eq_dir = models_dir / "equipment_detection"
    eq_dir.mkdir(parents=True, exist_ok=True)
    reports_dir.mkdir(parents=True, exist_ok=True)

    model_path = eq_dir / f"symbol_{backbone}_v1.keras"
    model.save(model_path)

    report = {
        "model_name": f"tf_keras_symbol_{backbone}",
        "framework": "tensorflow/keras",
        "tasks": ["Model 3: Industrial Equipment Detection", "Model 4: Fire Safety Symbol Detection"],
        "classes": classes,
        "train_samples": len(train_items),
        "val_samples": len(val_items),
        "test_samples": len(test_items),
        "epochs": epochs,
        "final_loss": round(float(history.history["loss"][-1]), 4),
        "classification_metrics": cls_metrics,
        "detection_map": map_metrics,
        "checkpoint_path": str(model_path),
        "trained_at": datetime.now(timezone.utc).isoformat(),
    }
    (reports_dir / "symbol_classifier_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


def run_stage7_training(
    task: str = "all",
    models_dir: Path = Path("models"),
    reports_dir: Path = Path("outputs/validation_reports"),
    epochs: int = 3,
    num_drawings: int = 12,
) -> Dict[str, Any]:
    """Run requested Stage 7 training pipeline(s) and return consolidated evaluation summary."""
    results: Dict[str, Any] = {}
    if task in {"all", "segmentation", "wall_detection", "room_segmentation"}:
        results["segmentation"] = train_structural_and_room_unet(
            models_dir=models_dir,
            reports_dir=reports_dir,
            epochs=epochs,
            num_drawings=num_drawings,
        )
    if task in {"all", "symbol_classifier", "equipment_detection", "safety_symbol_detection"}:
        results["symbol_classifier"] = train_symbol_classifier_model(
            models_dir=models_dir,
            reports_dir=reports_dir,
            epochs=epochs,
            num_drawings=num_drawings,
        )
    if task in {"all", "text_baseline", "ocr"}:
        results["text_baseline"] = train_text_classifier_baseline(
            models_dir=models_dir,
            reports_dir=reports_dir,
        )
    return {"task": task, "reports": results}
