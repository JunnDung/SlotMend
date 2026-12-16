"""Step 2: Candidate event matching with ambiguity & recurring-event safety guards."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime

from slotmend.contracts import CalendarEvent, CandidateEventSummary
from slotmend.detection.models import ChatExtraction

STOPWORDS = {
    "va", "cua", "cho", "voi", "nha", "nhe", "nhung", "thi", "khong", "ko", "duoc",
    "dc", "sang", "qua", "doi", "chuyen", "giu", "van", "luc", "vao", "thu", "ngay",
    "tuan", "sau", "mai", "mot", "hom", "nay", "gio", "phut", "quan", "phong", "di",
    "lai", "nua", "chot", "ok", "oke", "kia", "minh", "ban", "moi",
    "nguoi", "nhom", "buoi", "lich", "cuoc", "hen", "keo", "huy", "bo", "hay", "la",
    "nhu", "cu", "roi", "a", "o", "tai", "tu", "den", "trua", "chieu", "toi", "dem",
}


def _normalize(text: str) -> str:
    nfkd = unicodedata.normalize("NFKD", text)
    plain = "".join(ch for ch in nfkd if not unicodedata.combining(ch))
    plain = plain.replace("đ", "d").replace("Đ", "D")
    return plain.lower()


def _tokens(text: str) -> set[str]:
    norm = _normalize(text)
    raw = re.findall(r"[a-z0-9]{2,}", norm)
    return {t for t in raw if t not in STOPWORDS}


def _tokens_strict(text: str) -> set[str]:
    """Diacritic-preserving content tokens so e.g. 'sân' (court) never collides with 'sản' (product)."""
    folded = unicodedata.normalize("NFC", text).lower()
    raw = re.findall(r"[a-zà-ỹ0-9]{2,}", folded)
    return {t for t in raw if _normalize(t) not in STOPWORDS}


@dataclass(slots=True)
class MatchDecision:
    selected_event: CalendarEvent | None = None
    candidates: list[CandidateEventSummary] = field(default_factory=list)
    ambiguous: bool = False
    recurring_blocked: bool = False
    no_match: bool = False
    reason: str = ""


_EDIT_OR_UPDATE_CUE_RE = re.compile(
    r"\b(?:dời|doi|đổi|chuyển|chuyen|lùi|lui|sớm\s*hơn|som\s*hon|trễ\s*hơn|tre\s*hon|"
    r"muộn\s*hơn|muon\s*hon|đẩy\s*(?:lên|sớm)|day\s*(?:len|som)|hủy|huỷ|huy|bể\s*kèo|be\s*keo|"
    r"giữ\s*(?:nguyên|\d)|giu\s*(?:nguyen|\d)|vẫn\s*giữ|van\s*giu|vẫn\s*\d|van\s*\d|"
    r"kéo\s*dài|keo\s*dai|rút\s*ngắn|rut\s*ngan|cắt\s*ngắn|cat\s*ngan|delay|postpone|reschedule|cancel)\b",
    re.IGNORECASE,
)


def match_candidate_event(
    events: list[CalendarEvent],
    extraction: ChatExtraction,
    explicit_target_event_id: str | None = None,
    *,
    allow_create_new: bool = False,
) -> MatchDecision:
    """Step 2: Rank events against extracted chat cues and guard against wrong/ambiguous matches."""
    if not events:
        return MatchDecision(
            no_match=True,
            reason="Chưa có sự kiện nào trong bản lịch làm việc. Hãy nhập tệp .ics trước.",
        )

    if explicit_target_event_id:
        for ev in events:
            if ev.id == explicit_target_event_id:
                summary = CandidateEventSummary(
                    event_id=ev.id,
                    uid=ev.uid,
                    summary=ev.summary,
                    start_at=ev.start_at,
                    location=ev.location,
                    score=1.0,
                    is_recurring=ev.is_recurring,
                )
                if ev.is_recurring:
                    return MatchDecision(
                        selected_event=ev,
                        candidates=[summary],
                        recurring_blocked=True,
                        reason="Sự kiện được chọn là lịch lặp lại; bản 1.0 chưa hỗ trợ chỉnh chuỗi lặp.",
                    )
                return MatchDecision(selected_event=ev, candidates=[summary])
        return MatchDecision(
            no_match=True,
            reason="Không tìm thấy cuộc hẹn đích được chỉ định trong bản lịch làm việc.",
        )

    # Strip leading speaker labels (e.g. "An: ", "Nam: ") so speaker names never collide with
    # Vietnamese event verbs like "Ăn tối" after diacritic folding.
    speaker_stripped = re.sub(
        r"(?m)^\s*(?!\d{1,2}:\d{2})[A-Za-zÀ-ỹ][A-Za-zÀ-ỹ0-9_.\- ]{0,23}:\s*",
        "",
        extraction.topic_text,
    )
    excuse_stripped = re.sub(
        r"\b(?:vì|vi|bởi\s*vì|boi\s*vi|tại\s*vì|tai\s*vi|do)\s+"
        r"(?:(?:trước\s*đó|truoc\s*do|sau\s*đó|sau\s*do|lúc\s*đó|luc\s*do)\s+)?"
        r"(?:mình|minh|em|anh|chị|chi|tôi|toi|tui|bên\s*mình|nhóm|nhom)\s+"
        r"(?:bận|ban|kẹt|ket|trùng|trung|phải\s*đi|phai\s*di|có\s*lịch|co\s*lich)\b[^.!?\n]*",
        " ",
        speaker_stripped,
        flags=re.IGNORECASE,
    )
    topic_for_match = excuse_stripped if excuse_stripped.strip() else speaker_stripped
    chat_norm = _normalize(topic_for_match)
    chat_tokens = _tokens(topic_for_match)

    scored: list[tuple[float, float, CalendarEvent]] = []
    for ev in events:
        lexical_score = 0.0
        temporal_score = 0.0
        sum_norm = _normalize(ev.summary)
        sum_tokens = _tokens(ev.summary)
        loc_norm = _normalize(ev.location)
        loc_tokens = _tokens(ev.location)

        # Full or partial phrase match on summary
        if sum_norm and sum_norm in chat_norm:
            lexical_score += 6.0
        overlap = sum_tokens & chat_tokens
        if sum_tokens:
            lexical_score += 4.0 * (len(overlap) / len(sum_tokens))
            lexical_score += 0.8 * len(overlap)

        # Location mention match (old location mentioned in chat)
        if loc_norm and loc_norm in chat_norm:
            lexical_score += 3.0
        elif loc_tokens:
            loc_overlap = loc_tokens & chat_tokens
            if loc_overlap:
                lexical_score += 1.5 * (len(loc_overlap) / len(loc_tokens))

        # Weekday / hour cues match original event start
        ev_start = datetime.fromisoformat(ev.start_at)
        if extraction.referenced_weekday is not None and ev_start.weekday() == extraction.referenced_weekday:
            temporal_score += 1.5
        if extraction.referenced_time_hour is not None and ev_start.hour == extraction.referenced_time_hour:
            temporal_score += 1.5
        if extraction.time_intent is not None and extraction.time_intent.is_keep and ev_start.hour == extraction.time_intent.hour:
            temporal_score += 1.8

        total_score = lexical_score + temporal_score
        # Small penalty for already-cancelled events unless explicitly mentioned
        if ev.status.value == "CANCELLED":
            total_score -= 0.5

        scored.append((round(total_score, 3), round(lexical_score, 3), ev))

    scored.sort(key=lambda triple: (-triple[0], -triple[1], triple[2].start_at))
    top_candidates = [
        CandidateEventSummary(
            event_id=ev.id,
            uid=ev.uid,
            summary=ev.summary,
            start_at=ev.start_at,
            location=ev.location,
            score=sc,
            is_recurring=ev.is_recurring,
        )
        for sc, _, ev in scored[:5]
    ]

    best_score, best_lexical, best_ev = scored[0]

    # When allow_create_new=True and chat has NO edit/reschedule/cancel cue (sounds like scheduling a new event),
    # require strong lexical similarity (>= 4.0) so a brand-new event like "Đi ăn lẩu nhóm thiết kế" or
    # "Họp khẩn dự án Alpha" never hijacks an unrelated existing event that only shares "ăn" / "họp" / weekday.
    has_edit_cue = bool(_EDIT_OR_UPDATE_CUE_RE.search(topic_for_match)) or bool(
        extraction.cancel_intent is not None
        or extraction.time_delta_intent is not None
        or extraction.explicit_no_change
    )
    if allow_create_new and not has_edit_cue:
        best_sum_norm = _normalize(best_ev.summary)
        best_strict = _tokens_strict(best_ev.summary)
        chat_strict = _tokens_strict(topic_for_match)
        strict_ratio = (len(best_strict & chat_strict) / len(best_strict)) if best_strict else 0.0
        exact_phrase = bool(best_sum_norm and best_sum_norm in chat_norm)
        if not exact_phrase and (best_lexical < 4.0 or strict_ratio < 0.70):
            return MatchDecision(
                candidates=top_candidates,
                no_match=True,
                reason="Chưa có cuộc hẹn trùng khớp hoàn toàn; chuyển sang đề xuất tạo lịch mới.",
            )

    # If only 1 event exists in calendar and there is at least a weak cue (or score >= 0.8)
    if len(events) == 1 and best_score >= 0.8 and (not allow_create_new or best_lexical > 0.0):
        if best_ev.is_recurring:
            return MatchDecision(
                selected_event=best_ev,
                candidates=top_candidates,
                recurring_blocked=True,
                reason="Cuộc hẹn phù hợp là lịch lặp lại; bản 1.0 giữ nguyên và chưa hỗ trợ chỉnh.",
            )
        return MatchDecision(selected_event=best_ev, candidates=top_candidates)

    # Guard against matching unrelated events solely on weekday/hour coincidence when multiple events exist
    if best_score < 1.2 or (len(events) > 1 and best_lexical <= 0.0):
        return MatchDecision(
            candidates=top_candidates,
            no_match=True,
            reason=(
                "Chưa tìm thấy cuộc hẹn phù hợp trong bản lịch hiện có. "
                "SlotMend không tự tạo lịch mới khi chưa khớp cuộc hẹn cũ."
            ),
        )

    # Check ambiguity when 2+ events have nearly identical top scores (e.g., duplicate summaries!)
    if len(scored) >= 2:
        second_score, _, second_ev = scored[1]
        same_summary = _normalize(best_ev.summary) == _normalize(second_ev.summary)
        if second_score >= 1.2 and (best_score - second_score) <= 0.65:
            return MatchDecision(
                candidates=top_candidates[:3],
                ambiguous=True,
                reason=(
                    f"Có nhiều cuộc hẹn giống nhau ('{best_ev.summary}' và '{second_ev.summary}'). "
                    "Vui lòng chọn đúng cuộc hẹn bạn muốn cập nhật."
                    if same_summary
                    else "Có nhiều cuộc hẹn khớp tương đương với đoạn chat. Vui lòng chọn đúng cuộc hẹn đích."
                ),
            )

    if best_ev.is_recurring:
        return MatchDecision(
            selected_event=best_ev,
            candidates=top_candidates,
            recurring_blocked=True,
            reason="Cuộc hẹn phù hợp là lịch lặp lại; bản 1.0 giữ nguyên và chưa hỗ trợ chỉnh.",
        )

    return MatchDecision(selected_event=best_ev, candidates=top_candidates)
