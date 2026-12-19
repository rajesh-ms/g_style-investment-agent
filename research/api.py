"""Loopback HTTP interface for the synthetic demo."""

import os
from datetime import datetime
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException
from pydantic import AwareDatetime, BaseModel, ConfigDict, field_validator

from .journal import IntegrityError, Journal


ROOT = Path(__file__).resolve().parents[1]


class Question(BaseModel):
    model_config = ConfigDict(extra="forbid")
    intent: Literal["margin_change"]
    decision_at: AwareDatetime

    @field_validator("decision_at", mode="before")
    @classmethod
    def iso_timestamp(cls, value: object) -> datetime:
        if not isinstance(value, str):
            raise ValueError("Expected an ISO timestamp")
        return datetime.fromisoformat(value)


def create_app(db_path: Path, source_path: Path) -> FastAPI:
    app = FastAPI(title="Synthetic research")
    journal = Journal(db_path)

    @app.post("/runs", status_code=201)
    def create_run(question: Question):
        return journal.create(source_path, question.decision_at)

    def open_run(run_id: str, *, replay: bool = False):
        try:
            return journal.read(run_id, replay=replay)
        except LookupError:
            raise HTTPException(404, "Run not found") from None
        except IntegrityError:
            raise HTTPException(409, "Replay could not be verified.") from None

    @app.get("/runs/{run_id}")
    def get_run(run_id: str):
        return open_run(run_id)

    @app.post("/runs/{run_id}/replay")
    def show_calculation(run_id: str):
        return open_run(run_id, replay=True)

    return app


app = create_app(
    ROOT / os.environ.get("RESEARCH_DB", ".local/research.sqlite3"),
    ROOT / "fixtures/example-01.json",
)
