# Architectural Decision Records (ADR) — SlotMend v1.0

## ADR-001: Local-first Python FastAPI + SQLite + Zero-Build Web UI
- **Status:** Accepted (M0)
- **Context:** SlotMend is a local-only personal calendar utility targeting Windows and CI reproducibility without heavy cloud dependencies or dashboard bloat.
- **Decision:**
  - Backend: Python 3.11+ with FastAPI + Uvicorn bound strictly to `127.0.0.1`.
  - Storage: Local SQLite (`sqlite3`, WAL mode, foreign keys, atomic transactions) inside a configurable local data directory (`SLOTMEND_DATA_DIR`, defaulting to `./data/slotmend.db`).
  - Frontend: Single-page semantic HTML5 + CSS + vanilla ES modules served directly by FastAPI.
- **Consequences:** Fast clean checkout startup on Windows and Linux CI, minimal dependencies, auditable licenses, full keyboard/screen-reader accessibility without frontend bundler fragility.

## ADR-002: Identity Preservation, Non-Destructive Import, and iCalendar/iTIP Lessons
- **Status:** Accepted (M0)
- **Context:** Reviewed RFC 5546 (iTIP), SnapCal (offline privacy-first), and Selko (calm review queue).
- **Decision:**
  - Preserve `UID` as the stable event identity across re-imports and `.ics` copy exports.
  - Increment `SEQUENCE` monotonically on user-approved updates and cancellations (`STATUS:CANCELLED`).
  - Explicitly separate `UNSUPPORTED` items (e.g., recurring `RRULE`/`RDATE` events — imported read-only and blocked from mutation) from `MALFORMED` items (reported with diagnostic code, never silently dropped).
  - Never overwrite the source `.ics` file. Export generates a separate copy with a clear duplicate-import warning.

## ADR-003: Three-Way Merge, Optimistic Concurrency, and Safe Undo
- **Status:** Accepted (M0)
- **Context:** Users may edit an event while reviewing a chat proposal, or paste the same chat multiple times.
- **Decision:**
  - Every `CalendarEvent` carries a monotonic integer `version`.
  - Every `Proposal` records `base_version`, `base_snapshot`, and a deterministic `proposal_fingerprint`.
  - On Apply:
    1. If `proposal_fingerprint` was already applied to this target event with identical changes -> return `ALREADY_APPLIED` idempotently (zero duplicate events or duplicate revisions).
    2. Compare `base_snapshot` vs `current_event` vs `proposed` per approved field:
       - If no fields diverged -> apply atomically and record a revision.
       - If only **different** fields changed concurrently -> return `MERGE_REQUIRED` with merged preview; once user confirms (`confirm_merge=True`), apply merged state without losing the user's concurrent edit.
       - If the **same** field changed concurrently -> return `CONFLICT_STOPPED` and refuse to overwrite.
  - On Undo:
    - Compare current event fields against the revision's `after_snapshot` before restoring `before_snapshot`. If a newer edit modified any field that undo would revert, stop safely (`CONFLICT_STOPPED`) instead of silently overwriting newer data.

## ADR-004: Three-Step Detection Pipeline & Grounded Optional Local AI
- **Status:** Accepted (M0)
- **Context:** Chat messages contain polls, negations, abbreviations, and ambiguities ("7 giờ" without AM/PM, relative weekdays, old messages).
- **Decision:**
  - Pipeline is strictly partitioned into:
    1. **Extractor** (`detection/extractor.py`): Parses turns, classifies confirmed vs tentative/question vs negation, extracts structured field intents + verbatim chat evidence quotes.
    2. **Matcher** (`detection/matcher.py`): Ranks candidate events in the working calendar; blocks recurring events; asks for clarification on ambiguous matches or missing matches (never auto-creates events).
    3. **Validator** (`detection/validator.py`): Resolves dates from explicit anchor date + timezone, checks `CHANGE` / `KEEP` / `ASK`, checks overlaps with other calendar events (warn-only), computes `proposal_fingerprint`.
  - Optional local AI (M2, local Ollama on `127.0.0.1:11434`) may only participate in Step 1 (structured extraction with verbatim quote grounding) and is NEVER allowed to mutate calendar state. It only becomes default if offline evaluation on the held-out scenario-family benchmark shows measurable improvement over the rule baseline.

## ADR-005: Strict Privacy Logging Policy
- **Status:** Accepted (M0)
- **Decision:** Application logs record only HTTP status, route template, latency, counts, and opaque internal IDs/codes. Raw chat text, event summaries, locations, notes, participant names, and user filesystem paths are never logged.
