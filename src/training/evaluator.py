"""Evaluation metrics suite for Industrial Blueprint AI (Section 7): Precision/Recall/F1, mAP, IoU, CER/WER, polygon & door accuracy."""

from typing import Any, Dict, List, Sequence, Tuple

import numpy as np
from shapely.geometry import Polygon


def compute_classification_metrics(
    y_true: Sequence[int],
    y_pred: Sequence[int],
    class_names: Sequence[str],
) -> Dict[str, Any]:
    """Compute macro Precision, Recall, F1, Accuracy, and per-class metrics."""
    yt = np.asarray(y_true, dtype=np.int64)
    yp = np.asarray(y_pred, dtype=np.int64)
    if yt.size == 0:
        return {"accuracy": 0.0, "macro_precision": 0.0, "macro_recall": 0.0, "macro_f1": 0.0, "per_class": {}}

    per_class: Dict[str, Dict[str, float]] = {}
    precisions: List[float] = []
    recalls: List[float] = []
    f1s: List[float] = []

    for idx, cls_name in enumerate(class_names):
        tp = int(np.sum((yt == idx) & (yp == idx)))
        fp = int(np.sum((yt != idx) & (yp == idx)))
        fn = int(np.sum((yt == idx) & (yp != idx)))
        prec = tp / (tp + fp) if (tp + fp) > 0 else 0.0
        rec = tp / (tp + fn) if (tp + fn) > 0 else 0.0
        f1 = (2 * prec * rec / (prec + rec)) if (prec + rec) > 0 else 0.0
        per_class[cls_name] = {
            "precision": round(prec, 4),
            "recall": round(rec, 4),
            "f1_score": round(f1, 4),
            "support": int(np.sum(yt == idx)),
        }
        if np.sum(yt == idx) > 0 or np.sum(yp == idx) > 0:
            precisions.append(prec)
            recalls.append(rec)
            f1s.append(f1)

    return {
        "accuracy": round(float(np.mean(yt == yp)), 4),
        "macro_precision": round(float(np.mean(precisions)) if precisions else 0.0, 4),
        "macro_recall": round(float(np.mean(recalls)) if recalls else 0.0, 4),
        "macro_f1": round(float(np.mean(f1s)) if f1s else 0.0, 4),
        "per_class": per_class,
    }


def compute_segmentation_iou(
    y_true: np.ndarray,
    y_pred: np.ndarray,
    class_names: Sequence[str] = ("background", "wall", "room"),
) -> Dict[str, Any]:
    """Compute pixel accuracy and per-class / mean IoU for semantic segmentation masks."""
    yt = np.asarray(y_true, dtype=np.int32)
    yp = np.asarray(y_pred, dtype=np.int32)
    if yt.size == 0:
        return {"pixel_accuracy": 0.0, "mean_iou": 0.0, "iou_per_class": {}}

    iou_per_class: Dict[str, float] = {}
    ious: List[float] = []
    for idx, cls_name in enumerate(class_names):
        inter = int(np.sum((yt == idx) & (yp == idx)))
        union = int(np.sum((yt == idx) | (yp == idx)))
        iou = (inter / union) if union > 0 else 1.0
        iou_per_class[cls_name] = round(float(iou), 4)
        if union > 0:
            ious.append(iou)

    return {
        "pixel_accuracy": round(float(np.mean(yt == yp)), 4),
        "mean_iou": round(float(np.mean(ious)) if ious else 0.0, 4),
        "iou_per_class": iou_per_class,
    }


def _bbox_iou(box_a: Sequence[float], box_b: Sequence[float]) -> float:
    ax1, ay1, ax2, ay2 = box_a
    bx1, by1, bx2, by2 = box_b
    ix1, iy1 = max(ax1, bx1), max(ay1, by1)
    ix2, iy2 = min(ax2, bx2), min(ay2, by2)
    inter = max(0.0, ix2 - ix1) * max(0.0, iy2 - iy1)
    if inter <= 0.0:
        return 0.0
    area_a = max(0.0, ax2 - ax1) * max(0.0, ay2 - ay1)
    area_b = max(0.0, bx2 - bx1) * max(0.0, by2 - by1)
    union = area_a + area_b - inter
    return inter / union if union > 0 else 0.0


def compute_detection_map(
    predictions: List[Dict[str, Any]],
    ground_truths: List[Dict[str, Any]],
    iou_threshold: float = 0.50,
) -> Dict[str, Any]:
    """
    Compute per-class AP and mAP@iou_threshold across lists of
    {'image_id': str, 'class': str, 'bbox': [x1,y1,x2,y2], 'score': float}.
    """
    classes = sorted({g["class"] for g in ground_truths} | {p["class"] for p in predictions})
    ap_by_class: Dict[str, float] = {}

    for cls_name in classes:
        cls_preds = sorted([p for p in predictions if p["class"] == cls_name], key=lambda x: -float(x.get("score", 1.0)))
        cls_gts = [g for g in ground_truths if g["class"] == cls_name]
        if not cls_gts:
            ap_by_class[cls_name] = 0.0
            continue

        matched = set()
        tp = np.zeros(len(cls_preds), dtype=np.float32)
        fp = np.zeros(len(cls_preds), dtype=np.float32)

        for idx, pred in enumerate(cls_preds):
            best_iou = 0.0
            best_gt_idx = -1
            for g_idx, gt in enumerate(cls_gts):
                if gt["image_id"] != pred["image_id"] or g_idx in matched:
                    continue
                iou = _bbox_iou(pred["bbox"], gt["bbox"])
                if iou > best_iou:
                    best_iou = iou
                    best_gt_idx = g_idx
            if best_iou >= iou_threshold and best_gt_idx >= 0:
                tp[idx] = 1.0
                matched.add(best_gt_idx)
            else:
                fp[idx] = 1.0

        cum_tp = np.cumsum(tp)
        cum_fp = np.cumsum(fp)
        recalls = cum_tp / len(cls_gts)
        precisions = cum_tp / np.maximum(1.0, cum_tp + cum_fp)

        # Standard all-point interpolated AP
        mrec = np.concatenate(([0.0], recalls, [1.0]))
        mpre = np.concatenate(([0.0], precisions, [0.0]))
        for i in range(mpre.size - 1, 0, -1):
            mpre[i - 1] = max(mpre[i - 1], mpre[i])
        idx_change = np.where(mrec[1:] != mrec[:-1])[0]
        ap = float(np.sum((mrec[idx_change + 1] - mrec[idx_change]) * mpre[idx_change + 1]))
        ap_by_class[cls_name] = round(ap, 4)

    mean_ap = float(np.mean(list(ap_by_class.values()))) if ap_by_class else 0.0
    return {"iou_threshold": iou_threshold, "map": round(mean_ap, 4), "ap_per_class": ap_by_class}


def _levenshtein(a: Sequence[Any], b: Sequence[Any]) -> int:
    dp = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        new_dp = [i]
        for j, cb in enumerate(b, 1):
            cost = 0 if ca == cb else 1
            new_dp.append(min(new_dp[-1] + 1, dp[j] + 1, dp[j - 1] + cost))
        dp = new_dp
    return dp[-1]


def compute_cer_wer(references: Sequence[str], hypotheses: Sequence[str]) -> Dict[str, float]:
    """Compute OCR Character Error Rate (CER) and Word Error Rate (WER)."""
    total_chars = 0
    char_edits = 0
    total_words = 0
    word_edits = 0
    for ref, hyp in zip(references, hypotheses):
        r_str = (ref or "").strip()
        h_str = (hyp or "").strip()
        total_chars += max(1, len(r_str))
        char_edits += _levenshtein(r_str, h_str)
        r_words = r_str.split()
        h_words = h_str.split()
        total_words += max(1, len(r_words))
        word_edits += _levenshtein(r_words, h_words)
    return {
        "cer": round(char_edits / max(1, total_chars), 4),
        "wer": round(word_edits / max(1, total_words), 4),
    }


def compute_room_polygon_and_door_accuracy(
    pred_rooms: List[Polygon],
    gt_rooms: List[Polygon],
    pred_door_links: Sequence[Tuple[str, ...]],
    gt_door_links: Sequence[Tuple[str, ...]],
    iou_threshold: float = 0.50,
) -> Dict[str, float]:
    """Evaluate Room Polygon F1 / mean IoU and Door-to-Room Association accuracy."""
    matched_gt = set()
    matched_ious: List[float] = []
    for pr in pred_rooms:
        best_iou = 0.0
        best_idx = -1
        for g_idx, gr in enumerate(gt_rooms):
            if g_idx in matched_gt:
                continue
            inter = pr.intersection(gr).area
            union = pr.union(gr).area
            iou = inter / union if union > 0 else 0.0
            if iou > best_iou:
                best_iou = iou
                best_idx = g_idx
        if best_iou >= iou_threshold and best_idx >= 0:
            matched_gt.add(best_idx)
            matched_ious.append(best_iou)

    tp = len(matched_gt)
    prec = tp / len(pred_rooms) if pred_rooms else 0.0
    rec = tp / len(gt_rooms) if gt_rooms else 0.0
    poly_f1 = (2 * prec * rec / (prec + rec)) if (prec + rec) > 0 else 0.0

    gt_link_sets = {tuple(sorted(x)) for x in gt_door_links}
    pred_link_sets = {tuple(sorted(x)) for x in pred_door_links}
    door_acc = len(gt_link_sets & pred_link_sets) / max(1, len(gt_link_sets)) if gt_link_sets else 1.0

    return {
        "room_polygon_accuracy": round(poly_f1, 4),
        "room_mean_matched_iou": round(float(np.mean(matched_ious)) if matched_ious else 0.0, 4),
        "door_to_room_association_accuracy": round(door_acc, 4),
    }
