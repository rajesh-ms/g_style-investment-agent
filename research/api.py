"""Loopback HTTP interface for the synthetic demo."""

import os
from datetime import datetime
from pathlib import Path
from typing import Annotated, Literal
from uuid import UUID

from fastapi import FastAPI, HTTPException, Response
from pydantic import AwareDatetime, BaseModel, ConfigDict, StringConstraints, field_validator

from .journal import IntegrityError, Journal, SubmissionConflict


ROOT = Path(__file__).resolve().parents[1]


class Feedback(BaseModel):
    model_config = ConfigDict(extra="forbid")
    submission_id: UUID
    category: Literal["incorrect_fact", "missing_evidence", "presentation"]
    note: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]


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

    @app.get("/runs/{run_id}/feedback")
    def list_feedback(run_id: str):
        try:
            return journal.receipts(run_id)
        except LookupError:
            raise HTTPException(404, "Run not found") from None

    @app.post("/runs/{run_id}/feedback", status_code=201)
    def report_issue(run_id: str, feedback: Feedback, response: Response):
        try:
            receipt, created = journal.submit(
                run_id, str(feedback.submission_id), feedback.category, feedback.note
            )
        except LookupError:
            raise HTTPException(404, "Run not found") from None
        except SubmissionConflict:
            raise HTTPException(409, "Submission ID already used for different feedback") from None
        if not created:
            response.status_code = 200
        return receipt

    return app


app = create_app(
    ROOT / os.environ.get("RESEARCH_DB", ".local/research.sqlite3"),
    ROOT / "fixtures/example-01.json",
)
