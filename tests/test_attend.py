"""Test attend: rekap, export CSV, dan verifikasi HMAC WebSocket."""

import hashlib
import hmac
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient

from app.config import settings
from app.core.deps import require_admin
from app.route.ws import verify_signature

ADMIN = {"sub": "admin-id", "role": "admin", "type": "access"}

FAKE_LOGS = [
    {
        "id": "11111111-1111-1111-1111-111111111111",
        "user_id": "22222222-2222-2222-2222-222222222222",
        "user_name": "Sinta",
        "dept": "Engineering",
        "session_id": "33333333-3333-3333-3333-333333333333",
        "session_name": "Check-in Pagi",
        "status": "present",
        "confidence": 0.9312,
        "created_at": datetime(2026, 7, 6, 8, 0, tzinfo=UTC),
    },
]


@pytest.fixture
def attend_client(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    async def list_logs(**kwargs):
        return FAKE_LOGS

    monkeypatch.setattr("app.repo.attend.list_logs", list_logs)
    client.app.dependency_overrides[require_admin] = lambda: ADMIN
    return client


def test_list_attend_returns_logs(attend_client: TestClient):
    response = attend_client.get("/attend")
    assert response.status_code == 200
    data = response.json()["data"]
    assert len(data) == 1
    assert data[0]["user_name"] == "Sinta"
    assert data[0]["status"] == "present"


def test_list_attend_without_auth_returns_401(client: TestClient):
    assert client.get("/attend").status_code == 401


def test_export_csv_contains_header_and_rows(attend_client: TestClient):
    response = attend_client.get("/attend/export")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/csv")
    lines = response.text.strip().splitlines()
    assert lines[0] == "name,department,session,status,confidence,timestamp"
    assert "Sinta" in lines[1]
    assert "present" in lines[1]


# ---------- WebSocket HMAC ----------


def test_verify_signature_valid():
    data = "base64framedata"
    sig = hmac.new(settings.hmac_secret.encode(), data.encode(), hashlib.sha256).hexdigest()
    assert verify_signature(data, sig)


def test_verify_signature_tampered_returns_false():
    data = "base64framedata"
    sig = hmac.new(settings.hmac_secret.encode(), data.encode(), hashlib.sha256).hexdigest()
    assert not verify_signature(data + "x", sig)
    assert not verify_signature(data, "deadbeef")
