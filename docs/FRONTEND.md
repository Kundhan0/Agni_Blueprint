# Standalone Testing Frontend

The `frontend/` directory contains an independent React 18 + Vite 7 + Tailwind CSS v3 application for testing and human-in-the-loop verification.

## Configuration
- Copy `frontend/.env.example` to `frontend/.env` if you want to target a non-default backend URL:
  ```env
  VITE_API_BASE_URL=http://localhost:8000
  ```
- When `VITE_API_BASE_URL` is unset, Vite's dev server proxies `/api/*` to `http://127.0.0.1:8000` (configured in `frontend/vite.config.js`).

## Running Locally
```bash
cd frontend
npm install
npm run dev
```
Open `http://localhost:5173/`.

## Production Build
```bash
cd frontend
npm run build
```
