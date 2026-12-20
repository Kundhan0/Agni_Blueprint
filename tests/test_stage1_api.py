"""Stage 1 integration tests for upload, validation, immutability, corrections, and export."""

import hashlib
from io import BytesIO

from PIL import Image, ImageDraw


def _make_sample_png() -> bytes:
    img = Image.new("RGB", (640, 480), color=(255, 255, 255))
    draw = ImageDraw.Draw(img)
    draw.rectangle([40, 40, 600, 440], outline=(0, 0, 0), width=4)
    buf = BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _make_sample_pdf() -> bytes:
    import pymupdf

    doc = pymupdf.open()
    page = doc.new_page(width=400, height=300)
    page.draw_rect(pymupdf.Rect(40, 40, 360, 260))
    page.insert_text((80, 100), "ELECTRICAL ROOM")
    return doc.tobytes()


def _make_sample_dxf() -> bytes:
    from io import StringIO
    import ezdxf

    doc = ezdxf.new("R2010")
    msp = doc.modelspace()
    msp.add_line((0, 0), (10, 0))
    buf = StringIO()
    doc.write(buf)
    return buf.getvalue().encode("utf-8")


def test_health_and_taxonomy(client):
    res = client.get("/api/health")
    assert res.status_code == 200
    body = res.json()
    assert body["status"] == "ok"
    assert "pdf" in body["supported_formats"]
    assert "dxf" in body["supported_formats"]

    tax = client.get("/api/taxonomy")
    assert tax.status_code == 200
    assert "FIRE_SAFETY" in tax.json()["taxonomy"]


def test_upload_png_preserves_original_and_flags_unknown_units(client):
    png_bytes = _make_sample_png()
    expected_hash = hashlib.sha256(png_bytes).hexdigest()

    res = client.post(
        "/api/blueprints/upload",
        files={"file": ("plant_floor_1.png", png_bytes, "image/png")},
        data={"factory_id": "factory_alpha", "floor_id": "floor_01"},
    )
    assert res.status_code == 201
    bp = res.json()
    bp_id = bp["blueprint_id"]

    assert bp["file_format"] == "png"
    assert bp["sha256"] == expected_hash
    assert bp["image_width"] == 640
    assert bp["image_height"] == 480
    assert bp["units"] == "unknown"
    assert bp["unit_source"] == "unconfirmed"

    # Original file returned byte-for-byte
    raw_res = client.get(f"/api/blueprints/{bp_id}/file")
    assert raw_res.status_code == 200
    assert raw_res.content == png_bytes

    # Results must not invent rooms or equipment
    results_res = client.get(f"/api/blueprints/{bp_id}/results")
    assert results_res.status_code == 200
    results = results_res.json()
    assert results["rooms"] == []
    assert results["equipment"] == []
    assert any(u["category"] == "units_unconfirmed" and not u["resolved"] for u in results["uncertainties"])

    # Event published
    assert any(e["event_type"] == "blueprint.uploaded" and e["blueprint_id"] == bp_id for e in client.event_bus.local_events)


def test_upload_pdf_and_dxf_and_process_status(client):
    for fname, data, fmt in [
        ("layout.pdf", _make_sample_pdf(), "pdf"),
        ("floor.dxf", _make_sample_dxf(), "dxf"),
    ]:
        up = client.post(
            "/api/blueprints/upload",
            files={"file": (fname, data, "application/octet-stream")},
            data={"factory_id": "factory_beta", "floor_id": "ground", "units": "metres"},
        )
        assert up.status_code == 201
        bp_id = up.json()["blueprint_id"]
        assert up.json()["file_format"] == fmt
        assert up.json()["units"] == "metres"

        proc = client.post(f"/api/blueprints/{bp_id}/process")
        assert proc.status_code == 200
        assert proc.json()["status"] == "stage_5_reconstructed"

        status_res = client.get(f"/api/blueprints/{bp_id}/status")
        assert status_res.status_code == 200
        assert status_res.json()["processing_stage"] == "stage_5_rooms_and_connectivity_reconstructed"


def test_reject_invalid_or_spoofed_files(client):
    # Unsupported extension
    bad_ext = client.post(
        "/api/blueprints/upload",
        files={"file": ("malware.exe", b"MZ123", "application/octet-stream")},
    )
    assert bad_ext.status_code == 400

    # Spoofed PNG
    spoof_png = client.post(
        "/api/blueprints/upload",
        files={"file": ("fake.png", b"not actually a png", "image/png")},
    )
    assert spoof_png.status_code == 400

    # Empty file
    empty = client.post(
        "/api/blueprints/upload",
        files={"file": ("empty.pdf", b"", "application/pdf")},
    )
    assert empty.status_code == 400


def test_corrections_verification_export_and_audit_trail(client):
    png_bytes = _make_sample_png()
    up = client.post(
        "/api/blueprints/upload",
        files={"file": ("zone_a.png", png_bytes, "image/png")},
        data={"factory_id": "factory_001", "floor_id": "floor_02"},
    )
    bp_id = up.json()["blueprint_id"]

    # Confirm units and mark verified
    patch_res = client.patch(
        f"/api/blueprints/{bp_id}/corrections",
        json={
            "editor_id": "safety_engineer_1",
            "corrections": [
                {
                    "target_type": "blueprint",
                    "target_id": bp_id,
                    "action": "update",
                    "payload": {"units": "millimetres"},
                    "reason": "Verified title block scale",
                }
            ],
            "mark_blueprint_verified": True,
        },
    )
    assert patch_res.status_code == 200
    patch_body = patch_res.json()
    assert patch_body["verification_status"] == "verified"
    assert len(patch_body["audit_log_ids"]) == 2

    # Check uncertainty resolved and export JSON
    export_res = client.get(f"/api/blueprints/{bp_id}/export")
    assert export_res.status_code == 200
    exported = export_res.json()["data"]
    assert exported["units"] == "millimetres"
    assert exported["unit_source"] == "user_confirmed"
    assert all(u["resolved"] for u in exported["uncertainties"] if u["category"] == "units_unconfirmed")

    # Check endpoints: rooms, equipment, geometry, audit
    assert client.get(f"/api/blueprints/{bp_id}/rooms").status_code == 200
    assert client.get(f"/api/blueprints/{bp_id}/equipment").status_code == 200
    assert client.get(f"/api/blueprints/{bp_id}/geometry").status_code == 200

    audit_res = client.get(f"/api/blueprints/{bp_id}/audit")
    assert audit_res.status_code == 200
    actions = [log["action"] for log in audit_res.json()["audit_logs"]]
    assert "blueprint_uploaded" in actions
    assert "blueprint_update" in actions
    assert "blueprint_verified" in actions
