"""Entry point backend — membuat instance FastAPI dan merakit semua komponen.

Alur saat server dinyalakan (uvicorn app.main:app):
1. `create_app()` dipanggil → instance FastAPI dibuat.
2. Middleware CORS dipasang agar Flutter app (origin berbeda) boleh mengakses API.
3. Semua router (auth, users, enroll, dst.) didaftarkan ke app.
4. `lifespan` berjalan: buka pool database, konek Redis, dan load FAISS index
   (semua embedding wajah dibaca dari database ke memori untuk pencarian cepat).

Kalau database/Redis belum jalan, server TETAP hidup — hanya endpoint yang
butuh database yang akan error. Ini disengaja agar /health dan /docs tetap
bisa diakses saat development.
"""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware

from app.config import settings
from app.core.exceptions import http_exception_handler
from app.db import close_pool, get_pool
from app.redis import close_redis, get_redis
from app.route.attend import router as attend_router
from app.route.auth import router as auth_router
from app.route.enroll import router as enroll_router
from app.route.recognize import router as recognize_router
from app.route.session import router as session_router
from app.route.user import router as user_router
from app.route.ws import router as ws_router

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Kode sebelum `yield` berjalan saat startup, sesudahnya saat shutdown."""
    try:
        await get_pool()
        # Import di sini (bukan di atas file) agar library AI yang berat
        # tidak ikut ter-load saat testing yang tidak butuh FAISS.
        from app.face import index

        count = await index.rebuild()
        logger.info("Startup: FAISS index loaded (%d embeddings)", count)
    except Exception:
        logger.exception("Startup: database/FAISS unavailable — DB endpoints will fail")
    try:
        await get_redis()
    except Exception:
        logger.exception("Startup: Redis unavailable")

    yield  # ---- server melayani request di titik ini ----

    await close_pool()
    await close_redis()


def create_app() -> FastAPI:
    app = FastAPI(
        title="Face Attendance API",
        version="1.0.0",
        # Swagger UI hanya aktif saat development — di production disembunyikan
        # agar struktur API tidak terekspos ke publik.
        docs_url="/docs" if settings.app_env == "development" else None,
        lifespan=lifespan,
    )

    # CORS: tanpa ini, browser/Flutter web akan memblokir request lintas origin.
    # allow_origins=["*"] hanya pantas untuk development — batasi di production.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # Semua HTTPException (401, 404, dll.) diubah formatnya menjadi envelope
    # {success, message, data} yang konsisten — lihat core/exceptions.py.
    # type ignore: signature handler bawaan starlette terlalu longgar untuk subclass.
    app.add_exception_handler(HTTPException, http_exception_handler)  # type: ignore[arg-type]

    app.include_router(auth_router)       # /login /refresh /logout
    app.include_router(user_router)       # /users CRUD
    app.include_router(enroll_router)     # /enroll pendaftaran wajah
    app.include_router(recognize_router)  # /recognize uji satu frame
    app.include_router(attend_router)     # /attend rekap + /audit
    app.include_router(session_router)    # /sessions jadwal absensi
    app.include_router(ws_router)         # /stream WebSocket live feed

    @app.get("/health")
    async def health_check() -> dict[str, object]:
        """Health check — dipakai Docker healthcheck dan monitoring.

        `faiss_embeddings` menunjukkan berapa wajah yang ter-load di index;
        0 artinya belum ada enrollment atau database belum terhubung.
        """
        from app.face import index

        return {
            "status": "ok",
            "env": settings.app_env,
            "faiss_embeddings": index.size(),
        }

    return app


app = create_app()
