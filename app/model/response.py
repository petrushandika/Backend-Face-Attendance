"""Envelope response standar — bentuk JSON yang SAMA untuk semua endpoint.

Sukses : {"success": true,  "message": "Login successful", "data": {...}}
Gagal  : {"success": false, "message": "User not found",   "data": null}

Manfaatnya: frontend cukup cek `response.success` untuk tahu hasil request,
tanpa perlu menghafal format berbeda-beda per endpoint.
"""

from typing import Any

from pydantic import BaseModel


class ApiResponse(BaseModel):
    success: bool
    message: str
    # `Any | None` karena isinya bervariasi: object user, list log, token, atau kosong.
    data: Any | None = None
