"""Konfigurasi Celery — sistem antrian task background.

Konsepnya: endpoint HTTP tidak boleh membuat user menunggu pekerjaan berat.
Endpoint cukup "menitipkan" task ke antrian (Redis), lalu proses WORKER
terpisah mengambil dan mengerjakannya. Task yang tersedia:
- enroll.process (worker/enroll.py)  — enrollment batch besar
- index.rebuild  (worker/reindex.py) — bangun ulang FAISS index

Worker adalah PROSES BERBEDA dari server API. Menjalankannya:
    celery -A app.worker.celery:celery_app worker --loglevel=info
(di docker-compose sudah ada service `worker` yang menjalankan ini.)
"""

from celery import Celery

from app.config import settings

celery_app = Celery(
    "face_attendance",
    broker=settings.redis_url,   # antrian tempat task menunggu dikerjakan
    backend=settings.redis_url,  # tempat hasil task disimpan agar bisa diambil
    include=["app.worker.enroll", "app.worker.reindex"],  # module berisi definisi task
)

celery_app.conf.update(
    # JSON dipilih (bukan pickle) — pickle bisa mengeksekusi kode berbahaya
    # jika isi antrian sampai dimanipulasi pihak lain.
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    timezone="UTC",
    # Status task jadi "STARTED" saat mulai dikerjakan (default langsung
    # PENDING → SUCCESS) — berguna untuk menampilkan progres di UI.
    task_track_started=True,
)
