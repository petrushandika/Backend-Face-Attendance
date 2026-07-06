"""Endpoint enrollment — mendaftarkan wajah staff agar bisa dikenali kamera.

POST   /enroll            daftarkan wajah baru (user_id + 3-10 foto)
PUT    /enroll/{user_id}  daftar ulang, misal wajah berubah (rambut/kacamata)
DELETE /enroll/{user_id}  hapus data biometrik, misal staff resign (GDPR)

Alur pemrosesan (process_enrollment):
1. Tiap foto divalidasi: ada wajah? tidak blur/gelap? cukup dekat?
   Foto gagal di-SKIP dengan alasan, bukan membatalkan semuanya.
2. Jika foto valid < 3 → enrollment DITOLAK, admin diminta upload ulang
   (embedding dari foto terlalu sedikit tidak stabil → salah kenali).
3. Embedding foto-foto valid dirata-rata → satu "sidik wajah" per user.
4. Dienkripsi AES-256-GCM → simpan ke database.
5. FAISS index di-rebuild → wajah baru LANGSUNG bisa dikenali kamera.

Kenapa diproses inline (bukan lewat antrian Celery seperti di ARCHITECTURE):
admin mendapat hasil validasi per foto DETIK ITU JUGA di response — UX lebih
baik untuk 3-10 foto yang hanya butuh ~1-2 detik. Fungsi process_enrollment
juga dipanggil task Celery (worker/enroll.py) untuk kebutuhan batch besar.
"""

import asyncio

import numpy as np
from fastapi import APIRouter, Depends, File, Form, UploadFile

from app.config import settings
from app.core.deps import JwtPayload, require_admin
from app.core.exceptions import NotFoundError, ValidationError
from app.face import detect as detector
from app.face import embed as embedder
from app.face import encrypt
from app.face import index as faiss_index
from app.model.embed import EnrollResult, PhotoResult
from app.model.response import ApiResponse
from app.repo import attend as attend_repo
from app.repo import embed as embed_repo
from app.repo import user as user_repo

router = APIRouter(prefix="/enroll", tags=["enroll"])


def _validate_photo(data: bytes) -> tuple[str | None, np.ndarray | None]:
    """Validasi satu foto — sinkron/CPU-bound, dipanggil via asyncio.to_thread.

    Return (None, embedding) jika valid, atau (kode_alasan, None) jika gagal.
    Kode alasan mengikuti konstanta di face/detect.py (no_face, blurry, dst.).
    """
    image = detector.decode_image(data)
    if image is None:
        return "invalid_image", None

    result = detector.detect(image)
    if not result.ok:
        return result.reason, None

    return None, result.embedding


async def process_enrollment(user_id: str, photos: list[tuple[str, bytes]]) -> EnrollResult:
    """Inti proses enrollment: validasi → rata-rata → enkripsi → simpan → reindex.

    `photos` berupa list (filename, bytes) — bentuk netral agar fungsi ini
    bisa dipakai baik dari endpoint HTTP maupun task Celery.
    """
    if len(photos) > settings.max_photos_per_enrollment:
        raise ValidationError(
            f"Maximum {settings.max_photos_per_enrollment} photos per enrollment"
        )

    results: list[PhotoResult] = []
    embeddings: list[np.ndarray] = []
    for filename, data in photos:
        reason, embedding = await asyncio.to_thread(_validate_photo, data)
        valid = reason is None and embedding is not None
        results.append(PhotoResult(filename=filename, valid=valid, reason=reason))
        if valid and embedding is not None:
            embeddings.append(embedding)

    # Kurang dari minimum → kembalikan laporan per foto TANPA menyimpan apa pun.
    # Admin melihat foto mana yang gagal + alasannya, lalu upload ulang.
    if len(embeddings) < settings.min_valid_photos:
        return EnrollResult(
            user_id=user_id,
            enrolled=False,
            photo_count=len(embeddings),
            photos=results,
        )

    mean_vector = embedder.average(embeddings)
    encrypted = encrypt.encrypt(embedder.to_bytes(mean_vector))
    # Upsert: user yang sudah pernah enroll akan tertimpa datanya —
    # membuat POST (baru) dan PUT (ulang) memakai jalur kode yang sama.
    await embed_repo.upsert(
        user_id=user_id,
        encrypted=encrypted,
        plain_vector=mean_vector.tolist(),
        photo_count=len(embeddings),
        model=settings.insightface_model,
    )
    await faiss_index.rebuild()

    return EnrollResult(
        user_id=user_id,
        enrolled=True,
        photo_count=len(embeddings),
        photos=results,
    )


async def _read_files(files: list[UploadFile]) -> list[tuple[str, bytes]]:
    """Baca isi semua file upload ke memori sebagai (filename, bytes)."""
    return [(file.filename or "unnamed", await file.read()) for file in files]


async def _enroll_response(
    user_id: str,
    files: list[UploadFile],
    admin: JwtPayload,
    action: str,
) -> ApiResponse:
    """Alur bersama POST dan PUT: cek user ada → proses → audit → response.

    Enrollment gagal (foto kurang) tetap masuk audit dengan result="fail" —
    superadmin bisa melihat admin mana yang sering gagal enroll (indikasi
    butuh pelatihan cara foto yang benar).
    """
    user = await user_repo.find_by_id(user_id)
    if user is None:
        raise NotFoundError("User not found")

    result = await process_enrollment(user_id, await _read_files(files))
    await attend_repo.insert_audit(
        action=action,
        result="success" if result.enrolled else "fail",
        actor_id=admin["sub"],
        target_type="user",
        target_id=user_id,
        reason=None if result.enrolled else f"valid photos {result.photo_count} below minimum",
    )

    if not result.enrolled:
        return ApiResponse(
            success=False,
            message=(
                f"Only {result.photo_count} valid photos, "
                f"minimum {settings.min_valid_photos} required. Please re-upload."
            ),
            data=result.model_dump(),
        )
    return ApiResponse(
        success=True,
        message="Enrollment successful",
        data=result.model_dump(),
    )


@router.post("", status_code=201)
async def enroll(
    user_id: str = Form(...),
    files: list[UploadFile] = File(...),
    admin: JwtPayload = Depends(require_admin),
) -> ApiResponse:
    """Daftarkan wajah user baru.

    Request berupa multipart/form-data (bukan JSON) karena membawa file:
    field `user_id` (teks) + `files` (3-10 foto JPEG). Response memuat
    hasil validasi per foto — bahan widget preview di Flutter (PRD E-05).
    """
    return await _enroll_response(user_id, files, admin, action="enroll")


@router.put("/{user_id}")
async def update_enrollment(
    user_id: str,
    files: list[UploadFile] = File(...),
    admin: JwtPayload = Depends(require_admin),
) -> ApiResponse:
    """Daftar ulang wajah user (PRD E-03) — dipakai saat penampilan berubah
    signifikan atau confidence saat absen mulai sering rendah. Data lama
    ditimpa seluruhnya, bukan digabung."""
    return await _enroll_response(user_id, files, admin, action="enroll_update")


@router.delete("/{user_id}")
async def delete_enrollment(
    user_id: str, admin: JwtPayload = Depends(require_admin)
) -> ApiResponse:
    """Hapus PERMANEN data biometrik user (PRD E-04, kepatuhan GDPR).

    Berbeda dengan DELETE /users/{id} yang soft delete: data biometrik wajib
    bisa dihapus sungguhan. Setelah reindex, wajah user ini tidak akan
    dikenali kamera lagi — datanya user (nama, history absen) tetap ada.
    """
    deleted = await embed_repo.delete_by_user(user_id)
    if not deleted:
        raise NotFoundError("Enrollment not found")

    await faiss_index.rebuild()
    await attend_repo.insert_audit(
        action="enroll_delete",
        result="success",
        actor_id=admin["sub"],
        target_type="embedding",
        target_id=user_id,
    )
    return ApiResponse(success=True, message="Enrollment deleted")
