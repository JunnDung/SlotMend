"""Unit, privacy, and API tests for local-only phone screenshot OCR."""

from __future__ import annotations

import logging
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from slotmend.api.app import create_app
from slotmend.ocr.vision_ocr import (
    DEFAULT_OLLAMA_URL,
    _clean_ocr_text,
    _merge_wrapped_chat_lines,
    get_ocr_config,
    validate_image_bytes,
)

TINY_PNG = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc\xf8\x0f\x00"
    b"\x00\x01\x01\x00\x05\x18\xd8N\x00\x00\x00\x00IEND\xaeB`\x82"
)


def test_ocr_enforces_localhost_only_url(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SLOTMEND_OLLAMA_URL", "https://external.example.com")
    url, _ = get_ocr_config()
    assert url == DEFAULT_OLLAMA_URL


def test_validate_image_bytes_checks_magic_and_size() -> None:
    assert validate_image_bytes(TINY_PNG)[0] is True
    assert validate_image_bytes(b"")[0] is False
    assert validate_image_bytes(b"not an image")[0] is False
    assert validate_image_bytes(b"\x89PNG\r\n\x1a\n" + b"0" * (11 * 1024 * 1024))[0] is False


def test_clean_ocr_text_strips_think_and_fences() -> None:
    raw = "<think>internal</think>```text\nMinh: Giữ 19h nhé\n\nLan: Ok chốt nha\n```"
    assert _clean_ocr_text(raw) == "Minh: Giữ 19h nhé\nLan: Ok chốt nha"


def test_merge_wrapped_chat_lines_rejoins_bubbles() -> None:
    lines = ["Minh: Tối thứ Sáu ăn tối", "đổi sang Quán Bếp Xanh nhé.", "Lan: Ok chốt nha"]
    assert _merge_wrapped_chat_lines(lines) == (
        "Minh: Tối thứ Sáu ăn tối đổi sang Quán Bếp Xanh nhé.\nLan: Ok chốt nha"
    )


def test_ocr_endpoint_handles_unreachable_ollama_and_logs_no_chat(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.setenv("SLOTMEND_OLLAMA_URL", "http://127.0.0.1:19998")
    client = TestClient(create_app(db_path=str(tmp_path / "slotmend.db")))

    with caplog.at_level(logging.INFO, logger="slotmend.api"):
        resp = client.post(
            "/api/ocr/extract-chat?engine=ollama",
            files={"file": ("secret_chat_name.png", TINY_PNG, "image/png")},
        )
    assert resp.status_code == 200
    body = resp.json()
    assert body["ok"] is False
    assert "127.0.0.1" in body["error"]

    logs = "\n".join(r.getMessage() for r in caplog.records)
    assert "secret_chat_name" not in logs
    assert "ocr_extract ok=False" in logs


def test_ocr_endpoint_rejects_non_image_file(tmp_path: Path) -> None:
    client = TestClient(create_app(db_path=str(tmp_path / "slotmend.db")))
    resp = client.post(
        "/api/ocr/extract-chat",
        files={"file": ("evil.txt", b"plain text not png", "text/plain")},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["ok"] is False
    assert "PNG" in body["error"]
