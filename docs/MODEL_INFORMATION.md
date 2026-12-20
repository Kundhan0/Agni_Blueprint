# Model Information

## Production / Baseline Models
1. **OCR Engine:** `RapidOCREngine` (`rapidocr-onnxruntime>=1.4.0`, requires Python 3.6–3.12).
2. **Text Classifier Baseline:**
   - **File:** `models/ocr/text_classifier_sklearn.pkl`
   - **Purpose:** Classifies extracted blueprint text labels into structural/room/equipment categories.
   - **Evaluation Report:** `outputs/validation_reports/sklearn_text_baseline_report.json` (generated locally during Stage 7).
3. **Deep Learning Models (Stage 7):**
   - **Architectures:** TensorFlow/Keras U-Net (wall/room segmentation) and Symbol CNN (`src/training/tf_models.py`, `src/segmentation/tf_inference.py`).
   - **Note:** No large `.h5`/`.keras` weights are committed; training pipelines are triggered via `src/training/train_pipeline.py` or `/api/training`.

## Known Limitations
- `rapidocr-onnxruntime>=1.4.0` requires Python `<3.13` (Python 3.12 is recommended).
- Stage 9 safety zone outputs are screening-only (`certified_fire_plan=False`) and require confirmed drawing units and human verification.
