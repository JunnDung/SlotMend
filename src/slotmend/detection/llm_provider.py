"""Optional local-only Ollama structured extractor (Step 1 only; never mutates calendar)."""

from __future__ import annotations

import json
import os
import re
from typing import Any

import httpx

from slotmend.contracts import ChatEvidence
from slotmend.detection.extractor import parse_chat_turns
from slotmend.detection.models import (
    ChatExtraction,
    ChatTurn,
    ExtractedCancel,
    ExtractedDate,
    ExtractedLocation,
    ExtractedReminder,
    ExtractedTime,
)

DEFAULT_OLLAMA_URL = "http://127.0.0.1:11434"
DEFAULT_OLLAMA_MODEL = "qwen3:1.7b"

SYSTEM_PROMPT = """Bạn là bộ trích xuất thay đổi lịch từ hội thoại tiếng Việt cho SlotMend.
CHỈ trả về một đối tượng JSON hợp lệ (không giải thích thêm, không markdown).
Quy tắc an toàn bắt buộc:
1. Chỉ trích xuất các thay đổi ĐÃ CHỐT. Nếu chỉ là câu hỏi thăm dò chưa có xác nhận -> tentative_only=true.
2. Nếu hai người đề xuất trái ngược nhau và chưa có tin chốt -> điền conflict_question bằng một câu hỏi ngắn.
3. KHÔNG tự suy diễn giờ 12h (ví dụ "7 giờ" không có sáng/chiều/tối) -> đặt time.ambiguous_12h=true.
4. Mọi evidence_quote PHẢI là một đoạn trích nguyên văn có thật trong hội thoại.
5. Nếu hội thoại khẳng định giữ nguyên lịch hoặc không hủy -> explicit_no_change=true.

Schema JSON:
{
  "tentative_only": false,
  "explicit_no_change": false,
  "conflict_question": null,
  "cancel": {"cancelled": false, "evidence_quote": null},
  "date": {"kind": "weekday|relative_days|explicit|none", "year": null, "month": null, "day": null, "weekday": null, "offset_days": null, "next_week": false, "raw_phrase": "", "is_keep": false, "evidence_quote": null},
  "time": {"hour": null, "minute": 0, "ambiguous_12h": false, "raw_phrase": "", "is_keep": false, "evidence_quote": null},
  "location": {"value": null, "is_keep": false, "evidence_quote": null},
  "reminder": {"minutes_before": null, "raw_phrase": "", "evidence_quote": null}
}
Lưu ý: weekday dùng 0=Thứ Hai .. 5=Thứ Bảy, 6=Chủ Nhật."""


def get_ollama_config() -> tuple[str, str]:
    url = os.environ.get("SLOTMEND_OLLAMA_URL", DEFAULT_OLLAMA_URL).rstrip("/")
    model = os.environ.get("SLOTMEND_OLLAMA_MODEL", DEFAULT_OLLAMA_MODEL)
    # Enforce localhost-only privacy boundary
    if not (
        url.startswith("http://127.0.0.1")
        or url.startswith("http://localhost")
        or url.startswith("http://[::1]")
    ):
        url = DEFAULT_OLLAMA_URL
    return url, model


def is_ollama_available(timeout_s: float = 0.5) -> bool:
    url, _ = get_ollama_config()
    try:
        with httpx.Client(trust_env=False, timeout=timeout_s) as client:
            resp = client.get(f"{url}/api/tags")
            return resp.status_code == 200
    except Exception:
        return False


def _ground_quote(quote: str | None, turns: list[ChatTurn]) -> ChatEvidence | None:
    """Ensure any LLM-returned evidence quote actually exists verbatim in the input chat."""
    if not quote or not quote.strip():
        return None
    q_clean = quote.strip().strip("\"'“”")
    for turn in turns:
        if q_clean in turn.raw_line or q_clean in turn.text:
            return ChatEvidence(
                turn_index=turn.turn_index,
                speaker=turn.speaker,
                quote=turn.raw_line,
            )
    # Soft lowercase substring check
    q_low = q_clean.lower()
    for turn in turns:
        if q_low in turn.raw_line.lower():
            return ChatEvidence(
                turn_index=turn.turn_index,
                speaker=turn.speaker,
                quote=turn.raw_line,
            )
    return None


def _parse_json_response(raw_text: str) -> dict[str, Any]:
    # Strip optional <think>...</think> blocks produced by qwen3 reasoning models
    cleaned = re.sub(r"<think>.*?</think>", "", raw_text, flags=re.DOTALL).strip()
    # Extract first JSON object
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start == -1 or end == -1 or end <= start:
        raise ValueError("No JSON object in Ollama output")
    data = json.loads(cleaned[start : end + 1])
    if not isinstance(data, dict):
        raise ValueError("Ollama JSON root is not an object")
    return data


def extract_chat_intent_with_ollama(
    chat_text: str,
    timeout_s: float = 15.0,
) -> ChatExtraction:
    """Call local Ollama to produce a grounded ChatExtraction. Raises on failure so caller falls back."""
    url, model = get_ollama_config()
    turns = parse_chat_turns(chat_text)
    if not turns:
        return ChatExtraction(turns=[], topic_text=chat_text)

    payload = {
        "model": model,
        "stream": False,
        "format": "json",
        "think": False,
        "options": {"temperature": 0.0},
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": f"Hội thoại:\n{chat_text}"},
        ],
    }

    with httpx.Client(trust_env=False, timeout=timeout_s) as client:
        resp = client.post(f"{url}/api/chat", json=payload)
    resp.raise_for_status()
    body = resp.json()
    content = body.get("message", {}).get("content", "")
    parsed = _parse_json_response(str(content))

    ext = ChatExtraction(turns=turns, topic_text=chat_text)
    ext.tentative_only = bool(parsed.get("tentative_only", False))
    ext.explicit_no_change = bool(parsed.get("explicit_no_change", False))

    if ext.tentative_only and turns:
        ext.tentative_evidence = ChatEvidence(
            turn_index=turns[-1].turn_index,
            speaker=turns[-1].speaker,
            quote=turns[-1].raw_line,
        )
    if ext.explicit_no_change and turns:
        ext.no_change_evidence = ChatEvidence(
            turn_index=turns[-1].turn_index,
            speaker=turns[-1].speaker,
            quote=turns[-1].raw_line,
        )

    cq = parsed.get("conflict_question")
    if isinstance(cq, str) and cq.strip():
        ext.conflict_question = cq.strip()
        ext.conflict_evidence = [
            ChatEvidence(turn_index=t.turn_index, speaker=t.speaker, quote=t.raw_line)
            for t in turns[-2:]
        ]

    cancel_obj = parsed.get("cancel")
    if isinstance(cancel_obj, dict) and cancel_obj.get("cancelled") is True:
        cancel_ev = _ground_quote(cancel_obj.get("evidence_quote"), turns) or ChatEvidence(
            turn_index=turns[-1].turn_index, speaker=turns[-1].speaker, quote=turns[-1].raw_line
        )
        ext.cancel_intent = ExtractedCancel(cancelled=True, confirmed=True, evidence=cancel_ev)

    date_obj = parsed.get("date")
    if isinstance(date_obj, dict) and date_obj.get("kind") in ("explicit", "relative_days", "weekday"):
        date_ev = _ground_quote(date_obj.get("evidence_quote"), turns)
        ext.date_intent = ExtractedDate(
            kind=str(date_obj["kind"]),
            year=int(date_obj["year"]) if date_obj.get("year") is not None else None,
            month=int(date_obj["month"]) if date_obj.get("month") is not None else None,
            day=int(date_obj["day"]) if date_obj.get("day") is not None else None,
            weekday=int(date_obj["weekday"]) if date_obj.get("weekday") is not None else None,
            offset_days=int(date_obj["offset_days"]) if date_obj.get("offset_days") is not None else None,
            next_week=bool(date_obj.get("next_week", False)),
            raw_phrase=str(date_obj.get("raw_phrase") or ""),
            is_keep=bool(date_obj.get("is_keep", False)),
            confirmed=True,
            evidence=date_ev,
        )

    time_obj = parsed.get("time")
    if isinstance(time_obj, dict) and time_obj.get("hour") is not None:
        hour = int(time_obj["hour"])
        minute = int(time_obj.get("minute") or 0)
        if 0 <= hour <= 23 and 0 <= minute <= 59:
            amb = bool(time_obj.get("ambiguous_12h", False))
            time_ev = _ground_quote(time_obj.get("evidence_quote"), turns)
            is_keep = bool(time_obj.get("is_keep", False))
            ext.time_intent = ExtractedTime(
                hour=hour,
                minute=minute,
                ambiguous_12h=amb,
                raw_phrase=str(time_obj.get("raw_phrase") or f"{hour:02d}:{minute:02d}"),
                is_keep=is_keep,
                confirmed=True,
                evidence=time_ev,
            )
            if amb and not is_keep:
                ext.ambiguous_time_phrase = ext.time_intent.raw_phrase
                ext.ambiguous_time_evidence = time_ev

    loc_obj = parsed.get("location")
    if isinstance(loc_obj, dict):
        val = loc_obj.get("value")
        is_keep = bool(loc_obj.get("is_keep", False))
        if is_keep or (isinstance(val, str) and val.strip()):
            loc_ev = _ground_quote(loc_obj.get("evidence_quote"), turns)
            ext.location_intent = ExtractedLocation(
                value=str(val).strip() if isinstance(val, str) else "",
                is_keep=is_keep,
                confirmed=True,
                evidence=loc_ev,
            )

    rem_obj = parsed.get("reminder")
    if isinstance(rem_obj, dict) and rem_obj.get("minutes_before") is not None:
        mins = int(rem_obj["minutes_before"])
        if 0 < mins <= 1440:
            rem_ev = _ground_quote(rem_obj.get("evidence_quote"), turns)
            ext.reminder_intent = ExtractedReminder(
                minutes_before=mins,
                raw_phrase=str(rem_obj.get("raw_phrase") or f"trước {mins} phút"),
                confirmed=True,
                evidence=rem_ev,
            )

    return ext
