# Architecture — Industrial Blueprint AI

Industrial Blueprint AI is a standalone blueprint and spatial intelligence microservice within the **AGNI** industrial safety platform.

## High-Level Flow

```text
AGNI-HAZEMAP / Standalone Frontend (React + Vite)
        │  HTTP / REST (/api/*)
        ▼
FastAPI Backend (api/main.py)
  ├── Stage 1: Validation, SHA-256 Immutable Storage, SQLAlchemy DB
  ├── Stage 2: Format Parsers (PDF, DXF, SVG, PNG/JPG, DWG) & OpenCV Deskew
  ├── Stage 3: RapidOCR + Multilingual Normalization + Text-to-Room Association
  ├── Stage 4: Equipment & Fire Safety Symbol Recognition (BFM/YFM/FMZ/HW)
  ├── Stage 5: Shapely Room Polygonization & NetworkX Connectivity Graph
  ├── Stage 6: Interactive Editor & Human Verification + Audit Log
  ├── Stage 7: Dataset Export, Sklearn Baseline & TF/Keras U-Net/CNN Training
  ├── Stage 8: Industrial Hazard Classification (BlueprintHazardPayloadV1)
  ├── Stage 9: Rules-Based Safety Zone & Egress Distance Engine
  └── Stage 10: Central Orchestrator Events & Stdio MCP Server
```

## Directory Layout
- `api/` — FastAPI entrypoint (`main.py`) and 5 domain routers (`blueprint_routes.py`, `hazard_routes.py`, `safety_zone_routes.py`, `training_routes.py`, `orchestrator_routes.py`).
- `config/` — Environment-driven Pydantic settings (`settings.py`) and equipment/symbol taxonomy (`taxonomy.py`).
- `src/` — Core processing, OCR, geometry, room reconstruction, ML inference/training, DB, storage, event bus, and MCP server.
- `models/` — Saved model weights (`models/ocr/text_classifier_sklearn.pkl`).
- `frontend/` — Independent React + Vite + Tailwind CSS testing & verification UI.
- `docker/` & `docker-compose.yml` — Production stack (PostgreSQL+PostGIS, Redis, MinIO, Backend, Frontend).
