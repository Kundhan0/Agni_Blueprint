"""Stage 6 tests: Interactive blueprint editor corrections, boundary editing, object CRUD, and verification."""

from io import StringIO
import ezdxf


def _make_stage6_dxf() -> bytes:
    doc = ezdxf.new("R2010")
    doc.header["$INSUNITS"] = 6
    msp = doc.modelspace()

    for p1, p2 in [((0, 0), (20, 0)), ((20, 0), (20, 10)), ((20, 10), (0, 10)), ((0, 10), (0, 0))]:
        msp.add_line(p1, p2, dxfattribs={"layer": "WALL"})
    msp.add_line((10, 0), (10, 10), dxfattribs={"layer": "WALL"})
    msp.add_line((10, 4), (10, 5.5), dxfattribs={"layer": "DOOR"})

    msp.add_text("BOILER ROOM", dxfattribs={"layer": "ROOM_LABEL", "insert": (5, 5)})
    msp.add_text("ROOM 2", dxfattribs={"layer": "ROOM_LABEL", "insert": (15, 5)})

    buf = StringIO()
    doc.write(buf)
    return buf.getvalue().encode("utf-8")


def test_stage6_room_boundary_edit_and_manual_creation(client):
    dxf_bytes = _make_stage6_dxf()
    up = client.post(
        "/api/blueprints/upload",
        files={"file": ("stage6_factory.dxf", dxf_bytes, "application/dxf")},
        data={"factory_id": "fac_s6", "floor_id": "f1"},
    )
    assert up.status_code == 201
    bp_id = up.json()["blueprint_id"]
    orig_sha = up.json()["sha256"]

    proc = client.post(f"/api/blueprints/{bp_id}/process")
    assert proc.status_code == 200

    res = client.get(f"/api/blueprints/{bp_id}/results").json()
    assert len(res["rooms"]) == 2
    target_room = next(r for r in res["rooms"] if r["name"] == "ROOM 2")

    # 1. Edit room name, stored_material, and reshape boundary polygon (10..22 x 0..10 -> area 120)
    patch1 = client.patch(
        f"/api/blueprints/{bp_id}/corrections",
        json={
            "editor_id": "engineer_jane",
            "corrections": [
                {
                    "target_type": "room",
                    "target_id": target_room["room_id"],
                    "action": "update",
                    "payload": {
                        "name": "Solvent Storage",
                        "room_type": "chemical_storage",
                        "stored_material": "acetone",
                        "geometry": {
                            "type": "Polygon",
                            "coordinates": [[[10, 0], [22, 0], [22, 10], [10, 10], [10, 0]]],
                        },
                    },
                    "reason": "Corrected expanded bay boundary and hazardous material",
                }
            ],
        },
    )
    assert patch1.status_code == 200

    # 2. Manually draw a new Annex Room (22..30 x 0..10 -> area 80) + place missing equipment & fire extinguisher
    patch2 = client.patch(
        f"/api/blueprints/{bp_id}/corrections",
        json={
            "editor_id": "engineer_jane",
            "corrections": [
                {
                    "target_type": "room",
                    "target_id": "room_manual_annex",
                    "action": "create",
                    "payload": {
                        "name": "Pump Annex",
                        "room_type": "technical_room",
                        "geometry": {
                            "type": "Polygon",
                            "coordinates": [[[22, 0], [30, 0], [30, 10], [22, 10], [22, 0]]],
                        },
                    },
                },
                {
                    "target_type": "equipment",
                    "target_id": "eq_manual_pump",
                    "action": "create",
                    "payload": {
                        "object_type": "industrial_machine",
                        "name": "Feed Pump P-01",
                        "position": [25.0, 5.0],
                    },
                },
                {
                    "target_type": "safety_symbol",
                    "target_id": "sym_manual_fe",
                    "action": "create",
                    "payload": {
                        "object_type": "fire_extinguisher",
                        "label": "FE-09",
                        "position": [15.0, 5.0],
                    },
                },
                {
                    "target_type": "door",
                    "target_id": "door_manual_exit",
                    "action": "create",
                    "payload": {
                        "name": "Emergency Exit North",
                        "is_emergency_exit": True,
                        "position": [26.0, 10.0],
                    },
                },
            ],
        },
    )
    assert patch2.status_code == 200

    updated = client.get(f"/api/blueprints/{bp_id}/results").json()
    rooms_by_id = {r["room_id"]: r for r in updated["rooms"]}
    assert len(rooms_by_id) == 3
    assert rooms_by_id[target_room["room_id"]]["area"] == 120.0
    assert rooms_by_id[target_room["room_id"]]["stored_material"] == "acetone"
    assert rooms_by_id["room_manual_annex"]["area"] == 80.0

    # Manually placed pump should auto-link to enclosing 'room_manual_annex'
    eq_pump = next(e for e in updated["equipment"] if e["equipment_id"] == "eq_manual_pump")
    assert eq_pump["room_id"] == "room_manual_annex"
    assert eq_pump["verification_status"] == "verified"

    # Manually placed FE-09 should auto-link to Solvent Storage (10..22)
    sym_fe = next(s for s in updated["safety_symbols"] if s["symbol_id"] == "sym_manual_fe")
    assert sym_fe["room_id"] == target_room["room_id"]

    # 3. Move equipment into Boiler Room & delete temporary annex room cleanly
    boiler_room = next(r for r in updated["rooms"] if r["name"] == "BOILER ROOM")
    patch3 = client.patch(
        f"/api/blueprints/{bp_id}/corrections",
        json={
            "editor_id": "engineer_jane",
            "corrections": [
                {
                    "target_type": "equipment",
                    "target_id": "eq_manual_pump",
                    "action": "update",
                    "payload": {"position": [4.0, 5.0]},
                    "reason": "Relocated pump into Boiler Room",
                },
                {
                    "target_type": "room",
                    "target_id": "room_manual_annex",
                    "action": "delete",
                    "payload": {},
                    "reason": "Removed temporary annex boundary",
                },
            ],
            "mark_blueprint_verified": True,
        },
    )
    assert patch3.status_code == 200

    final_res = client.get(f"/api/blueprints/{bp_id}/results").json()
    assert len(final_res["rooms"]) == 2
    moved_pump = next(e for e in final_res["equipment"] if e["equipment_id"] == "eq_manual_pump")
    assert moved_pump["room_id"] == boiler_room["room_id"]

    detail = client.get(f"/api/blueprints/{bp_id}").json()
    assert detail["verification_status"] == "verified"
    assert detail["sha256"] == orig_sha

    audit = client.get(f"/api/blueprints/{bp_id}/audit").json()
    assert len(audit["audit_logs"]) >= 7
