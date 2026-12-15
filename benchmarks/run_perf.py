"""Local performance micro-benchmark measuring p50/p95/p99 latencies of core SlotMend operations."""

from __future__ import annotations

import statistics
import tempfile
import time
from pathlib import Path

from fastapi.testclient import TestClient

from slotmend.api.app import create_app


def _percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = min(len(ordered) - 1, int(round((pct / 100.0) * (len(ordered) - 1))))
    return round(ordered[idx], 2)


def _fmt(name: str, vals: list[float]) -> str:
    return (
        f"{name:12s} (n={len(vals):3d}): "
        f"p50={_percentile(vals, 50):6.2f}ms  "
        f"p95={_percentile(vals, 95):6.2f}ms  "
        f"p99={_percentile(vals, 99):6.2f}ms  "
        f"mean={statistics.mean(vals):6.2f}ms"
    )


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        app = create_app(db_path=str(Path(tmp) / "perf.db"))
        with TestClient(app) as client:
            client.post("/api/calendar/load-demo")

            chat = (
                "Minh: Tối thứ Sáu ăn tối nhóm sản phẩm hay là dời sang 20:00 được không?\n"
                "Lan: Thôi giữ 19h đi nhưng đổi sang Quán Bếp Xanh nhé.\n"
                "Minh: Ok chốt giữ 19h, đổi sang Quán Bếp Xanh nha. Nhớ rời nhà trước 30 phút."
            )

            list_ms: list[float] = []
            for _ in range(100):
                t0 = time.perf_counter()
                r = client.get("/api/events")
                assert r.status_code == 200
                list_ms.append((time.perf_counter() - t0) * 1000.0)

            analyze_ms: list[float] = []
            last_prop_id = ""
            for _ in range(100):
                t0 = time.perf_counter()
                r = client.post(
                    "/api/proposals/analyze",
                    json={
                        "chat_text": chat,
                        "reference_date": "2026-12-15",
                        "timezone": "Asia/Ho_Chi_Minh",
                    },
                )
                assert r.status_code == 200
                last_prop_id = r.json()["proposal_id"]
                analyze_ms.append((time.perf_counter() - t0) * 1000.0)

            apply_undo_ms: list[float] = []
            for _ in range(50):
                t0 = time.perf_counter()
                r1 = client.post("/api/proposals/apply", json={"proposal_id": last_prop_id})
                assert r1.status_code == 200 and r1.json()["status"] == "APPLIED"
                r2 = client.post("/api/revisions/undo", json={})
                assert r2.status_code == 200 and r2.json()["status"] == "UNDONE"
                apply_undo_ms.append((time.perf_counter() - t0) * 1000.0)

            export_ms: list[float] = []
            for _ in range(100):
                t0 = time.perf_counter()
                r = client.get("/api/calendar/export")
                assert r.status_code == 200
                export_ms.append((time.perf_counter() - t0) * 1000.0)

            print(_fmt("list_events", list_ms))
            print(_fmt("analyze", analyze_ms))
            print(_fmt("apply+undo", apply_undo_ms))
            print(_fmt("export", export_ms))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
