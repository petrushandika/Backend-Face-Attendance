"""Dependency injection FastAPI — "penjaga pintu" setiap endpoint.

Cara kerjanya: endpoint yang menulis parameter
    `admin: JwtPayload = Depends(require_admin)`
membuat FastAPI otomatis menjalankan `require_admin` SEBELUM isi endpoint.
Kalau dependency melempar error (401/403), isi endpoint tidak pernah dieksekusi.

Rantai pengecekan:
    bearer_scheme          → baca header "Authorization: Bearer <token>"
    get_current_user       → verifikasi token + cek blacklist Redis
    require_admin          → tambah syarat: role harus admin/superadmin
    require_superadmin     → tambah syarat: role harus superadmin
"""

from typing import Any

from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.core.exceptions import AuthError, ForbiddenError
from app.core.security import decode_token
from app.redis import get_redis

# Otomatis mengambil token dari header Authorization; kalau header tidak ada,
# FastAPI langsung menolak request sebelum kode kita berjalan.
bearer_scheme = HTTPBearer()

# Isi JWT hasil decode: {"sub": user_id, "role": ..., "exp": ..., "type": ..., "jti": ...}
JwtPayload = dict[str, Any]


async def get_current_user(
    credentials: HTTPAuthorizationCredentials = Depends(bearer_scheme),
) -> JwtPayload:
    """Validasi access token. Dipakai semua endpoint yang butuh login.

    Dua lapis pengecekan:
    1. Tanda tangan + expiry valid, dan jenisnya "access" (refresh token
       tidak boleh dipakai untuk mengakses API).
    2. Token tidak ada di blacklist Redis — token yang sudah logout masuk
       blacklist sampai masa berlakunya habis (lihat route/auth.py logout).
    """
    token = credentials.credentials
    payload = decode_token(token)
    if payload is None or payload.get("type") != "access":
        raise AuthError("Invalid or expired token")

    redis = await get_redis()
    if await redis.exists(f"blacklist:{token}"):
        raise AuthError("Token has been revoked")

    return payload


async def require_admin(
    user: JwtPayload = Depends(get_current_user),
) -> JwtPayload:
    """Batasi endpoint hanya untuk admin dan superadmin (RBAC)."""
    if user.get("role") not in ("admin", "superadmin"):
        raise ForbiddenError("Admin access required")
    return user


async def require_superadmin(
    user: JwtPayload = Depends(get_current_user),
) -> JwtPayload:
    """Batasi endpoint hanya untuk superadmin — misalnya audit log."""
    if user.get("role") != "superadmin":
        raise ForbiddenError("Superadmin access required")
    return user
