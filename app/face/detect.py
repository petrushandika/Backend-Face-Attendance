"""Step 1 pipeline — deteksi wajah + kontrol kualitas frame.

Memakai InsightFace FaceAnalysis (bundle buffalo_l) yang dalam SATU pass
sekaligus menghasilkan: bounding box, 5 landmark wajah, skor deteksi, DAN
embedding 512-dim. Jadi step embed (embed.py) tinggal membaca hasilnya —
tidak ada inferensi ganda, hemat waktu ~2x.

Frame ditolak lebih awal ("fail fast") jika kualitasnya buruk, supaya:
- tidak buang CPU untuk liveness/matching pada frame yang pasti gagal,
- user mendapat alasan spesifik ("terlalu gelap", "mendekat ke kamera")
  alih-alih sekadar "tidak dikenali".
"""

from dataclasses import dataclass
from typing import Any

import cv2
import numpy as np

from app.config import settings

_engine: Any = None

# Kode alasan penolakan — konstanta agar konsisten dipakai di API response,
# audit log, dan test (hindari typo string bebas).
NO_FACE = "no_face"                # tidak ada wajah di frame
LOW_CONFIDENCE = "low_confidence"  # detektor ragu itu wajah (< 0.7)
TOO_SMALL = "too_small"            # wajah < 100px — user terlalu jauh dari kamera
TOO_DARK = "too_dark"              # pencahayaan kurang
BLURRY = "blurry"                  # gambar buram (kamera goyang / tidak fokus)


@dataclass
class DetectResult:
    """Hasil deteksi satu frame.

    ok=True  → bbox, confidence, dan embedding terisi.
    ok=False → reason berisi salah satu kode di atas.
    """

    ok: bool
    reason: str | None = None
    bbox: tuple[int, int, int, int] | None = None  # (x1, y1, x2, y2) piksel
    confidence: float = 0.0
    embedding: np.ndarray | None = None  # 512-dim, sudah L2-normalized


def _get_engine() -> Any:
    """Lazy-load model AI — hanya dibuat saat pertama kali dipakai.

    Alasannya: model buffalo_l ~300MB dan di-download otomatis saat pertama
    kali. Kalau di-load saat import, `pytest` dan startup server ikut lambat
    padahal belum tentu butuh. ctx_id=-1 artinya jalan di CPU (bukan GPU).
    """
    global _engine
    if _engine is None:
        from insightface.app import FaceAnalysis

        _engine = FaceAnalysis(
            name=settings.insightface_model,
            providers=["CPUExecutionProvider"],
        )
        _engine.prepare(ctx_id=-1, det_size=(640, 640))
    return _engine


def decode_image(data: bytes) -> np.ndarray | None:
    """Ubah bytes JPEG (dari upload/WebSocket) menjadi matrix gambar OpenCV.

    Return None jika bytes bukan gambar valid (file rusak/bukan JPEG).
    """
    array = np.frombuffer(data, dtype=np.uint8)
    image = cv2.imdecode(array, cv2.IMREAD_COLOR)
    return image


def check_brightness(image: np.ndarray, min_mean: float = 40.0) -> bool:
    """Cek pencahayaan: rata-rata intensitas grayscale (0=hitam, 255=putih).

    Di bawah 40 berarti terlalu gelap — deteksi wajah tidak bisa diandalkan.
    """
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    return float(gray.mean()) >= min_mean


def check_blur(image: np.ndarray, min_variance: float = 60.0) -> bool:
    """Cek ketajaman dengan variance of Laplacian — teknik standar deteksi blur.

    Laplacian menonjolkan tepi (edge). Gambar tajam punya banyak tepi kuat →
    variance tinggi; gambar buram tepinya lembut → variance rendah.
    """
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    return float(cv2.Laplacian(gray, cv2.CV_64F).var()) >= min_variance


def detect(image: np.ndarray) -> DetectResult:
    """Deteksi wajah utama di frame + serangkaian validasi kualitas.

    Urutan pengecekan (dari yang paling murah secara komputasi):
    1. Pencahayaan cukup?           → TOO_DARK
    2. Ada wajah? (inferensi model) → NO_FACE
    3. Skor deteksi >= threshold?   → LOW_CONFIDENCE
    4. Ukuran wajah >= 100px?       → TOO_SMALL
    5. Area wajah tidak buram?      → BLURRY
    """
    if not check_brightness(image):
        return DetectResult(ok=False, reason=TOO_DARK)

    faces = _get_engine().get(image)
    if not faces:
        return DetectResult(ok=False, reason=NO_FACE)

    # Bisa ada beberapa wajah di frame (orang lewat di belakang). Ambil yang
    # arealnya paling besar = paling dekat kamera = orang yang sedang absen.
    face = max(faces, key=lambda f: (f.bbox[2] - f.bbox[0]) * (f.bbox[3] - f.bbox[1]))
    x1, y1, x2, y2 = (int(v) for v in face.bbox)
    confidence = float(face.det_score)

    if confidence < settings.detect_confidence_threshold:
        return DetectResult(ok=False, reason=LOW_CONFIDENCE, confidence=confidence)

    if (x2 - x1) < settings.min_face_size or (y2 - y1) < settings.min_face_size:
        return DetectResult(ok=False, reason=TOO_SMALL, confidence=confidence)

    # Cek blur hanya pada crop area wajah — background boleh buram (bokeh),
    # yang penting wajahnya tajam. max(0, ...) menjaga koordinat tidak negatif.
    crop = image[max(0, y1) : y2, max(0, x1) : x2]
    if crop.size == 0 or not check_blur(crop):
        return DetectResult(ok=False, reason=BLURRY, confidence=confidence)

    return DetectResult(
        ok=True,
        bbox=(x1, y1, x2, y2),
        confidence=confidence,
        embedding=np.asarray(face.normed_embedding, dtype=np.float32),
    )
