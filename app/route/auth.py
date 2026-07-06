"""Endpoint autentikasi — pintu masuk seluruh sistem.

POST /login             login admin dengan email + password → sepasang token
POST /refresh           tukar refresh token dengan pasangan token baru (rotation)
POST /logout            akhiri session: blacklist access token + revoke refresh
POST /logout/{user_id}  superadmin memaksa logout semua session milik satu user

Konsep token rotation yang dipakai di sini: setiap refresh token hanya boleh
dipakai SEKALI. Saat dipakai, ia langsung dicabut dan diganti yang baru.
Kalau token curian dipakai penyerang, token di tangan user asli otomatis
mati — anomali langsung ketahuan.
"""

import hashlib
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, Request
from fastapi.security import HTTPAuthorizationCredentials

from app.config import settings
from app.core.deps import JwtPayload, bearer_scheme, get_current_user, require_superadmin
from app.core.exceptions import AuthError
from app.core.security import (
    create_access_token,
    create_refresh_token,
    decode_token,
    verify_password,
)
from app.model.response import ApiResponse
from app.model.user import LoginRequest, RefreshRequest, TokenResponse
from app.redis import get_redis
from app.repo import attend as attend_repo
from app.repo import token as token_repo
from app.repo import user as user_repo

router = APIRouter(tags=["auth"])


def _hash_token(token: str) -> str:
    """Hash refresh token sebelum disimpan — database tidak pernah melihat
    token asli, hanya sidik jarinya (lihat repo/token.py)."""
    return hashlib.sha256(token.encode()).hexdigest()


async def _issue_tokens(user_id: str, role: str, request: Request) -> TokenResponse:
    """Terbitkan sepasang token + catat refresh token ke database.

    Dipakai bersama oleh /login dan /refresh agar aturannya identik.
    IP dan user-agent ikut dicatat untuk audit "perangkat mana yang login".
    """
    access = create_access_token(user_id, role)
    refresh = create_refresh_token(user_id)
    expires_at = datetime.now(UTC) + timedelta(seconds=settings.refresh_token_expire)
    await token_repo.save(
        user_id=user_id,
        token_hash=_hash_token(refresh),
        expires_at=expires_at,
        ip=request.client.host if request.client else None,
        user_agent=request.headers.get("user-agent"),
    )
    return TokenResponse(access_token=access, refresh_token=refresh)


@router.post("/login")
async def login(body: LoginRequest, request: Request) -> ApiResponse:
    """Login admin/superadmin. Staff sengaja TIDAK bisa login — mereka
    absen lewat kamera tanpa akun (lihat User Roles di MVP.md).

    Detail keamanan: pesan error untuk "email tidak terdaftar" dan "password
    salah" sengaja DISAMAKAN, supaya penyerang tidak bisa menebak-nebak email
    mana yang punya akun (user enumeration). Percobaan gagal dicatat ke audit
    agar pola brute-force terlihat.
    """
    user = await user_repo.find_by_email(body.email)
    if not user or not user["password"] or not verify_password(body.password, user["password"]):
        await attend_repo.insert_audit(
            action="login",
            result="fail",
            reason="invalid email or password",
            ip=request.client.host if request.client else None,
            user_agent=request.headers.get("user-agent"),
        )
        raise AuthError("Invalid email or password")

    if not user["is_active"]:
        raise AuthError("Account is inactive")

    if user["role"] not in ("admin", "superadmin"):
        raise AuthError("Staff accounts cannot log in")

    tokens = await _issue_tokens(str(user["id"]), user["role"], request)
    await attend_repo.insert_audit(
        action="login",
        result="success",
        actor_id=str(user["id"]),
        ip=request.client.host if request.client else None,
        user_agent=request.headers.get("user-agent"),
    )
    return ApiResponse(success=True, message="Login successful", data=tokens.model_dump())


@router.post("/refresh")
async def refresh_token(body: RefreshRequest, request: Request) -> ApiResponse:
    """Perpanjang session tanpa login ulang.

    Empat lapis validasi sebelum token baru diterbitkan:
    1. Tanda tangan JWT valid dan jenisnya memang "refresh".
    2. Hash-nya masih tercatat AKTIF di database (belum dipakai/dicabut) —
       inilah inti mekanisme rotation.
    3. User-nya masih ada dan aktif.
    4. Token lama dicabut DULU, baru pasangan baru diterbitkan.

    Role diambil segar dari database (bukan dari token) — perubahan role
    langsung berlaku pada refresh berikutnya.
    """
    payload = decode_token(body.refresh_token)
    if payload is None or payload.get("type") != "refresh":
        raise AuthError("Invalid refresh token")

    token_hash = _hash_token(body.refresh_token)
    stored = await token_repo.find_valid(token_hash)
    if stored is None:
        raise AuthError("Refresh token is invalid or already used")

    user = await user_repo.find_by_id(str(payload["sub"]))
    if not user or not user["is_active"]:
        raise AuthError("User not found or inactive")

    await token_repo.revoke(token_hash)
    tokens = await _issue_tokens(str(user["id"]), user["role"], request)
    return ApiResponse(success=True, message="Token refreshed", data=tokens.model_dump())


@router.post("/logout")
async def logout(
    user: JwtPayload = Depends(get_current_user),
    credentials: HTTPAuthorizationCredentials = Depends(bearer_scheme),
) -> ApiResponse:
    """Akhiri session. JWT tidak bisa "dibatalkan" begitu saja (stateless),
    jadi dua langkah aktif diperlukan:

    1. Access token → masuk blacklist Redis. TTL blacklist = sisa umur token,
       jadi entry terhapus sendiri saat token memang sudah kedaluwarsa —
       blacklist tidak menumpuk selamanya.
    2. Semua refresh token user → dicabut di database, session di perangkat
       lain ikut berakhir.
    """
    token = credentials.credentials
    exp = int(user.get("exp", 0))
    ttl = max(0, exp - int(datetime.now(UTC).timestamp()))
    if ttl > 0:
        redis = await get_redis()
        await redis.setex(f"blacklist:{token}", ttl, "1")

    await token_repo.revoke_all(user["sub"])
    await attend_repo.insert_audit(action="logout", result="success", actor_id=user["sub"])
    return ApiResponse(success=True, message="Logout successful")


@router.post("/logout/{user_id}")
async def force_logout(
    user_id: str, admin: JwtPayload = Depends(require_superadmin)
) -> ApiResponse:
    """Superadmin memaksa logout SEMUA session seorang user (PRD A-04) —
    misalnya akun admin yang dicurigai disusupi.

    Catatan: access token user yang masih hidup tetap berlaku maksimal
    15 menit lagi (tidak di-blacklist di sini karena server tidak menyimpan
    daftar access token aktif) — tapi tanpa refresh token, session mati total
    setelah itu.
    """
    revoked = await token_repo.revoke_all(user_id)
    await attend_repo.insert_audit(
        action="force_logout",
        result="success",
        actor_id=admin["sub"],
        target_type="user",
        target_id=user_id,
    )
    return ApiResponse(
        success=True,
        message=f"{revoked} sessions revoked",
        data={"revoked": revoked},
    )
