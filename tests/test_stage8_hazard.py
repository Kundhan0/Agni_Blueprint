"""Stage 8 tests: Decoupled Hazard Handoff contract, SDS/context classification, unknown-material clarifications, and remote adapter."""

from io import StringIO
import ezdxf

import httpx

from config.settings import Settings
from src.hazard_interface import (
    HazardClassificationRequest,
    OperationalContext,
    SDSRecord,
    VerifiedHazardOverride,
    dispatch_to_hazard_classifier,
)


def _make_stage8_dxf() -> bytes:
    doc = ezdxf.new("R2010")
    doc.header["$INSUNITS"] = 6
    msp = doc.modelspace()

    # Three enclosed rooms: Boiler Room (high thermal), Chemical Storage (unknown material), Warehouse (unknown contents)
    for p1, p2 in [((0, 0), (30, 0)), ((30, 0), (30, 10)), ((30, 10), (0, 10)), ((0, 10), (0, 0))]:
        msp.add_line(p1, p2, dxfattribs={"layer": "WALL"})
    msp.add_line((10, 0), (10, 10), dxfattribs={"layer": "WALL"})
    msp.add_line((20, 0), (20, 10), dxfattribs={"layer": "WALL"})

    msp.add_text("BOILER ROOM", dxfattribs={"layer": "ROOM_LABEL", "insert": (5, 7)})
    msp.add_text("BOILER B-01", dxfattribs={"layer": "EQUIPMENT", "insert": (5, 3)})
    msp.add_text("FIRE EXTINGUISHER FE-01", dxfattribs={"layer": "FIRE_SAFETY", "insert": (3, 3)})

    msp.add_text("CHEMICAL STORAGE", dxfattribs={"layer": "ROOM_LABEL", "insert": (15, 7)})
    msp.add_text("CHEMICAL TANK T-10", dxfattribs={"layer": "EQUIPMENT", "insert": (15, 3)})

    msp.add_text("STORAGE", dxfattribs={"layer": "ROOM_LABEL", "insert": (25, 7)})

    buf = StringIO()
    doc.write(buf)
    return buf.getvalue().encode("utf-8")


def test_stage8_hazard_handoff_preserves_unknown_and_evaluates_sds(client):
    dxf_bytes = _make_stage8_dxf()
    up = client.post(
        "/api/blueprints/upload",
        files={"file": ("stage8_plant.dxf", dxf_bytes, "application/dxf")},
        data={"factory_id": "fac_s8", "floor_id": "f1"},
    )
    assert up.status_code == 201
    bp_id = up.json()["blueprint_id"]
    assert client.post(f"/api/blueprints/{bp_id}/process").status_code == 200

    # 1. Inspect decoupled handoff payload before hazard classification
    payload_res = client.get(f"/api/blueprints/{bp_id}/hazard-payload")
    assert payload_res.status_code == 200
    payload = payload_res.json()
    assert len(payload["rooms"]) == 3

    # 2. Baseline run without SDS or stored_material MUST preserve 'unknown' & ask for clarification
    baseline_res = client.post(f"/api/blueprints/{bp_id}/hazard-classification", json={})
    assert baseline_res.status_code == 200
    baseline = baseline_res.json()
    by_name = {r["room_name"]: r for r in baseline["room_assessments"]}

    assert by_name["BOILER ROOM"]["hazard_class"] == "fire_thermal"
    assert by_name["BOILER ROOM"]["fire_risk_level"] == "high"
    assert "fire_extinguisher" in by_name["BOILER ROOM"]["fire_protection_present"]

    # Storage room with unknown contents must stay 'unknown' (never invented!) and request clarification
    assert by_name["STORAGE"]["hazard_class"] == "unknown"
    assert by_name["STORAGE"]["requires_clarification"] is True
    assert baseline["rooms_requiring_clarification"] >= 2

    # Chemical Storage with unknown material must explicitly ask for chemical identity & SDS
    chem_base = by_name["CHEMICAL STORAGE"]
    assert chem_base["requires_clarification"] is True
    assert any("chemical identity" in q.lower() for q in chem_base["clarification_questions"])

    # Events emitted for Stage 8 downstream orchestrator
    events = [ev["event_type"] for ev in client.event_bus.local_events]
    assert "blueprint.hazard_classified" in events
    assert "blueprint.hazard_clarification_required" in events

    # 3. Operator updates stored_material in Stage 6 & supplies official SDS + verified override
    chem_room_id = chem_base["room_id"]
    store_room_id = by_name["STORAGE"]["room_id"]
    patch = client.patch(
        f"/api/blueprints/{bp_id}/corrections",
        json={
            "editor_id": "safety_engineer",
            "corrections": [
                {
                    "target_type": "room",
                    "target_id": chem_room_id,
                    "action": "verify",
                    "payload": {"stored_material": "Acetone"},
                },
                {
                    "target_type": "room",
                    "target_id": store_room_id,
                    "action": "verify",
                    "payload": {"stored_material": "Cardboard Packaging"},
                },
            ],
            "mark_blueprint_verified": True,
        },
    )
    assert patch.status_code == 200

    # Re-run Stage 8 with attached NFPA SDS for Acetone & verified override for Storage
    sds_run = client.post(
        f"/api/blueprints/{bp_id}/hazard-classification",
        json={
            "sds_records": [
                {
                    "material_name": "Acetone",
                    "cas_number": "67-64-1",
                    "nfpa_health": 1,
                    "nfpa_flammability": 3,
                    "nfpa_instability": 0,
                    "flash_point_c": -20.0,
                }
            ],
            "operational_context": {
                "hot_work_permitted": True,
                "ventilation_operational": True,
                "verified_hazard_overrides": [
                    {
                        "room_id": store_room_id,
                        "hazard_class": "combustible_storage",
                        "fire_risk_level": "moderate",
                        "notes": "Verified Class A packaging warehouse",
                        "verified_by": "fire_marshal",
                    }
                ],
            },
        },
    )
    assert sds_run.status_code == 200
    enriched = sds_run.json()
    assert enriched["blueprint_verified"] is True
    assert enriched["overall_fire_risk"] == "critical"

    enriched_by_name = {r["room_name"]: r for r in enriched["room_assessments"]}
    chem_after = enriched_by_name["CHEMICAL STORAGE"]
    assert chem_after["hazard_class"] == "chemical_flammable"
    assert chem_after["fire_risk_level"] == "critical"
    assert chem_after["nfpa_rating_summary"]["cas_number"] == "67-64-1"
    assert "no_suppression_or_extinguisher_detected_in_room" in chem_after["fire_protection_gaps"]

    storage_after = enriched_by_name["STORAGE"]
    assert storage_after["hazard_class"] == "combustible_storage"
    assert storage_after["verification_status"] == "verified"

    # Latest report persisted via GET endpoint
    get_res = client.get(f"/api/blueprints/{bp_id}/hazard-classification")
    assert get_res.status_code == 200
    assert get_res.json()["overall_fire_risk"] == "critical"


def test_stage8_remote_hazard_service_dispatch(monkeypatch, client):
    dxf_bytes = _make_stage8_dxf()
    up = client.post(
        "/api/blueprints/upload",
        files={"file": ("remote_test.dxf", dxf_bytes, "application/dxf")},
        data={"factory_id": "fac_rem", "floor_id": "f1"},
    )
    bp_id = up.json()["blueprint_id"]
    client.post(f"/api/blueprints/{bp_id}/process")
    payload_data = client.get(f"/api/blueprints/{bp_id}/hazard-payload").json()

    from src.hazard_interface.schemas import BlueprintHazardPayloadV1

    payload_obj = BlueprintHazardPayloadV1(**payload_data)

    captured = {}

    def fake_post(url, json=None, timeout=None):
        captured["url"] = url
        captured["json"] = json
        return httpx.Response(
            200,
            json={
                "factory_id": payload_obj.factory_id,
                "blueprint_id": payload_obj.blueprint_id,
                "floor_id": payload_obj.floor_id,
                "classifier_engine": "external_hazard_microservice",
                "blueprint_verified": False,
                "overall_fire_risk": "high",
                "rooms_requiring_clarification": 0,
                "room_assessments": [],
                "clarification_requests": [],
                "warnings": [],
                "classified_at": "2026-12-19T00:00:00Z",
            },
            request=httpx.Request("POST", url),
        )

    monkeypatch.setattr(httpx, "post", fake_post)
    cfg = Settings(HAZARD_SERVICE_URL="http://hazard-ai.local/classify")
    report = dispatch_to_hazard_classifier(
        payload=payload_obj,
        request=HazardClassificationRequest(
            sds_records=[SDSRecord(material_name="Diesel", nfpa_flammability=2)],
            operational_context=OperationalContext(
                verified_hazard_overrides=[
                    VerifiedHazardOverride(
                        room_id="r1",
                        hazard_class="combustible_storage",
                        fire_risk_level="low",
                    )
                ]
            ),
            dispatch_remote=True,
        ),
        settings=cfg,
    )
    assert captured["url"] == "http://hazard-ai.local/classify"
    assert captured["json"]["blueprint_payload"]["blueprint_id"] == bp_id
    assert report.classifier_engine == "external_hazard_microservice"
    assert report.overall_fire_risk == "high"
