"""Test AI pipeline: orchestration antar step + unit embed/encrypt/index/match."""

import numpy as np
import pytest

from app.face import detect as detector
from app.face import embed as embedder
from app.face import encrypt, pipeline
from app.face import index as faiss_index
from app.face import match as matcher

FAKE_IMAGE = np.zeros((480, 640, 3), dtype=np.uint8)
FAKE_BBOX = (100, 100, 300, 300)


def _vector(seed: int) -> np.ndarray:
    rng = np.random.default_rng(seed)
    return embedder.normalize(rng.standard_normal(embedder.EMBED_DIM).astype(np.float32))


# ---------- embed.py ----------


def test_normalize_returns_unit_vector():
    vector = embedder.normalize(np.ones(embedder.EMBED_DIM, dtype=np.float32))
    assert np.isclose(float(np.linalg.norm(vector)), 1.0)


def test_average_of_identical_vectors_is_same_vector():
    vector = _vector(1)
    assert np.allclose(embedder.average([vector, vector, vector]), vector, atol=1e-5)


def test_embedding_bytes_roundtrip():
    vector = _vector(2)
    assert np.allclose(embedder.from_bytes(embedder.to_bytes(vector)), vector)


# ---------- encrypt.py ----------


def test_encrypt_decrypt_roundtrip():
    plaintext = embedder.to_bytes(_vector(3))
    assert encrypt.decrypt(encrypt.encrypt(plaintext)) == plaintext


def test_encrypt_produces_different_ciphertext_each_call():
    plaintext = b"embedding"
    assert encrypt.encrypt(plaintext) != encrypt.encrypt(plaintext)  # nonce acak


# ---------- index.py + match.py ----------


def test_faiss_search_finds_exact_match():
    vectors = np.stack([_vector(i) for i in range(5)])
    faiss_index.build(vectors, [f"user-{i}" for i in range(5)])

    results = faiss_index.search(vectors[2])
    assert results[0][0] == "user-2"
    assert results[0][1] > 0.99


async def test_match_below_threshold_returns_unmatched():
    faiss_index.build(np.stack([_vector(1)]), ["user-1"])
    # Vector acak lain — similarity jauh di bawah 0.85
    result = await matcher.match(_vector(99))
    assert not result.matched
    assert result.user_id is None


async def test_match_above_threshold_returns_user():
    vector = _vector(7)
    faiss_index.build(np.stack([vector]), ["user-7"])
    result = await matcher.match(vector)
    assert result.matched
    assert result.user_id == "user-7"


# ---------- pipeline.py orchestration ----------


@pytest.fixture
def pipe(monkeypatch: pytest.MonkeyPatch) -> dict:
    """Kontrol hasil setiap step via state dict."""
    state = {
        "image": FAKE_IMAGE,
        "detect": detector.DetectResult(
            ok=True, bbox=FAKE_BBOX, confidence=0.95, embedding=_vector(1)
        ),
        "live": (True, 0.9),
        "match": matcher.MatchResult(matched=True, user_id="user-1", similarity=0.93),
    }

    monkeypatch.setattr("app.face.detect.decode_image", lambda data: state["image"])
    monkeypatch.setattr("app.face.detect.detect", lambda image: state["detect"])
    monkeypatch.setattr("app.face.liveness.is_live", lambda image, bbox: state["live"])

    async def fake_match(vector):
        return state["match"]

    monkeypatch.setattr("app.face.match.match", fake_match)
    return state


async def test_pipeline_valid_frame_returns_recognized(pipe: dict):
    result = await pipeline.run(b"jpeg")
    assert result.status == pipeline.RECOGNIZED
    assert result.user_id == "user-1"
    assert result.confidence == 0.93


async def test_pipeline_undecodable_frame_returns_invalid(pipe: dict):
    pipe["image"] = None
    result = await pipeline.run(b"bukan jpeg")
    assert result.status == pipeline.INVALID_FRAME


async def test_pipeline_no_face_frame_returns_no_face(pipe: dict):
    pipe["detect"] = detector.DetectResult(ok=False, reason=detector.NO_FACE)
    result = await pipeline.run(b"jpeg")
    assert result.status == pipeline.NO_FACE


async def test_pipeline_dark_frame_returns_invalid_with_reason(pipe: dict):
    pipe["detect"] = detector.DetectResult(ok=False, reason=detector.TOO_DARK)
    result = await pipeline.run(b"jpeg")
    assert result.status == pipeline.INVALID_FRAME
    assert result.reason == detector.TOO_DARK


async def test_pipeline_spoof_frame_returns_rejected(pipe: dict):
    pipe["live"] = (False, 0.3)
    result = await pipeline.run(b"jpeg")
    assert result.status == pipeline.SPOOF
    assert result.user_id is None


async def test_pipeline_unregistered_face_returns_unknown(pipe: dict):
    pipe["match"] = matcher.MatchResult(matched=False, similarity=0.42)
    result = await pipeline.run(b"jpeg")
    assert result.status == pipeline.UNKNOWN
    assert result.confidence == 0.42


# ---------- detect.py quality checks ----------


def test_dark_image_rejected_by_brightness_check():
    assert not detector.check_brightness(np.zeros((100, 100, 3), dtype=np.uint8))


def test_flat_image_rejected_by_blur_check():
    assert not detector.check_blur(np.full((100, 100, 3), 128, dtype=np.uint8))
