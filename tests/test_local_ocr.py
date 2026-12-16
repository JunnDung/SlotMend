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
    assert "Minh: Toi thu Sau an toi nhóm san pham giữ 19h nhé." in cleaned
    assert "Ok chot đổi sang Quan Bếp Xanh" in cleaned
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


def test_ocr_stitch_deduplicates_overlapping_screenshots_and_noise() -> None:
    from slotmend.ocr.vision_ocr import _merge_wrapped_chat_lines, stitch_ocr_transcripts

    cleaned = _merge_wrapped_chat_lines(
        [
            "09:41 5G 98%",
            "Nhóm Sản Phẩm",
            "Thứ Ba, 15/12/2026",
            "Hôm nay · Chưa đọc",
            "Minh: Gọi điện đối tác đổi sang 21 h30 nhé. 1820 • oa xem",
            "👍 3",
            "Lan: Ok chốt 21h30.",
            "18:22 · Đã xem",
        ]
    )
    assert "21h30" in cleaned
    assert "Chưa đọc" not in cleaned
    assert "oa xem" not in cleaned
    assert "👍" not in cleaned

    part1 = (
        "Huy: Tối thứ Sáu ăn tối nhóm sản phẩm dời sang 20h được không?\n"
        "Minh: Mình bận sau 20h, hay vẫn giữ 19h nhé.\n"
        "Lan: Vậy giữ 19h nhưng đổi qua Quán Hoa Sứ."
    )
    part2 = (
        "Lan: Vay giu 19h nhung doi qua Quan Hoa Su.\n"
        "Huy: Ok chốt 19h ở Quán Hoa Sứ nhé."
    )
    stitched, deduped = stitch_ocr_transcripts([part1, part2])
    assert deduped == 1
    assert stitched.count("Quán Hoa Sứ") == 2  # once from Lan (part1), once from Huy (part2)
    assert len(stitched.splitlines()) == 4


def test_api_ocr_extract_batch_and_offline_health(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    import logging

    from fastapi.testclient import TestClient

    from slotmend.api import app as api_module
    from slotmend.contracts import OcrExtractResult
    from slotmend.ocr import vision_ocr

    caplog.set_level(logging.INFO)
    monkeypatch.setattr(api_module, "is_ollama_available", lambda: False)
    monkeypatch.setattr(api_module, "is_vision_ocr_available", lambda: True)

    seq = iter(
        [
            OcrExtractResult(
                ok=True,
                chat_text="Minh: Ăn tối giữ 19h nhé.\nLan: Đổi qua Quán Mùa Thu.",
                model="windows_winrt_ocr",
            ),
            OcrExtractResult(
                ok=True,
                chat_text="Lan: Doi qua Quan Mua Thu.\nHuy: Ok chốt Quán Mùa Thu nha.",
                model="windows_winrt_ocr",
            ),
        ]
    )
    monkeypatch.setattr(vision_ocr, "extract_chat_from_image", lambda raw, **kw: next(seq))

    client = TestClient(api_module.create_app(db_path=tmp_path / "ocr_batch.db"))
    health = client.get("/api/health").json()
    assert health["ollama_available"] is False
    assert health["ocr_available"] is True

    resp = client.post(
        "/api/ocr/extract-batch",
        files=[
            ("files", ("part1.png", TINY_PNG, "image/png")),
            ("files", ("part2.png", TINY_PNG, "image/png")),
        ],
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["ok"] is True
    assert len(body["chat_text"].splitlines()) == 3
    assert "Quán Mùa Thu" in body["chat_text"]
    assert any("1 dòng chồng lặp" in w for w in body["warnings"])
    # Privacy: never log chat contents
    assert "Quán Mùa Thu" not in caplog.text

    # Guardrail: reject >10 screenshots
    too_many = client.post(
        "/api/ocr/extract-batch",
        files=[("files", (f"p{i}.png", TINY_PNG, "image/png")) for i in range(11)],
    )
    assert too_many.status_code == 200
    assert too_many.json()["ok"] is False


def test_ocr_glitch_and_inline_read_receipt_cleanup() -> None:
    from slotmend.ocr.vision_ocr import _merge_wrapped_chat_lines

    raw_lines = [
        "09:41 5G 98%",
        "Nhóm Sản Phẩm",
        "Huy: Hop ra soat giao dién đổi sang th(f Sau 16h30 nhé. 18•uO • oa xem",
        "An: Ok chot 16h30 tai Phong 305. a",
        "08:18 xem",
        "Minh: Gọi điện chốt Idi lei nea tiéng nhé.",
        "Lan: GiU 14h và kéo dài thém 30 phut nhé.",
    ]
    cleaned = _merge_wrapped_chat_lines(raw_lines)
    assert "thứ Sau" in cleaned
    assert "oa xem" not in cleaned
    assert "08:18" not in cleaned
    assert "Phong 305." in cleaned and not cleaned.splitlines()[1].endswith(". a")
    assert "lùi lại nửa tiếng" in cleaned
    assert "thêm 30 phut" in cleaned
    assert "GiU" not in cleaned or "giữ" in cleaned.lower()


def test_ocr_sticker_reply_quote_and_speaker_huy_no_false_cancel() -> None:
    from slotmend.calendar_core.ics_codec import parse_ics_bytes
    from slotmend.contracts import AnalyzeChatRequest, ProposalOutcome
    from slotmend.demo_data import load_demo_ics_bytes
    from slotmend.detection.pipeline import analyze_chat_against_calendar
    from slotmend.ocr.vision_ocr import _merge_wrapped_chat_lines

    noisy = [
        "09:41 5G 98%",
        "Họp Giao Diện",
        "Tra Idi Minh: Ăn tối nhóm sản phẩm 19h tại Quán Phố Nhỏ",
        "🐱 [Sticker] OK!",
        "Huy. t6 hop ra soat giao dien doi sang 15h30 0 phong 402 nha",
        "An: Ok chot 15h30 phong 402 •",
    ]
    cleaned = _merge_wrapped_chat_lines(noisy)
    assert "Trả lời Minh:" in cleaned
    assert "[Sticker]" not in cleaned
    assert not cleaned.endswith("•")

    events, _ = parse_ics_bytes(load_demo_ics_bytes())
    prop = analyze_chat_against_calendar(
        AnalyzeChatRequest(
            chat_text="Huy. t6 hop ra soat giao dien doi sang 15h30 ở phong 402 nha\nAn: Ok chot 15h30 phong 402",
            reference_date="2026-12-15",
            timezone="Asia/Ho_Chi_Minh",
        ),
        events,
    )
    assert prop.outcome == ProposalOutcome.PROPOSE_UPDATE
    assert any(fc.field == "location" and "402" in str(fc.after) for fc in prop.field_changes)


def test_ocr_strips_bottom_compose_bar_and_fixes_bdt_and_split_hour() -> None:
    from slotmend.ocr.vision_ocr import _merge_wrapped_chat_lines

    noisy = [
        "09:41 5G 98%",
        "Nhóm Sản Phẩm",
        "Minh: Rút ngắn bdt 30 phút sang 2 lh nha.",
        "Nhap tin nhan... Gti",
    ]
    cleaned = _merge_wrapped_chat_lines(noisy)
    assert "Nhap tin nhan" not in cleaned
    assert "bớt 30 phút" in cleaned
    assert "21h" in cleaned


def test_ocr_strips_recalled_message_and_repairs_lowres_jpeg_time_glitches() -> None:
    from slotmend.ocr.vision_ocr import _merge_wrapped_chat_lines

    noisy = [
        "09:41 5G 98%",
        "Họp Giao Diện",
        "Huy: Hop ra soat giao dién chốt đổi sang 18945 tei Phong 502 nhé. • yern",
        "Tin nhan da dL(dc thu hoi",
        "[Hình ảnh]",
        "An: Ok chốt ISg45 Phdng 502 va nhac trudc 30 phut nha. 08 50 DO",
    ]
    cleaned = _merge_wrapped_chat_lines(noisy)
    assert "thu hoi" not in cleaned.lower()
    assert "yern" not in cleaned.lower()
    assert "08 50 DO" not in cleaned
    assert "sang 18g45 tại Phong 502" in cleaned
    assert "18g45 Phòng 502" in cleaned
    assert "trước 30 phut" in cleaned


def test_ocr_repairs_bilingual_slack_teams_and_street_address_glitches() -> None:
    from slotmend.ocr.vision_ocr import _merge_wrapped_chat_lines

    noisy = [
        "09:41 5G 98%",
        "Microsoft Teams",
        "Unread messages · Today",
        "Minh: Hop ra soat giao dién chot move sang 3:30pm d Phong 12A nhé team. 09 ..rn",
        "Lan: An toi nhóm san pham giữ 19h nhé, ddi dia diém sang 125 Nguyén Hué, Quan 1.",
    ]
    cleaned = _merge_wrapped_chat_lines(noisy)
    assert "Unread messages" not in cleaned
    assert "09 ..rn" not in cleaned
    assert "3:30pm ở Phong 12A" in cleaned
    assert "đổi địa điểm sang 125" in cleaned


def test_ocr_repairs_all_caps_tiny_font_and_desktop_header_glitches() -> None:
    from slotmend.ocr.vision_ocr import _merge_wrapped_chat_lines

    noisy = [
        "09:41 5G 98%",
        "Kénh HQP DV An — Desktop",
        "Forwarded from Minh",
        "Minh: AN NHOM sAN PHAM Ddl SANG 201-430 TAI QUAN PHO Mdl NHÉ!",
        "An: Ok chốt nhac truec 1 tiếng vi 20 phét ở Quan Vddn Truc va 18g45 d 125 Nguyén Hué",
    ]
    cleaned = _merge_wrapped_chat_lines(noisy)
    assert "Desktop" not in cleaned
    assert "Forwarded from" not in cleaned
    assert "20h30" in cleaned
    assert "QUAN PHO Mới" in cleaned
    assert "trước 1 tiếng và 20 phút" in cleaned
    assert "Quan Vườn Truc" in cleaned
    assert "18g45 ở 125" in cleaned


def test_ocr_repairs_regional_whatsapp_viber_unread_and_glare_glitches() -> None:
    from slotmend.ocr.vision_ocr import _merge_wrapped_chat_lines

    noisy = [
        "09:41 5G 98%",
        "Nhóm Sản Phẩm",
        "3 tin nhắn mới · Hôm nay",
        "Vy: Hop ra soat giao dién đổi qua bCfa mot 3 giờ rddi chiéu nha.",
        "Khoa: Ok chot 15h30 tai Hém 42 Lé Lgi, ddi xu6ng 20p, T TTM Vincom.",
        "Hung: Goi dien doi tac bé kéo roi, hiy kéo nhé. • z.•rn",
        "It:07",
    ]
    cleaned = _merge_wrapped_chat_lines(noisy)
    assert "3 tin nhắn mới" not in cleaned
    assert "It:07" not in cleaned
    assert "z.•rn" not in cleaned
    assert "bữa mốt 3 giờ rưỡi" in cleaned
    assert "Hẻm 42" in cleaned
    assert "dời xuống 20p" in cleaned
    assert "TTTM Vincom" in cleaned
    assert "bể kèo" in cleaned
    assert "hủy kèo" in cleaned


def test_ocr_strips_inline_status_bar_and_repairs_blur_lecture_hall_glitches() -> None:
    from slotmend.ocr.vision_ocr import _merge_wrapped_chat_lines

    noisy = [
        "09:41 5G 98%",
        "Nhóm Thực Hành",
        "Huy: Hop ra soat giao dién giữ 14h, đổi sang SG 98% Phong B204 - Giang dddng 2 nhé.",
        "An: Ok chot Phong B204 - Giang dddng 2. 0902 gem",
    ]
    cleaned = _merge_wrapped_chat_lines(noisy)
    assert "SG 98%" not in cleaned
    assert "0902 gem" not in cleaned
    assert "Giang đường 2" in cleaned


def test_ocr_repairs_written_time_gid_giff_voi_and_shorthand_glitches() -> None:
    from slotmend.ocr.vision_ocr import _merge_wrapped_chat_lines

    noisy = [
        "09:41 5G 98%",
        "Nhóm Sản Phẩm",
        "Minh: An toi nhóm san pham chot đổi sang tam gid toi nhé mpi ngudi.",
        "Thao: Hop ra soat giao dién giff 14h, nhac trước 45 phut vdi 15 phut nha.",
        "An: Ok chot t6 16b, chot luan nha.",
    ]
    cleaned = _merge_wrapped_chat_lines(noisy)
    assert "tam giờ toi" in cleaned
    assert "mọi người" in cleaned
    assert "giữ 14h" in cleaned
    assert "45 phut với 15 phut" in cleaned
    assert "t6 16h" in cleaned
    assert "chốt luôn" in cleaned


def test_ocr_repairs_oaxem_thif_lii_dlrgc_and_doi_gid_glitches() -> None:
    from slotmend.ocr.vision_ocr import _merge_wrapped_chat_lines

    noisy = [
        "09:41 5G 98%",
        "Nhóm Sản Phẩm",
        "Minh: An toi chot đổi sang thif Bay 18h30 nhé. 1640 Oaxem",
        "Lan: Ok chot lii 2 tiếng 15 phut, dl-rgc khong anh?",
        "Quan: Hop khong đổi gid nUa, chi đổi qua Phong 601.",
    ]
    cleaned = _merge_wrapped_chat_lines(noisy)
    assert "Oaxem" not in cleaned
    assert "thứ Bay 18h30" in cleaned
    assert "lùi 2 tiếng 15 phut" in cleaned
    assert "được khong" in cleaned
    assert "đổi giờ nữa" in cleaned


def test_ocr_repairs_written_hour_rddi_and_chieu_diacritic() -> None:
    from slotmend.ocr.vision_ocr import _merge_wrapped_chat_lines

    noisy = [
        "09:41 5G 98%",
        "Lịch Công Việc",
        "Lan: Hop ra soat giao dién chuyển sang ba giờ rddi chiéu nha.",
        "An: Lùi 1 tiếng rddi nhé.",
    ]
    cleaned = _merge_wrapped_chat_lines(noisy)
    assert "ba giờ rưỡi chiều" in cleaned
    assert "1 tiếng rưỡi" in cleaned


def test_ocr_repairs_tentative_chufa_chot_de_xem_and_doi_wa() -> None:
    from slotmend.ocr.vision_ocr import _merge_wrapped_chat_lines

    noisy = [
        "09:41 5G 98%",
        "Nhóm Sản Phẩm",
        "Lan: An toi nhóm san pham gap nhau tam gan 8h toi nha, dé xem lai chu chufa chốt han dau.",
        "Thao: Hop ra soat giao dién ddi wa Quan Song Xanh nha.",
    ]
    cleaned = _merge_wrapped_chat_lines(noisy)
    assert "để xem" in cleaned
    assert "chưa chốt" in cleaned
    assert "đổi wa" in cleaned
    assert "giao diện" in cleaned


def test_ocr_repairs_v19_tilted_thcr_bep_xua_dau_gid_and_truncated_da() -> None:
    from slotmend.ocr.vision_ocr import _merge_wrapped_chat_lines

    noisy = [
        "09:41 5G 98%",
        "Nhóm Giao Diện",
        "Minh: Hop ra soat giao diện đổi sang thc'r Nam tuan sau nữa luc 15h nhé. 11:10 .Da",
        "Huy: An toi nhóm san pham lùi 1 tiếng rưỡi va đổi sang Quan Bép Xda nhé.",
        "Mai: Ok chot Quan Bép Xtra.",
        "Linh: Ok chot 16h SGT va nhac trc(dc 45 phut.",
        "Nam: Hop ra soat giao diện đổi sang dau gid chiều thu Nam nhé.",
    ]
    cleaned = _merge_wrapped_chat_lines(noisy)
    assert "11:10 .Da" not in cleaned
    assert "thứ Nam" in cleaned
    assert "Bếp Xưa" in cleaned
    assert "Bép Xda" not in cleaned
    assert "Bép Xtra" not in cleaned
    assert "trước 45 phut" in cleaned
    assert "dau giờ chiều" in cleaned


def test_ocr_repairs_v20_lh30p_trvc_tiep_and_truncated_di() -> None:
    from slotmend.ocr.vision_ocr import _merge_wrapped_chat_lines

    noisy = [
        "09:41 5G 98%",
        "Nhóm Giao Diện",
        "Lan: An toi nhóm san pham đổi sang 20h kém 10, nhac trước lh30p nhé.",
        "Linh: Hop ra soat giao diện chuyển từ online sang gap trvc tiép d Phong 301 nhé. 08:50 Di",
    ]
    cleaned = _merge_wrapped_chat_lines(noisy)
    assert "1h30p" in cleaned
    assert "lh30p" not in cleaned
    assert "trực tiếp ở Phong 301" in cleaned
    assert "08:50 Di" not in cleaned


def test_ocr_repairs_v21_lii_lai_sdm_len_and_ddi_len() -> None:
    from slotmend.ocr.vision_ocr import _merge_wrapped_chat_lines

    noisy = [
        "09:41 5G 98%",
        "Nhóm Giao Diện",
        "Nam: Hop ra soat giao diện lii lai 1 ngay luc 15h nhé.",
        "Huy: An toi nhóm san pham day sdm lén 1 ngay va đổi sang Quan Bếp Xanh nha.",
        "Nam: Hop ra soat giao diện ddi lén sdm hdn may ngay nhé.",
    ]
    cleaned = _merge_wrapped_chat_lines(noisy)
    assert "lùi lại 1 ngay" in cleaned
    assert "sớm lên 1 ngay" in cleaned
    assert "dời lên sớm hơn may ngay" in cleaned


def test_ocr_repairs_v22_116m_hom_thc_bang_and_colonless_timestamp_di() -> None:
    from slotmend.ocr.vision_ocr import _merge_wrapped_chat_lines

    noisy = [
        "09:41 5G 98%",
        "Nhóm Giao Diện",
        "An: Ok chot 116m trước 15h.",
        "Vy: An tối nhóm san pham van 19h thc'! Sau, nhac trước hai tiếng nha.",
        "Minh: Hop ra soat giao diện đổi sang ngay 29/02/2027 luc 14h nhé. 1105 Di",
    ]
    cleaned = _merge_wrapped_chat_lines(noisy)
    assert "hôm trước 15h" in cleaned
    assert "thứ Sau" in cleaned
    assert "1105 Di" not in cleaned


def test_ocr_repairs_v23_rudi_tdi_den_and_gi_d6() -> None:
    from slotmend.ocr.vision_ocr import _merge_wrapped_chat_lines

    noisy = [
        "09:41 5G 98%",
        "Nhóm Giao Diện",
        "Minh: Hop ra soat giao diện đổi sang 14h30 tdi 16h rudi nhé.",
        "Linh: Hop ra soat giao diện đổi sang 14h kém 15 dén 15h30 nhé.",
        "Huy: An tối nhóm san pham đổi sang 19h rudi - 21h rudi va đổi sang Quan Bếp Viet nha.",
        "Lan: Hop ra soat giao diện đổi sang tam 15h gi d6 nhé.",
    ]
    cleaned = _merge_wrapped_chat_lines(noisy)
    assert "14h30 tới 16h rưỡi" in cleaned
    assert "14h kém 15 đến 15h30" in cleaned
    assert "19h rưỡi - 21h rưỡi" in cleaned
    assert "Bếp Việt" in cleaned
    assert "gì đó" in cleaned

