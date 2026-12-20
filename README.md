# Industrial Blueprint AI

Production-oriented Industrial Blueprint Understanding AI for AI-based industrial fire prediction, prevention, and emergency response.

## Implemented Stages (Stages 1–10 Complete)

1. **Stage 1 — Core API, Database & Immutable Ingestion**: FastAPI, Pydantic v2, SQLAlchemy ORM (PostgreSQL/PostGIS + SQLite dev), SHA-256 immutable raw file storage, audit logging, and React + Vite + Tailwind SVG viewer.
2. **Stage 2 — Format Parsing & OpenCV Preprocessing**: Native vector & raster ingestion for PDF (PyMuPDF), DXF (`ezdxf`), SVG (`svgpathtools`), PNG/JPG/JPEG, DWG converter integration, rotation deskew, and drawing boundary extraction.
3. **Stage 3 — Multilingual OCR & Structural Extraction**: `RapidOCREngine` + multi-language-to-English normalization, wall/text separation, room polygonization, and spatial text-to-room association.
4. **Stage 4 — Equipment & Fire Safety Symbol Recognition**: Standardized taxonomy mapping for equipment, boilers, tanks, electrical panels, fire extinguishers, alarms, smoke detectors, sprinklers, and exit signs (`BFM`/`YFM`/`FMZ`/`HW`).
5. **Stage 5 — Room Reconstruction & Connectivity Engine**: Shapely wall snapping, dangling/open-boundary detection, door-to-room association, and NetworkX spatial connectivity graphs.
6. **Stage 6 — Interactive Blueprint Editor & Human Verification**: Drag-and-drop room polygon vertex editing, object placement/relocation, split & side-by-side Original vs. Processed comparison, uncertainty resolution, and full audit history.
7. **Stage 7 — Dataset Annotation & TensorFlow Training Pipelines**: Label Studio / CVAT configs, zero-leakage source-drawing splits, COCO/mask dataset export, scikit-learn text baseline, and TensorFlow/Keras U-Net & symbol CNN training with mAP / IoU / F1 / CER / WER metrics.
8. **Stage 8 — Industrial Hazard Classification Interface**: Decoupled handoff payload (`BlueprintHazardPayloadV1`), SDS (NFPA/CAS) + operational context evaluation, fire-protection gap detection, and explicit clarification requests for unknown materials.
9. **Stage 9 — Rules-Based Safety Zone Engine**: Enforces confirmed units and human verification before computing NetworkX egress travel distances (in metres) and fire buffer zones (`certified_fire_plan=False` screening only).
10. **Stage 10 — Central AI Orchestrator & MCP Server**: Redis Streams / local event feed (`/api/orchestrator/events`), single-call orchestration (`/api/orchestrator/blueprints/{id}/run-pipeline`), and stdio JSON-RPC 2.0 MCP server (`src.mcp_server.server`) for Operator AI tools.

---

## Quick Start (Local Windows Dev)

### 1. Backend
```bat
cd /d "D:\Blueprint Ai"
pip install -r requirements.txt
python -m uvicorn api.main:app --reload --port 8000
```

### 2. Frontend
```bat
cd /d "D:\Blueprint Ai\frontend"
npm.cmd install
npm.cmd run dev
```
Open `http://localhost:5173/` (UI) and `http://127.0.0.1:8000/docs` (Swagger API docs).

### 3. Run Operator AI MCP Server (stdio JSON-RPC)
```bat
cd /d "D:\Blueprint Ai"
python -m src.mcp_server
```
Available MCP tools: `list_blueprints`, `get_blueprint_summary`, `get_room_connectivity`, `run_hazard_classification`, `evaluate_safety_zones`, `export_blueprint_v1`.

### 4. Run Automated Tests
```bat
cd /d "D:\Blueprint Ai"
python -m pytest -p no:cacheprovider
```

## Production Stack (Docker Compose)
```bat
docker compose up --build
```
Starts PostgreSQL 16 + PostGIS 3.4, Redis 7, MinIO object storage, FastAPI backend, and Vite React frontend.

---

## Running in VS Code (Recommended)

1. Open the extracted `Blueprint Ai` folder in **VS Code** (`File -> Open Folder...`).
2. Install dependencies once (in VS Code terminal):
   ```powershell
   pip install -r requirements.txt
   cd frontend
   npm install
   cd ..
   ```
3. Press **`Ctrl+Shift+B`** (or **Terminal -> Run Task... -> `Start Blueprint AI (Backend + Frontend)`**) to start both:
   - **Frontend UI**: `http://localhost:5173/`
   - **Backend API**: `http://127.0.0.1:8000/docs`
4. To run all automated tests: **Terminal -> Run Task... -> `Run Full Test Suite (Pytest)`** (or `python -m pytest -p no:cacheprovider`).
