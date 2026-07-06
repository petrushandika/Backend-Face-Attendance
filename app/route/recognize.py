"""POST /recognize — uji recognition SATU frame, tanpa mencatat absensi.

Bedanya dengan WebSocket /stream:
- /stream    = jalur absensi sungguhan (terus-menerus, mencatat ke logs).
- /recognize = alat bantu admin: cek "apakah wajah di foto ini dikenali?"
  untuk preview hasil enrollment (PRD E-05) dan debugging pipeline —
  TIDAK ADA efek samping apa pun ke data absensi.

Response selalu memuat detail teknis (confidence, liveness, bbox) supaya
admin bisa menilai kualitas match, bukan sekadar berhasil/gagal.
"""

from fastapi import APIRouter, Depends, File, UploadFile

from app.core.deps import JwtPayload, require_admin
from app.face import pipeline
from app.model.response import ApiResponse
from app.repo import user as user_repo

router = APIRouter(tags=["recognize"])


@router.post("/recognize")
async def recognize(
    file: UploadFile = File(...),
    admin: JwtPayload = Depends(require_admin),
) -> ApiResponse:
    """Jalankan pipeline lengkap (detect → liveness → embed → match) pada
    satu foto upload, lalu kembalikan hasil mentahnya."""
    frame = await file.read()
    result = await pipeline.run(frame)

    # Pipeline hanya tahu user_id — nama & departemen diambilkan dari DB
    # agar respons langsung informatif buat manusia.
    user_data: dict[str, str | None] | None = None
    if result.status == pipeline.RECOGNIZED and result.user_id is not None:
        user = await user_repo.find_by_id(result.user_id)
        if user is not None:
            user_data = {
                "id": str(user["id"]),
                "name": user["name"],
                "dept": user["dept"],
            }

    return ApiResponse(
        success=result.status == pipeline.RECOGNIZED,
        message=result.status,
        data={
            "status": result.status,      # recognized | unknown | spoof | no_face | invalid_frame
            "reason": result.reason,      # detail penyebab jika gagal
            "user": user_data,            # terisi hanya saat recognized
            "confidence": round(result.confidence, 4),
            "liveness": round(result.liveness, 4),
            "bbox": result.bbox,          # posisi wajah untuk overlay di UI
        },
    )
