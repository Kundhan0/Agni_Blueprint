"""Stage 7 tests: Dataset provenance, source-level splitting, annotation export, metrics, sklearn baseline, and TensorFlow training."""

from io import StringIO
from pathlib import Path
import ezdxf
import numpy as np
from shapely.geometry import box

from src.segmentation import predict_room_wall_mask
from src.training import (
    compute_cer_wer,
    compute_detection_map,
    compute_room_polygon_and_door_accuracy,
    compute_segmentation_iou,
    export_verified_blueprints_dataset,
    run_stage7_training,
    split_by_source_drawing,
    write_annotation_configs,
)


def test_stage7_dataset_registry_split_and_annotation_exports(client, tmp_path):
    # 1. Strict source-drawing split guarantees zero facility overlap across train/val/test
    records = [
        {"factory_id": f"fac_{i}", "blueprint_id": f"bp_{i}", "crop_id": c}
        for i in range(10)
        for c in range(3)
    ]
    splits = split_by_source_drawing(records, group_key="factory_id")
    train_facs = {r["factory_id"] for r in splits["train"]}
    val_facs = {r["factory_id"] for r in splits["val"]}
    test_facs = {r["factory_id"] for r in splits["test"]}
    assert train_facs and val_facs and test_facs
    assert train_facs.isdisjoint(val_facs)
    assert train_facs.isdisjoint(test_facs)
    assert val_facs.isdisjoint(test_facs)

    # 2. Annotation configs generated cleanly (Label Studio XML, CVAT JSON, guidelines MD)
    cfg = write_annotation_configs(tmp_path / "annotations")
    assert Path(cfg["label_studio_xml"]).exists()
    assert "fire_extinguisher" in Path(cfg["label_studio_xml"]).read_text(encoding="utf-8")
    assert Path(cfg["cvat_labels_json"]).exists()
    assert Path(cfg["guidelines_md"]).exists()

    # 3. API dataset provenance endpoint
    ds_res = client.get("/api/training/datasets")
    assert ds_res.status_code == 200
    ds_ids = {d["dataset_id"] for d in ds_res.json()["datasets"]}
    assert {"cubicasa5k", "floorplancad", "industrial_custom_verified"}.issubset(ds_ids)

    # 4. Verified blueprint export to COCO + mask PNGs
    doc = ezdxf.new("R2010")
    doc.header["$INSUNITS"] = 6
    msp = doc.modelspace()
    for p1, p2 in [((0, 0), (12, 0)), ((12, 0), (12, 8)), ((12, 8), (0, 8)), ((0, 8), (0, 0))]:
        msp.add_line(p1, p2, dxfattribs={"layer": "WALL"})
    msp.add_text("BOILER ROOM", dxfattribs={"layer": "ROOM_LABEL", "insert": (6, 4)})
    msp.add_text("BOILER B-1", dxfattribs={"layer": "EQUIPMENT", "insert": (4, 4)})
    buf = StringIO()
    doc.write(buf)

    up = client.post(
        "/api/blueprints/upload",
        files={"file": ("train_export.dxf", buf.getvalue().encode("utf-8"), "application/dxf")},
        data={"factory_id": "fac_train_01", "floor_id": "f1"},
    )
    bp_id = up.json()["blueprint_id"]
    assert client.post(f"/api/blueprints/{bp_id}/process").status_code == 200
    assert (
        client.patch(
            f"/api/blueprints/{bp_id}/corrections",
            json={
                "editor_id": "reviewer",
                "corrections": [{"target_type": "blueprint", "target_id": bp_id, "action": "verify", "payload": {}}],
                "mark_blueprint_verified": True,
            },
        ).status_code
        == 200
    )

    exp_res = client.post("/api/training/export-verified", json={"include_pending": False})
    assert exp_res.status_code == 200
    exp_data = exp_res.json()
    assert exp_data["exported_drawings"] >= 1
    assert Path(exp_data["coco_json_path"]).exists()


def test_stage7_evaluator_metrics():
    # Segmentation IoU
    yt = np.array([[0, 1, 2], [0, 1, 2]])
    yp = np.array([[0, 1, 2], [0, 1, 0]])
    seg = compute_segmentation_iou(yt, yp)
    assert seg["iou_per_class"]["wall"] == 1.0
    assert 0.4 < seg["mean_iou"] < 1.0

    # Detection mAP@0.5
    gts = [{"image_id": "im1", "class": "boiler", "bbox": [10, 10, 40, 40]}]
    preds = [{"image_id": "im1", "class": "boiler", "bbox": [11, 11, 41, 41], "score": 0.92}]
    dm = compute_detection_map(preds, gts, iou_threshold=0.5)
    assert dm["map"] == 1.0

    # OCR CER / WER
    cw = compute_cer_wer(["BOILER ROOM"], ["BOILER ROON"])
    assert 0.0 < cw["cer"] < 0.2
    assert cw["wer"] == 0.5

    # Room polygon & door-to-room association accuracy
    poly_acc = compute_room_polygon_and_door_accuracy(
        pred_rooms=[box(0, 0, 10, 10)],
        gt_rooms=[box(0, 0, 10, 10)],
        pred_door_links=[("room_1", "room_2")],
        gt_door_links=[("room_1", "room_2")],
    )
    assert poly_acc["room_polygon_accuracy"] == 1.0
    assert poly_acc["door_to_room_association_accuracy"] == 1.0


def test_stage7_tensorflow_and_sklearn_training_end_to_end(client, tmp_path):
    summary = run_stage7_training(
        task="all",
        models_dir=tmp_path / "models",
        reports_dir=tmp_path / "reports",
        epochs=2,
        num_drawings=9,
    )
    reports = summary["reports"]

    # Model 1/2: TensorFlow U-Net checkpoint & IoU metrics
    seg_rep = reports["segmentation"]
    seg_ckpt = Path(seg_rep["checkpoint_path"])
    assert seg_ckpt.exists()
    assert seg_rep["metrics"]["pixel_accuracy"] > 0.0

    # Inference wrapper loads saved .keras U-Net cleanly
    dummy_img = np.full((128, 128, 3), 240, dtype=np.uint8)
    pred_mask = predict_room_wall_mask(dummy_img, seg_ckpt, input_size=128)
    assert pred_mask is not None and pred_mask.shape == (128, 128)

    # Model 3/4: TensorFlow Symbol Classifier & mAP
    sym_rep = reports["symbol_classifier"]
    assert Path(sym_rep["checkpoint_path"]).exists()
    assert "macro_f1" in sym_rep["classification_metrics"]
    assert "map" in sym_rep["detection_map"]

    # Model 5: Scikit-learn Text Classification Baseline
    txt_rep = reports["text_baseline"]
    assert Path(txt_rep["checkpoint_path"]).exists()
    assert txt_rep["metrics"]["macro_f1"] >= 0.5

    # Verify API endpoints for training baseline & listing models work cleanly
    api_train = client.post("/api/training/train", json={"task": "text_baseline", "epochs": 1, "num_drawings": 6})
    assert api_train.status_code == 200
    assert "text_baseline" in api_train.json()["reports"]

    models_res = client.get("/api/training/models")
    assert models_res.status_code == 200
    assert len(models_res.json()["evaluation_reports"]) >= 1
