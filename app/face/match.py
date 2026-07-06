"""Step 4 pipeline — pencocokan identitas: embedding → siapa orangnya?

Logika keputusan:
1. Cari kandidat terdekat (FAISS jika siap, pgvector jika tidak).
2. Bandingkan similarity dengan threshold (default 0.85 dari .env).
   - Di atas threshold  → dikenali sebagai user tersebut.
   - Di bawah threshold → "tidak dikenali", MESKIPUN ada kandidat terdekat.

Threshold inilah yang mengatur trade-off keamanan vs kenyamanan:
- Terlalu tinggi → orang terdaftar sering ditolak (False Reject naik).
- Terlalu rendah → orang asing bisa dikenali sebagai orang lain (False
  Accept naik) — jauh lebih berbahaya untuk sistem absensi.
"""

import logging
from dataclasses import dataclass

import numpy as np

from app.config import settings
from app.face import index
from app.repo import embed as embed_repo

logger = logging.getLogger(__name__)

UNKNOWN = "unknown"


@dataclass
class MatchResult:
    """Hasil pencocokan.

    matched=False bisa berarti dua hal (bedakan lewat similarity):
    - similarity 0.0  → database kosong, tidak ada kandidat sama sekali.
    - similarity > 0  → ada kandidat tapi kemiripannya di bawah threshold.
    """

    matched: bool
    user_id: str | None = None
    similarity: float = 0.0


async def match(vector: np.ndarray) -> MatchResult:
    """Cocokkan satu embedding ke seluruh wajah terdaftar."""
    candidates: list[tuple[str, float]] = []

    if index.is_ready():
        # Jalur utama: FAISS di memori, mikrodetik per pencarian.
        candidates = index.search(vector, top_k=1)
    else:
        # Jalur cadangan: query pgvector langsung ke PostgreSQL. Lebih lambat,
        # tapi sistem tetap berfungsi saat index belum/gagal dibangun.
        logger.warning("FAISS index empty — falling back to pgvector search")
        rows = await embed_repo.search_similar(vector.tolist(), limit=1)
        candidates = [(str(r["user_id"]), float(r["similarity"])) for r in rows]

    if not candidates:
        return MatchResult(matched=False)

    user_id, similarity = candidates[0]
    if similarity < settings.face_confidence_threshold:
        # similarity tetap dikembalikan untuk logging/debugging — berguna
        # saat menyetel threshold di lapangan.
        return MatchResult(matched=False, similarity=similarity)

    return MatchResult(matched=True, user_id=user_id, similarity=similarity)
