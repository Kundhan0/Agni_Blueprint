"""Optional TensorFlow/Keras runtime inference wrapper with safe CAD/CV fallback."""

from pathlib import Path
from typing import Optional

import cv2
import numpy as np


def load_trained_keras_model(model_path: Path):
    """Load a saved `.keras` model if present; return None cleanly otherwise."""
    if not model_path.exists():
        return None
    import tensorflow as tf

    return tf.keras.models.load_model(model_path)


def predict_room_wall_mask(image_bgr: np.ndarray, model_path: Path, input_size: int = 128) -> Optional[np.ndarray]:
    """
    Run semantic segmentation inference returning integer mask (0=bg, 1=wall, 2=room)
    resized back to the original image dimensions, or None if no model checkpoint exists.
    """
    model = load_trained_keras_model(model_path)
    if model is None or image_bgr is None:
        return None
    orig_h, orig_w = image_bgr.shape[:2]
    resized = cv2.resize(image_bgr, (input_size, input_size), interpolation=cv2.INTER_AREA).astype(np.float32) / 255.0
    probs = model.predict(np.expand_dims(resized, axis=0), verbose=0)[0]
    pred_mask = np.argmax(probs, axis=-1).astype(np.uint8)
    return cv2.resize(pred_mask, (orig_w, orig_h), interpolation=cv2.INTER_NEAREST)
