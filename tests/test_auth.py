"""Test auth: security primitives + endpoint /login, /refresh, /logout."""


import pytest
from fastapi.testclient import TestClient

from app.core.security import (
    create_access_token,
    create_refresh_token,
    decode_token,
    hash_password,
    verify_password,
)

USER_ID = "550e8400-e29b-41d4-a716-446655440000"


# ---------- security.py ----------


def test_hash_password_verify_correct_returns_true():
    hashed = hash_password("admin123")
    assert hashed != "admin123"
    assert verify_password("admin123", hashed)


def test_hash_password_verify_wrong_returns_false():
    assert not verify_password("wrong", hash_password("admin123"))


def test_access_token_roundtrip_contains_claims():
    token = create_access_token(USER_ID, "admin")
    payload = decode_token(token)
    assert payload is not None
    assert payload["sub"] == USER_ID
    assert payload["role"] == "admin"
    assert payload["type"] == "access"


def test_refresh_token_type_is_refresh():
    payload = decode_token(create_refresh_token(USER_ID))
    assert payload is not None
    assert payload["type"] == "refresh"


def test_decode_token_garbage_returns_none():
    assert decode_token("bukan.token.valid") is None


# ---------- /login ----------


def _admin_record(password: str = "admin123") -> dict:
    return {
        "id": USER_ID,
        "name": "Admin",
        "email": "admin@face-attendance.com",
        "role": "superadmin",
        "dept": None,
        "is_active": True,
        "password": hash_password(password),
    }


@pytest.fixture
def auth_mocks(monkeypatch: pytest.MonkeyPatch, fake_redis) -> dict:
    state: dict = {"user": _admin_record(), "audits": [], "tokens": {}}

    async def find_by_email(email: str):
        user = state["user"]
        return user if user and user["email"] == email else None

    async def find_by_id(user_id: str):
        return state["user"]

    async def insert_audit(**kwargs):
        state["audits"].append(kwargs)

    async def token_save(user_id, token_hash, expires_at, ip=None, user_agent=None):
        state["tokens"][token_hash] = {"user_id": user_id, "expires_at": expires_at}

    async def token_find_valid(token_hash):
        return state["tokens"].get(token_hash)

    async def token_revoke(token_hash):
        state["tokens"].pop(token_hash, None)

    async def token_revoke_all(user_id):
        count = len(state["tokens"])
        state["tokens"].clear()
        return count

    monkeypatch.setattr("app.repo.user.find_by_email", find_by_email)
    monkeypatch.setattr("app.repo.user.find_by_id", find_by_id)
    monkeypatch.setattr("app.repo.attend.insert_audit", insert_audit)
    monkeypatch.setattr("app.repo.token.save", token_save)
    monkeypatch.setattr("app.repo.token.find_valid", token_find_valid)
    monkeypatch.setattr("app.repo.token.revoke", token_revoke)
    monkeypatch.setattr("app.repo.token.revoke_all", token_revoke_all)
    return state


def test_login_valid_returns_tokens(client: TestClient, auth_mocks: dict):
    response = client.post(
        "/login",
        json={"email": "admin@face-attendance.com", "password": "admin123"},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["success"] is True
    assert "access_token" in body["data"]
    assert "refresh_token" in body["data"]


def test_login_wrong_password_returns_401(client: TestClient, auth_mocks: dict):
    response = client.post(
        "/login",
        json={"email": "admin@face-attendance.com", "password": "wrong"},
    )
    assert response.status_code == 401
    assert response.json()["success"] is False


def test_login_wrong_password_writes_audit(client: TestClient, auth_mocks: dict):
    client.post("/login", json={"email": "admin@face-attendance.com", "password": "wrong"})
    assert any(a["result"] == "fail" for a in auth_mocks["audits"])


def test_refresh_rotation_old_token_rejected(client: TestClient, auth_mocks: dict):
    login = client.post(
        "/login",
        json={"email": "admin@face-attendance.com", "password": "admin123"},
    )
    refresh = login.json()["data"]["refresh_token"]

    first = client.post("/refresh", json={"refresh_token": refresh})
    assert first.status_code == 200

    # Refresh token lama sudah di-revoke — pemakaian kedua harus ditolak
    second = client.post("/refresh", json={"refresh_token": refresh})
    assert second.status_code == 401


def test_logout_blacklists_access_token(client: TestClient, auth_mocks: dict, fake_redis):
    login = client.post(
        "/login",
        json={"email": "admin@face-attendance.com", "password": "admin123"},
    )
    access = login.json()["data"]["access_token"]
    headers = {"Authorization": f"Bearer {access}"}

    assert client.post("/logout", headers=headers).status_code == 200
    assert f"blacklist:{access}" in fake_redis.store

    # Token yang sudah logout tidak bisa dipakai lagi
    assert client.post("/logout", headers=headers).status_code == 401


def test_protected_endpoint_without_token_returns_401(client: TestClient):
    assert client.post("/logout").status_code == 401
