"""Stage 2 automated tests: PDF, raster PNG/JPG, DXF, SVG, DWG adapter, and OpenCV preprocessing."""

import hashlib
from io import BytesIO, StringIO

import cv2
import ezdxf
import numpy as np
import pymupdf


def _make_skewed_blueprint_png(angle_deg: float = 3.5) -> bytes:
    canvas = np.full((600, 800, 3), 255, dtype=np.uint8)
    cv2.rectangle(canvas, (100, 100), (700, 500), (0, 0, 0), 4)
    cv2.line(canvas, (400, 100), (400, 500), (0, 0, 0), 3)
    mat = cv2.getRotationMatrix2D((400, 300), -angle_deg, 1.0)
    tilted = cv2.warpAffine(canvas, mat, (800, 600), borderValue=(255, 255, 255))
    ok, buf = cv2.imencode(".png", tilted)
    assert ok
    return buf.tobytes()


def _make_multipage_vector_pdf() -> bytes:
    doc = pymupdf.open()
    for idx, label in enumerate(["BOILER ROOM", "CHEMICAL STORAGE"], start=1):
        page = doc.new_page(width=500, height=400)
        page.draw_rect(pymupdf.Rect(30, 30, 470, 370))
        page.draw_line(pymupdf.Point(250, 30), pymupdf.Point(250, 370))
        page.insert_text((60, 80), f"FLOOR {idx} - {label}")
    return doc.tobytes()


def _make_industrial_dxf_bytes() -> bytes:
    doc = ezdxf.new("R2010")
    doc.header["$INSUNITS"] = 6  # metres
    doc.layers.add("WALLS")
    doc.layers.add("EQUIPMENT")
    doc.layers.add("FIRE_SAFETY")
    doc.layers.add("TEXT")

    msp = doc.modelspace()
    msp.add_lwpolyline([(0, 0), (20, 0), (20, 12), (0, 12)], close=True, dxfattribs={"layer": "WALLS"})
    msp.add_line((10, 0), (10, 12), dxfattribs={"layer": "WALLS"})
    msp.add_circle((5, 6), radius=1.5, dxfattribs={"layer": "EQUIPMENT"})
    msp.add_text("CHEMICAL TANK T-101", dxfattribs={"layer": "TEXT", "insert": (4, 8)})
    msp.add_text("FIRE EXTINGUISHER FE-01", dxfattribs={"layer": "FIRE_SAFETY", "insert": (15, 3)})

    buf = StringIO()
    doc.write(buf)
    return buf.getvalue().encode("utf-8")


def _make_svg_bytes() -> bytes:
    return (
        b'<svg xmlns="http://www.w3.org/2000/svg" xmlns:inkscape="http://www.inkscape.org/namespaces/inkscape" '
        b'width="800mm" height="600mm" viewBox="0 0 100 100">'
        b'<g id="layerWALL" inkscape:label="WALL">'
        b'<path d="M 10,10 L 90,10 L 90,90 L 10,90 Z"/>'
        b'</g>'
        b'<g id="layerDOOR_FIRE" inkscape:label="DOOR_FIRE">'
        b'<path d="M 45,10 A 10,10 0 0,0 55,20"/>'
        b'<text x="48" y="18">FM</text>'
        b'</g>'
        b'<line x1="50" y1="10" x2="50" y2="90" stroke="black"/>'
        b'<text x="20" y="30">TURBINE HALL</text>'
        b"</svg>"
    )


def test_raster_png_preprocessing_deskew_and_boundary(client):
    png_bytes = _make_skewed_blueprint_png(angle_deg=3.5)
    raw_sha = hashlib.sha256(png_bytes).hexdigest()

    up = client.post(
        "/api/blueprints/upload",
        files={"file": ("tilted_scan.png", png_bytes, "image/png")},
        data={"factory_id": "fac_1", "floor_id": "f1"},
    )
    assert up.status_code == 201
    bp_id = up.json()["blueprint_id"]

    proc = client.post(f"/api/blueprints/{bp_id}/process")
    assert proc.status_code == 200
    assert proc.json()["status"] == "stage_5_reconstructed"

    # Original raw file must remain byte-for-byte identical
    raw_file = client.get(f"/api/blueprints/{bp_id}/file")
    assert hashlib.sha256(raw_file.content).hexdigest() == raw_sha

    pages_res = client.get(f"/api/blueprints/{bp_id}/pages")
    assert pages_res.status_code == 200
    page_meta = pages_res.json()["pages"][0]
    assert page_meta["has_rendered_image"] is True
    assert page_meta["has_cleaned_image"] is True
    prep = page_meta["scale_info"]["preprocessing"]
    assert prep["rotation_applied"] is True
    assert abs(prep["skew_angle_deg"]) >= 1.5
    assert isinstance(prep["drawing_bbox"], list) and len(prep["drawing_bbox"]) == 4

    # Both rendered and cleaned PNGs are servable
    assert client.get(f"/api/blueprints/{bp_id}/pages/1/image?kind=rendered").status_code == 200
    assert client.get(f"/api/blueprints/{bp_id}/pages/1/image?kind=cleaned").status_code == 200


def test_multipage_vector_pdf_extraction(client):
    pdf_bytes = _make_multipage_vector_pdf()
    up = client.post(
        "/api/blueprints/upload",
        files={"file": ("plant_2floors.pdf", pdf_bytes, "application/pdf")},
        data={"factory_id": "fac_pdf", "floor_id": "multi"},
    )
    assert up.status_code == 201
    bp_id = up.json()["blueprint_id"]

    proc = client.post(f"/api/blueprints/{bp_id}/process")
    assert proc.status_code == 200

    pages_res = client.get(f"/api/blueprints/{bp_id}/pages")
    assert pages_res.status_code == 200
    assert pages_res.json()["page_count"] == 2

    parsed_res = client.get(f"/api/blueprints/{bp_id}/parsed")
    assert parsed_res.status_code == 200
    parsed = parsed_res.json()
    assert parsed["parsed"] is True
    assert parsed["vector_entity_count"] >= 4
    assert parsed["text_entity_count"] >= 2
    assert parsed["metadata"]["is_vector_pdf"] is True

    assert client.get(f"/api/blueprints/{bp_id}/pages/2/image?kind=rendered").status_code == 200
    assert client.get(f"/api/blueprints/{bp_id}/pages/2/image?kind=cleaned").status_code == 200


def test_dxf_cad_layer_entity_and_insunits_extraction(client):
    dxf_bytes = _make_industrial_dxf_bytes()
    up = client.post(
        "/api/blueprints/upload",
        files={"file": ("chem_plant.dxf", dxf_bytes, "application/dxf")},
        data={"factory_id": "fac_cad", "floor_id": "f1"},
    )
    assert up.status_code == 201
    bp_id = up.json()["blueprint_id"]
    assert up.json()["units"] == "unknown"

    proc = client.post(f"/api/blueprints/{bp_id}/process")
    assert proc.status_code == 200

    detail = client.get(f"/api/blueprints/{bp_id}").json()
    assert detail["units"] == "metres"
    assert detail["unit_source"] == "cad_metadata"

    parsed = client.get(f"/api/blueprints/{bp_id}/parsed").json()
    assert "WALLS" in parsed["layers"]
    assert "EQUIPMENT" in parsed["layers"]
    assert "FIRE_SAFETY" in parsed["layers"]
    assert parsed["vector_entity_count"] >= 3
    assert parsed["text_entity_count"] >= 2

    # Preview image generated for DXF
    assert client.get(f"/api/blueprints/{bp_id}/pages/1/image?kind=rendered").status_code == 200


def test_svg_parsing_and_dwg_missing_converter_behavior(client):
    svg_bytes = _make_svg_bytes()
    up_svg = client.post(
        "/api/blueprints/upload",
        files={"file": ("turbine.svg", svg_bytes, "image/svg+xml")},
        data={"factory_id": "fac_svg", "floor_id": "f1"},
    )
    assert up_svg.status_code == 201
    svg_id = up_svg.json()["blueprint_id"]
    assert client.post(f"/api/blueprints/{svg_id}/process").status_code == 200
    assert client.get(f"/api/blueprints/{svg_id}").json()["units"] == "millimetres"
    svg_parsed = client.get(f"/api/blueprints/{svg_id}/parsed").json()
    assert svg_parsed["text_entity_count"] == 2
    assert svg_parsed["vector_entity_count"] >= 5
    assert "WALL" in svg_parsed["layers"]
    assert "DOOR_FIRE" in svg_parsed["layers"]

    # DWG without external ODA/LibreDWG converter reports explicit blocked status & uncertainty
    dwg_bytes = b"AC1032" + b"\x00" * 64
    up_dwg = client.post(
        "/api/blueprints/upload",
        files={"file": ("legacy.dwg", dwg_bytes, "application/acad")},
        data={"factory_id": "fac_dwg", "floor_id": "f1"},
    )
    assert up_dwg.status_code == 201
    dwg_id = up_dwg.json()["blueprint_id"]
    proc_dwg = client.post(f"/api/blueprints/{dwg_id}/process")
    assert proc_dwg.status_code == 200
    assert proc_dwg.json()["status"] == "blocked_missing_converter"

    results_dwg = client.get(f"/api/blueprints/{dwg_id}/results").json()
    assert any(u["category"] == "dwg_converter_missing" for u in results_dwg["uncertainties"])
