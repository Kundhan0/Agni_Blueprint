# Deployment Guide

## 1. Local Development (Python 3.12 + Node.js)
```bash
python3.12 -m venv .venv312
source .venv312/bin/activate
pip install -r requirements.txt
cp .env.example .env
python -m uvicorn api.main:app --reload --port 8000
```
In a second terminal:
```bash
cd frontend
npm install
npm run dev
```

## 2. Production Stack (Docker Compose)
```bash
docker compose up --build
```
Starts:
- **PostgreSQL 16 + PostGIS 3.4** (`5432`)
- **Redis 7** (`6379`)
- **MinIO** (`9000` API, `9001` Console)
- **FastAPI Backend** (`8000`)
- **React/Vite Frontend** (`5173`)

## Environment Variables
See `.env.example` for all supported variables (`DATABASE_URL`, `STORAGE_BACKEND`, `REDIS_URL`, `CORS_ORIGINS`, `API_KEY`, `MAX_UPLOAD_MB`).
