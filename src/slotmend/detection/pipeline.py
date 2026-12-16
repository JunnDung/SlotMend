"""3-step detection pipeline: Extract (rules or grounded local Ollama) -> Match -> Validate."""

from __future__ import annotations

from slotmend.contracts import AnalyzeChatRequest, CalendarEvent, EngineMode, Proposal
from slotmend.detection.extractor import extract_chat_intent
from slotmend.detection.llm_provider import extract_chat_intent_with_ollama
from slotmend.detection.matcher import match_candidate_event
from slotmend.detection.validator import build_validated_proposal


def analyze_chat_against_calendar(
    request: AnalyzeChatRequest,
    events: list[CalendarEvent],
) -> Proposal:
    """Run the 3-step pipeline:
    1. Extract structured proposal + verbatim quotes (rules or optional local Ollama with fallback)
    2. Match candidate event with ambiguity & recurring-event safety guards
    3. Validate anchor date, timezone, conflicts, and build Proposal
    """
    engine_mode = EngineMode.RULES
    if request.engine_mode == "ollama":
        try:
            extraction = extract_chat_intent_with_ollama(request.chat_text)
            # Enrich topic cues (referenced weekday/time) from lightweight rules so matcher stays accurate
            rule_cues = extract_chat_intent(request.chat_text)
            extraction.referenced_weekday = rule_cues.referenced_weekday
            extraction.referenced_time_hour = rule_cues.referenced_time_hour
            engine_mode = EngineMode.OLLAMA
        except Exception:
            extraction = extract_chat_intent(request.chat_text)
            engine_mode = EngineMode.RULES_FALLBACK
            extraction.warnings.append(
                "Mô hình cục bộ (Ollama) không khả dụng hoặc trả về không hợp lệ; "
                "đã tự động chuyển về chế độ quy tắc có ghi rõ."
            )
    else:
        extraction = extract_chat_intent(request.chat_text)

    match = match_candidate_event(
        events=events,
        extraction=extraction,
        explicit_target_event_id=request.target_event_id,
        allow_create_new=request.allow_create_new,
    )
    return build_validated_proposal(
        extraction=extraction,
        match=match,
        all_events=events,
        reference_date_str=request.reference_date,
        timezone_str=request.timezone,
        engine_mode=engine_mode,
        detach_recurring_occurrence=request.detach_recurring_occurrence,
        allow_create_new=request.allow_create_new,
    )
