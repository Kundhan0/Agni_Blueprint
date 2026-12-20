"""MCP (Model Context Protocol) JSON-RPC 2.0 server exposing Blueprint AI tools for the Operator AI.

Note: MCP is exposed strictly as an Operator AI tool interface, never as the internal
communication bus between blueprint processing modules.
"""

import json
import sys
from typing import Any, Callable, Dict, List, Optional

from sqlalchemy.orm import Session, sessionmaker

from src.blueprint_pipeline import BlueprintPipelineService
from src.db.models import Blueprint
from src.db.session import SessionLocal
from src.hazard_interface import (
    HazardClassificationRequest,
    build_hazard_handoff_payload,
    dispatch_to_hazard_classifier,
)
from src.safety_zone_interface import (
    SafetyZoneRequest,
    build_safety_zone_payload,
    dispatch_to_safety_zone_engine,
)

MCP_TOOLS: List[Dict[str, Any]] = [
    {
        "name": "list_blueprints",
        "description": "List uploaded industrial blueprints with processing status, verification status, and units.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "limit": {"type": "integer", "minimum": 1, "maximum": 100, "default": 20},
            },
        },
    },
    {
        "name": "get_blueprint_summary",
        "description": "Return structured rooms, equipment, fire safety symbols, uncertainties, and metadata for a blueprint.",
        "inputSchema": {
            "type": "object",
            "properties": {"blueprint_id": {"type": "string"}},
            "required": ["blueprint_id"],
        },
    },
    {
        "name": "get_room_connectivity",
        "description": "Return Stage 5 room-to-room connectivity graph, doors, emergency exits, and dangling endpoints.",
        "inputSchema": {
            "type": "object",
            "properties": {"blueprint_id": {"type": "string"}},
            "required": ["blueprint_id"],
        },
    },
    {
        "name": "run_hazard_classification",
        "description": "Run Stage 8 Hazard Classification on a blueprint with optional Safety Data Sheets (SDS) and operational context.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "blueprint_id": {"type": "string"},
                "sds_records": {"type": "array", "items": {"type": "object"}},
                "hot_work_permitted": {"type": "boolean", "default": False},
            },
            "required": ["blueprint_id"],
        },
    },
    {
        "name": "evaluate_safety_zones",
        "description": "Run Stage 9 rules-based Safety Zone Engine screening (enforces verified geometry & confirmed units unless allow_provisional=true).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "blueprint_id": {"type": "string"},
                "allow_provisional": {"type": "boolean", "default": False},
            },
            "required": ["blueprint_id"],
        },
    },
    {
        "name": "export_blueprint_v1",
        "description": "Export full versioned BlueprintOutputV1 JSON for downstream modules.",
        "inputSchema": {
            "type": "object",
            "properties": {"blueprint_id": {"type": "string"}},
            "required": ["blueprint_id"],
        },
    },
]


class BlueprintMCPServer:
    """Stateless JSON-RPC 2.0 MCP server dispatching Operator AI calls to BlueprintPipelineService."""

    def __init__(
        self,
        session_factory: Callable[[], Session] = SessionLocal,
        pipeline_service: Optional[BlueprintPipelineService] = None,
    ):
        self.session_factory = session_factory
        self.pipeline = pipeline_service or BlueprintPipelineService()

    def _call_tool(self, name: str, arguments: Dict[str, Any]) -> Dict[str, Any]:
        db = self.session_factory()
        try:
            if name == "list_blueprints":
                limit = int(arguments.get("limit", 20))
                rows = db.query(Blueprint).order_by(Blueprint.created_at.desc()).limit(limit).all()
                return {
                    "count": len(rows),
                    "blueprints": [
                        {
                            "blueprint_id": b.id,
                            "factory_id": b.factory_id,
                            "floor_id": b.floor_id,
                            "filename": b.original_filename,
                            "status": b.status,
                            "verification_status": b.verification_status,
                            "units": b.units,
                        }
                        for b in rows
                    ],
                }

            blueprint_id = str(arguments.get("blueprint_id") or "").strip()
            if not blueprint_id:
                raise ValueError("Missing required parameter 'blueprint_id'.")
            bp = db.query(Blueprint).filter(Blueprint.id == blueprint_id).first()
            if not bp:
                raise ValueError(f"Blueprint '{blueprint_id}' not found.")

            output = self.pipeline.build_output_schema(bp)

            if name == "get_blueprint_summary":
                return {
                    "blueprint_id": bp.id,
                    "factory_id": bp.factory_id,
                    "floor_id": bp.floor_id,
                    "units": bp.units,
                    "verification_status": bp.verification_status,
                    "rooms": [r.model_dump(mode="json") for r in output.rooms],
                    "equipment": [e.model_dump(mode="json") for e in output.equipment],
                    "safety_symbols": [s.model_dump(mode="json") for s in output.safety_symbols],
                    "uncertainties": [u.model_dump(mode="json") for u in output.uncertainties],
                }

            if name == "get_room_connectivity":
                meta = bp.metadata_json or {}
                return {
                    "blueprint_id": bp.id,
                    "doors": [d.model_dump(mode="json") for d in output.doors],
                    "connections": [c.model_dump(mode="json") for c in output.connections],
                    "dangling_endpoint_count": meta.get("dangling_endpoint_count", 0),
                    "graph_summary": meta.get("connectivity_graph", {}),
                }

            if name == "run_hazard_classification":
                hz_payload = build_hazard_handoff_payload(output, bp.verification_status)
                req = HazardClassificationRequest(
                    sds_records=arguments.get("sds_records") or [],
                    operational_context={"hot_work_permitted": bool(arguments.get("hot_work_permitted", False))},
                )
                report = dispatch_to_hazard_classifier(hz_payload, req, settings=self.pipeline.settings)
                return report.model_dump(mode="json")

            if name == "evaluate_safety_zones":
                hz_payload = build_hazard_handoff_payload(output, bp.verification_status)
                hz_report = dispatch_to_hazard_classifier(
                    hz_payload, HazardClassificationRequest(), settings=self.pipeline.settings
                )
                sz_payload = build_safety_zone_payload(output, hz_report, bp.verification_status)
                sz_report = dispatch_to_safety_zone_engine(
                    sz_payload,
                    SafetyZoneRequest(allow_provisional=bool(arguments.get("allow_provisional", False))),
                    settings=self.pipeline.settings,
                )
                return sz_report.model_dump(mode="json")

            if name == "export_blueprint_v1":
                return output.model_dump(mode="json")

            raise ValueError(f"Unknown MCP tool: {name}")
        finally:
            db.close()

    def handle_jsonrpc_message(self, message: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """Process a single JSON-RPC 2.0 MCP request and return the response dict (or None for notifications)."""
        req_id = message.get("id")
        method = message.get("method")
        params = message.get("params") or {}

        if method == "notifications/initialized":
            return None

        if method == "initialize":
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "protocolVersion": "2024-11-05",
                    "serverInfo": {"name": "industrial-blueprint-ai-mcp", "version": "1.0.0"},
                    "capabilities": {"tools": {}},
                },
            }

        if method == "tools/list":
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {"tools": MCP_TOOLS},
            }

        if method == "tools/call":
            tool_name = params.get("name")
            arguments = params.get("arguments") or {}
            try:
                data = self._call_tool(tool_name, arguments)
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "content": [{"type": "text", "text": json.dumps(data, indent=2)}],
                        "isError": False,
                    },
                }
            except Exception as exc:
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "content": [{"type": "text", "text": str(exc)}],
                        "isError": True,
                    },
                }

        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "error": {"code": -32601, "message": f"Method not found: {method}"},
        }


def run_stdio_server() -> None:
    """Run newline-delimited JSON-RPC 2.0 MCP server over stdin/stdout."""
    server = BlueprintMCPServer()
    for line in sys.stdin:
        raw = line.strip()
        if not raw:
            continue
        try:
            msg = json.loads(raw)
        except json.JSONDecodeError:
            resp = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}}
            sys.stdout.write(json.dumps(resp) + "\n")
            sys.stdout.flush()
            continue
        resp = server.handle_jsonrpc_message(msg)
        if resp is not None:
            sys.stdout.write(json.dumps(resp) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    run_stdio_server()
