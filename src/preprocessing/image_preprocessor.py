"""OpenCV blueprint preprocessing: rotation/deskew, contrast enhancement, denoising, and boundary detection."""

from dataclasses import dataclass
import math
from pathlib import Path
from typing import Dict, List, Optional
import cv2
import numpy as np


@dataclass
class PreprocessingResult:
    cleaned_image_path: Path
    width: int
    height: int
    skew_angle_deg: float
    rotation_applied: bool
    drawing_bbox: Optional[List[int]]  # [x, y, w, h]
    metrics: Dict[str, object]


def estimate_skew_angle(gray: np.ndarray) -> float:
    """
    Estimate small rotational skew (-12 to +12 degrees) from dominant architectural lines.
    Returns 0.0 when no reliable dominant skew is found.
    """
    edges = cv2.Canny(gray, 50, 150, apertureSize=3)
    min_len = max(40, int(min(gray.shape[:2]) * 0.06))
    lines = cv2.HoughLinesP(edges, 1, np.pi / 180.0, threshold=80, minLineLength=min_len, maxLineGap=15)
    if lines is None or len(lines) == 0:
        return 0.0

    angles: List[float] = []
    weights: List[float] = []
    for line in lines.reshape(-1, 4):
        x1, y1, x2, y2 = line
        dx = float(x2 - x1)
        dy = float(y2 - y1)
        length = math.hypot(dx, dy)
        if length < min_len:
            continue
        angle = math.degrees(math.atan2(dy, dx))
        # Fold angle onto nearest 90-degree axis so both horizontal and vertical walls contribute
        while angle <= -45.0:
            angle += 90.0
        while angle > 45.0:
            angle -= 90.0
        if -12.0 <= angle <= 12.0:
            angles.append(angle)
            weights.append(length)

    if len(angles) < 3:
        return 0.0

    # Weighted median-like estimate using sorted angles
    paired = sorted(zip(angles, weights), key=lambda x: x[0])
    total_w = sum(w for _, w in paired)
    cum = 0.0
    median_angle = 0.0
    for ang, w in paired:
        cum += w
        if cum >= total_w * 0.5:
            median_angle = ang
            break
    return round(float(median_angle), 3)


def _rotate_image_white_bg(image: np.ndarray, angle_deg: float) -> np.ndarray:
    h, w = image.shape[:2]
    center = (w / 2.0, h / 2.0)
    mat = cv2.getRotationMatrix2D(center, angle_deg, 1.0)
    cos = abs(mat[0, 0])
    sin = abs(mat[0, 1])
    new_w = int((h * sin) + (w * cos))
    new_h = int((h * cos) + (w * sin))
    mat[0, 2] += (new_w / 2.0) - center[0]
    mat[1, 2] += (new_h / 2.0) - center[1]
    border_val = 255 if image.ndim == 2 else (255, 255, 255)
    return cv2.warpAffine(image, mat, (new_w, new_h), flags=cv2.INTER_CUBIC, borderValue=border_val)


def detect_drawing_boundary(binary_inv: np.ndarray) -> Optional[List[int]]:
    """Detect bounding box [x, y, w, h] of the main blueprint content area."""
    kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (5, 5))
    dilated = cv2.dilate(binary_inv, kernel, iterations=2)
    contours, _ = cv2.findContours(dilated, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not contours:
        return None

    img_h, img_w = binary_inv.shape[:2]
    min_area = (img_w * img_h) * 0.005
    xs, ys, x2s, y2s = [], [], [], []
    for cnt in contours:
        x, y, w, h = cv2.boundingRect(cnt)
        if w * h >= min_area:
            xs.append(x)
            ys.append(y)
            x2s.append(x + w)
            y2s.append(y + h)

    if not xs:
        x, y, w, h = cv2.boundingRect(cv2.findNonZero(binary_inv)) if cv2.countNonZero(binary_inv) > 0 else (0, 0, img_w, img_h)
        return [int(x), int(y), int(w), int(h)]

    bx = min(xs)
    by = min(ys)
    bw = max(x2s) - bx
    bh = max(y2s) - by
    return [int(bx), int(by), int(bw), int(bh)]


def preprocess_blueprint_image(
    rendered_image_path: Path,
    cleaned_output_path: Path,
    deskew: bool = True,
) -> PreprocessingResult:
    """
    Run non-destructive OpenCV preprocessing on a rendered working image:
    1. Grayscale conversion
    2. Optional deskew for small skew angles (0.35 <= |angle| <= 12 deg)
    3. Edge-preserving denoising (bilateral filter)
    4. Contrast enhancement (CLAHE)
    5. Morphological speckle cleanup + cleaned grayscale export
    6. Drawing boundary bounding-box detection
    """
    img = cv2.imread(str(rendered_image_path), cv2.IMREAD_COLOR)
    if img is None:
        raise ValueError(f"Failed to read working image for preprocessing: {rendered_image_path}")

    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)

    # Normalize dark-background / cyanotype blueprints (white lines on dark blue/black background)
    # by suppressing background grid/watermark below the 88th percentile and mapping bright linework to dark ink.
    mean_luminance = float(np.mean(gray))
    inverted_input = False
    if mean_luminance < 120.0:
        inverted_input = True
        p88 = float(np.percentile(gray, 88))
        lo = min(210.0, max(p88 + 20.0, mean_luminance + 45.0))
        hi = 238.0
        if hi - lo < 25.0:
            gray = cv2.bitwise_not(gray)
        else:
            norm = np.clip((gray.astype(np.float32) - lo) / (hi - lo), 0.0, 1.0)
            gray = ((1.0 - norm) * 255.0).astype(np.uint8)

    skew_angle = estimate_skew_angle(gray) if deskew else 0.0
    rotation_applied = False
    if deskew and 0.35 <= abs(skew_angle) <= 12.0:
        gray = _rotate_image_white_bg(gray, skew_angle)
        rotation_applied = True

    # Edge-preserving denoise
    denoised = cv2.bilateralFilter(gray, d=5, sigmaColor=40, sigmaSpace=40)

    # Local contrast enhancement (skip aggressive CLAHE on already high-contrast inverted cyanotypes)
    if inverted_input:
        enhanced = denoised
    else:
        clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
        enhanced = clahe.apply(denoised)

    # Binary inverse mask for boundary detection & speckle stats
    binary_inv = cv2.adaptiveThreshold(
        enhanced,
        255,
        cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
        cv2.THRESH_BINARY_INV,
        25,
        10,
    )
    # Remove 1-2px isolated noise specks in mask
    open_kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (2, 2))
    binary_clean_inv = cv2.morphologyEx(binary_inv, cv2.MORPH_OPEN, open_kernel)

    drawing_bbox = detect_drawing_boundary(binary_clean_inv)

    cleaned_output_path.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(cleaned_output_path), enhanced)

    out_h, out_w = enhanced.shape[:2]
    foreground_ratio = round(float(cv2.countNonZero(binary_clean_inv)) / max(1, out_w * out_h), 5)

    return PreprocessingResult(
        cleaned_image_path=cleaned_output_path,
        width=int(out_w),
        height=int(out_h),
        skew_angle_deg=float(skew_angle),
        rotation_applied=rotation_applied,
        drawing_bbox=drawing_bbox,
        metrics={
            "mean_input_luminance": round(mean_luminance, 2),
            "inverted_dark_background": inverted_input,
            "skew_angle_deg": float(skew_angle),
            "rotation_applied": rotation_applied,
            "foreground_ink_ratio": foreground_ratio,
            "drawing_bbox": drawing_bbox,
        },
    )
