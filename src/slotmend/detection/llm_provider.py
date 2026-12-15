"""Optional local-only Ollama structured extractor (Step 1 only; never mutates calendar)."""

from __future__ import annotations

import json
import os
import re
import socket
from typing import Any
from urllib.parse import urlparse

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

SYSTEM_PROMPT = """Trích xuất thay đổi lịch đã CHỐT từ hội thoại tiếng Việt thành JSON phẳng.
QUY TẮC NGHIÊM NGẶT:
- Mặc định mọi trường đều là null hoặc false. CHỈ điền trường có nhắc tới rõ ràng trong chat.
- KHÔNG bịa giờ (ví dụ 00:00) hay nhắc việc (ví dụ 30 phút) nếu chat không nói tới.
- Nếu chat chỉ hỏi/thăm dò ("hay là...", "được không?", "?") và chưa có câu chốt -> tentative_only=true, mọi trường đổi=null.
- Nếu 2 người nêu ý khác nhau mà chưa chốt -> conflict_question="...", mọi trường đổi=null.
- Nếu ghi giờ 1..11 không rõ sáng/chiều/tối (ví dụ "7 giờ", "8 giờ") -> time_ambiguous_12h=true.
- Nếu khẳng định không hủy / giữ nguyên lịch -> explicit_no_change=true.
- weekday: 0=T2, 1=T3, 2=T4, 3=T5, 4=T6, 5=T7, 6=CN.
- quote: trích nguyên văn 1 câu trong hội thoại.

Schema:
{"tentative_only":false,"explicit_no_change":false,"conflict_question":null,"cancel":false,"date_kind":null,"date_day":null,"date_month":null,"date_weekday":null,"date_offset_days":null,"date_next_week":false,"date_phrase":null,"time_hour":null,"time_minute":null,"time_keep":false,"time_ambiguous_12h":false,"time_phrase":null,"location_new":null,"location_keep":false,"reminder_minutes":null,"quote":null}"""

FEW_SHOT_MESSAGES: list[dict[str, str]] = [
    {
        "role": "user",
        "content": "Hội thoại:\nA: Tối t6 hay là dời sang 20:00 được không?\nB: Thôi giữ 19h đi nhưng đổi sang Quán Xanh nhé.\nA: Ok chốt giữ 19h, sang Quán Xanh nha.",
    },
    {
        "role": "assistant",
        "content": json.dumps(
            {
                "tentative_only": False,
                "explicit_no_change": False,
                "conflict_question": None,
                "cancel": False,
                "date_kind": None,
                "date_day": None,
                "date_month": None,
                "date_weekday": None,
                "date_offset_days": None,
                "date_next_week": False,
                "date_phrase": None,
                "time_hour": 19,
                "time_minute": 0,
                "time_keep": True,
                "time_ambiguous_12h": False,
                "time_phrase": "19h",
                "location_new": "Quán Xanh",
                "location_keep": False,
                "reminder_minutes": None,
                "quote": "A: Ok chốt giữ 19h, sang Quán Xanh nha.",
            },
            ensure_ascii=False,
        ),
    },
    {
        "role": "user",
        "content": "Hội thoại:\nA: Buổi họp sáng mai dời sang 7 giờ nhé.",
    },
    {
        "role": "assistant",
        "content": json.dumps(
            {
                "tentative_only": False,
                "explicit_no_change": False,
                "conflict_question": None,
                "cancel": False,
                "date_kind": None,
                "date_day": None,
                "date_month": None,
                "date_weekday": None,
                "date_offset_days": None,
                "date_next_week": False,
                "date_phrase": None,
                "time_hour": 7,
                "time_minute": 0,
                "time_keep": False,
                "time_ambiguous_12h": True,
                "time_phrase": "7 giờ",
                "location_new": None,
                "location_keep": False,
                "reminder_minutes": None,
                "quote": "A: Buổi họp sáng mai dời sang 7 giờ nhé.",
            },
            ensure_ascii=False,
        ),
    },
    {
        "role": "user",
        "content": "Hội thoại:\nA: Buổi gặp tuần này hay là dời sang 16:00 được không?",
    },
    {
        "role": "assistant",
        "content": json.dumps(
            {
                "tentative_only": True,
                "explicit_no_change": False,
                "conflict_question": None,
                "cancel": False,
                "date_kind": None,
                "date_day": None,
                "date_month": None,
                "date_weekday": None,
                "date_offset_days": None,
                "date_next_week": False,
                "date_phrase": None,
                "time_hour": None,
                "time_minute": None,
                "time_keep": False,
                "time_ambiguous_12h": False,
                "time_phrase": None,
                "location_new": None,
                "location_keep": False,
                "reminder_minutes": None,
                "quote": "A: Buổi gặp tuần này hay là dời sang 16:00 được không?",
            },
            ensure_ascii=False,
        ),
    },
    {
        "role": "user",
        "content": "Hội thoại:\nA: Tuần này bận rồi, chốt hủy lịch này nhé.",
    },
    {
        "role": "assistant",
        "content": json.dumps(
            {
                "tentative_only": False,
                "explicit_no_change": False,
                "conflict_question": None,
                "cancel": True,
                "date_kind": None,
                "date_day": None,
                "date_month": None,
                "date_weekday": None,
                "date_offset_days": None,
                "date_next_week": False,
                "date_phrase": None,
                "time_hour": None,
                "time_minute": None,
                "time_keep": False,
                "time_ambiguous_12h": False,
                "time_phrase": None,
                "location_new": None,
                "location_keep": False,
                "reminder_minutes": None,
                "quote": "A: Tuần này bận rồi, chốt hủy lịch này nhé.",
            },
            ensure_ascii=False,
        ),
    },
]


def get_ollama_config() -> tuple[str, str]:
    url = os.environ.get("SLOTMEND_OLLAMA_URL", DEFAULT_OLLAMA_URL).rstrip("/")
    model = os.environ.get("SLOTMEND_OLLAMA_MODEL", DEFAULT_OLLAMA_MODEL)
    if not (
        url.startswith("http://127.0.0.1")
        or url.startswith("http://localhost")
        or url.startswith("http://[::1]")
    ):
        url = DEFAULT_OLLAMA_URL
    return url, model


def _is_loopback_port_open(url: str, timeout_s: float = 0.06) -> bool:
    parsed = urlparse(url)
    host = parsed.hostname or "127.0.0.1"
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    try:
        with socket.create_connection((host, port), timeout=timeout_s):
            return True
    except OSError:
        return False


def is_ollama_available(timeout_s: float = 0.5) -> bool:
    url, _ = get_ollama_config()
    if not _is_loopback_port_open(url, timeout_s=min(timeout_s, 0.08)):
        return False
    try:
        import httpx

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
    cleaned = re.sub(r"<think>.*?</think>", "", raw_text, flags=re.DOTALL).strip()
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
    """Call local Ollama with flat null-by-default few-shot schema to produce a grounded ChatExtraction."""
    url, model = get_ollama_config()
    turns = parse_chat_turns(chat_text)
    if not turns:
        return ChatExtraction(turns=[], topic_text=chat_text)

    payload = {
        "model": model,
        "stream": False,
        "format": "json",
        "think": False,
        "options": {"temperature": 0.0, "num_predict": 256},
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            *FEW_SHOT_MESSAGES,
            {"role": "user", "content": f"Hội thoại:\n{chat_text}"},
        ],
    }

    import httpx

    with httpx.Client(trust_env=False, timeout=timeout_s) as client:
        resp = client.post(f"{url}/api/chat", json=payload)
    resp.raise_for_status()
    body = resp.json()
    content = body.get("message", {}).get("content", "")
    parsed = _parse_json_response(str(content))

    ext = ChatExtraction(turns=turns, topic_text=chat_text)
    base_ev = _ground_quote(parsed.get("quote"), turns) or ChatEvidence(
        turn_index=turns[-1].turn_index, speaker=turns[-1].speaker, quote=turns[-1].raw_line
    )

    ext.tentative_only = bool(parsed.get("tentative_only", False))
    ext.explicit_no_change = bool(parsed.get("explicit_no_change", False))
    if ext.tentative_only:
        ext.tentative_evidence = base_ev
    if ext.explicit_no_change:
        ext.no_change_evidence = base_ev

    cq = parsed.get("conflict_question")
    if isinstance(cq, str) and cq.strip():
        ext.conflict_question = cq.strip()
        ext.conflict_evidence = [
            ChatEvidence(turn_index=t.turn_index, speaker=t.speaker, quote=t.raw_line)
            for t in turns[-2:]
        ]

    if parsed.get("cancel") is True:
        ext.cancel_intent = ExtractedCancel(cancelled=True, confirmed=True, evidence=base_ev)

    date_kind = parsed.get("date_kind")
    if date_kind in ("explicit", "relative_days", "weekday"):
        ext.date_intent = ExtractedDate(
            kind=str(date_kind),
            month=int(parsed["date_month"]) if parsed.get("date_month") is not None else None,
            day=int(parsed["date_day"]) if parsed.get("date_day") is not None else None,
            weekday=int(parsed["date_weekday"]) if parsed.get("date_weekday") is not None else None,
            offset_days=int(parsed["date_offset_days"]) if parsed.get("date_offset_days") is not None else None,
            next_week=bool(parsed.get("date_next_week", False)),
            raw_phrase=str(parsed.get("date_phrase") or ""),
            is_keep=False,
            confirmed=True,
            evidence=base_ev,
        )

    if parsed.get("time_hour") is not None:
        hour = int(parsed["time_hour"])
        minute = int(parsed.get("time_minute") or 0)
        if 0 <= hour <= 23 and 0 <= minute <= 59:
            amb = bool(parsed.get("time_ambiguous_12h", False))
            is_keep = bool(parsed.get("time_keep", False))
            ext.time_intent = ExtractedTime(
                hour=hour,
                minute=minute,
                ambiguous_12h=amb,
                raw_phrase=str(parsed.get("time_phrase") or f"{hour:02d}:{minute:02d}"),
                is_keep=is_keep,
                confirmed=True,
                evidence=base_ev,
            )
            if amb and not is_keep:
                ext.ambiguous_time_phrase = ext.time_intent.raw_phrase
                ext.ambiguous_time_evidence = base_ev

    loc_new = parsed.get("location_new")
    loc_keep = bool(parsed.get("location_keep", False))
    if loc_keep or (isinstance(loc_new, str) and loc_new.strip()):
        ext.location_intent = ExtractedLocation(
            value=str(loc_new).strip() if isinstance(loc_new, str) else "",
            is_keep=loc_keep,
            confirmed=True,
            evidence=base_ev,
        )

    rem_mins = parsed.get("reminder_minutes")
    if rem_mins is not None:
        mins = int(rem_mins)
        if 0 < mins <= 1440:
            ext.reminder_intent = ExtractedReminder(
                minutes_before=mins,
                raw_phrase=f"trước {mins} phút",
                confirmed=True,
                evidence=base_ev,
            )

    return ext
