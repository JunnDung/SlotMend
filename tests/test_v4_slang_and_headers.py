"""Regression tests for Improvement #10: v4 teencode, slang, typos, chat export timestamps, 4-turn threads."""

from __future__ import annotations

from pathlib import Path

from benchmarks.dataset_v4_slang import build_v4_slang_cases
from benchmarks.run_benchmark import evaluate_engine
from fastapi.testclient import TestClient

from slotmend.api.app import create_app


def test_chat_export_timestamps_in_headers_never_leak_into_event_time(tmp_path: Path) -> None:
    client = TestClient(create_app(db_path=str(tmp_path / "slotmend.db")))
    client.post("/api/calendar/load-demo")

    prop = client.post(
        "/api/proposals/analyze",
        json={
            "chat_text": "An (19:02): Ăn tối nhóm sản phẩm chốt đổi sang Quán Bến Sông nhé.",
            "reference_date": "2026-12-15",
            "timezone": "Asia/Ho_Chi_Minh",
        },
    ).json()
    assert prop["outcome"] == "PROPOSE_UPDATE"
    by_f = {fc["field"]: fc for fc in prop["field_changes"]}
    assert by_f["start_at"]["kind"] == "KEEP"
    assert by_f["location"]["after"] == "Quán Bến Sông"


def test_four_turn_interleaved_reject_and_counter_with_okla(tmp_path: Path) -> None:
    client = TestClient(create_app(db_path=str(tmp_path / "slotmend.db")))
    client.post("/api/calendar/load-demo")

    chat = (
        "An: Ăn tối nhóm sản phẩm hay đổi sang 20h nhé?\n"
        "Bình: 20h mình kẹt rồi mn ơi.\n"
        "Chi: Vậy giữ 19h đi, đổi sang Quán Sân Thượng nhé.\n"
        "An: okla chốt"
    )
    prop = client.post(
        "/api/proposals/analyze",
        json={
            "chat_text": chat,
            "reference_date": "2026-12-15",
            "timezone": "Asia/Ho_Chi_Minh",
        },
    ).json()
    assert prop["outcome"] == "PROPOSE_UPDATE"
    by_f = {fc["field"]: fc for fc in prop["field_changes"]}
    assert by_f["start_at"]["kind"] == "KEEP"
    assert by_f["location"]["after"] == "Quán Sân Thượng"


def test_v4_slang_benchmark_regression_gate() -> None:
    cases = build_v4_slang_cases()
    assert len(cases) == 24
    res = evaluate_engine(cases, "rules_engine", "all")
    assert res.wrong_event_num == 0
    assert res.wrong_field_num == 0
    assert res.timely_ask_num == res.timely_ask_den
    assert res.sufficient_resolved_num == res.sufficient_resolved_den
