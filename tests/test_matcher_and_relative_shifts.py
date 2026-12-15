"""Regression tests for Improvement 1: matcher lexical guard, relative time shifts, unaccented Vietnamese."""

from __future__ import annotations

from pathlib import Path

from benchmarks.dataset_v2_hard import build_hard_v2_cases
from benchmarks.run_benchmark import evaluate_engine
from fastapi.testclient import TestClient

from slotmend.api.app import create_app


def test_matcher_lexical_guard_prevents_false_match_on_same_weekday_and_hour(tmp_path: Path) -> None:
    client = TestClient(create_app(db_path=str(tmp_path / "slotmend.db")))
    client.post("/api/calendar/load-demo")

    # Demo has Friday 19:00 "Ăn tối nhóm sản phẩm"; chat talks about an UNRELATED Friday 19:00 concert
    prop = client.post(
        "/api/proposals/analyze",
        json={
            "chat_text": "Hòa: Tối thứ Sáu lúc 19:00 đi xem hòa nhạc ngoài trời nha.",
            "reference_date": "2026-12-15",
            "timezone": "Asia/Ho_Chi_Minh",
        },
    ).json()
    assert prop["outcome"] == "NEEDS_CLARIFICATION"
    assert prop["target_event_uid"] is None
    assert "EVENT_NOT_FOUND" in prop["clarification_reasons"]


def test_relative_time_shift_delay_and_earlier_preserve_duration(tmp_path: Path) -> None:
    client = TestClient(create_app(db_path=str(tmp_path / "slotmend.db")))
    client.post("/api/calendar/load-demo")

    # Delay by 30 minutes (14:00 -> 14:30, end 15:30 -> 16:00)
    p1 = client.post(
        "/api/proposals/analyze",
        json={
            "chat_text": "Lan: Họp rà soát giao diện chốt lùi lại 30 phút nhé.",
            "reference_date": "2026-12-15",
            "timezone": "Asia/Ho_Chi_Minh",
        },
    ).json()
    assert p1["outcome"] == "PROPOSE_UPDATE"
    by_f1 = {fc["field"]: fc for fc in p1["field_changes"]}
    assert by_f1["start_at"]["after"].startswith("2026-12-17T14:30:00")
    assert by_f1["end_at"]["after"].startswith("2026-12-17T16:00:00")

    # Earlier by 1 hour (19:00 -> 18:00, end 21:00 -> 20:00)
    p2 = client.post(
        "/api/proposals/analyze",
        json={
            "chat_text": "Minh: Ăn tối nhóm sản phẩm đẩy sớm hơn 1 tiếng nha.",
            "reference_date": "2026-12-15",
            "timezone": "Asia/Ho_Chi_Minh",
        },
    ).json()
    assert p2["outcome"] == "PROPOSE_UPDATE"
    by_f2 = {fc["field"]: fc for fc in p2["field_changes"]}
    assert by_f2["start_at"]["after"].startswith("2026-12-18T18:00:00")
    assert by_f2["end_at"]["after"].startswith("2026-12-18T20:00:00")


def test_unaccented_vietnamese_mobile_chat(tmp_path: Path) -> None:
    client = TestClient(create_app(db_path=str(tmp_path / "slotmend.db")))
    client.post("/api/calendar/load-demo")

    prop = client.post(
        "/api/proposals/analyze",
        json={
            "chat_text": "Minh: An toi nhom san pham giu 19h nhe, chot doi sang Quan Bep Xanh nha.",
            "reference_date": "2026-12-15",
            "timezone": "Asia/Ho_Chi_Minh",
        },
    ).json()
    assert prop["outcome"] == "PROPOSE_UPDATE"
    by_f = {fc["field"]: fc for fc in prop["field_changes"]}
    assert by_f["start_at"]["kind"] == "KEEP"
    assert by_f["location"]["kind"] == "CHANGE"
    assert by_f["location"]["after"] == "Quan Bep Xanh"


def test_v2_hard_benchmark_regression_gate() -> None:
    cases = build_hard_v2_cases()
    assert len(cases) == 18
    res = evaluate_engine(cases, "rules_engine", "all")
    assert res.wrong_event_num == 0
    assert res.wrong_field_num == 0
    assert res.timely_ask_num == res.timely_ask_den
    assert res.sufficient_resolved_num == res.sufficient_resolved_den
