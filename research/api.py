"""Loopback HTTP interface for synthetic and locally archived research."""

import os
from datetime import datetime
from pathlib import Path
from typing import Annotated, Literal
from uuid import UUID

from fastapi import FastAPI, HTTPException, Request, Response
from pydantic import AwareDatetime, BaseModel, ConfigDict, StringConstraints, field_validator
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import desk
from .filings import FilingArchive, InvalidSet
from .filings.models import SET_ID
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
    filing_set_id: Annotated[str, StringConstraints(pattern=SET_ID)] | None = None

    @field_validator("filing_set_id", mode="before")
    @classmethod
    def explicit_selection(cls, value: object) -> object:
        if value is None:
            raise ValueError("Omit the set ID for synthetic research")
        return value

    @field_validator("decision_at", mode="before")
    @classmethod
    def iso_timestamp(cls, value: object) -> datetime:
        if not isinstance(value, str):
            raise ValueError("Expected an ISO timestamp")
        return datetime.fromisoformat(value)


def create_app(db_path: Path, source_path: Path, *, archive_root: Path | None = None,
               filing_set_id: str | None = None, reviews: Path = ROOT / "fixtures/filings",
               comparison_sets: tuple[str, ...] = (), market_root: Path | None = None) -> FastAPI:
    app = FastAPI(title="Local research")

    @app.middleware("http")
    async def check_origin(request: Request, call_next):
        if len(request.headers.getlist("host")) != 1:
            return Response(status_code=400)
        if request.method not in {"GET", "HEAD", "OPTIONS"}:
            origins = request.headers.getlist("origin")
            expected = f"{request.url.scheme}://{request.headers['host'].lower()}"
            if ((origins and origins != [expected])
                    or request.headers.get("sec-fetch-site", "same-origin") != "same-origin"):
                return Response(status_code=403)
        return await call_next(request)

    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost", "[::1]"],
                       www_redirect=False)
    archive = FilingArchive(archive_root) if archive_root else None
    journal = Journal(db_path, archive)
    desk.install(app, journal, reviews, comparison_sets, market_root or db_path.parent / "prices")

    @app.get("/filing-sets")
    def catalog():
        if not filing_set_id or archive is None:
            return []
        try:
            reviewed = archive.load(filing_set_id)
        except InvalidSet:
            raise HTTPException(409, "Configured archive is unavailable") from None
        return [{"set_id": reviewed.set_id, "issuer": reviewed.issuer, "periods": reviewed.periods}]

    @app.post("/runs", status_code=201)
    def create_run(question: Question):
        if question.filing_set_id is not None:
            if archive is None or question.filing_set_id != filing_set_id:
                raise HTTPException(404, "Filing set not available")
            try:
                return journal.create_filing(question.filing_set_id, question.decision_at)
            except InvalidSet:
                raise HTTPException(409, "Filing evidence could not be verified.") from None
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
    archive_root=ROOT / os.environ.get("RESEARCH_ARCHIVE", ".local/filings"),
    filing_set_id=os.environ.get("RESEARCH_FILING_SET"),
    reviews=ROOT / os.environ.get("RESEARCH_REVIEWS", "fixtures/filings"),
    comparison_sets=tuple(s.strip() for s in os.environ.get("RESEARCH_COMPARISON_SETS", "").split(",")
                          if s.strip()),
    market_root=ROOT / os.environ.get("RESEARCH_MARKET", ".local/prices"),
)
