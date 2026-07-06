"""Step 2 pipeline — passive liveness / anti-spoofing.

Tujuan: membedakan wajah ASLI (kulit hidup di depan kamera) dari SPOOF
(foto cetak yang ditunjukkan ke kamera, atau video yang diputar di layar HP).
"Passive" artinya tanpa menyuruh user melakukan apa pun (kedip, toleh) —
cukup analisis satu frame.

Versi MVP ini memakai heuristik pengolahan citra. Prinsipnya: media spoof
meninggalkan artefak fisik yang bisa diukur:
- Kertas foto → permukaan datar, tekstur kulit hilang.
- Layar HP    → pola moiré (interferensi piksel layar vs piksel kamera).
- Keduanya    → rentang warna lebih sempit dari kulit asli.

Skor akhir 0..1 dibandingkan dengan settings.liveness_threshold (0.80).

TODO produksi: ganti dengan model ONNX Silent-Face (MiniVision) yang
akurasinya jauh lebih tinggi; struktur fungsi is_live() tidak perlu berubah.
"""

import cv2
import numpy as np

from app.config import settings

SPOOF = "spoof"  # kode alasan untuk audit log dan API response


def liveness_score(image: np.ndarray, bbox: tuple[int, int, int, int]) -> float:
    """Hitung skor liveness 0..1 dari crop area wajah (makin tinggi makin asli)."""
    x1, y1, x2, y2 = bbox
    crop = image[max(0, y1) : y2, max(0, x1) : x2]
    if crop.size == 0:
        return 0.0

    gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)

    # --- Sinyal 1 (bobot 45%): kekayaan tekstur ---
    # Kulit asli punya pori, garis halus, gradasi → variance Laplacian tinggi.
    # Foto cetak/layar cenderung datar. Dinormalisasi ke 0..1 (cap di 300).
    texture = float(cv2.Laplacian(gray, cv2.CV_64F).var())
    texture_score = min(texture / 300.0, 1.0)

    # --- Sinyal 2 (bobot 30%): deteksi moiré via analisis frekuensi (FFT) ---
    # Merekam layar HP memunculkan pola periodik frekuensi tinggi yang tidak
    # ada di wajah asli. Kita ukur porsi energi di luar area frekuensi rendah
    # (pusat spektrum); porsi tinggi = indikasi moiré = skor turun.
    f = np.fft.fftshift(np.abs(np.fft.fft2(gray.astype(np.float64))))
    h, w = f.shape
    center = f[h // 4 : 3 * h // 4, w // 4 : 3 * w // 4]
    total = float(f.sum())
    high_freq_ratio = 1.0 - (float(center.sum()) / total) if total > 0 else 1.0
    moire_score = 1.0 - min(high_freq_ratio / 0.35, 1.0)

    # --- Sinyal 3 (bobot 25%): variasi warna ---
    # Standar deviasi saturasi (kanal S di HSV): kulit asli bervariasi karena
    # pantulan cahaya 3D; media cetak/layar lebih seragam.
    hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)
    saturation_std = float(hsv[:, :, 1].std())
    color_score = min(saturation_std / 40.0, 1.0)

    return round(0.45 * texture_score + 0.30 * moire_score + 0.25 * color_score, 4)


def is_live(image: np.ndarray, bbox: tuple[int, int, int, int]) -> tuple[bool, float]:
    """Keputusan akhir: (lolos_atau_tidak, skor).

    Skor ikut dikembalikan agar bisa dicatat/ditampilkan — berguna saat
    tuning threshold di lapangan.
    """
    score = liveness_score(image, bbox)
    return score >= settings.liveness_threshold, score
