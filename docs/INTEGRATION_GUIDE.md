# AGNI Platform Integration Guide

This service is designed to operate independently and integrate with the central **AGNI Central Backend / API Gateway** and **AGNI-HAZEMAP** frontend without coupling internal Python modules.

## Integration Contract
- **Health Check:** `GET /api/health`
- **Single-Call Pipeline:** `POST /api/orchestrator/blueprints/{id}/run-pipeline`
- **Event Feed:** `GET /api/orchestrator/events` (backed by Redis Streams `blueprint_ai:events` in production)
- **Hazard Handoff Schema:** `BlueprintHazardPayloadV1` (`src/hazard_interface/schemas.py`)
- **MCP Server (Operator AI):** `python -m src.mcp_server` (stdio JSON-RPC 2.0)

## CORS & Security
- Configure `CORS_ORIGINS` in `.env` to include the AGNI-HAZEMAP / API Gateway origin(s).
- Set `API_KEY` in staging/production to enforce authenticated access.
