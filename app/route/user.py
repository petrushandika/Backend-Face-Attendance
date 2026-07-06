"""Endpoint user management — CRUD data staff/admin (khusus role admin).

GET    /users        list + filter (departemen, status aktif, cari nama)
POST   /users        tambah staff/admin baru
GET    /users/{id}   detail satu user (termasuk status enrolled)
PUT    /users/{id}   edit sebagian field (partial update)
DELETE /users/{id}   soft delete — history absensi tetap utuh

Semua aksi tulis (create/update/delete) dicatat ke audit trail lengkap
dengan siapa admin pelakunya — kebutuhan akuntabilitas data karyawan.
"""

from typing import Any

from fastapi import APIRouter, Depends, Query

from app.core.deps import JwtPayload, require_admin
from app.core.exceptions import NotFoundError
from app.core.security import hash_password
from app.model.response import ApiResponse
from app.model.user import UserCreate, UserOut, UserUpdate
from app.repo import attend as attend_repo
from app.repo import user as user_repo

router = APIRouter(prefix="/users", tags=["users"])


def _to_out(record: object) -> dict[str, Any]:
    """Konversi baris database → bentuk aman untuk client.

    Tiga hal terjadi di sini: UUID → string (JSON tidak punya tipe UUID),
    kolom password DIBUANG, dan validasi lewat schema UserOut.
    """
    row = dict(record)  # type: ignore[call-overload]
    row["id"] = str(row["id"])
    row.pop("password", None)
    return UserOut(**row).model_dump()


@router.get("")
async def list_users(
    dept: str | None = None,
    is_active: bool | None = None,
    search: str | None = None,
    limit: int = Query(default=100, le=500),
    offset: int = Query(default=0, ge=0),
    admin: JwtPayload = Depends(require_admin),
) -> ApiResponse:
    """List user untuk halaman User Management.

    Semua filter opsional dan bisa digabung. limit/offset = pagination;
    `le=500` membatasi agar client tidak bisa menarik seluruh tabel sekaligus.
    """
    rows = await user_repo.list_all(
        dept=dept, is_active=is_active, search=search, limit=limit, offset=offset
    )
    return ApiResponse(
        success=True,
        message="OK",
        data=[_to_out(r) for r in rows],
    )


@router.post("", status_code=201)
async def create_user(body: UserCreate, admin: JwtPayload = Depends(require_admin)) -> ApiResponse:
    """Daftarkan staff/admin baru.

    Password bersifat opsional: staff tidak butuh (mereka tidak login,
    hanya absen via kamera); admin baru wajib diberi password. Password
    di-hash bcrypt SEBELUM menyentuh database.
    """
    password_hash = hash_password(body.password) if body.password else None
    row = await user_repo.create(
        name=body.name,
        email=body.email,
        role=body.role,
        dept=body.dept,
        password_hash=password_hash,
    )
    await attend_repo.insert_audit(
        action="user_create",
        result="success",
        actor_id=admin["sub"],
        target_type="user",
        target_id=str(row["id"]),
    )
    return ApiResponse(success=True, message="User created", data=_to_out(row))


@router.get("/{user_id}")
async def get_user(user_id: str, admin: JwtPayload = Depends(require_admin)) -> ApiResponse:
    """Detail satu user — dipakai halaman detail + cek status enrolled
    (field `enrolled` true jika wajahnya sudah terdaftar)."""
    row = await user_repo.find_by_id(user_id)
    if row is None:
        raise NotFoundError("User not found")
    return ApiResponse(success=True, message="OK", data=_to_out(row))


@router.put("/{user_id}")
async def update_user(
    user_id: str, body: UserUpdate, admin: JwtPayload = Depends(require_admin)
) -> ApiResponse:
    """Edit data user — hanya field yang dikirim client yang berubah.

    `exclude_unset=True`: field yang tidak ada di body request tidak ikut
    di-UPDATE, jadi mengirim {"dept": "HR"} tidak akan mengosongkan nama.
    Termasuk di sini toggle aktif/nonaktif (PRD U-02) via {"is_active": false}
    — user nonaktif otomatis tak dikenali kamera (disaring di repo/embed.py).
    """
    fields = body.model_dump(exclude_unset=True)
    if "password" in fields:
        # Password baru harus di-hash dulu; string kosong/None diabaikan.
        password = fields.pop("password")
        if password:
            fields["password"] = hash_password(password)

    row = await user_repo.update(user_id, fields)
    if row is None:
        raise NotFoundError("User not found")

    await attend_repo.insert_audit(
        action="user_update",
        result="success",
        actor_id=admin["sub"],
        target_type="user",
        target_id=user_id,
    )
    return ApiResponse(success=True, message="User updated", data=_to_out(row))


@router.delete("/{user_id}")
async def delete_user(user_id: str, admin: JwtPayload = Depends(require_admin)) -> ApiResponse:
    """Hapus user secara SOFT — baris tetap ada, ditandai `deleted_at`.

    Kenapa bukan DELETE sungguhan: history absensinya masih dibutuhkan
    untuk rekap dan audit (PRD: "admin hapus staff → data history tetap ada").
    Catatan: embedding TIDAK ikut terhapus di sini — hapus data biometrik
    adalah aksi eksplisit terpisah lewat DELETE /enroll/{user_id}.
    """
    deleted = await user_repo.soft_delete(user_id)
    if not deleted:
        raise NotFoundError("User not found")

    await attend_repo.insert_audit(
        action="user_delete",
        result="success",
        actor_id=admin["sub"],
        target_type="user",
        target_id=user_id,
    )
    return ApiResponse(success=True, message="User deleted")
