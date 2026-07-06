"""Repository tabel `tokens` — pelacakan refresh token untuk rotasi & revoke.

Kenapa refresh token perlu dicatat di database (access token tidak):
- Access token umurnya 15 menit — cukup diblacklist di Redis saat logout.
- Refresh token umurnya 7 HARI. Kalau dicuri, penyerang bisa terus membuat
  access token baru. Dengan mencatatnya di DB kita bisa: (a) menandai token
  yang sudah dipakai agar tidak bisa dipakai ulang (rotation), dan
  (b) mencabut SEMUA session user sekaligus (force logout).

Yang disimpan adalah HASH SHA-256 dari token, bukan token mentahnya —
kalau database bocor, isi tabel ini tidak bisa dipakai login.
"""

import asyncpg

from app.db import get_pool


async def save(
    user_id: str,
    token_hash: str,
    expires_at: object,
    ip: str | None = None,
    user_agent: str | None = None,
) -> None:
    """Catat refresh token baru saat login/refresh berhasil.

    ip + user_agent ikut disimpan agar kelak bisa menampilkan daftar
    "perangkat yang sedang login" ke user.
    """
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute(
            "INSERT INTO tokens (user_id, token_hash, expires_at, ip, user_agent) "
            "VALUES ($1, $2, $3, $4, $5)",
            user_id,
            token_hash,
            expires_at,
            ip,
            user_agent,
        )


async def find_valid(token_hash: str) -> asyncpg.Record | None:
    """Cek apakah refresh token masih boleh dipakai.

    Tiga syarat sekaligus di WHERE: hash cocok, belum di-revoke, belum
    kedaluwarsa. Kalau salah satu gagal → None → route menolak refresh.
    """
    pool = await get_pool()
    async with pool.acquire() as conn:
        return await conn.fetchrow(
            "SELECT id, user_id, expires_at FROM tokens "
            "WHERE token_hash = $1 AND revoked_at IS NULL AND expires_at > NOW()",
            token_hash,
        )


async def revoke(token_hash: str) -> None:
    """Matikan satu refresh token — dipanggil setiap kali token dipakai
    refresh (rotation): token lama langsung hangus, diganti yang baru."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute(
            "UPDATE tokens SET revoked_at = NOW() "
            "WHERE token_hash = $1 AND revoked_at IS NULL",
            token_hash,
        )


async def revoke_all(user_id: str) -> int:
    """Matikan SEMUA refresh token milik satu user.

    Dipakai saat: (a) user logout — session di perangkat lain ikut mati,
    (b) superadmin force logout user yang dicurigai (PRD A-04).
    Return jumlah token yang dicabut.
    """
    pool = await get_pool()
    async with pool.acquire() as conn:
        result = await conn.execute(
            "UPDATE tokens SET revoked_at = NOW() "
            "WHERE user_id = $1 AND revoked_at IS NULL",
            user_id,
        )
    return int(result.split()[-1])
