"""Regression tests for Improvement #6: multi-timezone conversion, time ranges, duration, online platforms, v3_hard."""

from __future__ import annotations

from pathlib import Path

from benchmarks.dataset_v3_multitz import build_v3_multitz_cases
from benchmarks.run_benchmark import evaluate_engine
from fastapi.testclient import TestClient

from slotmend.api.app import create_app


def test_cross_timezone_jst_to_vn_and_cross_midnight(tmp_path: Path) -> None:
    client = TestClient(create_app(db_path=str(tmp_path / "slotmend.db")))
    client.post("/api/calendar/load-demo")

    # 19:00 JST (UTC+9) -> 17:00 Asia/Ho_Chi_Minh (UTC+7)
    p1 = client.post(
        "/api/proposals/analyze",
        json={
            "chat_text": "Minh: Ăn tối nhóm sản phẩm chốt dời sang 19h giờ Nhật nhé.",
            "reference_date": "2026-12-15",
            "timezone": "Asia/Ho_Chi_Minh",
        },
    ).json()
    assert p1["outcome"] == "PROPOSE_UPDATE"
    by_f = {fc["field"]: fc for fc in p1["field_changes"]}
    assert by_f["start_at"]["after"].startswith("2026-12-18T17:00:00+07:00")
    assert "Asia/Tokyo" in by_f["start_at"]["reason"]

    # Ambiguous US timezone MUST ask clarification
    p_amb = client.post(
        "/api/proposals/analyze",
        json={
            "chat_text": "Minh: Ăn tối nhóm sản phẩm chốt dời sang 9h sáng giờ Mỹ nhé.",
            "reference_date": "2026-12-15",
            "timezone": "Asia/Ho_Chi_Minh",
        },
    ).json()
    assert p_amb["outcome"] == "NEEDS_CLARIFICATION"
    assert "AMBIGUOUS_TIMEZONE" in p_amb["clarification_reasons"]


def test_explicit_time_range_and_duration_and_invalid_range_guard(tmp_path: Path) -> None:
    client = TestClient(create_app(db_path=str(tmp_path / "slotmend.db")))
    client.post("/api/calendar/load-demo")

    # Range 19h–20h30 updates both start_at and end_at
    p_range = client.post(
        "/api/proposals/analyze",
        json={
            "chat_text": "Lan: Họp rà soát giao diện chốt đổi sang 15:00–16:45 nhé.",
            "reference_date": "2026-12-15",
            "timezone": "Asia/Ho_Chi_Minh",
        },
    ).json()
    assert p_range["outcome"] == "PROPOSE_UPDATE"
    by_f = {fc["field"]: fc for fc in p_range["field_changes"]}
    assert by_f["start_at"]["after"].startswith("2026-12-17T15:00:00")
    assert by_f["end_at"]["after"].startswith("2026-12-17T16:45:00")

    # Inverted range 18:00–16:00 MUST ask clarification
    p_inv = client.post(
        "/api/proposals/analyze",
        json={
            "chat_text": "Lan: Họp rà soát giao diện chốt đổi sang 18:00–16:00 nhé.",
            "reference_date": "2026-12-15",
            "timezone": "Asia/Ho_Chi_Minh",
        },
    ).json()
    assert p_inv["outcome"] == "NEEDS_CLARIFICATION"
    assert "INVALID_TIME_RANGE" in p_inv["clarification_reasons"]


def test_v3_multitz_benchmark_regression_gate() -> None:
    cases = build_v3_multitz_cases()
    assert len(cases) == 24
    res = evaluate_engine(cases, "rules_engine", "all")
    assert res.wrong_event_num == 0
    assert res.wrong_field_num == 0
    assert res.timely_ask_num == res.timely_ask_den
    assert res.sufficient_resolved_num == res.sufficient_resolved_den
