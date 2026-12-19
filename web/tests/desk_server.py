"""Playwright-only ASGI dispatcher. Production never selects a DB from a request."""

import re
from functools import lru_cache
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import Response

from research.api import create_app

WEB = Path(__file__).resolve().parents[1]
FIXTURES = WEB.parent / "fixtures"
health = FastAPI()


@lru_cache(maxsize=8)
def isolated(folder):
    return create_app(
        folder / "research.sqlite3", FIXTURES / "example-01.json",
        archive_root=folder / "archive", filing_set_id="example-02",
        market_root=folder / "archive", reviews=FIXTURES / "filings",
        comparison_sets=("example-02", "example-03", "example-04"),
    )


async def app(scope, receive, send):
    if scope["type"] != "http" or scope["path"] == "/openapi.json":
        return await health(scope, receive, send)
    identity = Request(scope).cookies.get("test_journal", "")
    if re.fullmatch("[a-f0-9]{32}", identity):
        folder = WEB / "test-results" / identity
        if (folder / "archive").is_dir():
            return await isolated(folder)(scope, receive, send)
    return await Response(status_code=404)(scope, receive, send)
