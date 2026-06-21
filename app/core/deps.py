from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.core.exceptions import AuthError
from app.core.security import decode_token

bearer_scheme = HTTPBearer()


async def get_current_user(
    credentials: HTTPAuthorizationCredentials = Depends(bearer_scheme),
) -> dict:
    token = credentials.credentials
    payload = decode_token(token)
    if payload is None or payload.get("type") != "access":
        raise AuthError("Invalid or expired token")
    return payload


async def require_admin(
    user: dict = Depends(get_current_user),
) -> dict:
    if user.get("role") not in ("admin", "superadmin"):
        raise AuthError("Admin access required")
    return user
