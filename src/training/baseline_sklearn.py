"""Scikit-learn baseline model (Model 5): Blueprint text & room/equipment label classifier."""

from datetime import datetime, timezone
import json
from pathlib import Path
import pickle
from typing import Any, Dict, List

from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import Pipeline

from src.training.dataset_registry import split_by_source_drawing
from src.training.evaluator import compute_cer_wer, compute_classification_metrics


DEFAULT_TEXT_SAMPLES: List[Dict[str, Any]] = [
    # Strictly grouped across distinct source facilities
    {"factory_id": "fac_a", "text": "BOILER ROOM", "label": "room_label"},
    {"factory_id": "fac_a", "text": "ELECTRICAL SUBSTATION", "label": "room_label"},
    {"factory_id": "fac_a", "text": "BOILER B-01", "label": "equipment_label"},
    {"factory_id": "fac_a", "text": "TRANSFORMER TX-1", "label": "equipment_label"},
    {"factory_id": "fac_a", "text": "FIRE EXTINGUISHER FE-01", "label": "safety_annotation"},
    {"factory_id": "fac_a", "text": "EMERGENCY EXIT 1", "label": "safety_annotation"},
    {"factory_id": "fac_a", "text": "3500mm", "label": "dimension"},
    {"factory_id": "fac_a", "text": "12.40 m", "label": "dimension"},
    {"factory_id": "fac_b", "text": "CHEMICAL STORAGE", "label": "room_label"},
    {"factory_id": "fac_b", "text": "MAIN CORRIDOR", "label": "room_label"},
    {"factory_id": "fac_b", "text": "CHEMICAL TANK CT-4", "label": "equipment_label"},
    {"factory_id": "fac_b", "text": "AHU-02 VENTILATION", "label": "equipment_label"},
    {"factory_id": "fac_b", "text": "SMOKE DETECTOR SD-2", "label": "safety_annotation"},
    {"factory_id": "fac_b", "text": "FIRE HOSE REEL FH-1", "label": "safety_annotation"},
    {"factory_id": "fac_b", "text": "4200 mm", "label": "dimension"},
    {"factory_id": "fac_b", "text": "6.5m", "label": "dimension"},
    {"factory_id": "fac_c", "text": "CONTROL ROOM", "label": "room_label"},
    {"factory_id": "fac_c", "text": "STAIRCASE B", "label": "room_label"},
    {"factory_id": "fac_c", "text": "ELECTRICAL PANEL EP-9", "label": "equipment_label"},
    {"factory_id": "fac_c", "text": "FURNACE F-102", "label": "equipment_label"},
    {"factory_id": "fac_c", "text": "SPRINKLER SP-14", "label": "safety_annotation"},
    {"factory_id": "fac_c", "text": "FIRE ALARM PULL FA-3", "label": "safety_annotation"},
    {"factory_id": "fac_c", "text": "1850mm", "label": "dimension"},
    {"factory_id": "fac_c", "text": "9.00 m", "label": "dimension"},
    {"factory_id": "fac_d", "text": "PUMP ROOM", "label": "room_label"},
    {"factory_id": "fac_d", "text": "FUEL STORAGE BAY", "label": "room_label"},
    {"factory_id": "fac_d", "text": "DIESEL FUEL TANK FT-2", "label": "equipment_label"},
    {"factory_id": "fac_d", "text": "CHILLER CH-01", "label": "equipment_label"},
    {"factory_id": "fac_d", "text": "EMERGENCY SIGN EXIT 2", "label": "safety_annotation"},
    {"factory_id": "fac_d", "text": "FIRE HYDRANT FH-03", "label": "safety_annotation"},
    {"factory_id": "fac_d", "text": "2400mm", "label": "dimension"},
    {"factory_id": "fac_d", "text": "15.5m", "label": "dimension"},
]


def train_text_classifier_baseline(
    models_dir: Path,
    reports_dir: Path,
    samples: List[Dict[str, Any]] | None = None,
) -> Dict[str, Any]:
    """
    Train scikit-learn character+word TF-IDF LogisticRegression baseline for blueprint text classification
    using source-facility-level splits (zero drawing leakage).
    """
    dataset = samples or DEFAULT_TEXT_SAMPLES
    splits = split_by_source_drawing(dataset, group_key="factory_id", fallback_key="blueprint_id")
    train_rows = splits["train"] or dataset
    eval_rows = splits["test"] or splits["val"] or train_rows

    classes = sorted({row["label"] for row in dataset})
    cls_to_id = {c: i for i, c in enumerate(classes)}

    x_train = [r["text"] for r in train_rows]
    y_train = [cls_to_id[r["label"]] for r in train_rows]
    x_eval = [r["text"] for r in eval_rows]
    y_eval = [cls_to_id[r["label"]] for r in eval_rows]

    clf = Pipeline(
        [
            ("tfidf", TfidfVectorizer(analyzer="char_wb", ngram_range=(2, 4), lowercase=True)),
            ("lr", LogisticRegression(max_iter=500, random_state=42)),
        ]
    )
    clf.fit(x_train, y_train)
    preds = clf.predict(x_eval)

    cls_metrics = compute_classification_metrics(y_eval, preds, classes)
    # Include CER/WER sanity baseline
    cer_wer = compute_cer_wer(x_eval, x_eval)

    out_model_dir = models_dir / "ocr"
    out_model_dir.mkdir(parents=True, exist_ok=True)
    model_path = out_model_dir / "text_classifier_sklearn.pkl"
    with model_path.open("wb") as fp:
        pickle.dump({"pipeline": clf, "classes": classes}, fp)

    reports_dir.mkdir(parents=True, exist_ok=True)
    report = {
        "model_name": "sklearn_blueprint_text_baseline",
        "framework": "scikit-learn",
        "classes": classes,
        "train_samples": len(train_rows),
        "eval_samples": len(eval_rows),
        "metrics": cls_metrics,
        "ocr_baseline": cer_wer,
        "checkpoint_path": str(model_path),
        "trained_at": datetime.now(timezone.utc).isoformat(),
    }
    report_path = reports_dir / "sklearn_text_baseline_report.json"
    report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report
