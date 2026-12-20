"""Stage 10 tests: Central AI Orchestrator endpoints, event stream feed, and Operator AI MCP JSON-RPC server."""

from io import StringIO
import json
import ezdxf

from api.dependencies import get_pipeline_service
from src.db.session import get_db
from src.mcp_server import BlueprintMCPServer


def _make_stage10_dxf() -> bytes:
    doc = ezdxf.new("R2010")
    doc.header["$INSUNITS"] = 6
    msp = doc.modelspace()
    for p1, p2 in [((0, 0), (20, 0)), ((20, 0), (20, 10)), ((20, 10), (0, 10)), ((0, 10), (0, 0))]:
        msp.add_line(p1, p2, dxfattribs={"layer": "WALL"})
    msp.add_line((10, 0), (10, 10), dxfattribs={"layer": "WALL"})
    msp.add_line((10, 4.0), (10, 5.5), dxfattribs={"layer": "DOOR"})
    msp.add_line((20, 4.0), (20, 5.5), dxfattribs={"layer": "EXIT"})
    msp.add_text("BOILER ROOM", dxfattribs={"layer": "ROOM_LABEL", "insert": (5, 5)})
    msp.add_text("BOILER B-01", dxfattribs={"layer": "EQUIPMENT", "insert": (4, 3)})
    msp.add_text("CONTROL ROOM", dxfattribs={"layer": "ROOM_LABEL", "insert": (15, 5)})
    buf = StringIO()
    doc.write(buf)
    return buf.getvalue().encode("utf-8")


def test_stage10_orchestrator_run_pipeline_summary_and_events(client):
    up = client.post(
        "/api/blueprints/upload",
        files={"file": ("orch_plant.dxf", _make_stage10_dxf(), "application/dxf")},
        data={"factory_id": "fac_s10", "floor_id": "f1"},
    )
    assert up.status_code == 201
    bp_id = up.json()["blueprint_id"]

    # End-to-end orchestrator run (Stages 2-5 -> Stage 8 -> Stage 9)
    orch_res = client.post(
        f"/api/orchestrator/blueprints/{bp_id}/run-pipeline",
        json={
            "force_reprocess": True,
            "safety_zone_request": {"allow_provisional": True},
        },
    )
    assert orch_res.status_code == 200
    orch = orch_res.json()
    assert len(orch["blueprint"]["rooms"]) == 2
    assert orch["hazard_assessment"]["overall_fire_risk"] == "high"
    assert orch["safety_zone_assessment"]["status"] == "provisional_unverified"

    summary_res = client.get(f"/api/orchestrator/blueprints/{bp_id}/summary")
    assert summary_res.status_code == 200
    summary = summary_res.json()
    assert summary["room_count"] == 2
    assert summary["hazard_assessment"]["overall_fire_risk"] == "high"
    assert summary["safety_zone_assessment"]["status"] == "provisional_unverified"

    events_res = client.get("/api/orchestrator/events", params={"blueprint_id": bp_id})
    assert events_res.status_code == 200
    ev_types = {ev["event_type"] for ev in events_res.json()["events"]}
    assert "blueprint.uploaded" in ev_types
    assert "blueprint.orchestration_completed" in ev_types


def test_stage10_mcp_server_initialize_list_and_call_tools(client):
    up = client.post(
        "/api/blueprints/upload",
        files={"file": ("mcp_plant.dxf", _make_stage10_dxf(), "application/dxf")},
        data={"factory_id": "fac_mcp", "floor_id": "f1"},
    )
    bp_id = up.json()["blueprint_id"]
    assert client.post(f"/api/blueprints/{bp_id}/process").status_code == 200

    # Wire MCP server directly to the isolated test DB session & pipeline service
    db_override = client.app.dependency_overrides[get_db]
    pipeline = client.app.dependency_overrides[get_pipeline_service]()

    def session_factory():
        gen = db_override()
        return next(gen)

    mcp = BlueprintMCPServer(session_factory=session_factory, pipeline_service=pipeline)

    init_resp = mcp.handle_jsonrpc_message({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
    assert init_resp["result"]["serverInfo"]["name"] == "industrial-blueprint-ai-mcp"

    list_resp = mcp.handle_jsonrpc_message({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
    tool_names = {t["name"] for t in list_resp["result"]["tools"]}
    assert {
        "list_blueprints",
        "get_blueprint_summary",
        "get_room_connectivity",
        "run_hazard_classification",
        "evaluate_safety_zones",
        "export_blueprint_v1",
    }.issubset(tool_names)

    for tool_name, args in [
        ("list_blueprints", {"limit": 5}),
        ("get_blueprint_summary", {"blueprint_id": bp_id}),
        ("get_room_connectivity", {"blueprint_id": bp_id}),
        ("run_hazard_classification", {"blueprint_id": bp_id}),
        ("evaluate_safety_zones", {"blueprint_id": bp_id, "allow_provisional": True}),
        ("export_blueprint_v1", {"blueprint_id": bp_id}),
    ]:
        call_resp = mcp.handle_jsonrpc_message(
            {
                "jsonrpc": "2.0",
                "id": 10,
                "method": "tools/call",
                "params": {"name": tool_name, "arguments": args},
            }
        )
        assert call_resp["result"]["isError"] is False
        parsed = json.loads(call_resp["result"]["content"][0]["text"])
        if tool_name == "list_blueprints":
            assert parsed["count"] >= 1
        elif tool_name == "run_hazard_classification":
            assert parsed["overall_fire_risk"] == "high"
        elif tool_name == "evaluate_safety_zones":
            assert parsed["certified_fire_plan"] is False
        elif tool_name == "export_blueprint_v1":
            assert parsed["blueprint_id"] == bp_id
