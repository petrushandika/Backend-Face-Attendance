"""Task Celery: bangun ulang FAISS index dari database.

Berguna untuk pemulihan tanpa restart server: index korup, data embeddings
diubah manual di database, atau selesai enrollment batch — jalankan task ini
dan index kembali sinkron. Return jumlah embedding yang ter-index.
"""

import asyncio

from app.worker.celery import celery_app


@celery_app.task(name="index.rebuild")
def reindex_task() -> int:
    from app.face import index

    return asyncio.run(index.rebuild())
