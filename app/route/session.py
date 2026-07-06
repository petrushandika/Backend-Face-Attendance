"""Endpoint /sessions — kelola jadwal absensi (PRD R-06).

"Session" = jendela waktu absensi, misal "Morning Check-in 07:00-09:00".
Absensi HANYA bisa tercatat saat ada sesi aktif yang mencakup waktu tersebut
(divalidasi di route/ws.py) — di luar itu kamera menolak mencatat.

GET    /sessions       list semua sesi
POST   /sessions       buat sesi baru
PUT    /sessions/{id}  ubah jadwal/status sesi
DELETE /sessions/{id}  nonaktifkan sesi (bukan hapus fisik)
"""

from typing import Any

from fastapi import APIRouter, Depends

from app.core.deps import JwtPayload, require_admin
from app.core.exceptions import NotFoundError, ValidationError
from app.model.attend import SessionCreate, SessionOut, SessionUpdate
from app.model.response import ApiResponse
from app.repo import attend as attend_repo

router = APIRouter(prefix="/sessions", tags=["sessions"])


def _to_out(record: object) -> dict[str, Any]:
    """Baris database → JSON-ready (UUID ke string, validasi via SessionOut)."""
    row = dict(record)  # type: ignore[call-overload]
    row["id"] = str(row["id"])
    return SessionOut(**row).model_dump()


@router.get("")
async def list_sessions(
    is_active: bool | None = None,
    admin: JwtPayload = Depends(require_admin),
) -> ApiResponse:
    """List sesi. Tanpa parameter = semua; ?is_active=true = yang aktif saja
    (dipakai app kamera untuk memilih sesi yang sedang berjalan)."""
    rows = await attend_repo.list_sessions(is_active=is_active)
    return ApiResponse(success=True, message="OK", data=[_to_out(r) for r in rows])


@router.post("", status_code=201)
async def create_session(
    body: SessionCreate, admin: JwtPayload = Depends(require_admin)
) -> ApiResponse:
    """Buat jadwal absensi baru.

    `dept` kosong = sesi berlaku untuk semua departemen; diisi = hanya
    departemen itu. Validasi urutan waktu dilakukan di sini karena Pydantic
    hanya mengecek FORMAT tanggal, bukan hubungan antar field.
    """
    if body.end_at <= body.start_at:
        raise ValidationError("end_at must be after start_at")

    row = await attend_repo.create_session(
        name=body.name,
        type_=body.type,
        start_at=body.start_at,
        end_at=body.end_at,
        dept=body.dept,
        created_by=admin["sub"],
    )
    return ApiResponse(success=True, message="Session created", data=_to_out(row))


@router.put("/{session_id}")
async def update_session(
    session_id: str,
    body: SessionUpdate,
    admin: JwtPayload = Depends(require_admin),
) -> ApiResponse:
    """Ubah sesi — partial update, hanya field yang dikirim yang berubah
    (pola sama dengan PUT /users/{id})."""
    fields = body.model_dump(exclude_unset=True)

    row = await attend_repo.update_session(session_id, fields)
    if row is None:
        raise NotFoundError("Session not found")
    return ApiResponse(success=True, message="Session updated", data=_to_out(row))


@router.delete("/{session_id}")
async def delete_session(
    session_id: str, admin: JwtPayload = Depends(require_admin)
) -> ApiResponse:
    """Nonaktifkan sesi. Sengaja bukan DELETE fisik: log absensi lama masih
    menunjuk ke sesi ini (foreign key), jadi barisnya harus tetap ada —
    cukup dimatikan agar tidak bisa dipakai absen lagi."""
    deleted = await attend_repo.delete_session(session_id)
    if not deleted:
        raise NotFoundError("Session not found")
    return ApiResponse(success=True, message="Session deactivated")
