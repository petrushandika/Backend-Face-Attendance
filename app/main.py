from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware

from app.config import settings
from app.core.exceptions import http_exception_handler
from app.route.auth import router as auth_router

def create_app() -> FastAPI:
    app = FastAPI(
        title="Face Attendance API",
        version="1.0.0",
        docs_url="/docs" if settings.app_env == "development" else None,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.add_exception_handler(HTTPException, http_exception_handler)

    app.include_router(auth_router)

    @app.get("/health")
    async def health_check():
        return {"status": "ok", "env": settings.app_env}

    return app

app = create_app()