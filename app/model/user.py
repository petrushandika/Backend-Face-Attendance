"""Schema Pydantic untuk auth dan user management.

Penting dipahami: ini BUKAN model database. Ini "kontrak" bentuk data yang
masuk (request) dan keluar (response) lewat API. Kalau client mengirim JSON
yang tidak sesuai schema, Pydantic otomatis menolak dengan error 422 —
kode endpoint kita tidak pernah menerima data kotor.

Pola penamaan:
- *Request / *Create / *Update → data MASUK (divalidasi ketat)
- *Response / *Out             → data KELUAR (menyaring field sensitif)
"""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, EmailStr


class LoginRequest(BaseModel):
    """Body POST /login. EmailStr otomatis menolak format email yang salah."""

    email: EmailStr
    password: str


class RefreshRequest(BaseModel):
    """Body POST /refresh — hanya butuh refresh token yang masih valid."""

    refresh_token: str


class TokenResponse(BaseModel):
    """Sepasang token yang diterima client setelah login/refresh berhasil.

    `token_type: "bearer"` memberi tahu client cara memakainya:
    header `Authorization: Bearer <access_token>`.
    """

    access_token: str
    refresh_token: str
    token_type: str = "bearer"


class UserCreate(BaseModel):
    """Body POST /users — data staff/admin baru.

    `Literal["admin", "staff"]` sengaja TIDAK menyertakan "superadmin":
    superadmin hanya dibuat lewat seed database, tidak bisa lewat API.
    """

    name: str
    email: EmailStr
    role: Literal["admin", "staff"] = "staff"
    dept: str | None = None
    password: str | None = None  # wajib diisi untuk admin; None untuk staff (tidak login)


class UserUpdate(BaseModel):
    """Body PUT /users/{id} — semua field opsional (partial update).

    Endpoint memakai `model_dump(exclude_unset=True)` sehingga hanya field
    yang benar-benar dikirim client yang di-UPDATE ke database.
    """

    name: str | None = None
    email: EmailStr | None = None
    role: Literal["admin", "staff"] | None = None
    dept: str | None = None
    is_active: bool | None = None
    password: str | None = None


class UserOut(BaseModel):
    """Bentuk data user yang AMAN dikirim ke client — tanpa password hash.

    `enrolled` dihitung dari join ke tabel embeddings: True artinya wajah
    user ini sudah terdaftar dan bisa dikenali kamera.
    """

    id: str
    name: str
    email: str
    role: str
    dept: str | None = None
    avatar_url: str | None = None
    is_active: bool = True
    enrolled: bool = False
    created_at: datetime | None = None

    # Izinkan Pydantic membaca dari object atribut (ORM/Record), bukan hanya dict.
    model_config = {"from_attributes": True}
