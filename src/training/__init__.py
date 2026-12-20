"""Stage 7 dataset management, annotation templates, evaluation metrics, and TensorFlow training pipelines."""

from src.training.annotation_pipeline import write_annotation_configs
from src.training.baseline_sklearn import train_text_classifier_baseline
from src.training.dataset_exporter import (
    export_verified_blueprints_dataset,
    generate_synthetic_industrial_training_samples,
)
from src.training.dataset_registry import PUBLIC_BENCHMARK_CATALOG, split_by_source_drawing
from src.training.evaluator import (
    compute_cer_wer,
    compute_classification_metrics,
    compute_detection_map,
    compute_room_polygon_and_door_accuracy,
    compute_segmentation_iou,
)
from src.training.train_pipeline import (
    run_stage7_training,
    train_structural_and_room_unet,
    train_symbol_classifier_model,
)

__all__ = [
    "PUBLIC_BENCHMARK_CATALOG",
    "compute_cer_wer",
    "compute_classification_metrics",
    "compute_detection_map",
    "compute_room_polygon_and_door_accuracy",
    "compute_segmentation_iou",
    "export_verified_blueprints_dataset",
    "generate_synthetic_industrial_training_samples",
    "run_stage7_training",
    "split_by_source_drawing",
    "train_structural_and_room_unet",
    "train_symbol_classifier_model",
    "train_text_classifier_baseline",
    "write_annotation_configs",
]
