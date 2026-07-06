"""Koneksi database — connection pool PostgreSQL via asyncpg.

Kenapa pakai pool, bukan koneksi baru per request:
- Membuka koneksi TCP + autentikasi ke PostgreSQL itu mahal (puluhan ms).
- Pool menyiapkan beberapa koneksi sekali di awal, lalu request "meminjam"
  koneksi yang sudah ada dan mengembalikannya setelah selesai.
- min_size=2 artinya selalu ada 2 koneksi siap; max_size=10 membatasi
  agar server tidak membanjiri database saat traffic tinggi.

Pattern singleton: `_pool` dibuat sekali saat pertama dipanggil (startup),
pemanggilan berikutnya mengembalikan pool yang sama.
"""

import asyncpg

from app.config import settings

_pool: asyncpg.Pool | None = None


def _dsn() -> str:
    # asyncpg hanya menerima scheme "postgresql://". Jika .env memakai format
    # SQLAlchemy "postgresql+asyncpg://", bagian "+asyncpg" dibuang di sini.
    return settings.database_url.replace("postgresql+asyncpg://", "postgresql://", 1)


async def get_pool() -> asyncpg.Pool:
    global _pool
    if _pool is None:
        _pool = await asyncpg.create_pool(dsn=_dsn(), min_size=2, max_size=10)
    return _pool


async def close_pool() -> None:
    # Dipanggil saat server shutdown agar semua koneksi ditutup dengan bersih.
    global _pool
    if _pool is not None:
        await _pool.close()
        _pool = None
