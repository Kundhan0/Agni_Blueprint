"""Stage 5 tests: Wall snapping, open-boundary detection, door-to-room association, and NetworkX graph."""

from io import StringIO
import ezdxf


def _make_connected_factory_dxf() -> bytes:
    """Create 3 rooms connected via doors + 1 corridor + 1 exterior emergency exit + micro-gap wall corner."""
    doc = ezdxf.new("R2010")
    doc.header["$INSUNITS"] = 6
    msp = doc.modelspace()

    # Outer rectangle (0,0)-(30,10) with an intentional tiny 0.08m corner micro-gap at (30, 0)
    msp.add_line((0, 0), (29.95, 0), dxfattribs={"layer": "WALL"})
    msp.add_line((30, 0.04), (30, 10), dxfattribs={"layer": "WALL"})
    msp.add_line((30, 10), (0, 10), dxfattribs={"layer": "WALL"})
    msp.add_line((0, 10), (0, 0), dxfattribs={"layer": "WALL"})

    # Partition walls at x=10 and x=20
    msp.add_line((10, 0), (10, 10), dxfattribs={"layer": "WALL"})
    msp.add_line((20, 0), (20, 10), dxfattribs={"layer": "WALL"})

    # Door between Room 1 and Corridor (x=10), Door between Corridor and Room 3 (x=20), Exterior Exit on Room 3 (x=30)
    msp.add_line((10, 4.0), (10, 5.5), dxfattribs={"layer": "DOOR"})
    msp.add_line((20, 4.0), (20, 5.5), dxfattribs={"layer": "DOOR"})
    msp.add_line((30, 4.0), (30, 5.5), dxfattribs={"layer": "EXIT"})

    msp.add_text("BOILER ROOM", dxfattribs={"layer": "ROOM_LABEL", "insert": (5, 5)})
    msp.add_text("MAIN CORRIDOR", dxfattribs={"layer": "ROOM_LABEL", "insert": (15, 5)})
    msp.add_text("CHEMICAL STORAGE", dxfattribs={"layer": "ROOM_LABEL", "insert": (25, 5)})

    buf = StringIO()
    doc.write(buf)
    return buf.getvalue().encode("utf-8")


def _make_open_boundary_dxf() -> bytes:
    """Create 1 closed room + 1 dangling incomplete partition wall that must NOT be auto-closed."""
    doc = ezdxf.new("R2010")
    doc.header["$INSUNITS"] = 6
    msp = doc.modelspace()

    msp.add_line((0, 0), (10, 0), dxfattribs={"layer": "WALL"})
    msp.add_line((10, 0), (10, 10), dxfattribs={"layer": "WALL"})
    msp.add_line((10, 10), (0, 10), dxfattribs={"layer": "WALL"})
    msp.add_line((0, 10), (0, 0), dxfattribs={"layer": "WALL"})
    # Dangling incomplete wall sticking out to (16, 5)
    msp.add_line((10, 5), (16, 5), dxfattribs={"layer": "WALL"})

    msp.add_text("ELECTRICAL ROOM", dxfattribs={"layer": "ROOM_LABEL", "insert": (5, 5)})

    buf = StringIO()
    doc.write(buf)
    return buf.getvalue().encode("utf-8")


def test_stage5_wall_snapping_door_association_and_networkx_connectivity(client):
    dxf_bytes = _make_connected_factory_dxf()
    up = client.post(
        "/api/blueprints/upload",
        files={"file": ("connected_plant.dxf", dxf_bytes, "application/dxf")},
        data={"factory_id": "fac_5", "floor_id": "f1"},
    )
    assert up.status_code == 201
    bp_id = up.json()["blueprint_id"]

    proc = client.post(f"/api/blueprints/{bp_id}/process")
    assert proc.status_code == 200
    assert proc.json()["status"] == "stage_5_reconstructed"

    results = client.get(f"/api/blueprints/{bp_id}/results").json()
    assert len(results["rooms"]) == 3
    rooms_by_name = {r["name"]: r for r in results["rooms"]}
    assert rooms_by_name["BOILER ROOM"]["room_type"] == "boiler_room"
    assert rooms_by_name["MAIN CORRIDOR"]["room_type"] == "corridor"
    assert rooms_by_name["CHEMICAL STORAGE"]["room_type"] == "chemical_storage"

    # Doors associated with adjacent rooms
    assert len(results["doors"]) == 3
    interior_doors = [d for d in results["doors"] if not d["is_emergency_exit"]]
    assert all(len(d["connected_room_ids"]) == 2 for d in interior_doors)

    # Connections include 2 room-to-room door edges + 1 exterior emergency exit route
    assert len(results["connections"]) >= 3
    assert any(c["is_emergency_route"] and c["to_room_id"] == "EXTERIOR_EGRESS" for c in results["connections"])

    conn_res = client.get(f"/api/blueprints/{bp_id}/connectivity").json()
    graph = conn_res["graph_summary"]
    assert graph["node_count"] == 3
    assert graph["edge_count"] == 2
    assert graph["connected_components"] == 1
    assert graph["isolated_room_ids"] == []


def test_stage5_detects_open_dangling_wall_without_inventing_room(client):
    dxf_bytes = _make_open_boundary_dxf()
    up = client.post(
        "/api/blueprints/upload",
        files={"file": ("open_wall.dxf", dxf_bytes, "application/dxf")},
        data={"factory_id": "fac_5b", "floor_id": "f1"},
    )
    bp_id = up.json()["blueprint_id"]

    proc = client.post(f"/api/blueprints/{bp_id}/process")
    assert proc.status_code == 200

    results = client.get(f"/api/blueprints/{bp_id}/results").json()
    # Only the 1 truly closed room is created; dangling area is NOT fabricated
    assert len(results["rooms"]) == 1
    assert results["rooms"][0]["name"] == "ELECTRICAL ROOM"
    assert any("dangling wall endpoint" in u["message"] for u in results["uncertainties"])

    conn_res = client.get(f"/api/blueprints/{bp_id}/connectivity").json()
    assert conn_res["dangling_endpoint_count"] >= 1


def test_stage5_site_boundary_and_open_area_excluded_and_symbol_classification(client):
    """Ensure SITE_BOUNDARY lot lines do not form rooms, 'FURNACE BAY' is not fake equipment, and EXIT/BFM map properly."""
    doc = ezdxf.new("R2010")
    doc.header["$INSUNITS"] = 6
    msp = doc.modelspace()

    # Outer property boundary must NOT produce an exterior yard room
    msp.add_line((-10, -10), (30, -10), dxfattribs={"layer": "SITE_BOUNDARY"})
    msp.add_line((30, -10), (30, 20), dxfattribs={"layer": "SITE_BOUNDARY"})
    msp.add_line((30, 20), (-10, 20), dxfattribs={"layer": "SITE_BOUNDARY"})
    msp.add_line((-10, 20), (-10, -10), dxfattribs={"layer": "SITE_BOUNDARY"})

    # Real enclosed building room
    msp.add_line((0, 0), (12, 0), dxfattribs={"layer": "WALL"})
    msp.add_line((12, 0), (12, 10), dxfattribs={"layer": "WALL"})
    msp.add_line((12, 10), (0, 10), dxfattribs={"layer": "WALL"})
    msp.add_line((0, 10), (0, 0), dxfattribs={"layer": "WALL"})
    msp.add_text("FURNACE BAY", dxfattribs={"layer": "ROOM_LABEL", "insert": (6, 5)})
    msp.add_text("EXIT 2", dxfattribs={"layer": "FIRE_SAFETY", "insert": (11, 5)})
    msp.add_text("BFM1221", dxfattribs={"layer": "TEXT", "insert": (1, 5)})
    msp.add_text("M1524", dxfattribs={"layer": "TEXT", "insert": (2, 1)})

    buf = StringIO()
    doc.write(buf)
    up = client.post(
        "/api/blueprints/upload",
        files={"file": ("site_test.dxf", buf.getvalue().encode("utf-8"), "application/dxf")},
        data={"factory_id": "fac_site", "floor_id": "f1"},
    )
    bp_id = up.json()["blueprint_id"]
    proc = client.post(f"/api/blueprints/{bp_id}/process")
    assert proc.status_code == 200

    results = client.get(f"/api/blueprints/{bp_id}/results").json()
    assert len(results["rooms"]) == 1
    assert results["rooms"][0]["name"] == "FURNACE BAY"
    assert results["rooms"][0]["room_type"] == "boiler_room"

    # FURNACE BAY and standard door tag M1524 must not pollute equipment
    assert all(e["name"] not in ("FURNACE BAY", "M1524") for e in results["equipment"])

    sym_map = {s["label"]: s["symbol_type"] for s in results["safety_symbols"]}
    assert sym_map.get("EXIT 2") == "emergency_sign"
    assert sym_map.get("BFM1221") == "emergency_sign"


def test_bilingual_fire_room_mep_translation_and_open_area_associator():
    """Verify Chinese fire-room/MEP normalization, English taxonomy mapping, and exterior Backyard pruning."""
    from src.equipment_extraction.taxonomy_matcher import match_equipment_or_safety_taxonomy
    from src.ocr import associate_texts_to_rooms, classify_text, translate_to_english

    en_vest, ok1 = translate_to_english("合用前室", confidence=0.98)
    assert ok1 and en_vest == "Shared Vestibule"
    assert classify_text("消防电梯") == "room_label"
    assert classify_text("M1524") == "technical_annotation"

    en_vent, ok2 = translate_to_english("正压送风", confidence=0.98)
    assert ok2 and en_vent == "Positive-Pressure Ventilation"
    vent_match = match_equipment_or_safety_taxonomy(text=en_vent)
    assert vent_match is not None and vent_match.object_type == "ventilation_unit"

    hw_match = match_equipment_or_safety_taxonomy(text="HW")
    assert hw_match is not None and hw_match.object_type == "boiler"

    rooms = [
        {
            "id": "r_yard",
            "name": None,
            "room_type": "unknown",
            "position_json": [150.0, 150.0],
            "geometry_geojson": {"type": "Polygon", "coordinates": [[[100, 100], [200, 100], [200, 200], [100, 200], [100, 100]]]},
        },
        {
            "id": "r_shop",
            "name": None,
            "room_type": "unknown",
            "position_json": [350.0, 150.0],
            "geometry_geojson": {"type": "Polygon", "coordinates": [[[300, 100], [400, 100], [400, 200], [300, 200], [300, 100]]]},
        },
    ]
    texts = [
        {"id": "t1", "raw_text": "Backyard", "normalized_text": "Backyard", "text_class": "technical_annotation", "bbox": [120, 140, 180, 160]},
        {"id": "t2", "raw_text": "STORAGE", "normalized_text": "STORAGE", "text_class": "room_label", "bbox": [320, 140, 380, 160]},
    ]
    associate_texts_to_rooms(texts, rooms)
    assert len(rooms) == 1
    assert rooms[0]["id"] == "r_shop"
    assert rooms[0]["name"] == "STORAGE"
