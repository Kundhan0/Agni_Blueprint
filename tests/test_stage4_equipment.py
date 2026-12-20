"""Stage 4 tests: Equipment & Fire Safety Symbol recognition, room association, red markers, and corrections."""

from io import StringIO
from typing import List

import cv2
import ezdxf
import numpy as np

from api.dependencies import get_pipeline_service
from src.blueprint_pipeline import BlueprintPipelineService
from src.events.bus import BlueprintEventBus
from src.ocr.ocr_engine import BaseOCREngine, OCRDetection
from src.storage.object_store import LocalObjectStore


class _EquipmentStubOCR(BaseOCREngine):
    name = "stub_eq_ocr"

    def extract_text(self, _image_path, page_number: int = 1) -> List[OCRDetection]:
        return [
            OCRDetection(page_number, "BOILER ROOM", 0.96, [90, 90, 260, 120], [175, 105]),
            OCRDetection(page_number, "BOILER B-01", 0.95, [120, 180, 250, 210], [185, 195]),
            OCRDetection(page_number, "ELECTRICAL PANEL EP-2", 0.92, [420, 180, 620, 210], [520, 195]),
            OCRDetection(page_number, "FIRE EXTINGUISHER FE-01", 0.94, [110, 320, 310, 350], [210, 335]),
            OCRDetection(page_number, "SMOKE DETECTOR SD-04", 0.91, [440, 320, 620, 350], [530, 335]),
        ]


def _make_industrial_equipment_dxf() -> bytes:
    doc = ezdxf.new("R2010")
    doc.header["$INSUNITS"] = 6
    msp = doc.modelspace()

    # Two enclosed rooms
    msp.add_line((0, 0), (20, 0), dxfattribs={"layer": "ROOM_BOUNDARY"})
    msp.add_line((20, 0), (20, 12), dxfattribs={"layer": "ROOM_BOUNDARY"})
    msp.add_line((20, 12), (0, 12), dxfattribs={"layer": "ROOM_BOUNDARY"})
    msp.add_line((0, 12), (0, 0), dxfattribs={"layer": "ROOM_BOUNDARY"})
    msp.add_line((10, 0), (10, 12), dxfattribs={"layer": "ROOM_BOUNDARY"})

    msp.add_text("CHEMICAL STORAGE", dxfattribs={"layer": "ROOM_LABEL", "insert": (5, 9)})
    msp.add_text("ELECTRICAL ROOM", dxfattribs={"layer": "ROOM_LABEL", "insert": (15, 9)})

    # Equipment & fire safety vectors + labels
    msp.add_circle((4, 5), radius=1.2, dxfattribs={"layer": "EQUIPMENT"})
    msp.add_text("CHEMICAL TANK T-101", dxfattribs={"layer": "EQUIP_LABEL", "insert": (4.5, 5.2)})

    msp.add_circle((14, 5), radius=0.5, dxfattribs={"layer": "EQUIPMENT"})
    msp.add_text("TRANSFORMER TX-1", dxfattribs={"layer": "EQUIP_LABEL", "insert": (14.2, 5.2)})

    msp.add_circle((8, 2), radius=0.3, dxfattribs={"layer": "FIRE_SAFETY"})
    msp.add_text("FIRE EXTINGUISHER FE-01", dxfattribs={"layer": "SAFETY_LABEL", "insert": (8.2, 2.2)})

    msp.add_circle((17, 2), radius=0.3, dxfattribs={"layer": "FIRE_SAFETY"})
    msp.add_text("SPRINKLER SP-12", dxfattribs={"layer": "SAFETY_LABEL", "insert": (17.1, 2.1)})

    buf = StringIO()
    doc.write(buf)
    return buf.getvalue().encode("utf-8")


def test_stage4_dxf_equipment_and_fire_safety_extraction(client):
    dxf_bytes = _make_industrial_equipment_dxf()
    up = client.post(
        "/api/blueprints/upload",
        files={"file": ("industrial_floor.dxf", dxf_bytes, "application/dxf")},
        data={"factory_id": "fac_4", "floor_id": "f1"},
    )
    assert up.status_code == 201
    bp_id = up.json()["blueprint_id"]

    proc = client.post(f"/api/blueprints/{bp_id}/process")
    assert proc.status_code == 200
    assert proc.json()["status"] == "stage_5_reconstructed"

    results = client.get(f"/api/blueprints/{bp_id}/results").json()
    eq_types = {e["object_type"] for e in results["equipment"]}
    sym_types = {s["symbol_type"] for s in results["safety_symbols"]}

    assert "chemical_tank" in eq_types
    assert "transformer" in eq_types
    assert "fire_extinguisher" in sym_types
    assert "sprinkler" in sym_types

    # Verify equipment is linked to enclosing room_id
    rooms_by_name = {r["name"]: r for r in results["rooms"]}
    chem_room = rooms_by_name["CHEMICAL STORAGE"]
    elec_room = rooms_by_name["ELECTRICAL ROOM"]
    assert len(chem_room["equipment_ids"]) >= 1
    assert len(elec_room["equipment_ids"]) >= 1

    eq_res = client.get(f"/api/blueprints/{bp_id}/equipment").json()
    assert len(eq_res["equipment"]) >= 2
    assert len(eq_res["safety_symbols"]) >= 2


def test_stage4_raster_ocr_and_red_safety_marker_detection_and_corrections(client, test_settings):
    pipeline = BlueprintPipelineService(
        settings=test_settings,
        store=LocalObjectStore(test_settings),
        event_bus=BlueprintEventBus(test_settings),
        ocr_engine=_EquipmentStubOCR(),
    )
    client.app.dependency_overrides[get_pipeline_service] = lambda: pipeline

    # Create raster blueprint with 2 rooms + a bright red safety symbol marker in room 2
    canvas = np.full((500, 700, 3), 255, dtype=np.uint8)
    cv2.rectangle(canvas, (50, 50), (650, 450), (0, 0, 0), 8)
    cv2.line(canvas, (350, 50), (350, 450), (0, 0, 0), 8)
    # Red fire safety square marker inside right room (BGR: 0, 0, 230)
    cv2.rectangle(canvas, (580, 380), (605, 405), (0, 0, 230), -1)
    ok, buf = cv2.imencode(".png", canvas)
    assert ok

    up = client.post(
        "/api/blueprints/upload",
        files={"file": ("factory_raster.png", buf.tobytes(), "image/png")},
        data={"factory_id": "fac_r4", "floor_id": "f1"},
    )
    bp_id = up.json()["blueprint_id"]

    proc = client.post(f"/api/blueprints/{bp_id}/process")
    assert proc.status_code == 200
    assert proc.json()["status"] == "stage_5_reconstructed"

    results = client.get(f"/api/blueprints/{bp_id}/results").json()
    eq_types = {e["object_type"] for e in results["equipment"]}
    sym_types = {s["symbol_type"] for s in results["safety_symbols"]}

    assert "boiler" in eq_types
    assert "electrical_panel" in eq_types
    assert "fire_extinguisher" in sym_types
    assert "smoke_detector" in sym_types
    # Red unlabeled marker flagged with low confidence < 0.75
    assert any(s["confidence"] == 0.68 and s["extraction_method"] == "cv_detection" for s in results["safety_symbols"])
    assert any("confidence < 0.75" in u["message"] for u in results["uncertainties"])

    # Verify human correction API supports creating & verifying equipment
    patch = client.patch(
        f"/api/blueprints/{bp_id}/corrections",
        json={
            "editor_id": "fire_engineer",
            "corrections": [
                {
                    "target_type": "equipment",
                    "target_id": "eq_manual_01",
                    "action": "create",
                    "payload": {
                        "object_type": "chemical_tank",
                        "name": "Acid Tank C-09",
                        "position": [160.0, 240.0],
                    },
                    "reason": "Added missing tank manually",
                }
            ],
        },
    )
    assert patch.status_code == 200
    updated_results = client.get(f"/api/blueprints/{bp_id}/results").json()
    assert any(e["equipment_id"] == "eq_manual_01" and e["verification_status"] == "verified" for e in updated_results["equipment"])
