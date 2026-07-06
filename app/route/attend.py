"""Endpoint rekap absensi + audit trail.

GET /attend         list absensi dengan filter (motor halaman Dashboard/Report)
GET /attend/export  unduh rekap sebagai file CSV (buka di Excel)
GET /audit          jejak aktivitas sistem — KHUSUS superadmin

Endpoint ini read-only. Penulisan log absensi terjadi di WebSocket /stream
(route/ws.py); endpoint ini hanya menyajikan datanya untuk admin.
"""

import csv
import io
from datetime import date
from typing import Any

from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse

from app.core.deps import JwtPayload, require_admin, require_superadmin
from app.model.attend import AttendLogOut
from app.model.response import ApiResponse
from app.repo import attend as attend_repo

router = APIRouter(tags=["attend"])


def _to_out(record: object) -> dict[str, Any]:
    """Baris database → JSON-ready: semua UUID dikonversi ke string."""
    row = dict(record)  # type: ignore[call-overload]
    row["id"] = str(row["id"])
    row["user_id"] = str(row["user_id"])
    row["session_id"] = str(row["session_id"])
    return AttendLogOut(**row).model_dump()


@router.get("/attend")
async def list_attend(
    date_from: date | None = None,
    date_to: date | None = None,
    dept: str | None = None,
    user_id: str | None = None,
    session_id: str | None = None,
    limit: int = Query(default=100, le=1000),
    offset: int = Query(default=0, ge=0),
    admin: JwtPayload = Depends(require_admin),
) -> ApiResponse:
    """Rekap absensi dengan filter bertumpuk.

    Contoh pemakaian dari frontend:
    - Dashboard hari ini : /attend?date_from=2026-07-06&date_to=2026-07-06
    - Filter departemen  : tambah &dept=Engineering (PRD D-02)
    - History per orang  : /attend?user_id=<uuid> (PRD D-04)
    """
    rows = await attend_repo.list_logs(
        date_from=date_from,
        date_to=date_to,
        dept=dept,
        user_id=user_id,
        session_id=session_id,
        limit=limit,
        offset=offset,
    )
    return ApiResponse(success=True, message="OK", data=[_to_out(r) for r in rows])


@router.get("/attend/export")
async def export_attend(
    date_from: date | None = None,
    date_to: date | None = None,
    dept: str | None = None,
    admin: JwtPayload = Depends(require_admin),
) -> StreamingResponse:
    """Export rekap ke CSV (PRD D-03) — untuk kebutuhan Admin HR yang
    terbiasa mengolah rekap di Excel.

    Response ini BUKAN envelope JSON melainkan file: header
    `Content-Disposition: attachment` membuat browser otomatis mengunduhnya.
    limit=100_000 dianggap cukup untuk rekap satu periode organisasi 500 orang.
    """
    rows = await attend_repo.list_logs(
        date_from=date_from, date_to=date_to, dept=dept, limit=100_000
    )

    # CSV dirakit di memori (StringIO), bukan file sementara di disk.
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["name", "department", "session", "status", "confidence", "timestamp"])
    for row in rows:
        writer.writerow(
            [
                row["user_name"],
                row["dept"] or "-",
                row["session_name"],
                row["status"],
                f"{row['confidence']:.4f}",
                row["created_at"].isoformat(),
            ]
        )
    buffer.seek(0)

    filename = f"attendance_{date_from or 'all'}_{date_to or 'all'}.csv"
    return StreamingResponse(
        iter([buffer.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/audit")
async def list_audit(
    limit: int = Query(default=100, le=1000),
    offset: int = Query(default=0, ge=0),
    superadmin: JwtPayload = Depends(require_superadmin),
) -> ApiResponse:
    """Audit trail seluruh sistem (PRD D-05) — siapa login, siapa enroll,
    percobaan spoof, dsb. Hanya superadmin karena isinya mencakup aktivitas
    para admin itu sendiri (admin tidak boleh mengawasi dirinya sendiri).
    """
    rows = await attend_repo.list_audit(limit=limit, offset=offset)
    data = []
    for row in rows:
        item = dict(row)
        # UUID dan INET adalah tipe khusus PostgreSQL — ubah ke string
        # agar bisa diserialisasi ke JSON.
        for key in ("id", "actor_id", "target_id"):
            if item.get(key) is not None:
                item[key] = str(item[key])
        if item.get("ip") is not None:
            item["ip"] = str(item["ip"])
        data.append(item)
    return ApiResponse(success=True, message="OK", data=data)
