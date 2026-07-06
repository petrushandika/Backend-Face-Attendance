"""WebSocket /stream — jalur absensi live, endpoint terpenting di sistem ini.

Alur end-to-end:
1. App kamera (Flutter) membuka koneksi WebSocket dan mengirim satu frame
   JPEG per detik.
2. Server memverifikasi tanda tangan HMAC frame (menolak frame palsu yang
   tidak berasal dari app resmi).
3. Frame masuk pipeline AI: detect → liveness → embed → match.
4. Jika dikenali: cek sesi valid + belum absen → catat ke tabel logs.
5. Server membalas hasil di koneksi yang sama → app menampilkan nama user
   atau pesan error secara real-time.

Format pesan (kontrak dengan frontend, ARCHITECTURE.md bagian 9):
  Client → {"type": "frame", "data": "<base64 JPEG>", "session_id": uuid,
            "sig": "<HMAC-SHA256 hex dari data>", "device_id": opsional}
  Server → {"type": "result", "status": recognized|unknown|spoof|no_face|
            already_in|invalid|error, "user": {...}|null, "confidence": float,
            "reason": str|null, "timestamp": ISO8601}

Kenapa WebSocket, bukan HTTP biasa: 1 frame/detik lewat HTTP berarti
handshake + header berulang setiap detik. WebSocket membuka koneksi SEKALI
lalu bertukar pesan ringan dua arah — latensi turun, sesuai target < 1 detik.
"""

import base64
import hashlib
import hmac
import json
import logging
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from app.config import settings
from app.face import pipeline
from app.redis import get_redis
from app.repo import attend as attend_repo
from app.repo import user as user_repo

logger = logging.getLogger(__name__)

router = APIRouter(tags=["stream"])

# Jeda minimum antar-catatan audit untuk kegagalan yang sama dari device sama.
_AUDIT_THROTTLE_SECONDS = 10


def verify_signature(data: str, signature: str) -> bool:
    """Verifikasi HMAC-SHA256 frame.

    App dan server memegang HMAC_SECRET yang sama. App menandatangani setiap
    frame; server menghitung ulang dan membandingkan. Frame dari pihak yang
    tidak tahu secret (script kiddie yang menemukan endpoint) pasti ditolak.

    `hmac.compare_digest` (bukan `==`) mencegah timing attack: waktu
    perbandingannya konstan, tidak bocor "berapa karakter awal yang cocok".
    """
    expected = hmac.new(
        settings.hmac_secret.encode(),
        data.encode(),
        hashlib.sha256,
    ).hexdigest()
    return hmac.compare_digest(expected, signature)


def _result(
    status: str,
    user: dict[str, str | None] | None = None,
    confidence: float = 0.0,
    reason: str | None = None,
) -> str:
    """Rakit pesan balasan server dalam format kontrak di atas."""
    return json.dumps(
        {
            "type": "result",
            "status": status,
            "user": user,
            "confidence": round(confidence, 4),
            "reason": reason,
            "timestamp": datetime.now(UTC).isoformat(),
        }
    )


async def _audit_throttled(action: str, reason: str, device_id: str | None) -> None:
    """Catat kegagalan ke audit dengan pembatasan frekuensi.

    Masalah yang dicegah: frame datang tiap detik — orang tak terdaftar yang
    berdiri 1 menit di depan kamera akan menghasilkan 60 baris audit identik.
    Solusi: `SET NX EX` di Redis = "tulis key ini hanya jika belum ada,
    kedaluwarsa 10 detik". Berhasil menulis key = boleh mencatat audit;
    gagal = sudah tercatat baru-baru ini, lewati.
    """
    redis = await get_redis()
    key = f"audit_throttle:{action}:{device_id or 'unknown'}"
    if await redis.set(key, "1", ex=_AUDIT_THROTTLE_SECONDS, nx=True):
        await attend_repo.insert_audit(
            action=action,
            result="spoof" if reason == "spoof" else "fail",
            reason=reason,
            device_id=device_id,
        )


async def _handle_recognized(
    result: pipeline.PipelineResult,
    session_id: str,
    frame: bytes,
    device_id: str | None,
) -> str:
    """Wajah sudah dikenali pipeline — kini putuskan: boleh dicatat absen?

    Rangkaian pemeriksaan bisnis (pipeline hanya urusan "siapa", fungsi ini
    urusan "boleh atau tidak"):
    1. User masih aktif di sistem?
    2. Sesi valid, aktif, dan waktu sekarang di dalam jendelanya?
    3. Belum absen di sesi ini? (dedup)
    """
    user = await user_repo.find_by_id(result.user_id or "")
    if user is None or not user["is_active"]:
        return _result(pipeline.UNKNOWN, reason="user is inactive")

    user_data = {"id": str(user["id"]), "name": user["name"], "dept": user["dept"]}

    session = await attend_repo.find_session_by_id(session_id)
    now = datetime.now(UTC)
    if session is None or not session["is_active"]:
        return _result("error", user=user_data, reason="session not found or inactive")
    if not (session["start_at"] <= now <= session["end_at"]):
        return _result("error", user=user_data, reason="outside session time window")

    # Dedup dua lapis (PRD R-05):
    # Lapis 1 — Redis SET NX: atomik, hanya SATU request yang berhasil klaim
    #   key ini meski beberapa frame dikenali bersamaan. TTL sampai sesi
    #   berakhir, setelah itu key bersih sendiri.
    redis = await get_redis()
    dedup_key = f"attend:{session_id}:{user['id']}"
    ttl = max(60, int((session["end_at"] - now).total_seconds()))
    is_new = await redis.set(dedup_key, "1", ex=ttl, nx=True)
    if not is_new:
        return _result("already_in", user=user_data, confidence=result.confidence)

    # Tentukan status kehadiran: melewati batas toleransi = terlambat.
    late_limit = session["start_at"] + timedelta(minutes=settings.late_threshold_minutes)
    status = "late" if now > late_limit else "present"

    # Lapis 2 — unique index (user_id, session_id) di tabel logs: kalau Redis
    # sempat kosong (restart), database tetap menolak duplikat → insert None.
    inserted = await attend_repo.insert_log(
        user_id=str(user["id"]),
        session_id=session_id,
        status=status,
        confidence=result.confidence,
        snapshot_hash=hashlib.sha256(frame).hexdigest(),
        device_id=device_id,
    )
    if inserted is None:
        return _result("already_in", user=user_data, confidence=result.confidence)

    await attend_repo.insert_audit(
        action="recognize",
        result="success",
        actor_id=str(user["id"]),
        target_type="log",
        target_id=str(inserted["id"]),
        device_id=device_id,
    )
    return _result(pipeline.RECOGNIZED, user=user_data, confidence=result.confidence)


@router.websocket("/stream")
async def stream(websocket: WebSocket) -> None:
    """Loop utama koneksi: terima frame → proses → balas, sampai client putus.

    Prinsip penting: kesalahan pada SATU frame (JSON rusak, signature salah)
    dibalas sebagai pesan error lalu `continue` — koneksi TIDAK diputus,
    karena frame berikutnya dari kamera mungkin baik-baik saja.
    """
    await websocket.accept()
    try:
        while True:
            raw = await websocket.receive_text()

            # Validasi berlapis dari yang termurah: bentuk JSON → tipe pesan
            # → signature → isi base64. Gagal di lapis mana pun = balas error.
            try:
                message = json.loads(raw)
            except json.JSONDecodeError:
                await websocket.send_text(_result("invalid", reason="invalid JSON"))
                continue

            if message.get("type") != "frame":
                await websocket.send_text(_result("invalid", reason="type must be 'frame'"))
                continue

            data = message.get("data", "")
            session_id = message.get("session_id", "")
            device_id = message.get("device_id")

            if not verify_signature(data, message.get("sig", "")):
                await websocket.send_text(_result("invalid", reason="invalid signature"))
                continue

            try:
                frame = base64.b64decode(data)
            except ValueError:
                await websocket.send_text(_result("invalid", reason="invalid base64"))
                continue

            # Frame valid — jalankan pipeline AI.
            result = await pipeline.run(frame)

            if result.status == pipeline.RECOGNIZED:
                response = await _handle_recognized(result, session_id, frame, device_id)
            elif result.status == pipeline.SPOOF:
                # Percobaan pakai foto/video — WAJIB masuk audit (PRD R-04).
                await _audit_throttled("recognize", "spoof", device_id)
                response = _result(pipeline.SPOOF, reason="spoof detected")
            elif result.status == pipeline.UNKNOWN:
                await _audit_throttled("recognize", "face not registered", device_id)
                response = _result(
                    pipeline.UNKNOWN,
                    confidence=result.confidence,
                    reason="face not registered, contact admin",
                )
            else:
                # no_face / invalid_frame — kejadian normal (orang belum pas
                # posisinya), cukup dibalas tanpa audit.
                response = _result(result.status, reason=result.reason)

            await websocket.send_text(response)
    except WebSocketDisconnect:
        # Client menutup app / koneksi putus — bukan error, cukup dicatat.
        logger.info("WebSocket client disconnected")
