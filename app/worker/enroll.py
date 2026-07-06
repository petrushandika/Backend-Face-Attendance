"""Task Celery: enrollment di background.

Kapan dipakai: endpoint POST /enroll memproses langsung (inline) karena
3-10 foto cuma butuh 1-2 detik dan admin ingin lihat hasilnya seketika.
Task ini untuk skenario BERAT — misal migrasi awal ratusan karyawan —
yang kalau inline akan membuat request timeout.

Logika intinya SAMA PERSIS (import process_enrollment dari route/enroll.py),
jadi tidak ada dua versi aturan validasi yang bisa saling menyimpang.
"""

import asyncio
import base64

from app.worker.celery import celery_app


@celery_app.task(name="enroll.process")
def enroll_task(user_id: str, photos_b64: list[list[str]]) -> dict[str, object]:
    """Proses enrollment satu user dari antrian.

    Parameter task harus JSON-serializable, sehingga foto dikirim sebagai
    base64: list of [filename, base64_jpeg].

    Dua penyesuaian karena dunia Celery berbeda dari dunia FastAPI:
    - Import di dalam fungsi — worker tidak perlu memuat seluruh app saat boot.
    - `asyncio.run(...)` — process_enrollment itu async (dipakai FastAPI),
      sedangkan Celery task berjalan sinkron; kita buatkan event loop sendiri.
    """
    from app.route.enroll import process_enrollment

    photos = [(name, base64.b64decode(data)) for name, data in photos_b64]
    result = asyncio.run(process_enrollment(user_id, photos))
    return result.model_dump()
