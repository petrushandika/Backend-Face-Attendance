"""Koneksi Redis — dipakai untuk tiga hal berbeda:

1. Token blacklist  — access token yang sudah logout disimpan di sini sampai
   masa berlakunya habis, supaya tidak bisa dipakai lagi (lihat core/deps.py).
2. Dedup absensi    — key "attend:{session}:{user}" mencegah satu orang
   tercatat dua kali dalam sesi yang sama (lihat route/ws.py).
3. Broker Celery    — antrian task background (lihat worker/celery.py).

`decode_responses=True` membuat semua nilai yang dibaca otomatis menjadi
string Python (default Redis mengembalikan bytes).
"""

import redis.asyncio as aioredis

from app.config import settings

_redis: aioredis.Redis | None = None


async def get_redis() -> aioredis.Redis:
    global _redis
    if _redis is None:
        _redis = aioredis.from_url(
            settings.redis_url,
            encoding="utf-8",
            decode_responses=True,
        )
    return _redis


async def close_redis() -> None:
    # Dipanggil saat server shutdown.
    global _redis
    if _redis is not None:
        await _redis.aclose()
        _redis = None
