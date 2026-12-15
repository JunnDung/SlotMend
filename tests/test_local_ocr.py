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


def test_postprocess_strips_mobile_chrome_and_normalizes_latin_ocr_glitches() -> None:
    noisy_lines = [
        "09:41 5G 98%",
        "Nhóm Sản Phẩm",
        "Minh: Töi thü Såu än töi nh6m sån phäm giÜ 19h nhé.",
        "18:02 · Dä xem",
        "Lan: 0k chöt ddi sang Quån Bép Xanh, nhåc rdi nhå trddc 30 phüt.",
        "18:05 Dä xem",
    ]
    cleaned = _merge_wrapped_chat_lines(noisy_lines)
    assert "09:41" not in cleaned
    assert "18:02" not in cleaned
    assert "18:05" not in cleaned
    assert "Minh: Toi thu Sau an toi nhóm san pham giU 19h nhé." in cleaned
    assert "Ok chot đổi sang Quan Bép Xanh" in cleaned
    assert "rời nhà trước 30 phut" in cleaned


def test_tesseract_missing_returns_clear_vietnamese_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from slotmend.ocr import vision_ocr

    monkeypatch.setattr(vision_ocr, "find_tesseract_executable", lambda: None)
    res = vision_ocr.extract_chat_from_image(TINY_PNG, engine="tesseract")
    assert res.ok is False
    assert res.error is not None and "Tesseract" in res.error


def test_tesseract_vie_eng_tier_and_auto_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import subprocess

    from slotmend.ocr import vision_ocr

    calls: list[list[str]] = []

    def _fake_run(cmd: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        calls.append(cmd)
        if "--list-langs" in cmd:
            return subprocess.CompletedProcess(cmd, 0, "List of available languages:\neng\nvie\n", "")
        return subprocess.CompletedProcess(
            cmd,
            0,
            "09:41 5G\nNhóm Sản Phẩm\nMinh: Ăn tối giữ 19h đổi sang Quán Bếp Xanh nhé.\n18:01 Đã xem\n",
            "",
        )

    monkeypatch.setattr(vision_ocr, "find_tesseract_executable", lambda: "/usr/bin/tesseract")
    monkeypatch.setattr(vision_ocr.subprocess, "run", _fake_run)
    monkeypatch.setenv("SLOTMEND_OLLAMA_URL", "http://127.0.0.1:19998")

    # Direct tesseract engine uses vie+eng and cleans chrome
    res = vision_ocr.extract_chat_from_image(TINY_PNG, engine="tesseract")
    assert res.ok is True
    assert res.model == "tesseract:vie+eng"
    assert "09:41" not in res.chat_text
    assert "Quán Bếp Xanh" in res.chat_text
    assert any("-l" in c and "vie+eng" in c for c in calls)

    # Auto mode falls back from unreachable Ollama -> Tier 2 Tesseract cleanly
    res_auto = vision_ocr.extract_chat_from_image(TINY_PNG, engine="auto")
    assert res_auto.ok is True
    assert res_auto.model == "tesseract:vie+eng"
    assert any("Tesseract" in w for w in res_auto.warnings)


def test_tesseract_eng_only_emits_diacritic_warning(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import subprocess

    from slotmend.ocr import vision_ocr

    def _fake_run(cmd: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        if "--list-langs" in cmd:
            return subprocess.CompletedProcess(cmd, 0, "List of available languages:\neng\n", "")
        return subprocess.CompletedProcess(cmd, 0, "Minh: Doi sang 20h nhe.\n", "")

    monkeypatch.setattr(vision_ocr, "find_tesseract_executable", lambda: "/usr/bin/tesseract")
    monkeypatch.setattr(vision_ocr.subprocess, "run", _fake_run)

    res = vision_ocr.extract_chat_from_image(TINY_PNG, engine="tesseract")
    assert res.ok is True
    assert res.model == "tesseract:eng"
    assert any("vie" in w for w in res.warnings)
