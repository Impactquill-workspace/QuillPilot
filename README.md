# QuillPilot

Standalone Chrome Extension (Manifest V3) + FastAPI Backend + SQLAlchemy + Redis/Celery email campaign platform.

## Project Structure

- `main.py` — Root backend entrypoint (`uvicorn main:app --reload` or `python main.py`)
- `extension/` — Chrome Extension MV3 (TypeScript + React + Vite)
- `backend/` — FastAPI backend, SQLAlchemy + Alembic, provider adapter layer
- `workers/` — Celery workers and Celery Beat scheduler
- `dashboard/` — Standalone React web dashboard (expanded in Phase 4)
- `tests/` — Pytest suite
- `docs/` — Architecture and phase documentation

## Quick Start (Run Directly from Project Root)

### 1. Environment Variables
Copy `.env.example` to `.env`:
```powershell
Copy-Item .env.example .env
```
By default `.env.example` uses local SQLite (`quillpilot.db`) so you can run the API immediately without installing PostgreSQL. Switch `DATABASE_URL` to PostgreSQL when needed.

### 2. Install Python Dependencies & Start Backend (from root)
```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
uvicorn main:app --reload --port 8000
```
Or simply:
```powershell
python main.py
```
API docs: `http://localhost:8000/docs` | Health check: `http://localhost:8000/api/v1/health`

### 3. Run Tests & Migrations (from root)
```powershell
pytest
alembic -c backend/alembic.ini upgrade head
```

### 4. Run Celery Worker (from root, when Redis is running)
```powershell
celery -A workers.celery_app:celery_app worker --loglevel=info --pool=solo
```

### 5. Build Chrome Extension
```powershell
cd extension
npm install
npm run build
```
Load `extension/dist` in Chrome at `chrome://extensions` with **Developer mode** enabled -> **Load unpacked**.

### 6. Run Web Dashboard
```powershell
cd dashboard
npm install
npm run dev
```
