"""Stage 9 tests: Rules-based Safety Zone Engine, unverified/unknown-units blocking, and egress distance calculation."""

from io import StringIO
import ezdxf


def _make_stage9_dxf(with_units: bool = True) -> bytes:
    doc = ezdxf.new("R2010")
    doc.header["$INSUNITS"] = 6 if with_units else 0  # 6=metres, 0=unitless/unknown
    msp = doc.modelspace()

    # 3 connected rooms in a 30m x 10m building with an emergency exit on the far right (x=30, y=5)
    for p1, p2 in [((0, 0), (30, 0)), ((30, 0), (30, 10)), ((30, 10), (0, 10)), ((0, 10), (0, 0))]:
        msp.add_line(p1, p2, dxfattribs={"layer": "WALL"})
    msp.add_line((10, 0), (10, 10), dxfattribs={"layer": "WALL"})
    msp.add_line((20, 0), (20, 10), dxfattribs={"layer": "WALL"})

    msp.add_line((10, 4.0), (10, 5.5), dxfattribs={"layer": "DOOR"})
    msp.add_line((20, 4.0), (20, 5.5), dxfattribs={"layer": "DOOR"})
    msp.add_line((30, 4.0), (30, 5.5), dxfattribs={"layer": "EXIT"})

    msp.add_text("BOILER ROOM", dxfattribs={"layer": "ROOM_LABEL", "insert": (5, 5)})
    msp.add_text("BOILER B-01", dxfattribs={"layer": "EQUIPMENT", "insert": (4, 3)})
    msp.add_text("MAIN CORRIDOR", dxfattribs={"layer": "ROOM_LABEL", "insert": (15, 5)})
    msp.add_text("CHEMICAL STORAGE", dxfattribs={"layer": "ROOM_LABEL", "insert": (25, 5)})
    msp.add_text("CHEMICAL TANK CT-1", dxfattribs={"layer": "EQUIPMENT", "insert": (25, 3)})

    buf = StringIO()
    doc.write(buf)
    return buf.getvalue().encode("utf-8")


def test_stage9_blocks_unverified_and_unknown_units_then_evaluates_verified(client):
    # 1. Upload & process DXF WITHOUT $INSUNITS (units='unknown')
    up = client.post(
        "/api/blueprints/upload",
        files={"file": ("stage9_unknown.dxf", _make_stage9_dxf(with_units=False), "application/dxf")},
        data={"factory_id": "fac_s9", "floor_id": "f1"},
    )
    assert up.status_code == 201
    bp_id = up.json()["blueprint_id"]
    assert client.post(f"/api/blueprints/{bp_id}/process").status_code == 200

    # Strict Safety Zone evaluation MUST block when units == 'unknown' and blueprint is unverified
    blocked_res = client.post(f"/api/blueprints/{bp_id}/safety-zones", json={"allow_provisional": False})
    assert blocked_res.status_code == 200
    blocked = blocked_res.json()
    assert blocked["status"] == "blocked_unverified_or_unknown_units"
    assert blocked["certified_fire_plan"] is False
    assert len(blocked["blocking_reasons"]) >= 2
    assert all(z["zone_category"] == "unclassified_blocked" for z in blocked["room_zones"])

    # 2. Confirm units='metres', provide stored_material, resolve uncertainties, and verify blueprint in Stage 6
    results = client.get(f"/api/blueprints/{bp_id}/results").json()
    chem_room = next(r for r in results["rooms"] if r["name"] == "CHEMICAL STORAGE")
    corrections = [
        {
            "target_type": "blueprint",
            "target_id": bp_id,
            "action": "verify",
            "payload": {"units": "metres"},
        },
        {
            "target_type": "room",
            "target_id": chem_room["room_id"],
            "action": "verify",
            "payload": {"stored_material": "Acetone"},
        },
    ]
    for unc in results["uncertainties"]:
        if not unc["resolved"]:
            corrections.append(
                {
                    "target_type": "uncertainty",
                    "target_id": unc["uncertainty_id"],
                    "action": "verify",
                    "payload": {"resolved": True},
                }
            )

    patch = client.patch(
        f"/api/blueprints/{bp_id}/corrections",
        json={"editor_id": "fire_engineer", "corrections": corrections, "mark_blueprint_verified": True},
    )
    assert patch.status_code == 200

    # Run Stage 8 Hazard Classification first
    hz = client.post(
        f"/api/blueprints/{bp_id}/hazard-classification",
        json={"sds_records": [{"material_name": "Acetone", "nfpa_flammability": 3, "flash_point_c": -20.0}]},
    )
    assert hz.status_code == 200

    # 3. Run Stage 9 Safety Zone Engine on verified geometry + confirmed units
    sz_res = client.post(f"/api/blueprints/{bp_id}/safety-zones", json={"allow_provisional": False})
    assert sz_res.status_code == 200
    sz = sz_res.json()
    assert sz["status"] == "evaluated"
    assert sz["certified_fire_plan"] is False
    assert sz["unit_scale_to_metres"] == 1.0
    assert "not constitute a certified fire safety plan" in sz["disclaimer"].lower()

    by_name = {z["room_name"]: z for z in sz["room_zones"]}
    assert by_name["CHEMICAL STORAGE"]["zone_category"] == "exclusion_or_containment_zone"
    assert by_name["CHEMICAL STORAGE"]["recommended_buffer_m"] == 6.0
    assert by_name["BOILER ROOM"]["zone_category"] == "thermal_or_arc_buffer_zone"
    assert by_name["BOILER ROOM"]["recommended_buffer_m"] == 4.5
    assert by_name["MAIN CORRIDOR"]["zone_category"] == "protected_egress_corridor"

    # Egress travel distances: Boiler Room (5,5) -> Corridor (15,5) -> Chem Storage (25,5) -> Exit (30,4.75) (~25m)
    assert by_name["CHEMICAL STORAGE"]["egress_distance_m"] < by_name["BOILER ROOM"]["egress_distance_m"]
    assert by_name["BOILER ROOM"]["egress_within_threshold"] is False  # > 23.0m high-hazard limit
    assert by_name["CHEMICAL STORAGE"]["egress_within_threshold"] is True

    # Event bus notification emitted
    events = [ev["event_type"] for ev in client.event_bus.local_events]
    assert "blueprint.safety_zones_evaluated" in events

    # GET endpoint returns persisted Safety Zone report
    get_sz = client.get(f"/api/blueprints/{bp_id}/safety-zones")
    assert get_sz.status_code == 200
    assert get_sz.json()["status"] == "evaluated"


def test_stage8_and_9_kitchen_control_room_and_exit_symbol_egress(client):
    """Verify Kitchen, Control Room, and emergency_sign symbols are analyzed cleanly per room."""
    doc = ezdxf.new("R2010")
    doc.header["$INSUNITS"] = 6
    msp = doc.modelspace()
    for p1, p2 in [((0, 0), (20, 0)), ((20, 0), (20, 10)), ((20, 10), (0, 10)), ((0, 10), (0, 0))]:
        msp.add_line(p1, p2, dxfattribs={"layer": "WALL"})
    msp.add_line((10, 0), (10, 10), dxfattribs={"layer": "WALL"})
    msp.add_line((10, 4.0), (10, 5.5), dxfattribs={"layer": "DOOR"})
    msp.add_text("KITCHEN", dxfattribs={"layer": "ROOM_LABEL", "insert": (5, 5)})
    msp.add_text("CONTROL ROOM", dxfattribs={"layer": "ROOM_LABEL", "insert": (15, 5)})
    msp.add_text("EXIT 1", dxfattribs={"layer": "FIRE_SAFETY", "insert": (19, 5)})

    buf = StringIO()
    doc.write(buf)
    up = client.post(
        "/api/blueprints/upload",
        files={"file": ("kitchen_ctrl.dxf", buf.getvalue().encode("utf-8"), "application/dxf")},
        data={"factory_id": "fac_kc", "floor_id": "f1"},
    )
    bp_id = up.json()["blueprint_id"]
    assert client.post(f"/api/blueprints/{bp_id}/process").status_code == 200

    hz = client.post(f"/api/blueprints/{bp_id}/hazard-classification", json={}).json()
    hz_by_name = {r["room_name"]: r for r in hz["room_assessments"]}
    assert hz_by_name["KITCHEN"]["hazard_class"] == "fire_thermal"
    assert hz_by_name["KITCHEN"]["fire_risk_level"] == "moderate"
    assert hz_by_name["CONTROL ROOM"]["hazard_class"] == "electrical_arc"
    assert hz_by_name["CONTROL ROOM"]["fire_risk_level"] == "moderate"

    # Provisional Safety Zone run should link 'EXIT 1' safety symbol to CONTROL ROOM and route KITCHEN through it
    sz = client.post(f"/api/blueprints/{bp_id}/safety-zones", json={"allow_provisional": True}).json()
    sz_by_name = {z["room_name"]: z for z in sz["room_zones"]}
    assert sz_by_name["CONTROL ROOM"]["egress_distance_m"] is not None
    assert sz_by_name["KITCHEN"]["egress_distance_m"] > sz_by_name["CONTROL ROOM"]["egress_distance_m"]
