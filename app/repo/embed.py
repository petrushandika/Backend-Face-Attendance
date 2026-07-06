"""Repository tabel `embeddings` — penyimpanan "sidik wajah" digital.

Satu user = satu embedding (rata-rata dari beberapa foto). Vector disimpan
DUA kali dengan tujuan berbeda:
- `vector`    (BYTEA)      : terenkripsi AES-256-GCM — sumber kebenaran yang
                             aman; dibaca saat membangun FAISS index di memori.
- `vector_pg` (VECTOR 512) : plaintext untuk extension pgvector — HANYA sebagai
                             fallback pencarian jika FAISS index belum siap.
"""

import asyncpg

from app.db import get_pool


def _to_pgvector(vector: list[float]) -> str:
    """Konversi list float Python → format literal pgvector: "[0.1,0.2,...]".

    asyncpg tidak mengenal tipe VECTOR secara native, jadi kita kirim sebagai
    string lalu di-cast dengan `::vector` di dalam query.
    """
    return "[" + ",".join(f"{v:.8f}" for v in vector) + "]"


async def upsert(
    user_id: str,
    encrypted: bytes,
    plain_vector: list[float],
    photo_count: int,
    model: str,
) -> None:
    """Simpan atau timpa embedding user (upsert).

    ON CONFLICT (user_id) DO UPDATE = kalau user sudah pernah enroll,
    data lama ditimpa — inilah yang membuat re-enrollment (PUT /enroll)
    bekerja tanpa perlu DELETE dulu.
    """
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute(
            "INSERT INTO embeddings (user_id, vector, vector_pg, photo_count, model) "
            "VALUES ($1, $2, $3::vector, $4, $5) "
            "ON CONFLICT (user_id) DO UPDATE SET "
            "vector = EXCLUDED.vector, vector_pg = EXCLUDED.vector_pg, "
            "photo_count = EXCLUDED.photo_count, model = EXCLUDED.model",
            user_id,
            encrypted,
            _to_pgvector(plain_vector),
            photo_count,
            model,
        )


async def get_all() -> list[asyncpg.Record]:
    """Ambil semua embedding terenkripsi milik user AKTIF — bahan baku
    pembangunan FAISS index (face/index.py rebuild).

    User nonaktif/terhapus sengaja tidak diikutkan: wajah mereka otomatis
    tidak akan dikenali kamera meski embedding-nya masih ada di database.
    """
    pool = await get_pool()
    async with pool.acquire() as conn:
        return await conn.fetch(
            "SELECT e.user_id, e.vector FROM embeddings e "
            "JOIN users u ON u.id = e.user_id "
            "WHERE u.is_active = true AND u.deleted_at IS NULL",
        )


async def get_by_user(user_id: str) -> asyncpg.Record | None:
    """Metadata enrollment satu user (tanpa vector) — untuk ditampilkan di UI."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        return await conn.fetchrow(
            "SELECT id, user_id, photo_count, model, created_at, updated_at "
            "FROM embeddings WHERE user_id = $1",
            user_id,
        )


async def delete_by_user(user_id: str) -> bool:
    """Hapus permanen embedding user — dipakai saat staff resign (GDPR:
    data biometrik harus bisa dihapus total, tidak cukup soft delete)."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        result = await conn.execute("DELETE FROM embeddings WHERE user_id = $1", user_id)
    return result.endswith("1")


async def search_similar(vector: list[float], limit: int = 1) -> list[asyncpg.Record]:
    """Pencarian kemiripan via pgvector — FALLBACK saat FAISS index kosong.

    Operator `<=>` menghitung cosine DISTANCE (0 = identik, 2 = berlawanan),
    maka similarity = 1 - distance. ORDER BY distance ASC = paling mirip dulu.
    Lebih lambat dari FAISS tapi tetap benar — sistem tidak mati total.
    """
    pool = await get_pool()
    async with pool.acquire() as conn:
        return await conn.fetch(
            "SELECT e.user_id, 1 - (e.vector_pg <=> $1::vector) AS similarity "
            "FROM embeddings e "
            "JOIN users u ON u.id = e.user_id "
            "WHERE u.is_active = true AND u.deleted_at IS NULL "
            "ORDER BY e.vector_pg <=> $1::vector ASC LIMIT $2",
            _to_pgvector(vector),
            limit,
        )
