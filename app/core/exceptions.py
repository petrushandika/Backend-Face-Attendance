"""Exception custom + handler agar SEMUA error punya format response sama.

Tanpa file ini, FastAPI mengembalikan error dalam format {"detail": "..."} —
berbeda dengan envelope sukses kita {success, message, data}. Frontend jadi
harus menangani dua format. Handler di bawah menyeragamkannya.

Class-class di sini hanyalah shortcut supaya kode route ringkas:
    raise NotFoundError("User not found")
lebih enak dibaca daripada
    raise HTTPException(status_code=404, detail="User not found")
"""

from fastapi import HTTPException, Request, status
from fastapi.responses import JSONResponse


class AuthError(HTTPException):
    """401 — belum login, token invalid/kedaluwarsa/di-blacklist."""

    def __init__(self, detail: str = "Not authenticated"):
        super().__init__(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=detail,
        )


class ForbiddenError(HTTPException):
    """403 — sudah login tapi role-nya tidak berhak (staff akses endpoint admin)."""

    def __init__(self, detail: str = "Forbidden"):
        super().__init__(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=detail,
        )


class NotFoundError(HTTPException):
    """404 — data yang diminta tidak ada di database."""

    def __init__(self, detail: str = "Not found"):
        super().__init__(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=detail,
        )


class ValidationError(HTTPException):
    """400 — input secara teknis valid JSON tapi melanggar aturan bisnis
    (misal: end_at sebelum start_at, upload foto melebihi batas)."""

    def __init__(self, detail: str = "Invalid request"):
        super().__init__(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=detail,
        )


class ConflictError(HTTPException):
    """409 — data bentrok dengan yang sudah ada (misal email duplikat)."""

    def __init__(self, detail: str = "Conflict"):
        super().__init__(
            status_code=status.HTTP_409_CONFLICT,
            detail=detail,
        )


async def http_exception_handler(request: Request, exc: HTTPException) -> JSONResponse:
    """Tangkap semua HTTPException dan bungkus ke envelope standar.

    Didaftarkan di main.py via app.add_exception_handler() sehingga berlaku
    untuk seluruh endpoint tanpa perlu try/except di masing-masing route.
    """
    return JSONResponse(
        status_code=exc.status_code,
        content={
            "success": False,
            "message": exc.detail,
            "data": None,
        },
    )
