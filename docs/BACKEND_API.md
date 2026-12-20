# Backend API Reference

**Base URL (Local):** `http://127.0.0.1:8000`  
**Swagger UI:** `http://127.0.0.1:8000/docs`  
**OpenAPI JSON:** `http://127.0.0.1:8000/openapi.json`

## System Endpoints
- `GET /` — Service metadata and links.
- `GET /api/health` — Health check returning `status`, `app`, `storage_backend`, `database_driver`, and `supported_formats`.
- `GET /api/taxonomy` — Standardized equipment & fire-safety symbol taxonomy (`BFM`, `YFM`, `FMZ`, `HW`).

## Domain Routers
1. **Blueprints (`api/blueprint_routes.py`, prefix `/api/blueprints`):**
   - Upload, list, inspect, run processing pipeline, edit room polygons/objects, verify layout, and view audit history.
2. **Hazards (`api/hazard_routes.py`, prefix `/api/hazards`):**
   - Evaluate `BlueprintHazardPayloadV1` with SDS (NFPA/CAS) and operational context; detect fire-protection gaps.
3. **Safety Zones (`api/safety_zone_routes.py`, prefix `/api/safety-zones`):**
   - Compute NetworkX egress travel distances (metres) and fire buffer zones (`certified_fire_plan=False` screening).
4. **Training (`api/training_routes.py`, prefix `/api/training`):**
   - Dataset export, annotation config generation, baseline & TF model training triggers.
5. **Orchestrator (`api/orchestrator_routes.py`, prefix `/api/orchestrator`):**
   - `/api/orchestrator/events` (Redis Streams / local event feed) and `/api/orchestrator/blueprints/{id}/run-pipeline`.
