"""Schema hasil enrollment — laporan validasi per foto untuk admin.

Dirancang agar admin tahu PERSIS foto mana yang gagal dan kenapa,
sehingga bisa langsung mengganti foto yang bermasalah saja.
"""

from pydantic import BaseModel


class PhotoResult(BaseModel):
    """Hasil validasi satu foto yang di-upload."""

    filename: str
    valid: bool
    # Alasan penolakan jika valid=False. Nilai yang mungkin:
    # no_face (tidak ada wajah), low_confidence (deteksi ragu), blurry (buram),
    # too_dark (gelap), too_small (wajah terlalu kecil), invalid_image (file rusak).
    reason: str | None = None


class EnrollResult(BaseModel):
    """Rangkuman keseluruhan proses enrollment satu user."""

    user_id: str
    enrolled: bool        # True hanya jika foto valid >= min_valid_photos (default 3)
    photo_count: int      # jumlah foto yang lolos validasi
    photos: list[PhotoResult]  # detail per foto — ditampilkan di UI preview
