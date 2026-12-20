# PROJECT AUDIT — Industrial Blueprint AI

**Date:** 2026-12-20  
**Stage:** Stage 1 — Inspection Only (no existing files modified)  
**Project Path:** `/home/kundhan/Documents/Blueprint_Ai_Shareable/Blueprint Ai`

---

## 1. Project Identity & Purpose

- **Project Name:** Industrial Blueprint AI (`industrial-blueprint-ai-frontend` / `Industrial Blueprint AI`)
- **Primary Classification:** **Blueprint / Spatial Intelligence Service & Complete Application (Backend + Standalone Frontend + Training/Evaluation Pipeline + MCP Server)**
- **Purpose:** Production-oriented industrial blueprint understanding AI for industrial fire prediction, prevention, and emergency response. It ingests CAD/vector/raster blueprints (PDF, PNG, JPG/JPEG, DXF, SVG, IFC, DWG), extracts geometry/walls/rooms/doors, runs multilingual OCR, recognizes equipment and fire safety symbols, builds spatial connectivity graphs, supports human-in-the-loop interactive editing, evaluates industrial hazards & safety zones, and exposes an orchestrator + stdio MCP server.

---

## 2. Architecture Overview

### 2.1 Backend (`api/` + `src/` + `config/`)
- **Framework:** FastAPI (`api/main.py`) with Pydantic v2 (`pydantic-settings`), SQLAlchemy 2.x ORM (`src/db/`), and Uvicorn.
- **API Routers (`api/`):**
  - `api/blueprint_routes.py` — Blueprint upload, immutable raw storage, parsing, preprocessing, OCR, geometry, room reconstruction, interactive editing, verification, and audit history.
  - `api/hazard_routes.py` — Stage 8 industrial hazard classification (`BlueprintHazardPayloadV1`, SDS/NFPA/CAS evaluation, fire-protection gap detection).
  - `api/safety_zone_routes.py` — Stage 9 rules-based safety zone & NetworkX egress travel distance engine (`certified_fire_plan=False` screening).
  - `api/training_routes.py` — Stage 7 dataset export, annotation configs, baseline & TF model training triggers.
  - `api/orchestrator_routes.py` — Stage 10 central orchestrator (`/api/orchestrator/events`, `/api/orchestrator/blueprints/{id}/run-pipeline`).
  - System endpoints in `api/main.py`: `GET /`, `GET /api/health`, `GET /api/taxonomy`.
- **Core Modules (`src/`):**
  - `src/blueprint_pipeline.py` — End-to-end pipeline coordinator.
  - `src/parsers/` — PDF (`PyMuPDF`), DXF (`ezdxf`), SVG (`svgpathtools`), PNG/JPG (`image_parser.py`), DWG (`dwg_converter.py`).
  - `src/preprocessing/` — Deskew, drawing boundary extraction, text removal (`image_preprocessor.py`, `text_remover.py`).
  - `src/ocr/` — `RapidOCREngine` (`rapidocr-onnxruntime`), multilingual-to-English normalization (`translator.py`), `text_classifier.py`, `text_associator.py`, `text_merger.py`.
  - `src/detection/` & `src/geometry/` — Structural CV & vector geometry extraction.
  - `src/equipment_extraction/` — Equipment & fire safety symbol recognition + taxonomy matching (`BFM`/`YFM`/`FMZ`/`HW`).
  - `src/room_extraction/` — Shapely wall snapping, polygon reconstruction, NetworkX connectivity graph.
  - `src/segmentation/` — TensorFlow/Keras U-Net & symbol CNN inference (`tf_inference.py`).
  - `src/hazard_interface/` & `src/safety_zone_interface/` — Decoupled Stage 8 & Stage 9 engines/clients.
  - `src/training/` — Label Studio / CVAT annotation pipeline, dataset registry/exporter, scikit-learn baseline, TF/Keras training & evaluator.
  - `src/mcp_server/` — Stdio JSON-RPC 2.0 MCP server (`python -m src.mcp_server`).
  - `src/db/`, `src/storage/`, `src/events/`, `src/validation/`, `src/schemas/` — SQLAlchemy models/session, local/S3(MinIO) storage, Redis Streams / local event bus, file validation, Pydantic schemas.

### 2.2 Frontend (`frontend/`)
- **Stack:** React 18 + Vite 7 + Tailwind CSS v3 + `lucide-react`.
- **Components (`frontend/src/components/`):**
  - `UploadPanel.jsx`, `BlueprintList.jsx`, `BlueprintViewer.jsx` (interactive SVG canvas, drag-and-drop vertex editing, split/side-by-side comparison), `InspectorPanel.jsx`, `LayerControlPanel.jsx`, `SelectedObjectEditor.jsx`.
- **API Client:** `frontend/src/api/client.js` (uses `/api` proxied via `frontend/vite.config.js`).
- **Note:** `frontend/vite.config.js` was temporarily edited during earlier local troubleshooting (`8000` -> `8001`).

### 2.3 Database & Storage
- **Dev:** SQLite (`data/blueprint_ai.db`, ~26M `data/` total).
- **Prod (Docker):** PostgreSQL 16 + PostGIS 3.4 (`docker/init_postgis.sql`), Redis 7, MinIO S3-compatible object storage.

### 2.4 Models & Weights (`models/`)
- `models/ocr/text_classifier_sklearn.pkl` (~21 KB) — scikit-learn text baseline model.
- TensorFlow/Keras U-Net & symbol CNN architectures are defined in `src/training/tf_models.py` and `src/segmentation/tf_inference.py`.

### 2.5 Datasets, Annotations & Outputs (`data/`, `outputs/`)
- `data/raw/` — Raw uploaded/sample blueprints (`dxf`, `ifc`, `jpeg`, `jpg`, `png`, `svg`).
- `data/processed/` — Intermediate outputs (`cleaned_drawings`, `converted_images`, `extracted_geometry`, `extracted_text`, `segmented_rooms`).
- `data/annotations/` — `ANNOTATION_GUIDELINES.md`, `cvat_labels.json`, `label_studio_industrial.xml`, `bounding_boxes/`, `wall_annotations/`.
- `data/datasets/` — `dataset_registry.json`, `industrial_blueprints/` (`train.json`, `val.json`, `test.json`, `images/`).
- `outputs/` — `extracted_blueprints/`, `room_json/`, `validation_reports/` (~556 KB).

### 2.6 Testing Infrastructure (`tests/`)
- 10 stage-aligned test suites: `test_stage1_api.py` through `test_stage10_orchestrator_mcp.py`, plus `conftest.py` and `pytest.ini`.

### 2.7 Deployment & Configuration
- `docker-compose.yml`, `docker/Dockerfile.backend`, `docker/Dockerfile.frontend`, `docker/init_postgis.sql`.
- `.env.example` (no `.env` committed), `config/settings.py`, `config/taxonomy.py`.
- `requirements.txt` (requires Python 3.12 due to `rapidocr-onnxruntime>=1.4.0` `<3.13` constraint).

### 2.8 Git Status
- **Not a Git repository** (`fatal: not a git repository`). No `.git` directory, branches, or remotes exist yet.
- Local `.venv/` (Python 3.14, incomplete) and `.venv312/` (Python 3.12, working) exist in the project root from earlier setup.
