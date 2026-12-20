"""Stage 3 tests: OCR classification, spatial text-to-room association, vector & CV structural geometry."""

from io import StringIO
from typing import List

import cv2
import ezdxf
import numpy as np
import pymupdf

from api.dependencies import get_pipeline_service
from src.blueprint_pipeline import BlueprintPipelineService
from src.events.bus import BlueprintEventBus
from src.ocr.ocr_engine import BaseOCREngine, OCRDetection
from src.storage.object_store import LocalObjectStore


class _StubOCREngine(BaseOCREngine):
    name = "stub_ocr"

    def extract_text(self, _image_path, page_number: int = 1) -> List[OCRDetection]:
        return [
            OCRDetection(
                page_number=page_number,
                raw_text="ELECTRICAL ROOM",
                confidence=0.94,
                bbox=[110.0, 220.0, 280.0, 250.0],
                position=[195.0, 235.0],
                extraction_method="ocr_stub",
            ),
            OCRDetection(
                page_number=page_number,
                raw_text="PUMP-02?",
                confidence=0.52,
                bbox=[480.0, 220.0, 590.0, 250.0],
                position=[535.0, 235.0],
                extraction_method="ocr_stub",
            ),
        ]


def _make_two_room_dxf() -> bytes:
    doc = ezdxf.new("R2010")
    doc.header["$INSUNITS"] = 6  # metres
    msp = doc.modelspace()
    # Two adjacent 10x10 rooms sharing a wall at x=10
    msp.add_line((0, 0), (20, 0), dxfattribs={"layer": "ROOM_BOUNDARY"})
    msp.add_line((20, 0), (20, 10), dxfattribs={"layer": "ROOM_BOUNDARY"})
    msp.add_line((20, 10), (0, 10), dxfattribs={"layer": "ROOM_BOUNDARY"})
    msp.add_line((0, 10), (0, 0), dxfattribs={"layer": "ROOM_BOUNDARY"})
    msp.add_line((10, 0), (10, 10), dxfattribs={"layer": "ROOM_BOUNDARY"})

    # Regular door & emergency exit
    msp.add_line((10, 4), (10, 6), dxfattribs={"layer": "DOOR"})
    msp.add_line((19, 4), (20, 6), dxfattribs={"layer": "EXIT"})

    # Labels
    msp.add_text("BOILER ROOM", dxfattribs={"layer": "ROOM_LABEL", "insert": (5, 5)})
    msp.add_text("CHEMICAL STORAGE", dxfattribs={"layer": "ROOM_LABEL", "insert": (15, 5)})
    msp.add_text("T-101", dxfattribs={"layer": "EQUIP_LABEL", "insert": (15, 8)})
    msp.add_text("FIRE EXTINGUISHER", dxfattribs={"layer": "SAFETY_LABEL", "insert": (2, 2)})
    msp.add_text("10.0 m", dxfattribs={"layer": "DIM", "insert": (5, 11)})

    buf = StringIO()
    doc.write(buf)
    return buf.getvalue().encode("utf-8")


def _make_two_room_raster_png() -> bytes:
    canvas = np.full((500, 700, 3), 255, dtype=np.uint8)
    # Outer thick walls + central dividing wall
    cv2.rectangle(canvas, (60, 60), (640, 440), (0, 0, 0), 8)
    cv2.line(canvas, (350, 60), (350, 440), (0, 0, 0), 8)
    ok, buf = cv2.imencode(".png", canvas)
    assert ok
    return buf.tobytes()


def test_stage3_dxf_room_polygonization_doors_and_text_association(client):
    dxf_bytes = _make_two_room_dxf()
    up = client.post(
        "/api/blueprints/upload",
        files={"file": ("two_rooms.dxf", dxf_bytes, "application/dxf")},
        data={"factory_id": "fac_3", "floor_id": "f1"},
    )
    assert up.status_code == 201
    bp_id = up.json()["blueprint_id"]

    proc = client.post(f"/api/blueprints/{bp_id}/process")
    assert proc.status_code == 200
    assert proc.json()["status"] == "stage_5_reconstructed"

    results = client.get(f"/api/blueprints/{bp_id}/results").json()
    assert len(results["rooms"]) == 2
    room_names = {r["name"] for r in results["rooms"]}
    assert room_names == {"BOILER ROOM", "CHEMICAL STORAGE"}
    assert all(r["area"] == 100.0 for r in results["rooms"])
    assert any(d["is_emergency_exit"] is True for d in results["doors"])
    assert any(d["is_emergency_exit"] is False for d in results["doors"])

    texts_body = client.get(f"/api/blueprints/{bp_id}/texts").json()
    by_text = {t["raw_text"]: t for t in texts_body["texts"]}
    assert by_text["BOILER ROOM"]["text_class"] == "room_label"
    assert by_text["BOILER ROOM"]["associated_object_id"] is not None
    assert by_text["T-101"]["text_class"] == "equipment_label"
    assert by_text["FIRE EXTINGUISHER"]["text_class"] == "safety_annotation"
    assert by_text["10.0 m"]["text_class"] == "dimension"


def test_stage3_pdf_unit_hint_does_not_override_unknown_units(client):
    doc = pymupdf.open()
    page = doc.new_page(width=500, height=400)
    page.draw_rect(pymupdf.Rect(50, 50, 450, 350))
    page.insert_text((180, 180), "CONTROL ROOM")
    page.insert_text((180, 380), "1200 mm")
    pdf_bytes = doc.tobytes()

    up = client.post(
        "/api/blueprints/upload",
        files={"file": ("control.pdf", pdf_bytes, "application/pdf")},
        data={"factory_id": "fac_pdf3", "floor_id": "f1"},
    )
    bp_id = up.json()["blueprint_id"]

    proc = client.post(f"/api/blueprints/{bp_id}/process")
    assert proc.status_code == 200

    results = client.get(f"/api/blueprints/{bp_id}/results").json()
    # Must NEVER invent scale/units automatically from dimension strings
    assert results["units"] == "unknown"
    assert any("millimetres" in u["message"] for u in results["uncertainties"])
    assert any(r["name"] == "CONTROL ROOM" for r in results["rooms"])


def test_stage3_raster_cv_rooms_and_low_confidence_ocr_flagging(client, test_settings):
    # Inject stub OCR engine to verify raster OCR association & <0.70 confidence warning
    pipeline = BlueprintPipelineService(
        settings=test_settings,
        store=LocalObjectStore(test_settings),
        event_bus=BlueprintEventBus(test_settings),
        ocr_engine=_StubOCREngine(),
    )
    client.app.dependency_overrides[get_pipeline_service] = lambda: pipeline

    png_bytes = _make_two_room_raster_png()
    up = client.post(
        "/api/blueprints/upload",
        files={"file": ("raster_rooms.png", png_bytes, "image/png")},
        data={"factory_id": "fac_cv", "floor_id": "f1"},
    )
    bp_id = up.json()["blueprint_id"]

    proc = client.post(f"/api/blueprints/{bp_id}/process")
    assert proc.status_code == 200

    results = client.get(f"/api/blueprints/{bp_id}/results").json()
    assert len(results["structural_elements"]) >= 4
    assert len(results["rooms"]) == 2
    assert any(r["name"] == "ELECTRICAL ROOM" for r in results["rooms"])
    assert any("confidence < 0.70" in u["message"] for u in results["uncertainties"])


def test_stage3_bilingual_classification_and_rapidocr_available():
    from src.ocr import (
        associate_texts_to_rooms,
        classify_text,
        extract_unit_hint_from_texts,
        get_available_ocr_engine,
        translate_to_english,
    )

    assert classify_text("钢结构连廊") == "room_label"
    assert classify_text("平台") == "room_label"
    assert classify_text("四层防火分区示意图") == "safety_annotation"
    assert classify_text("54.29m²") == "dimension"
    assert extract_unit_hint_from_texts(["3.60m", "54.29m²"]) == "metres"

    en1, ok1 = translate_to_english("钢结构连廊", 0.99)
    assert ok1 is True and en1 == "Steel Structure Corridor"

    en2, ok2 = translate_to_english("四层防火分区示意图", 0.99)
    assert ok2 is True and "Fire Compartment Diagram" in en2 and en2.isascii()

    en3, ok3 = translate_to_english("Notausgang", 0.95)
    assert ok3 is True and en3 == "Emergency Exit"

    # Confidence-aware association picks high-confidence translated English label over low-confidence garble
    rooms = [
        {
            "id": "r1",
            "geometry_geojson": {
                "type": "Polygon",
                "coordinates": [[[0, 0], [100, 0], [100, 100], [0, 100], [0, 0]]],
            },
        }
    ]
    texts = [
        {
            "raw_text": "鼎间",
            "normalized_text": "Review Label",
            "translation_complete": False,
            "text_class": "room_label",
            "confidence": 0.58,
            "position": [30, 30],
        },
        {
            "raw_text": "平台",
            "normalized_text": "Platform",
            "translation_complete": True,
            "text_class": "room_label",
            "confidence": 0.94,
            "position": [50, 50],
        },
    ]
    associate_texts_to_rooms(texts, rooms)
    assert rooms[0]["name"] == "Platform"

    engine = get_available_ocr_engine()
    assert engine is not None
    assert engine.name == "rapidocr"


def test_remove_text_preserves_walls_and_clears_text_pixels(tmp_path):
    from src.preprocessing import remove_text_from_cleaned_image

    img = np.full((300, 400), 255, dtype=np.uint8)
    # Thick structural wall across y=50 and x=50
    cv2.line(img, (40, 50), (360, 50), 0, 5)
    cv2.line(img, (50, 40), (50, 260), 0, 5)
    # Background text inside room
    cv2.putText(img, "BOILER", (120, 150), cv2.FONT_HERSHEY_SIMPLEX, 1.0, 0, 2)

    in_path = tmp_path / "in.png"
    out_path = tmp_path / "out.png"
    cv2.imwrite(str(in_path), img)

    remove_text_from_cleaned_image(
        in_path,
        [{"bbox": [115, 120, 250, 165], "raw_text": "BOILER"}],
        out_path,
    )
    cleaned = cv2.imread(str(out_path), cv2.IMREAD_GRAYSCALE)
    # Text region erased to white
    assert cleaned[130:155, 120:240].min() >= 200
    # Structural wall line preserved as dark pixels
    assert cleaned[50, 200] < 50


def test_ocr_token_merger_and_open_concept_multi_zone_naming():
    from src.ocr import OCRDetection, associate_texts_to_rooms, merge_adjacent_ocr_tokens

    raw_dets = [
        OCRDetection(1, "MASTE", 0.91, [679, 217, 735, 235], [707, 226]),
        OCRDetection(1, "R", 0.91, [733, 221, 741, 231], [737, 226]),
        OCRDetection(1, "BATH", 0.94, [691, 233, 733, 252], [712, 243]),
        OCRDetection(1, "LIVINGROOM", 0.99, [479, 542, 577, 555], [528, 549]),
    ]
    merged = merge_adjacent_ocr_tokens(raw_dets)
    texts = [d.raw_text for d in merged]
    assert "MASTER BATH" in texts
    assert "LIVING ROOM" in texts

    open_room = [
        {
            "id": "open_1",
            "geometry_geojson": {
                "type": "Polygon",
                "coordinates": [[[0, 0], [500, 0], [500, 500], [0, 500], [0, 0]]],
            },
        }
    ]
    zone_texts = [
        {"raw_text": "DINING ROOM", "normalized_text": "DINING ROOM", "text_class": "room_label", "confidence": 0.98, "position": [350, 400]},
        {"raw_text": "LIVING ROOM", "normalized_text": "LIVING ROOM", "text_class": "room_label", "confidence": 0.99, "position": [100, 120]},
        {"raw_text": "KITCHEN", "normalized_text": "KITCHEN", "text_class": "room_label", "confidence": 0.95, "position": [350, 180]},
    ]
    associate_texts_to_rooms(zone_texts, open_room)
    assert open_room[0]["name"] == "LIVING ROOM / KITCHEN / DINING ROOM"
