"""Local-only research desk routes, kept separate from legacy run serialization."""

from pathlib import Path

from fastapi import APIRouter, FastAPI
from fastapi.responses import JSONResponse

from . import comparison, followup, lab, market, valuation
from .journal import IntegrityError, Journal, SubmissionConflict
from .studies import StudyBook


def install(app: FastAPI, journal: Journal, reviews: Path, comparison_sets: tuple[str, ...], market_root: Path):
    book = StudyBook(journal)
    router = APIRouter(prefix="/desk")

    @app.exception_handler(IntegrityError)
    async def integrity(_, exc):
        return JSONResponse({"detail": "Evidence could not be verified."}, status_code=409)

    @app.exception_handler(SubmissionConflict)
    async def conflict(_, exc):
        return JSONResponse({"detail": "Submission already used."}, status_code=409)

    @app.exception_handler(LookupError)
    async def missing(_, exc):
        return JSONResponse({"detail": "Research record not found."}, status_code=404)

    @router.get("/studies/{study_id}")
    @router.post("/studies/{study_id}/replay")
    def read(study_id: str):
        return book.read(study_id)

    followup.install(router, book, reviews)
    lab.install(router, book)
    comparison.install(router, book, comparison_sets)
    market.install(router, market_root)
    valuation.install(router, book, market_root)
    app.include_router(router)
