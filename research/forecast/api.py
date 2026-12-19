"""Closed browser contract: local dataset IDs, never filenames or arbitrary tools."""

from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError

from .service import Lab


class Run(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["run"]
    dataset_id: str = Field(pattern=r"^(example|[a-f0-9]{64})$")
    cuts: list[str] = Field(min_length=1,max_length=64)


class Review(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["review"]
    parent_id: UUID
    symbol: str = Field(max_length=48)
    cut: str
    mode: Literal["none","local","copilot"]


_draft = TypeAdapter(Annotated[Run|Review,Field(discriminator="action")])


def install(router: APIRouter, journal):
    lab = Lab(journal)

    @router.get("/forecast")
    def catalog():
        return lab.catalog()

    @router.get("/forecast/{identity}")
    @router.post("/forecast/{identity}/replay")
    def read(identity: UUID):
        saved = lab.read(str(identity), report_only=True)
        if saved["action"] in ("resolve","correct"):
            # Settlement sources stay operator-only. Expose the scored cohort
            # as a read-only report without disclosing the submitted export.
            saved["request"] = dict(action=saved["action"],dataset_id=saved["dataset_id"],
                                    parent_id=saved["request"]["parent_id"],
                                    cuts=sorted({c["cut"] for c in saved["result"].get("cases",[])}))
        return saved

    def process(body, submit):
        try:
            if submit:
                key = str(UUID(body.pop("submission_id")))
                digest = body.pop("preview_digest")
            draft = _draft.validate_python(body).model_dump(mode="json")
        except (ValidationError, KeyError, ValueError, AttributeError, TypeError):
            raise HTTPException(422,"Check the forecast fields.") from None
        try:
            return lab.submit(draft, digest, key, report_only=True) if submit else lab.preview(draft)
        except (ValueError, OSError):
            raise HTTPException(409,"Review the dates, dataset and experiment status again.") from None

    @router.post("/forecast/preview")
    def preview(body: dict):
        return process(body,False)

    @router.post("/forecast",status_code=201)
    def submit(body: dict):
        return process(body,True)
