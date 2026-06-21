from fastapi import APIRouter, Depends

from app.core.deps import get_current_user
from app.core.security import (
    create_access_token,
    create_refresh_token,
    decode_token,
    hash_password,
    verify_password,
)
from app.core.exceptions import AuthError
from app.model.response import ApiResponse
from app.model.user import LoginRequest, TokenResponse

router = APIRouter(tags=["auth"])

# Hardcoded user untuk development — nanti diganti query database
FAKE_USERS = {
    "admin@face-attendance.local": {
        "id": "550e8400-e29b-41d4-a716-446655440000",
        "name": "Admin",
        "email": "admin@face-attendance.local",
        "role": "superadmin",
        "password": hash_password("admin123"),
    },
}


@router.post("/login")
async def login(body: LoginRequest):
    user = FAKE_USERS.get(body.email)
    if not user or not verify_password(body.password, user["password"]):
        raise AuthError("Email atau password salah")

    access = create_access_token(user["id"], user["role"])
    refresh = create_refresh_token(user["id"])

    return ApiResponse(
        success=True,
        message="Login berhasil",
        data=TokenResponse(access_token=access, refresh_token=refresh).model_dump(),
    )


@router.post("/refresh")
async def refresh_token(body: dict):
    token = body.get("refresh_token", "")
    payload = decode_token(token)
    if payload is None or payload.get("type") != "refresh":
        raise AuthError("Refresh token tidak valid")

    user_id = payload["sub"]
    access = create_access_token(user_id, "superadmin")
    refresh = create_refresh_token(user_id)

    return ApiResponse(
        success=True,
        message="Token refreshed",
        data=TokenResponse(access_token=access, refresh_token=refresh).model_dump(),
    )


@router.post("/logout")
async def logout(user: dict = Depends(get_current_user)):
    # TODO: tambahkan token ke Redis blacklist
    return ApiResponse(success=True, message="Logout berhasil")
