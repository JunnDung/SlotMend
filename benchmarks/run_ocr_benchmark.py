"""Offline local OCR benchmark on 8 synthetic Vietnamese mobile chat screenshots.

Generates 8 clean synthetic PNG screenshots via headless Chrome/Edge (100% fictional data,
saved only in a temporary directory and never committed) and evaluates:
1) Local Windows WinRT OCR accuracy (CER, token accuracy, end-to-end SlotMend proposal match)
2) Local Tesseract OCR availability & graceful fallback behavior (cross-platform)
3) Post-OCR noise filtering (stripping mobile status-bar timestamps / 'Đã xem' / OCR glyph glitches)
"""

from __future__ import annotations

import json
import tempfile
import time
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from playwright.sync_api import Browser, sync_playwright

from slotmend.calendar_core.ics_codec import parse_ics_bytes
from slotmend.contracts import AnalyzeChatRequest
from slotmend.demo_data import load_demo_ics_bytes
from slotmend.detection.pipeline import analyze_chat_against_calendar
from slotmend.ocr.vision_ocr import extract_chat_from_image


@dataclass(frozen=True)
class SyntheticOcrCase:
    case_id: str
    header_title: str
    messages: list[tuple[str, str, str]]  # (speaker, text, bubble_time)
    expected_outcome: str
    expected_field_contains: dict[str, str]
    reference_date: str = "2026-12-15"


CASES: list[SyntheticOcrCase] = [
    SyntheticOcrCase(
        case_id="ocr_01_keep_time_change_venue",
        header_title="Nhóm Sản Phẩm",
        messages=[
            ("Minh", "Tối thứ Sáu ăn tối nhóm sản phẩm vẫn giữ 19h nhé.", "18:02"),
            ("Lan", "Ok chốt đổi sang Quán Bếp Xanh nha mọi người.", "18:05"),
        ],
        expected_outcome="PROPOSE_UPDATE",
        expected_field_contains={"location": "Bếp Xanh"},
    ),
    SyntheticOcrCase(
        case_id="ocr_02_reschedule_day_and_hour",
        header_title="Họp Giao Diện",
        messages=[
            ("Huy", "Chốt dời buổi Họp rà soát giao diện sang thứ Sáu 15h30 nhé.", "09:14"),
        ],
        expected_outcome="PROPOSE_UPDATE",
        expected_field_contains={"start_at": "2026-12-18T15:30"},
    ),
    SyntheticOcrCase(
        case_id="ocr_03_relative_shift_30m",
        header_title="Kỹ Thuật",
        messages=[
            ("An", "Gọi điện đối tác kỹ thuật lùi lại 30 phút nhé, mình kẹt xe.", "19:40"),
            ("Minh", "Ok chốt lùi 30 phút nha.", "19:41"),
        ],
        expected_outcome="PROPOSE_UPDATE",
        expected_field_contains={"start_at": "2026-12-18T21:00"},
    ),
    SyntheticOcrCase(
        case_id="ocr_04_confirmed_cancel",
        header_title="Nhóm Sản Phẩm",
        messages=[
            ("Lan", "Mọi người bận hết rồi, chốt hủy buổi Ăn tối nhóm sản phẩm nhé.", "11:20"),
        ],
        expected_outcome="PROPOSE_CANCEL",
        expected_field_contains={"status": "CANCELLED"},
    ),
    SyntheticOcrCase(
        case_id="ocr_05_ambiguous_12h_ask",
        header_title="Họp Giao Diện",
        messages=[
            ("Minh", "Họp rà soát giao diện đổi sang 7 giờ nha.", "10:05"),
        ],
        expected_outcome="NEEDS_CLARIFICATION",
        expected_field_contains={},
    ),
    SyntheticOcrCase(
        case_id="ocr_06_switch_to_online_meet",
        header_title="Họp Giao Diện",
        messages=[
            ("Huy", "Trời mưa to quá, Họp rà soát giao diện đổi sang Google Meet nhé.", "13:15"),
            ("Lan", "Ok chốt họp Google Meet.", "13:16"),
        ],
        expected_outcome="PROPOSE_UPDATE",
        expected_field_contains={"location": "Google Meet"},
    ),
    SyntheticOcrCase(
        case_id="ocr_07_relative_reminder_and_venue",
        header_title="Nhóm Sản Phẩm",
        messages=[
            ("Minh", "Ăn tối nhóm sản phẩm giữ 19h, đổi sang Quán Lá Xanh, nhắc rời nhà trước 30 phút nhé.", "16:30"),
        ],
        expected_outcome="PROPOSE_UPDATE",
        expected_field_contains={"location": "Lá Xanh", "relative_reminder_minutes": "30"},
    ),
    SyntheticOcrCase(
        case_id="ocr_08_unconfirmed_question_ask",
        header_title="Nhóm Sản Phẩm",
        messages=[
            ("Huy", "Ăn tối nhóm sản phẩm dời sang 20h30 được không mọi người?", "15:10"),
        ],
        expected_outcome="NEEDS_CLARIFICATION",
        expected_field_contains={},
    ),
]


def _levenshtein(a: str, b: str) -> int:
    if a == b:
        return 0
    if not a:
        return len(b)
    if not b:
        return len(a)
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        curr = [i]
        for j, cb in enumerate(b, 1):
            cost = 0 if ca == cb else 1
            curr.append(min(curr[j - 1] + 1, prev[j] + 1, prev[j - 1] + cost))
        prev = curr
    return prev[-1]


def _render_chat_html(case: SyntheticOcrCase) -> str:
    bubbles = []
    for idx, (speaker, text, btime) in enumerate(case.messages):
        side = "right" if idx % 2 == 1 else "left"
        bubbles.append(
            f"""
            <div class="msg {side}">
              <div class="bubble">
                <div class="txt">{speaker}: {text}</div>
                <div class="meta">{btime} · Đã xem</div>
              </div>
            </div>
            """
        )
    return f"""<!DOCTYPE html>
<html lang="vi"><head><meta charset="utf-8" />
<style>
  body {{ margin: 0; background: #e8eef5; font-family: "Segoe UI", Arial, sans-serif; width: 460px; }}
  .status-bar {{ background: #145da0; color: #fff; font-size: 13px; padding: 6px 14px; display: flex; justify-content: space-between; }}
  .chat-header {{ background: #145da0; color: #fff; padding: 8px 14px 12px; font-weight: 700; font-size: 17px; }}
  .body {{ padding: 16px 14px 22px; display: flex; flex-direction: column; gap: 12px; }}
  .msg {{ display: flex; }}
  .msg.left {{ justify-content: flex-start; }}
  .msg.right {{ justify-content: flex-end; }}
  .bubble {{ background: #fff; color: #111827; padding: 12px 14px; border-radius: 12px; max-width: 92%; box-shadow: 0 1px 2px rgba(0,0,0,0.08); }}
  .msg.right .bubble {{ background: #dbeafe; }}
  .txt {{ font-size: 18px; line-height: 1.45; }}
  .meta {{ font-size: 11px; color: #64748b; margin-top: 4px; text-align: right; }}
</style></head>
<body>
  <div class="status-bar"><span>09:41</span><span>5G 98%</span></div>
  <div class="chat-header">{case.header_title}</div>
  <div class="body">{"".join(bubbles)}</div>
</body></html>"""


def _launch_browser(pw: Any) -> Browser:
    for kwargs in (
        {"channel": "chrome", "headless": True},
        {"channel": "msedge", "headless": True},
        {"headless": True},
    ):
        try:
            return pw.chromium.launch(**kwargs)  # type: ignore[no-any-return]
        except Exception:
            continue
    raise RuntimeError("No local browser found to render synthetic OCR screenshots")


def run_ocr_benchmark(engine: str = "winrt") -> dict[str, Any]:
    events, _ = parse_ics_bytes(load_demo_ics_bytes())
    rows: list[dict[str, Any]] = []

    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)
        img_paths: dict[str, Path] = {}
        with sync_playwright() as pw:
            browser = _launch_browser(pw)
            ctx = browser.new_context(viewport={"width": 460, "height": 520}, device_scale_factor=2)
            page = ctx.new_page()
            for case in CASES:
                page.set_content(_render_chat_html(case), wait_until="load")
                out = tmp_dir / f"{case.case_id}.png"
                page.screenshot(path=str(out), full_page=True)
                img_paths[case.case_id] = out
            ctx.close()
            browser.close()

        for case in CASES:
            raw_bytes = img_paths[case.case_id].read_bytes()
            expected_text = "\n".join(f"{spk}: {txt}" for spk, txt, _ in case.messages)
            t0 = time.perf_counter()
            res = extract_chat_from_image(raw_bytes, engine=engine)
            ms = round((time.perf_counter() - t0) * 1000, 1)

            cer = (
                round(_levenshtein(expected_text.lower(), res.chat_text.lower()) / max(1, len(expected_text)), 4)
                if res.ok
                else 1.0
            )
            e2e_ok = False
            got_outcome = "OCR_FAILED"
            if res.ok:
                prop = analyze_chat_against_calendar(
                    AnalyzeChatRequest(
                        chat_text=res.chat_text,
                        reference_date=case.reference_date,
                        timezone="Asia/Ho_Chi_Minh",
                    ),
                    events,
                )
                got_outcome = prop.outcome.value
                if got_outcome == case.expected_outcome:
                    e2e_ok = True
                    by_field = {fc.field: str(fc.after or "") for fc in prop.field_changes if fc.kind.value == "CHANGE"}
                    def _fold(s: str) -> str:
                        n = unicodedata.normalize("NFKD", s.replace("đ", "d").replace("Đ", "D"))
                        return "".join(c for c in n if unicodedata.category(c) != "Mn").lower()
                    for field, needle in case.expected_field_contains.items():
                        if _fold(needle) not in _fold(by_field.get(field, "")):
                            e2e_ok = False
                            break

            rows.append(
                {
                    "case_id": case.case_id,
                    "ocr_ok": res.ok,
                    "model": res.model,
                    "latency_ms": ms,
                    "cer": cer,
                    "e2e_match": e2e_ok,
                    "expected_outcome": case.expected_outcome,
                    "got_outcome": got_outcome,
                    "extracted_preview": res.chat_text[:120],
                }
            )

    ocr_ok_count = sum(1 for r in rows if r["ocr_ok"])
    e2e_count = sum(1 for r in rows if r["e2e_match"])
    avg_cer = round(sum(r["cer"] for r in rows) / max(1, len(rows)), 4)
    avg_ms = round(sum(r["latency_ms"] for r in rows) / max(1, len(rows)), 1)
    return {
        "engine": engine,
        "total": len(rows),
        "ocr_extracted": ocr_ok_count,
        "e2e_proposal_matched": e2e_count,
        "avg_cer": avg_cer,
        "avg_latency_ms": avg_ms,
        "cases": rows,
    }


if __name__ == "__main__":
    report = run_ocr_benchmark("winrt")
    print(json.dumps(report, indent=2, ensure_ascii=False))
