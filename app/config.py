"""Konfigurasi aplikasi — semua nilai dibaca dari file `.env`.

Kenapa file ini penting:
- Nilai sensitif (kunci JWT, kunci AES, kredensial database) TIDAK BOLEH
  ditulis langsung di kode. File ini membacanya dari environment variable.
- `pydantic-settings` otomatis mencocokkan nama field dengan nama variable
  di `.env` (case-insensitive). Contoh: field `app_env` dibaca dari `APP_ENV`.
- Object `settings` di bawah adalah singleton: di-import dari module mana pun,
  nilainya selalu sama dan hanya dibaca sekali saat startup.
"""

from pydantic import field_validator
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    # --- Aplikasi ---
    app_env: str = "development"  # "development" mengaktifkan Swagger di /docs
    app_host: str = "0.0.0.0"
    app_port: int = 8000

    # --- Database (PostgreSQL via Supabase atau lokal) ---
    database_url: str = ""
    supabase_url: str = ""
    supabase_key: str = ""

    # --- Redis: token blacklist, dedup absensi, broker Celery ---
    redis_url: str = "redis://localhost:6379/0"

    # --- JWT RS256: private key untuk tanda tangan, public key untuk verifikasi ---
    jwt_private_key: str = ""
    jwt_public_key: str = ""
    access_token_expire: int = 900        # 15 menit — token utama tiap request
    refresh_token_expire: int = 604800    # 7 hari — untuk minta access token baru

    # --- Threshold AI (bisa di-tune tanpa ubah kode, cukup ubah .env) ---
    face_confidence_threshold: float = 0.85   # minimal cosine similarity agar dianggap match
    liveness_threshold: float = 0.80          # minimal skor liveness agar dianggap wajah asli
    insightface_model: str = "buffalo_l"      # bundle model InsightFace yang dipakai
    detect_confidence_threshold: float = 0.70  # minimal keyakinan detektor bahwa itu wajah
    min_face_size: int = 100                  # wajah < 100px ditolak (terlalu jauh dari kamera)
    min_valid_photos: int = 3                 # enrollment butuh minimal 3 foto valid
    max_photos_per_enrollment: int = 10       # batas atas upload foto per enrollment

    # --- Aturan absensi ---
    late_threshold_minutes: int = 30  # absen > 30 menit setelah sesi mulai = "late"

    # --- Kunci kriptografi ---
    aes_key: str = ""      # 32 byte hex — enkripsi embedding di database
    hmac_secret: str = ""  # penandatangan frame WebSocket dari client

    # --- Monitoring ---
    sentry_dsn: str = ""

    model_config = {"env_file": ".env", "env_file_encoding": "utf-8"}

    @field_validator("jwt_private_key", "jwt_public_key")
    @classmethod
    def _normalize_pem(cls, value: str) -> str:
        # File .env tidak mendukung multi-baris, jadi kunci PEM disimpan satu
        # baris dengan literal "\n". Library JWT butuh newline asli — konversi di sini.
        return value.replace("\\n", "\n")


settings = Settings()
