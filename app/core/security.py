"""Jantung keamanan aplikasi: hashing password dan JWT.

Dua konsep kunci di file ini:

1. bcrypt (hash password) — satu arah, tidak bisa dibalik.
   "admin123" → "$2b$12$..." — untuk memverifikasi login kita hash ulang
   input user dan bandingkan hasilnya, bukan menyimpan password asli.

2. JWT RS256 (token) — asymmetric signing.
   - PRIVATE key: hanya server ini yang punya, dipakai MENANDATANGANI token.
   - PUBLIC key : boleh dibagikan, dipakai MEMVERIFIKASI token.
   Lebih aman dari HS256 karena service lain bisa memverifikasi token
   tanpa perlu tahu kunci rahasia untuk membuatnya.

Dua jenis token yang diterbitkan:
- Access token  (15 menit) — dikirim di header setiap request API.
- Refresh token (7 hari)   — hanya untuk menukar access token baru tanpa
  login ulang; disimpan hash-nya di tabel `tokens` (lihat route/auth.py).
"""

import uuid
from datetime import UTC, datetime, timedelta

from jose import JWTError, jwt
from passlib.context import CryptContext

from app.config import settings

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")

ALGORITHM = "RS256"


def hash_password(password: str) -> str:
    """Hash password dengan bcrypt (otomatis diberi salt acak)."""
    return pwd_context.hash(password)


def verify_password(plain: str, hashed: str) -> bool:
    """Cocokkan password mentah dengan hash di database. True = benar."""
    return pwd_context.verify(plain, hashed)


def create_access_token(user_id: str, role: str) -> str:
    """Buat access token berumur pendek berisi identitas + role user.

    Claim standar JWT yang dipakai:
    - sub (subject) : user_id pemilik token
    - exp (expiry)  : kapan token kedaluwarsa — library otomatis menolak
                      token yang lewat waktu ini saat decode
    - jti (JWT ID)  : UUID acak agar dua token yang dibuat pada detik yang
                      sama tetap berbeda (penting untuk blacklist/rotation)
    - role, type    : claim custom kita untuk otorisasi dan pembeda jenis token
    """
    expire = datetime.now(UTC) + timedelta(seconds=settings.access_token_expire)
    payload = {
        "sub": user_id,
        "role": role,
        "exp": expire,
        "type": "access",
        "jti": str(uuid.uuid4()),
    }
    return jwt.encode(payload, settings.jwt_private_key, algorithm=ALGORITHM)


def create_refresh_token(user_id: str) -> str:
    """Buat refresh token berumur panjang. Sengaja TIDAK berisi role —
    role selalu dibaca ulang dari database saat refresh, sehingga perubahan
    role (misal admin diturunkan) langsung berlaku."""
    expire = datetime.now(UTC) + timedelta(seconds=settings.refresh_token_expire)
    payload = {"sub": user_id, "exp": expire, "type": "refresh", "jti": str(uuid.uuid4())}
    return jwt.encode(payload, settings.jwt_private_key, algorithm=ALGORITHM)


def decode_token(token: str) -> dict[str, object] | None:
    """Verifikasi tanda tangan + masa berlaku token, lalu kembalikan isinya.

    Return None (bukan raise) jika token kedaluwarsa, rusak, atau dipalsukan —
    pemanggil yang memutuskan error apa yang pantas dikirim ke client.
    """
    try:
        payload = jwt.decode(
            token,
            settings.jwt_public_key,
            algorithms=[ALGORITHM],
        )
        return payload
    except JWTError:
        return None
