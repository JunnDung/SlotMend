"""FastAPI application for SlotMend (M0 scaffold -> full implementation in M1-M3)."""

from __future__ import annotations

from fastapi import FastAPI, HTTPException

from slotmend import __version__
from slotmend.contracts import (
    AnalyzeChatRequest,
    ApplyProposalRequest,
    EngineMode,
    HealthResponse,
)


def create_app(db_path: str | None = None) -> FastAPI:
    app = FastAPI(
        title="SlotMend",
        version=__version__,
        description="Plans change. Your calendar should keep up.",
    )
    app.state.db_path = db_path

    @app.get("/api/health", response_model=HealthResponse)
    def health() -> HealthResponse:
        return HealthResponse(
            status="ok",
            version=__version__,
            local_only=True,
            ollama_available=False,
            default_engine=EngineMode.RULES,
        )

    @app.post("/api/calendar/import")
    def import_calendar() -> dict[str, str]:
        raise HTTPException(status_code=501, detail="Calendar import pending M1 implementation")

    @app.get("/api/events")
    def list_events() -> dict[str, str]:
        raise HTTPException(status_code=501, detail="Event listing pending M1 implementation")

    @app.post("/api/proposals/analyze")
    def analyze_chat(_req: AnalyzeChatRequest) -> dict[str, str]:
        raise HTTPException(status_code=501, detail="Chat analysis pending M1 implementation")

    @app.post("/api/proposals/apply")
    def apply_proposal(_req: ApplyProposalRequest) -> dict[str, str]:
        raise HTTPException(status_code=501, detail="Proposal apply pending M1 implementation")

    return app


app = create_app()
