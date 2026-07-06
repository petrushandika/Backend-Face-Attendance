"""Step 3 pipeline — utilitas embedding wajah (ArcFace R100, 512 dimensi).

Apa itu embedding: representasi wajah sebagai 512 angka (vector). Wajah yang
mirip menghasilkan vector yang "searah" — kemiripan diukur dengan cosine
similarity. Inilah yang disimpan di database, BUKAN fotonya.

Catatan arsitektur: inferensi embedding sebenarnya terjadi di detect.py
(FaceAnalysis menghasilkan deteksi + embedding sekaligus). File ini berisi
operasi matematika di atas vector tersebut: normalisasi, rata-rata untuk
enrollment, dan konversi ke/dari bytes untuk penyimpanan.
"""

import numpy as np

EMBED_DIM = 512  # dimensi output ArcFace R100 — juga ukuran kolom VECTOR di DB


def normalize(vector: np.ndarray) -> np.ndarray:
    """L2-normalize: skala vector sehingga panjangnya = 1.

    Ini krusial — setelah dinormalisasi, inner product dua vector SAMA DENGAN
    cosine similarity mereka. FAISS index kita (IndexFlatIP) mengandalkan
    properti ini. Guard norm==0 mencegah pembagian dengan nol.
    """
    norm = float(np.linalg.norm(vector))
    if norm == 0.0:
        return vector.astype(np.float32)
    return (vector / norm).astype(np.float32)


def average(vectors: list[np.ndarray]) -> np.ndarray:
    """Gabungkan beberapa embedding (dari 3-10 foto enrollment) jadi satu.

    Kenapa dirata-rata: tiap foto menangkap kondisi berbeda (angle, cahaya,
    ekspresi). Rata-ratanya menjadi representasi wajah yang lebih stabil
    daripada satu foto mana pun. Hasilnya dinormalisasi ulang karena
    rata-rata vector unit belum tentu unit.
    """
    stacked = np.stack([normalize(v) for v in vectors])
    return normalize(stacked.mean(axis=0))


def to_bytes(vector: np.ndarray) -> bytes:
    """Serialize vector → bytes (512 float32 = 2048 bytes) untuk dienkripsi
    lalu disimpan ke kolom BYTEA di database."""
    return normalize(vector).tobytes()


def from_bytes(data: bytes) -> np.ndarray:
    """Kebalikan to_bytes — dipakai saat load embedding dari DB ke FAISS.

    .copy() penting: np.frombuffer mengembalikan view read-only di atas
    bytes; FAISS butuh array yang writable.
    """
    return np.frombuffer(data, dtype=np.float32).copy()
