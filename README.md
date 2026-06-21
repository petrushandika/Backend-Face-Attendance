# Face Attendance — Backend (FastAPI)

An AI-powered face recognition attendance API built using FastAPI, PostgreSQL, FAISS, and InsightFace.

## Tech Stack
- **Web Framework:** [FastAPI](https://fastapi.tiangolo.com) (Python 3.13 async)
- **Database:** PostgreSQL (via [Supabase](https://supabase.com) Cloud)
- **Vector Search:** FAISS (Facebook AI Vector Search) & pgvector (database fallback)
- **AI & ML Pipeline:**
  - **InsightFace (ArcFace R100 Buffalo_L):** 512-dimension face embedding generation
  - **OpenCV:** Image preprocessing and brightness checking
  - **Silent-Face-Anti-Spoofing:** Liveness check to detect print/replay presentation attacks
- **Caching & Queue:** Redis (session storage, token blacklist) & Celery (async background tasks)
- **Security:** AES-256-GCM (at-rest embedding encryption), bcrypt (password hashing), JWT RS256 (asymmetric auth tokens)
- **Linter & Formatter:** Ruff, MyPy (static type check), and Pytest (unit testing)

## Project Structure
```
Backend/
├── app/
│   ├── core/         # Security (security.py), dependencies (deps.py), custom exceptions
│   ├── face/         # AI models (detect, liveness, embed, match, encrypt, index, pipeline)
│   ├── route/        # API route handlers (auth, enroll, recognize, attend, user, ws)
│   ├── model/        # Pydantic schemas (user, attend, response)
│   ├── repo/         # Database access layer (user, embed, attend)
│   └── worker/       # Celery asynchronous tasks (celery, enroll, reindex)
├── tests/            # Test suites
├── .env.example      # Template environment file
├── pyproject.toml    # Tool configurations (ruff, mypy, pytest)
└── requirements.txt  # Python package dependencies
```

## Getting Started

### 1. Prerequisites
- Python 3.13+ installed.
- Redis server running locally or in Docker.

### 2. Set Up Virtual Environment
Create and activate a Python virtual environment:
```bash
python3 -m venv .venv
source .venv/bin/activate
```

### 3. Install Dependencies
```bash
pip install -r requirements.txt
```

### 4. Configure Environment Variables
Copy `.env.example` to `.env` and fill in the required keys:
```bash
cp .env.example .env
```

### 5. Running the API Server
Start the Uvicorn development server:
```bash
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

### 6. Code Quality & Formatting
Run Ruff to format and lint the code:
```bash
ruff check app/
```
