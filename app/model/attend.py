"""Schema untuk rekap absensi dan sesi absensi.

Konsep "session" di sini = jadwal absensi (misal "Check-in Pagi 07:00-09:00"),
BUKAN session login. Setiap log absensi selalu menempel ke satu session,
dan satu user hanya boleh punya satu log per session.
"""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel


class AttendLogOut(BaseModel):
    """Satu baris rekap absensi — hasil join tabel logs + users + sessions,
    supaya frontend tidak perlu request tambahan untuk nama user/sesi."""

    id: str
    user_id: str
    user_name: str
    dept: str | None = None
    session_id: str
    session_name: str
    status: str        # "present" (tepat waktu) | "late" (terlambat) | "absent"
    confidence: float  # skor kemiripan wajah saat absen (0..1) — bukti kualitas match
    created_at: datetime


class SessionCreate(BaseModel):
    """Body POST /sessions — membuat jadwal absensi baru."""

    name: str
    type: Literal["checkin", "checkout"]
    start_at: datetime
    end_at: datetime
    dept: str | None = None  # None = berlaku untuk semua departemen


class SessionUpdate(BaseModel):
    """Body PUT /sessions/{id} — partial update, semua field opsional."""

    name: str | None = None
    type: Literal["checkin", "checkout"] | None = None
    start_at: datetime | None = None
    end_at: datetime | None = None
    dept: str | None = None
    is_active: bool | None = None


class SessionOut(BaseModel):
    """Bentuk data sesi yang dikirim ke client."""

    id: str
    name: str
    type: str
    start_at: datetime
    end_at: datetime
    dept: str | None = None
    is_active: bool
    created_at: datetime
