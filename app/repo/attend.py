"""Repository tabel `logs` (absensi), `sessions` (jadwal), dan `audit` (jejak).

Tiga tabel dengan karakter berbeda:
- logs     : IMMUTABLE — sekali tercatat tidak boleh diubah (bukti kehadiran).
- sessions : jadwal absensi yang dikelola admin, boleh diubah.
- audit    : APPEND-ONLY — semua aktivitas penting sistem dicatat di sini
             dan tidak pernah di-update/delete (kebutuhan compliance).
"""

from datetime import date, datetime

import asyncpg

from app.db import get_pool

# Kolom rekap absensi hasil join 3 tabel — frontend dapat nama user & sesi
# langsung tanpa harus request terpisah.
_LOG_COLS = (
    "l.id, l.user_id, u.name AS user_name, u.dept, "
    "l.session_id, s.name AS session_name, "
    "l.status, l.confidence, l.created_at"
)


async def insert_log(
    user_id: str,
    session_id: str,
    status: str,
    confidence: float,
    snapshot_hash: str,
    device_id: str | None = None,
    ip: str | None = None,
) -> asyncpg.Record | None:
    """Catat satu absensi. Return None jika user SUDAH absen di sesi ini.

    `ON CONFLICT (user_id, session_id) DO NOTHING` memanfaatkan unique index
    di database sebagai pertahanan terakhir anti-duplikat — meski dua request
    masuk bersamaan (race condition), hanya satu yang berhasil insert.

    `snapshot_hash` = SHA-256 dari frame saat absen. Kita simpan HASH-nya saja,
    bukan fotonya — sesuai aturan "tidak menyimpan foto wajah mentah" (MVP.md).
    """
    pool = await get_pool()
    async with pool.acquire() as conn:
        return await conn.fetchrow(
            "INSERT INTO logs (user_id, session_id, status, confidence, snapshot_hash, "
            "device_id, ip) VALUES ($1, $2, $3, $4, $5, $6, $7) "
            "ON CONFLICT (user_id, session_id) DO NOTHING "
            "RETURNING id, user_id, session_id, status, confidence, created_at",
            user_id,
            session_id,
            status,
            confidence,
            snapshot_hash,
            device_id,
            ip,
        )


async def list_logs(
    date_from: date | None = None,
    date_to: date | None = None,
    dept: str | None = None,
    user_id: str | None = None,
    session_id: str | None = None,
    limit: int = 100,
    offset: int = 0,
) -> list[asyncpg.Record]:
    """Rekap absensi dengan filter bertumpuk — motor halaman Dashboard/Report.

    Semua filter opsional dan bisa dikombinasikan (misal: dept Engineering
    antara 1-30 Juni). Pola pembangunan query dinamisnya sama dengan
    repo/user.py list_all.
    """
    conditions = ["true"]  # placeholder agar string WHERE selalu valid
    params: list[object] = []

    if date_from is not None:
        params.append(date_from)
        conditions.append(f"DATE(l.created_at) >= ${len(params)}")
    if date_to is not None:
        params.append(date_to)
        conditions.append(f"DATE(l.created_at) <= ${len(params)}")
    if dept is not None:
        params.append(dept)
        conditions.append(f"u.dept = ${len(params)}")
    if user_id is not None:
        # Filter per user = fitur "history absensi per individu" (PRD D-04).
        params.append(user_id)
        conditions.append(f"l.user_id = ${len(params)}")
    if session_id is not None:
        params.append(session_id)
        conditions.append(f"l.session_id = ${len(params)}")

    params.extend([limit, offset])
    query = (
        f"SELECT {_LOG_COLS} FROM logs l "
        "JOIN users u ON u.id = l.user_id "
        "JOIN sessions s ON s.id = l.session_id "
        f"WHERE {' AND '.join(conditions)} "
        f"ORDER BY l.created_at DESC LIMIT ${len(params) - 1} OFFSET ${len(params)}"
    )
    pool = await get_pool()
    async with pool.acquire() as conn:
        return await conn.fetch(query, *params)


async def find_active_session(at: datetime, dept: str | None = None) -> asyncpg.Record | None:
    """Cari sesi yang sedang berlangsung pada waktu `at`.

    Jika ada dua sesi cocok (satu khusus departemen, satu global/dept NULL),
    sesi khusus departemen yang menang — itulah guna ORDER BY dept NULLS LAST.
    """
    pool = await get_pool()
    async with pool.acquire() as conn:
        return await conn.fetchrow(
            "SELECT id, name, type, start_at, end_at, dept FROM sessions "
            "WHERE is_active = true AND start_at <= $1 AND end_at >= $1 "
            "AND (dept IS NULL OR dept = $2) "
            "ORDER BY dept NULLS LAST, start_at DESC LIMIT 1",
            at,
            dept,
        )


async def find_session_by_id(session_id: str) -> asyncpg.Record | None:
    """Ambil satu sesi — dipakai WebSocket untuk memvalidasi session_id
    yang dikirim client sebelum mencatat absensi."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        return await conn.fetchrow(
            "SELECT id, name, type, start_at, end_at, dept, is_active, created_at "
            "FROM sessions WHERE id = $1",
            session_id,
        )


async def list_sessions(is_active: bool | None = None) -> list[asyncpg.Record]:
    """List semua sesi; filter is_active opsional (None = tampilkan semua)."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        if is_active is None:
            return await conn.fetch(
                "SELECT id, name, type, start_at, end_at, dept, is_active, created_at "
                "FROM sessions ORDER BY start_at DESC",
            )
        return await conn.fetch(
            "SELECT id, name, type, start_at, end_at, dept, is_active, created_at "
            "FROM sessions WHERE is_active = $1 ORDER BY start_at DESC",
            is_active,
        )


async def create_session(
    name: str,
    type_: str,
    start_at: datetime,
    end_at: datetime,
    dept: str | None,
    created_by: str,
) -> asyncpg.Record:
    """Buat jadwal absensi baru. `type_` pakai underscore karena `type`
    adalah nama builtin Python."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        return await conn.fetchrow(
            "INSERT INTO sessions (name, type, start_at, end_at, dept, created_by) "
            "VALUES ($1, $2, $3, $4, $5, $6) "
            "RETURNING id, name, type, start_at, end_at, dept, is_active, created_at",
            name,
            type_,
            start_at,
            end_at,
            dept,
            created_by,
        )


async def update_session(session_id: str, fields: dict[str, object]) -> asyncpg.Record | None:
    """Partial update sesi — pola sama dengan repo/user.py update."""
    if not fields:
        return await find_session_by_id(session_id)

    sets: list[str] = []
    params: list[object] = []
    for key, value in fields.items():
        params.append(value)
        sets.append(f"{key} = ${len(params)}")
    params.append(session_id)

    pool = await get_pool()
    async with pool.acquire() as conn:
        return await conn.fetchrow(
            f"UPDATE sessions SET {', '.join(sets)} WHERE id = ${len(params)} "
            "RETURNING id, name, type, start_at, end_at, dept, is_active, created_at",
            *params,
        )


async def delete_session(session_id: str) -> bool:
    """Nonaktifkan sesi (bukan DELETE fisik) — log absensi lama masih
    mereferensikan sesi ini lewat foreign key, jadi barisnya harus tetap ada."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        result = await conn.execute(
            "UPDATE sessions SET is_active = false WHERE id = $1",
            session_id,
        )
    return result.endswith("1")


async def insert_audit(
    action: str,
    result: str,
    actor_id: str | None = None,
    target_type: str | None = None,
    target_id: str | None = None,
    reason: str | None = None,
    ip: str | None = None,
    device_id: str | None = None,
    user_agent: str | None = None,
) -> None:
    """Catat satu kejadian ke audit trail.

    Konvensi kolom:
    - action   : apa yang terjadi — "login", "enroll", "recognize", "user_delete"
    - result   : "success" | "fail" | "spoof" | "error"
    - actor_id : siapa pelakunya; None jika anonim (misal percobaan login gagal)
    - target_* : object yang dikenai aksi (user/embedding/log tertentu)
    - reason   : keterangan tambahan, terutama untuk kegagalan
    """
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute(
            "INSERT INTO audit (actor_id, action, target_type, target_id, result, reason, "
            "ip, device_id, user_agent) VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9)",
            actor_id,
            action,
            target_type,
            target_id,
            result,
            reason,
            ip,
            device_id,
            user_agent,
        )


async def list_audit(limit: int = 100, offset: int = 0) -> list[asyncpg.Record]:
    """Baca audit trail terbaru — hanya boleh diakses superadmin (route/attend.py)."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        return await conn.fetch(
            "SELECT id, actor_id, action, target_type, target_id, result, reason, "
            "ip, device_id, user_agent, created_at "
            "FROM audit ORDER BY created_at DESC LIMIT $1 OFFSET $2",
            limit,
            offset,
        )
