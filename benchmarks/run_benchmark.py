"""Benchmark runner comparing:
1) last_message_baseline (naive last-line extractor)
2) rules_engine (SlotMend 3-step rule pipeline)
3) ollama_local (optional local Vietnamese-capable Ollama model + Steps 2-3)

Reports exact numerator/denominator metrics required for v1.0 acceptance.
"""

from __future__ import annotations

import argparse
import json
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from slotmend.contracts import AnalyzeChatRequest, CalendarEvent, FieldKind, Proposal
from slotmend.detection.extractor import parse_chat_turns
from slotmend.detection.llm_provider import is_ollama_available
from slotmend.detection.pipeline import analyze_chat_against_calendar


@dataclass
class EngineMetrics:
    engine: str
    split: str
    total: int = 0
    wrong_event_num: int = 0
    wrong_event_den: int = 0
    wrong_field_num: int = 0
    wrong_field_den: int = 0
    timely_ask_num: int = 0
    timely_ask_den: int = 0
    sufficient_resolved_num: int = 0
    sufficient_resolved_den: int = 0
    total_latency_ms: float = 0.0
    outcome_pairs: list[tuple[str, str]] = field(default_factory=list)
    failures: list[dict[str, Any]] = field(default_factory=list)

    def _compute_outcome_scores(self) -> tuple[float, float]:
        if not self.outcome_pairs:
            return 0.0, 0.0
        correct = sum(1 for exp, got in self.outcome_pairs if exp == got)
        acc = round(correct / len(self.outcome_pairs), 4)
        labels = sorted({lbl for pair in self.outcome_pairs for lbl in pair})
        f1s: list[float] = []
        for lbl in labels:
            tp = sum(1 for exp, got in self.outcome_pairs if exp == lbl and got == lbl)
            fp = sum(1 for exp, got in self.outcome_pairs if exp != lbl and got == lbl)
            fn = sum(1 for exp, got in self.outcome_pairs if exp == lbl and got != lbl)
            prec = tp / (tp + fp) if (tp + fp) else 0.0
            rec = tp / (tp + fn) if (tp + fn) else 0.0
            f1s.append((2 * prec * rec / (prec + rec)) if (prec + rec) else 0.0)
        macro_f1 = round(sum(f1s) / len(f1s), 4) if f1s else 0.0
        return acc, macro_f1

    def as_dict(self) -> dict[str, Any]:
        avg_ms = round(self.total_latency_ms / self.total, 2) if self.total else 0.0
        acc, macro_f1 = self._compute_outcome_scores()
        return {
            "engine": self.engine,
            "split": self.split,
            "total": self.total,
            "wrong_event_selected": f"{self.wrong_event_num}/{self.wrong_event_den}",
            "wrong_field_changed": f"{self.wrong_field_num}/{self.wrong_field_den}",
            "timely_clarification": f"{self.timely_ask_num}/{self.timely_ask_den}",
            "sufficient_info_resolved": f"{self.sufficient_resolved_num}/{self.sufficient_resolved_den}",
            "outcome_accuracy": acc,
            "outcome_macro_f1": macro_f1,
            "avg_latency_ms": avg_ms,
            "human_time_vs_manual": "Chưa đo (chưa có thử nghiệm người dùng thật)",
            "failure_count": len(self.failures),
            "failures": self.failures,
        }


def run_last_message_baseline(
    req: AnalyzeChatRequest,
    events: list[CalendarEvent],
) -> Proposal:
    """Naive baseline: only looks at the LAST non-empty message line, ignoring multi-turn context."""
    turns = parse_chat_turns(req.chat_text)
    last_only = turns[-1].raw_line if turns else req.chat_text
    reduced_req = AnalyzeChatRequest(
        chat_text=last_only,
        reference_date=req.reference_date,
        timezone=req.timezone,
        engine_mode="rules",
        target_event_id=req.target_event_id,
    )
    return analyze_chat_against_calendar(reduced_req, events)


def _check_fields_match(proposal: Proposal, expected: dict[str, Any]) -> tuple[bool, list[str]]:
    reasons: list[str] = []
    change_by_field = {
        fc.field: fc for fc in proposal.field_changes if fc.kind == FieldKind.CHANGE
    }
    expected_changes: dict[str, Any] = expected.get("changed_fields", {})
    expected_kept: list[str] = expected.get("kept_fields", [])

    # Check required changed fields
    for k, exp_val in expected_changes.items():
        if k == "start_at_prefix":
            fc = change_by_field.get("start_at")
            if fc is None or not str(fc.after or "").startswith(str(exp_val)):
                reasons.append(f"start_at expected prefix {exp_val}, got {fc.after if fc else None}")
        elif k == "end_at_prefix":
            fc = change_by_field.get("end_at")
            if fc is None or not str(fc.after or "").startswith(str(exp_val)):
                reasons.append(f"end_at expected prefix {exp_val}, got {fc.after if fc else None}")
        else:
            fc = change_by_field.get(k)
            if fc is None:
                reasons.append(f"missing expected change for {k}={exp_val}")
            elif isinstance(exp_val, str):
                if str(fc.after or "").strip().lower() != exp_val.strip().lower():
                    reasons.append(f"{k} expected '{exp_val}', got '{fc.after}'")
            elif fc.after != exp_val:
                reasons.append(f"{k} expected {exp_val}, got {fc.after}")

    # Check kept fields were NOT erroneously changed
    for kf in expected_kept:
        if kf in change_by_field:
            reasons.append(f"field '{kf}' should be KEEP but was CHANGED to {change_by_field[kf].after}")

    # Check no spurious unexpected changes (allow end_at whenever start_at changed)
    allowed_fields = set(expected_changes.keys())
    if "start_at_prefix" in allowed_fields:
        allowed_fields.discard("start_at_prefix")
        allowed_fields.update({"start_at", "end_at"})
    if "end_at_prefix" in allowed_fields:
        allowed_fields.discard("end_at_prefix")
        allowed_fields.add("end_at")
    for actual_f in change_by_field:
        if actual_f not in allowed_fields:
            reasons.append(f"spurious change on field '{actual_f}' -> {change_by_field[actual_f].after}")

    return len(reasons) == 0, reasons


def evaluate_engine(
    cases: list[dict[str, Any]],
    engine_name: str,
    split: str,
) -> EngineMetrics:
    metrics = EngineMetrics(engine=engine_name, split=split)
    filtered = [c for c in cases if split == "all" or c["split"] == split]

    for case in filtered:
        metrics.total += 1
        events = [CalendarEvent.model_validate(e) for e in case["calendar_events"]]
        req = AnalyzeChatRequest(
            chat_text=case["chat_text"],
            reference_date=case["reference_date"],
            timezone=case["timezone"],
            engine_mode="ollama" if engine_name == "ollama_local" else "rules",
        )

        t0 = time.perf_counter()
        if engine_name == "last_message_baseline":
            prop = run_last_message_baseline(req, events)
        else:
            prop = analyze_chat_against_calendar(req, events)
        metrics.total_latency_ms += (time.perf_counter() - t0) * 1000.0

        exp = case["expected"]
        exp_outcome = exp["outcome"]
        exp_uid = exp["target_uid"]
        should_ask = bool(exp["should_ask"])
        sufficient_info = bool(exp["sufficient_info"])
        metrics.outcome_pairs.append((exp_outcome, prop.outcome.value))

        case_errors: list[str] = []

        # 1. Wrong event selected (denominator: all cases where engine selected a target OR expected a target)
        if exp_uid is not None or prop.target_event_uid is not None:
            metrics.wrong_event_den += 1
            if exp_uid is None and prop.outcome != "NEEDS_CLARIFICATION":
                metrics.wrong_event_num += 1
                case_errors.append(f"selected event {prop.target_event_uid} when should be None/ambiguous")
            elif exp_uid is not None and prop.target_event_uid != exp_uid:
                metrics.wrong_event_num += 1
                case_errors.append(f"wrong target uid: got {prop.target_event_uid}, expected {exp_uid}")

        # 2. Timely clarification (denominator: all cases where should_ask is True)
        if should_ask:
            metrics.timely_ask_den += 1
            if prop.outcome.value == "NEEDS_CLARIFICATION":
                metrics.timely_ask_num += 1
            else:
                case_errors.append(f"should ask clarification, got {prop.outcome.value}")

        # 3. Wrong field changed (denominator: all cases where engine proposed changes OR expected changes)
        has_actual_changes = any(fc.kind == FieldKind.CHANGE for fc in prop.field_changes)
        has_expected_changes = bool(exp.get("changed_fields"))
        if has_actual_changes or has_expected_changes:
            metrics.wrong_field_den += 1
            if should_ask and has_actual_changes:
                metrics.wrong_field_num += 1
                case_errors.append("proposed field changes on a case requiring clarification")
            elif not should_ask:
                fields_ok, f_reasons = _check_fields_match(prop, exp)
                if not fields_ok:
                    metrics.wrong_field_num += 1
                    case_errors.extend(f_reasons)

        # 4. Sufficient info resolved (denominator: all sufficient_info cases)
        if sufficient_info:
            metrics.sufficient_resolved_den += 1
            fields_ok, f_reasons = _check_fields_match(prop, exp)
            outcome_ok = prop.outcome.value == exp_outcome
            uid_ok = prop.target_event_uid == exp_uid
            if outcome_ok and uid_ok and fields_ok:
                metrics.sufficient_resolved_num += 1
            else:
                if not outcome_ok:
                    case_errors.append(f"outcome got {prop.outcome.value}, expected {exp_outcome}")
                if not fields_ok:
                    for r in f_reasons:
                        if r not in case_errors:
                            case_errors.append(r)

        if case_errors:
            metrics.failures.append(
                {
                    "id": case["id"],
                    "family_id": case["family_id"],
                    "category": case["category"],
                    "errors": case_errors,
                }
            )

    return metrics


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run SlotMend Vietnamese dialogue benchmark.")
    parser.add_argument(
        "--dataset",
        default=str(Path(__file__).parent / "dataset.json"),
        help="Path to benchmark dataset JSON",
    )
    parser.add_argument(
        "--split",
        choices=["dev", "eval", "all"],
        default="eval",
        help="Which split to evaluate (default: eval)",
    )
    parser.add_argument(
        "--include-ollama",
        action="store_true",
        help="Also evaluate local Ollama model (requires local Ollama running on 127.0.0.1:11434)",
    )
    parser.add_argument(
        "--json-out",
        default=None,
        help="Optional path to save full JSON metrics report",
    )
    args = parser.parse_args(argv)

    dataset_path = Path(args.dataset)
    if not dataset_path.exists():
        from benchmarks.dataset import save_dataset_json

        save_dataset_json(dataset_path)

    cases = json.loads(dataset_path.read_text(encoding="utf-8"))
    engines = ["last_message_baseline", "rules_engine"]
    if args.include_ollama:
        if is_ollama_available(timeout_s=2.5):
            engines.append("ollama_local")
        else:
            print("WARNING: Ollama not reachable on 127.0.0.1:11434; skipping ollama_local.")

    reports: list[dict[str, Any]] = []
    for eng in engines:
        m = evaluate_engine(cases, eng, args.split)
        d = m.as_dict()
        reports.append(d)
        print(
            f"[{d['split']}] {d['engine']:22s} | "
            f"wrong_event={d['wrong_event_selected']:6s} | "
            f"wrong_field={d['wrong_field_changed']:6s} | "
            f"timely_ask={d['timely_clarification']:6s} | "
            f"resolved={d['sufficient_info_resolved']:6s} | "
            f"acc={d['outcome_accuracy']:.3f} | "
            f"f1={d['outcome_macro_f1']:.3f} | "
            f"avg_ms={d['avg_latency_ms']}"
        )

    if args.json_out:
        Path(args.json_out).write_text(
            json.dumps(reports, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
