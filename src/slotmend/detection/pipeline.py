"""3-step detection pipeline: Extract -> Match -> Validate."""

from __future__ import annotations

from slotmend.contracts import AnalyzeChatRequest, CalendarEvent, EngineMode, Proposal
from slotmend.detection.extractor import extract_chat_intent
from slotmend.detection.matcher import match_candidate_event
from slotmend.detection.validator import build_validated_proposal


def analyze_chat_against_calendar(
    request: AnalyzeChatRequest,
    events: list[CalendarEvent],
) -> Proposal:
    """Run the 3-step pipeline (Extract -> Match -> Validate) with rule baseline."""
    engine_mode = EngineMode.RULES
    extraction = extract_chat_intent(request.chat_text)
    if request.engine_mode == "ollama":
        # Local Ollama integration wired in M2; fallback explicitly recorded when unavailable.
        engine_mode = EngineMode.RULES_FALLBACK
        extraction.warnings.append(
            "Mô hình cục bộ chưa sẵn sàng; đã chuyển về chế độ quy tắc có ghi rõ."
        )

    match = match_candidate_event(
        events=events,
        extraction=extraction,
        explicit_target_event_id=request.target_event_id,
    )
    return build_validated_proposal(
        extraction=extraction,
        match=match,
        all_events=events,
        reference_date_str=request.reference_date,
        timezone_str=request.timezone,
        engine_mode=engine_mode,
    )
