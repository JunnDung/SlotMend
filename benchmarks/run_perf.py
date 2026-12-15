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


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        client = TestClient(create_app(db_path=str(Path(tmp) / "perf.db")))
        client.post("/api/calendar/load-demo")

        chat = (
            "Minh: Tối thứ Sáu ăn tối nhóm sản phẩm hay là dời sang 20:00 được không?\n"
            "Lan: Thôi giữ 19h đi nhưng đổi sang Quán Bếp Xanh nhé.\n"
            "Minh: Ok chốt giữ 19h, đổi sang Quán Bếp Xanh nha. Nhớ rời nhà trước 30 phút."
        )

        analyze_ms: list[float] = []
        for _ in range(50):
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
            analyze_ms.append((time.perf_counter() - t0) * 1000.0)

        export_ms: list[float] = []
        for _ in range(50):
            t0 = time.perf_counter()
            r = client.get("/api/calendar/export")
            assert r.status_code == 200
            export_ms.append((time.perf_counter() - t0) * 1000.0)

        print(
            f"analyze (n=50): p50={_percentile(analyze_ms, 50)}ms "
            f"p95={_percentile(analyze_ms, 95)}ms p99={_percentile(analyze_ms, 99)}ms "
            f"mean={statistics.mean(analyze_ms):.2f}ms"
        )
        print(
            f"export  (n=50): p50={_percentile(export_ms, 50)}ms "
            f"p95={_percentile(export_ms, 95)}ms p99={_percentile(export_ms, 99)}ms "
            f"mean={statistics.mean(export_ms):.2f}ms"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
