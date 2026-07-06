"""Repository tabel `users` — SATU-SATUNYA tempat SQL untuk data user.

Kenapa dipisah dari route (repository pattern):
- Endpoint fokus ke logika HTTP; SQL terkumpul di sini, mudah dicari dan diuji.
- Kalau kelak ganti database/ORM, hanya folder repo yang berubah.

Aturan keamanan yang dipakai di seluruh file:
- Parameter binding ($1, $2, ...) — JANGAN PERNAH menyambung string ke SQL
  (f"...{email}") karena itu celah SQL injection.
- Tidak ada SELECT * — kolom disebut eksplisit agar tidak bocor kolom sensitif
  dan hasil query stabil saat schema berubah.
- Soft delete — baris tidak pernah benar-benar dihapus, hanya diberi tanda
  `deleted_at`. Semua query membaca menyaring `deleted_at IS NULL`.
"""

import asyncpg

from app.db import get_pool

# Kolom yang aman ditampilkan ke client (tanpa password) — dipakai berulang.
_USER_COLS = "u.id, u.name, u.email, u.role, u.dept, u.avatar_url, u.is_active, u.created_at"


async def find_by_email(email: str) -> asyncpg.Record | None:
    """Cari user untuk proses login — hanya query yang menyertakan kolom
    password, karena route login perlu memverifikasi hash-nya."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        return await conn.fetchrow(
            "SELECT id, name, email, role, dept, is_active, password "
            "FROM users WHERE email = $1 AND deleted_at IS NULL",
            email,
        )


async def find_by_id(user_id: str) -> asyncpg.Record | None:
    """Ambil satu user + status enrolled.

    LEFT JOIN ke embeddings: kalau ada baris embedding, berarti wajah user
    sudah terdaftar → kolom virtual `enrolled` bernilai true.
    """
    pool = await get_pool()
    async with pool.acquire() as conn:
        return await conn.fetchrow(
            f"SELECT {_USER_COLS}, (e.id IS NOT NULL) AS enrolled "
            "FROM users u LEFT JOIN embeddings e ON e.user_id = u.id "
            "WHERE u.id = $1 AND u.deleted_at IS NULL",
            user_id,
        )


async def list_all(
    dept: str | None = None,
    is_active: bool | None = None,
    search: str | None = None,
    limit: int = 100,
    offset: int = 0,
) -> list[asyncpg.Record]:
    """List user dengan filter opsional — dipakai halaman User Management.

    Query dibangun dinamis: setiap filter yang diisi menambah satu kondisi
    WHERE dan satu parameter. Nomor placeholder ($1, $2, ...) mengikuti
    panjang list params agar selalu sinkron.
    """
    conditions = ["u.deleted_at IS NULL"]
    params: list[object] = []

    if dept is not None:
        params.append(dept)
        conditions.append(f"u.dept = ${len(params)}")
    if is_active is not None:
        params.append(is_active)
        conditions.append(f"u.is_active = ${len(params)}")
    if search is not None:
        # ILIKE = LIKE yang case-insensitive; %...% = cocok di posisi mana pun.
        params.append(f"%{search}%")
        conditions.append(f"u.name ILIKE ${len(params)}")

    params.extend([limit, offset])
    query = (
        f"SELECT {_USER_COLS}, (e.id IS NOT NULL) AS enrolled "
        "FROM users u LEFT JOIN embeddings e ON e.user_id = u.id "
        f"WHERE {' AND '.join(conditions)} "
        f"ORDER BY u.name ASC LIMIT ${len(params) - 1} OFFSET ${len(params)}"
    )
    pool = await get_pool()
    async with pool.acquire() as conn:
        return await conn.fetch(query, *params)


async def create(
    name: str,
    email: str,
    role: str,
    dept: str | None,
    password_hash: str | None,
) -> asyncpg.Record:
    """Insert user baru. RETURNING mengembalikan baris yang baru dibuat
    (termasuk id yang di-generate database) dalam satu round-trip."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        return await conn.fetchrow(
            "INSERT INTO users (name, email, role, dept, password) "
            "VALUES ($1, $2, $3, $4, $5) "
            "RETURNING id, name, email, role, dept, avatar_url, is_active, created_at",
            name,
            email,
            role,
            dept,
            password_hash,
        )


async def update(user_id: str, fields: dict[str, object]) -> asyncpg.Record | None:
    """Partial update — hanya kolom yang ada di `fields` yang di-SET.

    Aman dari injection karena NAMA kolom berasal dari schema Pydantic
    (UserUpdate), bukan dari input bebas user; NILAI-nya tetap via binding.
    """
    if not fields:
        return await find_by_id(user_id)

    sets: list[str] = []
    params: list[object] = []
    for key, value in fields.items():
        params.append(value)
        sets.append(f"{key} = ${len(params)}")
    params.append(user_id)

    pool = await get_pool()
    async with pool.acquire() as conn:
        return await conn.fetchrow(
            f"UPDATE users SET {', '.join(sets)} "
            f"WHERE id = ${len(params)} AND deleted_at IS NULL "
            "RETURNING id, name, email, role, dept, avatar_url, is_active, created_at",
            *params,
        )


async def soft_delete(user_id: str) -> bool:
    """Tandai user terhapus TANPA menghilangkan history absensinya.

    Return True jika ada baris yang berubah. `result` dari execute berbentuk
    string "UPDATE <n>", jadi kita cek angka terakhirnya.
    """
    pool = await get_pool()
    async with pool.acquire() as conn:
        result = await conn.execute(
            "UPDATE users SET deleted_at = NOW(), is_active = false "
            "WHERE id = $1 AND deleted_at IS NULL",
            user_id,
        )
    return result.endswith("1")
