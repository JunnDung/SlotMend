"""Multi-event Vietnamese chat decomposition: split one thread updating 2+ events into independent Proposals.

Safety invariants:
- Never auto-applies changes; each returned Proposal must be reviewed & approved independently.
- Never over-splits single-event chats (even with casual passing mentions of other events).
- Preserves recurring-event locks, ambiguity guards, and verbatim speaker evidence.
"""

from __future__ import annotations

import re

from slotmend.contracts import (
    AnalyzeChatRequest,
    CalendarEvent,
    MultiEventAnalysisResult,
    Proposal,
    ProposalOutcome,
)
from slotmend.detection.extractor import extract_chat_intent, parse_chat_turns
from slotmend.detection.matcher import _normalize, _tokens
from slotmend.detection.pipeline import analyze_chat_against_calendar

_PIVOT_SPLIT_RE = re.compile(
    r"(?:(?<=[.!?;])\s+|"
    r"(?<!\w)(?=[1-9]\)\s+)|"
    r"(?<=[:;\s])(?=[1-9]\.\s+)|"
    r"(?<!\w)(?=(?:còn\s+(?:buổi|lịch|cuộc\s*họp|kèo|việc|vụ|phần)|"
    r"riêng\s+(?:buổi|lịch|cuộc\s*họp)|ngoài\s+ra\s*,?|tiện\s+thể\s*,?)\b))",
    re.IGNORECASE,
)


def _lexical_event_score(clause_norm: str, clause_tokens: set[str], ev: CalendarEvent) -> float:
    score = 0.0
    sum_norm = _normalize(ev.summary)
    sum_tokens = _tokens(ev.summary)
    if sum_norm and sum_norm in clause_norm:
        score += 6.0
    if sum_tokens:
        overlap = sum_tokens & clause_tokens
        if overlap:
            score += 4.0 * (len(overlap) / len(sum_tokens))
            score += 0.8 * len(overlap)
    loc_norm = _normalize(ev.location)
    if loc_norm and len(loc_norm) >= 4 and loc_norm in clause_norm:
        score += 2.5
    return round(score, 3)


def _match_clause_event(
    clause_text: str,
    events: list[CalendarEvent],
) -> tuple[CalendarEvent | None, bool]:
    """Return (matched_event, is_ambiguous_same_title) for a single discourse clause."""
    clause_norm = _normalize(clause_text)
    clause_tokens = _tokens(clause_text)
    if not clause_tokens:
        return None, False

    scored = [
        (_lexical_event_score(clause_norm, clause_tokens, ev), ev)
        for ev in events
    ]
    scored.sort(key=lambda pair: (-pair[0], pair[1].start_at))
    if not scored or scored[0][0] < 3.0:
        return None, False

    best_score, best_ev = scored[0]
    if len(scored) >= 2 and (best_score - scored[1][0]) < 0.8:
        # Two distinct events match equally strongly (e.g. duplicate title) -> ambiguous, do not split
        return None, True
    return best_ev, False


def _split_turn_into_clauses(text: str) -> list[str]:
    parts = [p.strip(" ,;") for p in _PIVOT_SPLIT_RE.split(text) if p and p.strip(" ,;")]
    return parts or [text.strip()]


def _has_actionable_calendar_signal(segment_text: str) -> bool:
    """Return True if segment contains a real schedule update/cancel/ask/keep signal (not casual chatter)."""
    ext = extract_chat_intent(segment_text)
    return any(
        [
            ext.cancel_intent is not None,
            ext.time_intent is not None,
            ext.end_time_intent is not None,
            ext.duration_intent is not None,
            ext.time_delta_intent is not None,
            ext.date_intent is not None,
            ext.location_intent is not None,
            ext.reminder_intent is not None,
            ext.explicit_no_change,
            ext.tentative_only,
            ext.conflict_question is not None,
            ext.ambiguous_time_phrase is not None,
            ext.ambiguous_timezone_phrase is not None,
            ext.invalid_time_range_reason is not None,
        ]
    )


def analyze_multi_event_chat(
    request: AnalyzeChatRequest,
    events: list[CalendarEvent],
) -> MultiEventAnalysisResult:
    """Decompose a Vietnamese chat mentioning 2+ distinct events into independent validated Proposals.

    Falls back seamlessly to single-event `analyze_chat_against_calendar` when 0 or 1 actionable
    event is detected, or when `target_event_id` is explicitly provided.
    """
    if request.target_event_id or (len(events) < 2 and not request.allow_create_new):
        single = analyze_chat_against_calendar(request, events)
        return MultiEventAnalysisResult(
            is_multi_event=False,
            event_count=1 if (single.target_event_id or single.outcome == ProposalOutcome.PROPOSE_CREATE) else 0,
            proposals=[single],
            message="Phân tích đơn sự kiện.",
        )

    turns = parse_chat_turns(request.chat_text)
    if not turns:
        single = analyze_chat_against_calendar(request, events)
        return MultiEventAnalysisResult(
            is_multi_event=False,
            event_count=0,
            proposals=[single],
            message="Không có lượt hội thoại để tách.",
        )

    # Assign each clause to its anchored event (or inherit active event from previous clause)
    event_clauses: dict[str, list[str]] = {}
    event_order: list[str] = []
    event_by_id = {ev.id: ev for ev in events}
    active_event_id: str | None = None
    saw_ambiguous_clause = False

    for turn in turns:
        clauses = _split_turn_into_clauses(turn.text)
        prefix = f"{turn.speaker}: " if turn.speaker else ""
        for clause in clauses:
            matched_ev, is_ambig = _match_clause_event(clause, events)
            if is_ambig:
                saw_ambiguous_clause = True
            if matched_ev is not None:
                active_event_id = matched_ev.id
                if active_event_id not in event_clauses:
                    event_clauses[active_event_id] = []
                    event_order.append(active_event_id)
                event_clauses[active_event_id].append(f"{prefix}{clause}")
            elif active_event_id is not None:
                event_clauses[active_event_id].append(f"{prefix}{clause}")

    # Filter to events whose segmented clauses actually carry a calendar signal (ignore passing distractor mentions)
    actionable_ids = [
        eid
        for eid in event_order
        if _has_actionable_calendar_signal("\n".join(event_clauses[eid]))
    ]

    if len(actionable_ids) < 2 or (saw_ambiguous_clause and len(actionable_ids) < 2):
        # When allow_create_new=True, also support numbered multi-item lists ("1) ... 2) ...") creating/updating 2+ events
        if request.allow_create_new:
            raw_clauses: list[str] = []
            for turn in turns:
                pfx = f"{turn.speaker}: " if turn.speaker else ""
                for cl in _split_turn_into_clauses(turn.text):
                    if _has_actionable_calendar_signal(cl):
                        raw_clauses.append(f"{pfx}{cl}")
            if len(raw_clauses) >= 2 and any(
                re.search(r"(?:^|\s)[1-9][.)]\s+", t.text) for t in turns
            ):
                created_or_updated: list[Proposal] = []
                for seg_text in raw_clauses:
                    sub_req = AnalyzeChatRequest(
                        chat_text=seg_text,
                        reference_date=request.reference_date,
                        timezone=request.timezone,
                        engine_mode=request.engine_mode,
                        detach_recurring_occurrence=request.detach_recurring_occurrence,
                        allow_create_new=True,
                    )
                    sub_prop = analyze_chat_against_calendar(sub_req, events)
                    if sub_prop.outcome in (
                        ProposalOutcome.PROPOSE_CREATE,
                        ProposalOutcome.PROPOSE_UPDATE,
                        ProposalOutcome.PROPOSE_CANCEL,
                    ):
                        created_or_updated.append(sub_prop)
                if len(created_or_updated) >= 2:
                    return MultiEventAnalysisResult(
                        is_multi_event=True,
                        event_count=len(created_or_updated),
                        proposals=created_or_updated,
                        message=(
                            f"Đã tách hội thoại thành {len(created_or_updated)} đề xuất độc lập "
                            "(tạo mới / cập nhật từng cuộc hẹn)."
                        ),
                    )
        single = analyze_chat_against_calendar(request, events)
        return MultiEventAnalysisResult(
            is_multi_event=False,
            event_count=1 if (single.target_event_id or single.outcome == ProposalOutcome.PROPOSE_CREATE) else 0,
            proposals=[single],
            message="Phát hiện một cuộc hẹn đích trong hội thoại.",
        )

    proposals: list[Proposal] = []
    for eid in actionable_ids:
        seg_text = "\n".join(event_clauses[eid])
        ev_obj = event_by_id[eid]
        sub_req = AnalyzeChatRequest(
            chat_text=seg_text,
            reference_date=request.reference_date,
            timezone=request.timezone,
            engine_mode=request.engine_mode,
            target_event_id=eid,
            detach_recurring_occurrence=request.detach_recurring_occurrence,
            allow_create_new=request.allow_create_new,
        )
        prop = analyze_chat_against_calendar(sub_req, events)
        if (
            prop.outcome != ProposalOutcome.NO_CHANGE
            or extract_chat_intent(seg_text).explicit_no_change
            or ev_obj.is_recurring
        ):
            proposals.append(prop)

    if len(proposals) < 2:
        single = analyze_chat_against_calendar(request, events)
        return MultiEventAnalysisResult(
            is_multi_event=False,
            event_count=1 if single.target_event_id else 0,
            proposals=[single],
            message="Chỉ có một cuộc hẹn có thay đổi hợp lệ.",
        )

    return MultiEventAnalysisResult(
        is_multi_event=True,
        event_count=len(proposals),
        proposals=proposals,
        message=(
            f"Đã tách hội thoại thành {len(proposals)} đề xuất độc lập theo từng cuộc hẹn. "
            "Vui lòng xem và duyệt riêng từng mục."
        ),
    )
