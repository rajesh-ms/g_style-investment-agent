import json
from datetime import datetime
from pathlib import Path

import pytest

from research.attribution import resolve_review
from research.filings import FilingArchive, import_set
from research.filings.documents import InvalidEvidence
from research.journal import Journal


FILINGS = Path(__file__).parents[1] / "fixtures/filings"
PEERS = [
    ("example-02", "EXAMPLE-02", "9999999902", (100, 10, 125, 15), "10.0", "12.0", "2.0"),
    ("example-03", "EXAMPLE-03", "9999999903", (150, 12, 200, 22), "8.0", "11.0", "3.0"),
    ("example-04", "EXAMPLE-04", "9999999904", (250, 30, 300, 27), "12.0", "9.0", "-3.0"),
]


def import_peers(archive):
    for set_id, *_ in PEERS:
        assert import_set(FILINGS / set_id / "manifest.json", archive) == set_id
    return FilingArchive(archive)


def test_aligned_peers_replay_independent_margins(archive, tmp_path):
    peers = import_peers(archive)
    journal = Journal(tmp_path / "runs.sqlite3", peers)
    cutoff = datetime.fromisoformat("2025-05-03T05:00:00Z")
    for set_id, issuer, cik, amounts_millions, first, second, change in PEERS:
        run = journal.create_filing(set_id, cutoff)
        replay = journal.read(run["run_id"], replay=True)
        filing = replay["filing"]
        assert replay["replay_status"] == "matched"
        assert (filing["set_id"], filing["issuer"], filing["cik"]) == (set_id, issuer, cik)
        assert filing["periods"] == ["2023-12-31", "2024-12-31"]
        assert [(doc["accession"], doc["available_at"]) for doc in filing["documents"]] == [
            (f"{cik}-24-000001", "2024-02-16T05:00:00Z"),
            (f"{cik}-25-000001", "2025-02-15T05:00:00Z"),
            (f"{cik}-25-000002", "2025-05-03T05:00:00Z"),
        ]
        event, = filing["events"]
        assert (event["original"], event["scope"]) == (f"{cik}-25-000001", "non_financial")
        assert replay["answer"]["status"] == "verified"
        assert replay["answer"]["metrics"] == {
            "fy1_pct": first, "fy2_pct": second, "delta_pp": change,
        }
        revenue1, income1, revenue2, income2 = amounts_millions
        assert {(row["accession"], row["field"]): int(row["value"])
                for row in replay["inputs"]} == {
            (f"{cik}-24-000001", "revenue"): revenue1 * 1_000_000,
            (f"{cik}-24-000001", "operating_income"): income1 * 1_000_000,
            (f"{cik}-25-000001", "revenue"): revenue2 * 1_000_000,
            (f"{cik}-25-000001", "operating_income"): income2 * 1_000_000,
        }
        review = json.loads((FILINGS / set_id / "review.json").read_text("utf-8"))
        assert resolve_review(peers, replay, review)["accession"] == f"{cik}-25-000001"


def test_import_refuses_another_issuers_rehashed_instance(manifest, revise, archive):
    original = (manifest.parent / "second.xml").read_text("utf-8")
    peer = (FILINGS / "example-04/second.xml").read_text("utf-8")
    revise("second.xml", original, peer)
    with pytest.raises(InvalidEvidence):
        import_set(manifest, archive)


def test_replayed_peer_refuses_another_issuers_review(archive, tmp_path):
    peers = import_peers(archive)
    journal = Journal(tmp_path / "runs.sqlite3", peers)
    run = journal.create_filing("example-03", datetime.fromisoformat("2025-02-15T05:00:00Z"))
    replay = journal.read(run["run_id"], replay=True)
    assert replay["answer"]["status"] == "verified"
    review = json.loads((FILINGS / "example-02/review.json").read_text("utf-8"))
    with pytest.raises(InvalidEvidence):
        resolve_review(peers, replay, review)
