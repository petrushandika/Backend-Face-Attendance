"""Shared fixtures — semua test jalan tanpa PostgreSQL, Redis, atau model AI."""

import pytest
from fastapi.testclient import TestClient


class FakeRedis:
    """In-memory pengganti redis.asyncio untuk test."""

    def __init__(self) -> None:
        self.store: dict[str, str] = {}

    async def exists(self, key: str) -> int:
        return 1 if key in self.store else 0

    async def set(self, key: str, value: str, ex: int | None = None, nx: bool = False):
        if nx and key in self.store:
            return None
        self.store[key] = value
        return True

    async def setex(self, key: str, ttl: int, value: str) -> None:
        self.store[key] = value

    async def aclose(self) -> None:
        return None


@pytest.fixture
def fake_redis(monkeypatch: pytest.MonkeyPatch) -> FakeRedis:
    redis = FakeRedis()

    async def get_fake_redis():
        return redis

    monkeypatch.setattr("app.core.deps.get_redis", get_fake_redis)
    monkeypatch.setattr("app.route.auth.get_redis", get_fake_redis)
    monkeypatch.setattr("app.route.ws.get_redis", get_fake_redis)
    return redis


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> TestClient:
    """TestClient tanpa startup DB/FAISS (lifespan di-bypass agar tidak konek keluar)."""

    async def noop_pool():
        raise RuntimeError("DB tidak tersedia di unit test")

    monkeypatch.setattr("app.main.get_pool", noop_pool)

    from app.main import create_app

    return TestClient(create_app())
