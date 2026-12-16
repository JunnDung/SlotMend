"""Internal typed models shared between Detection Step 1 (Extractor), Step 2 (Matcher), and Step 3 (Validator)."""

from __future__ import annotations

from dataclasses import dataclass, field

from slotmend.contracts import ChatEvidence


@dataclass(slots=True)
class ChatTurn:
    turn_index: int
    speaker: str | None
    text: str
    raw_line: str


@dataclass(slots=True)
class ExtractedDate:
    kind: str  # "explicit" | "relative_days" | "event_offset_days" | "relative_month_day" | "weekday"
    year: int | None = None
    month: int | None = None
    day: int | None = None
    weekday: int | None = None  # Monday=0 .. Sunday=6
    stated_weekday: int | None = None  # Explicit weekday co-stated alongside DD/MM (for mismatch check)
    stated_weekday_phrase: str = ""
    offset_days: int | None = None
    month_offset: int | None = None
    next_week: bool = False
    weeks_ahead: int = 0
    raw_phrase: str = ""
    is_keep: bool = False
    confirmed: bool = False
    evidence: ChatEvidence | None = None


@dataclass(slots=True)
class ExtractedTime:
    hour: int
    minute: int
    ambiguous_12h: bool = False
    raw_phrase: str = ""
    is_keep: bool = False
    confirmed: bool = False
    source_timezone: str | None = None
    evidence: ChatEvidence | None = None


@dataclass(slots=True)
class ExtractedDuration:
    minutes: int
    raw_phrase: str = ""
    is_delta: bool = False
    confirmed: bool = False
    evidence: ChatEvidence | None = None


@dataclass(slots=True)
class ExtractedLocation:
    value: str
    is_keep: bool = False
    confirmed: bool = False
    evidence: ChatEvidence | None = None


@dataclass(slots=True)
class ExtractedCancel:
    cancelled: bool
    confirmed: bool = False
    evidence: ChatEvidence | None = None


@dataclass(slots=True)
class ExtractedReminder:
    minutes_before: int | None
    extra_minutes_before: list[int] = field(default_factory=list)
    is_additive: bool = False
    raw_phrase: str = ""
    confirmed: bool = False
    evidence: ChatEvidence | None = None


@dataclass(slots=True)
class ExtractedTimeDelta:
    delta_minutes: int
    raw_phrase: str = ""
    confirmed: bool = False
    evidence: ChatEvidence | None = None


@dataclass(slots=True)
class ChatExtraction:
    turns: list[ChatTurn] = field(default_factory=list)
    date_intent: ExtractedDate | None = None
    time_intent: ExtractedTime | None = None
    end_time_intent: ExtractedTime | None = None
    duration_intent: ExtractedDuration | None = None
    time_delta_intent: ExtractedTimeDelta | None = None
    location_intent: ExtractedLocation | None = None
    cancel_intent: ExtractedCancel | None = None
    reminder_intent: ExtractedReminder | None = None
    referenced_weekday: int | None = None
    referenced_time_hour: int | None = None
    topic_text: str = ""
    explicit_no_change: bool = False
    no_change_evidence: ChatEvidence | None = None
    tentative_only: bool = False
    tentative_evidence: ChatEvidence | None = None
    conflict_question: str | None = None
    conflict_evidence: list[ChatEvidence] = field(default_factory=list)
    ambiguous_time_phrase: str | None = None
    ambiguous_time_evidence: ChatEvidence | None = None
    ambiguous_timezone_phrase: str | None = None
    ambiguous_timezone_evidence: ChatEvidence | None = None
    invalid_time_range_reason: str | None = None
    invalid_time_range_evidence: ChatEvidence | None = None
    warnings: list[str] = field(default_factory=list)
