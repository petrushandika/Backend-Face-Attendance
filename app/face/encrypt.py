"""Enkripsi embedding at rest — AES-256-GCM.

Kenapa embedding harus dienkripsi: embedding adalah DATA BIOMETRIK. Kalau
database bocor, penyerang yang mendapat embedding mentah bisa memakainya
untuk impersonasi di sistem face recognition lain. Dengan enkripsi, data
curian tidak berguna tanpa kunci AES (yang hidup di .env server, bukan di DB).

Kenapa GCM (bukan CBC/ECB): GCM = authenticated encryption. Selain
merahasiakan, ia menghasilkan tag autentikasi — kalau ciphertext diubah
1 bit saja, decrypt GAGAL dengan exception, bukan menghasilkan data korup
secara diam-diam.

Format payload yang disimpan: [nonce 12 byte][ciphertext + tag].
Nonce WAJIB acak dan unik per enkripsi — nonce sama + kunci sama = fatal
untuk keamanan GCM. Karena acak, mengenkripsi data yang sama dua kali
menghasilkan ciphertext berbeda (dan itu benar).
"""

import os

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.config import settings

_NONCE_SIZE = 12  # 96-bit — ukuran nonce standar/optimal untuk GCM


def _key() -> bytes:
    """Baca kunci dari .env (format hex) dan validasi panjangnya.

    AES-256 mensyaratkan kunci tepat 32 byte = 64 karakter hex. Gagal cepat
    dengan pesan jelas lebih baik daripada error kriptografi yang misterius.
    """
    key = bytes.fromhex(settings.aes_key)
    if len(key) != 32:
        raise ValueError("AES_KEY must be 32 bytes hex (64 hex characters)")
    return key


def encrypt(plaintext: bytes) -> bytes:
    """Enkripsi embedding. Nonce baru di-generate setiap panggilan dan
    ditempel di depan ciphertext supaya decrypt() bisa menemukannya lagi."""
    nonce = os.urandom(_NONCE_SIZE)
    ciphertext = AESGCM(_key()).encrypt(nonce, plaintext, None)
    return nonce + ciphertext


def decrypt(payload: bytes) -> bytes:
    """Dekripsi payload dari database: pisahkan nonce (12 byte pertama)
    dari ciphertext, lalu decrypt + verifikasi tag sekaligus.

    Melempar exception jika kunci salah atau data telah dimodifikasi.
    """
    nonce, ciphertext = payload[:_NONCE_SIZE], payload[_NONCE_SIZE:]
    return AESGCM(_key()).decrypt(nonce, ciphertext, None)
