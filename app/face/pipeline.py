"""Orchestrator pipeline AI — merangkai 4 step menjadi satu pintu masuk.

    frame JPEG → [1] detect → [2] liveness → [3] embed → [4] match → hasil

Satu fungsi `run(frame_bytes)` dipakai oleh dua endpoint:
- POST /recognize      (uji satu frame oleh admin)
- WebSocket /stream    (absensi live dari kamera)
sehingga logika recognition dijamin identik di keduanya.

Setiap step bisa menghentikan pipeline lebih awal (short-circuit): frame
gelap tidak perlu dicek liveness, wajah spoof tidak perlu di-match — hemat
CPU dan alasannya jelas untuk user.

Catatan performa: detect + liveness adalah komputasi berat (CPU-bound).
Kalau dijalankan langsung di event loop async, SEMUA request lain ikut
macet menunggu. `asyncio.to_thread` memindahkannya ke thread terpisah
sehingga server tetap responsif.
"""

import asyncio
from dataclasses import dataclass

import numpy as np

from app.face import detect as detector
from app.face import liveness as liveness_checker
from app.face import match as matcher

# Status hasil pipeline — kontrak dengan frontend (ARCHITECTURE.md bagian 9).
RECOGNIZED = "recognized"        # wajah dikenali, user_id terisi
UNKNOWN = "unknown"              # wajah asli tapi tidak terdaftar / di bawah threshold
SPOOF = "spoof"                  # terdeteksi foto/video, bukan wajah asli
NO_FACE = "no_face"              # tidak ada wajah di frame
INVALID_FRAME = "invalid_frame"  # frame rusak atau kualitas buruk (lihat reason)


@dataclass
class PipelineResult:
    """Hasil akhir pipeline untuk satu frame."""

    status: str
    reason: str | None = None    # detail penyebab untuk status gagal
    user_id: str | None = None   # terisi hanya saat status RECOGNIZED
    confidence: float = 0.0      # cosine similarity hasil matching
    liveness: float = 0.0        # skor anti-spoofing (0..1)
    bbox: tuple[int, int, int, int] | None = None  # posisi wajah — untuk overlay kotak di UI


def _detect_and_liveness(
    frame: bytes,
) -> tuple[detector.DetectResult | None, bool, float]:
    """Bagian sinkron/CPU-bound dari pipeline — dijalankan di thread terpisah.

    Digabung dalam satu fungsi agar decode + detect + liveness cukup satu kali
    perpindahan thread (perpindahan itu sendiri ada biayanya).
    """
    image = detector.decode_image(frame)
    if image is None:
        return None, False, 0.0

    result = detector.detect(image)
    if not result.ok or result.bbox is None:
        return result, False, 0.0

    live, score = liveness_checker.is_live(image, result.bbox)
    return result, live, score


async def run(frame: bytes) -> PipelineResult:
    """Jalankan pipeline lengkap untuk satu frame JPEG.

    Urutan keputusan:
    1. Frame tidak bisa didecode        → INVALID_FRAME
    2. Deteksi gagal (gelap/blur/jauh)  → NO_FACE atau INVALID_FRAME + reason
    3. Liveness di bawah threshold      → SPOOF (absensi DITOLAK)
    4. Similarity di bawah threshold    → UNKNOWN
    5. Semua lolos                      → RECOGNIZED + user_id + confidence
    """
    detected, live, live_score = await asyncio.to_thread(_detect_and_liveness, frame)

    if detected is None:
        return PipelineResult(status=INVALID_FRAME, reason="frame could not be decoded")

    if not detected.ok:
        # "no_face" dibedakan dari masalah kualitas agar UI bisa menampilkan
        # pesan yang tepat ("hadapkan wajah ke kamera" vs "tambah pencahayaan").
        status = NO_FACE if detected.reason == detector.NO_FACE else INVALID_FRAME
        return PipelineResult(status=status, reason=detected.reason)

    if not live:
        return PipelineResult(
            status=SPOOF,
            reason=liveness_checker.SPOOF,
            liveness=live_score,
            bbox=detected.bbox,
        )

    # Embedding sudah dihitung oleh detect (satu pass model) — langsung match.
    embedding: np.ndarray = detected.embedding  # type: ignore[assignment]
    result = await matcher.match(embedding)

    if not result.matched:
        return PipelineResult(
            status=UNKNOWN,
            confidence=result.similarity,
            liveness=live_score,
            bbox=detected.bbox,
        )

    return PipelineResult(
        status=RECOGNIZED,
        user_id=result.user_id,
        confidence=result.similarity,
        liveness=live_score,
        bbox=detected.bbox,
    )
