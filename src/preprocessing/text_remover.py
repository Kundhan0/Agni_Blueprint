"""Non-destructive removal of detected text annotations from working cleaned blueprint images."""

from pathlib import Path
from typing import Any, Dict, List
import cv2
import numpy as np


def remove_text_from_cleaned_image(
    cleaned_image_path: Path,
    text_items: List[Dict[str, Any]],
    output_path: Path,
) -> Path:
    """
    Erase background text strokes inside OCR bounding boxes on the working image
    using local surrounding background intensity (never white rectangular patches)
    while preserving dominant structural horizontal/vertical wall lines.
    """
    img = cv2.imread(str(cleaned_image_path), cv2.IMREAD_GRAYSCALE)
    if img is None:
        return cleaned_image_path

    if not text_items:
        cv2.imwrite(str(output_path), img)
        return output_path

    h, w = img.shape[:2]

    # Identify dominant structural wall lines (>=7% of min dim) so text removal never breaks walls
    binary_inv = cv2.adaptiveThreshold(
        img, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY_INV, 25, 12
    )
    k_len = max(32, int(min(h, w) * 0.07))
    horiz = cv2.morphologyEx(binary_inv, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (k_len, 1)))
    vert = cv2.morphologyEx(binary_inv, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (1, k_len)))
    wall_protect = cv2.dilate(cv2.bitwise_or(horiz, vert), cv2.getStructuringElement(cv2.MORPH_RECT, (3, 3)))

    cleaned = img.copy()
    dilate_k = cv2.getStructuringElement(cv2.MORPH_RECT, (3, 3))

    for txt in text_items:
        bbox = txt.get("bbox")
        if not bbox or len(bbox) != 4:
            continue
        x0, y0, x1, y1 = [int(round(v)) for v in bbox]
        pad = 3
        x0 = max(0, x0 - pad)
        y0 = max(0, y0 - pad)
        x1 = min(w, x1 + pad)
        y1 = min(h, y1 + pad)
        if x1 <= x0 or y1 <= y0:
            continue

        # Estimate local background brightness from the 4px ring just outside the text box
        rx0, ry0 = max(0, x0 - 4), max(0, y0 - 4)
        rx1, ry1 = min(w, x1 + 4), min(h, y1 + 4)
        ring_samples = []
        if y0 > ry0:
            ring_samples.append(img[ry0:y0, rx0:rx1].ravel())
        if ry1 > y1:
            ring_samples.append(img[y1:ry1, rx0:rx1].ravel())
        if x0 > rx0:
            ring_samples.append(img[y0:y1, rx0:x0].ravel())
        if rx1 > x1:
            ring_samples.append(img[y0:y1, x1:rx1].ravel())

        if ring_samples:
            ring_vals = np.concatenate(ring_samples)
            local_bg = int(np.percentile(ring_vals, 75)) if ring_vals.size > 0 else 255
        else:
            local_bg = 255

        patch = img[y0:y1, x0:x1]
        prot = wall_protect[y0:y1, x0:x1]

        # Erase only pixels noticeably darker than local background (text strokes, not grid/paper)
        stroke_thresh = max(140, local_bg - 26)
        stroke_mask = ((patch < stroke_thresh) & (prot == 0)).astype(np.uint8) * 255
        stroke_mask = cv2.dilate(stroke_mask, dilate_k)
        stroke_mask = cv2.bitwise_and(stroke_mask, cv2.bitwise_not(prot))

        if cv2.countNonZero(stroke_mask) > 0:
            out_patch = cleaned[y0:y1, x0:x1]
            out_patch[stroke_mask > 0] = local_bg

    output_path.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(output_path), cleaned)
    return output_path
