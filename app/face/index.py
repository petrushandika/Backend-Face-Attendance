"""Manajemen FAISS index — mesin pencari wajah super cepat di memori (RAM).

Cara kerjanya: semua embedding dari database dimuat ke satu index FAISS saat
startup. Saat ada wajah baru dari kamera, index mencari vector terdekat dalam
hitungan mikrodetik — jauh lebih cepat daripada query database per frame.

Konsekuensinya: index harus DI-REBUILD setiap data embedding berubah
(enrollment baru/update/hapus) — itulah kenapa route/enroll.py selalu
memanggil rebuild() setelah menulis ke database.

Kenapa IndexFlatIP, bukan IVFFlat seperti di ARCHITECTURE.md:
- FlatIP = exact search (bandingkan ke semua vector). Untuk < 100k wajah
  tetap < 10ms, dan hasilnya selalu akurat.
- IVFFlat butuh "training" dengan data yang cukup banyak — bermasalah saat
  sistem baru berisi sedikit user. FlatIP tidak butuh training sama sekali.
- IP (inner product) = cosine similarity, karena semua vector kita sudah
  L2-normalized (lihat face/embed.py normalize).
"""

import asyncio
import logging

import faiss
import numpy as np

from app.face import embed as embedder
from app.face import encrypt
from app.repo import embed as embed_repo

logger = logging.getLogger(__name__)

# State index di memori. _user_ids sejajar dengan isi index: hasil search
# FAISS berupa posisi (angka), _user_ids menerjemahkannya kembali ke user.
_index: faiss.Index | None = None
_user_ids: list[str] = []
# Lock mencegah dua rebuild berjalan bersamaan (misal dua admin enroll serentak).
_lock = asyncio.Lock()


def is_ready() -> bool:
    """True jika index sudah dibangun dan berisi minimal satu wajah."""
    return _index is not None and _index.ntotal > 0


def size() -> int:
    """Jumlah wajah yang ter-index — ditampilkan di endpoint /health."""
    return _index.ntotal if _index is not None else 0


def build(vectors: np.ndarray, user_ids: list[str]) -> None:
    """Bangun index dari matrix (n, 512) + daftar user_id yang sejajar.

    Dipisah dari rebuild() supaya bisa dipanggil langsung di unit test
    dengan data sintetis, tanpa perlu database.
    """
    global _index, _user_ids
    index = faiss.IndexFlatIP(embedder.EMBED_DIM)
    if len(user_ids) > 0:
        # FAISS mensyaratkan array float32 yang contiguous di memori.
        index.add(np.ascontiguousarray(vectors, dtype=np.float32))
    _index = index
    _user_ids = list(user_ids)


def search(vector: np.ndarray, top_k: int = 1) -> list[tuple[str, float]]:
    """Cari wajah paling mirip. Return [(user_id, similarity)], terurut
    dari yang paling mirip.

    FAISS mengembalikan dua array: scores (similarity) dan indices (posisi
    di index). Posisi -1 berarti slot kosong (diminta top_k > isi index) —
    disaring dengan `if i >= 0`.
    """
    if _index is None or _index.ntotal == 0:
        return []
    query = np.ascontiguousarray(vector.reshape(1, -1), dtype=np.float32)
    scores, indices = _index.search(query, min(top_k, _index.ntotal))
    return [
        (_user_ids[i], float(s))
        for i, s in zip(indices[0], scores[0], strict=True)
        if i >= 0
    ]


async def rebuild() -> int:
    """Bangun ulang index dari database: baca semua embedding terenkripsi,
    decrypt satu per satu, lalu build index baru. Return jumlah embedding.

    Dipanggil saat: startup server, setelah enrollment (create/update/delete),
    dan oleh Celery task reindex. Embedding yang gagal di-decrypt (misal kunci
    AES berganti) di-skip dengan log error — satu data rusak tidak boleh
    melumpuhkan seluruh sistem absensi.
    """
    async with _lock:
        rows = await embed_repo.get_all()
        vectors: list[np.ndarray] = []
        user_ids: list[str] = []
        for row in rows:
            try:
                raw = encrypt.decrypt(bytes(row["vector"]))
                vectors.append(embedder.from_bytes(raw))
                user_ids.append(str(row["user_id"]))
            except Exception:
                logger.exception(
                    "Failed to decrypt embedding for user %s — skipped", row["user_id"]
                )

        matrix = (
            np.stack(vectors)
            if vectors
            else np.empty((0, embedder.EMBED_DIM), dtype=np.float32)
        )
        build(matrix, user_ids)
        logger.info("FAISS index built: %d embeddings", len(user_ids))
        return len(user_ids)
