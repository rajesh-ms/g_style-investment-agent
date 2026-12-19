"""Release authority is local to the OS account controlling the journal."""

import argparse
from dataclasses import dataclass
from pathlib import Path

from fastapi import APIRouter, HTTPException

from . import followup, lab
from .filings import FilingArchive
from .journal import Journal
from .studies import StudyBook, fingerprint


@dataclass(frozen=True)
class Result:
    status_code: int
    message: str


def adjudicate(book: StudyBook, identity: str, finding: str, ref: str, reason: str) -> Result:
    try:
        with lab.transaction(book.journal, write=True) as log:
            report = log.find("feedback", identity)
            study = lab.checked_study(book, report["data"]["study_id"])
            receipt = lab.reviewed_receipt(log, report, study)
            lab.require(receipt["finding"] == "pending", "This report already has an owner review.")
            lab.require(finding in {"confirmed", "not_supported", "unresolved"}
                        and ref in receipt["claim"]["refs"] and 0 < len(reason.strip()) <= 1000,
                        "Use a cited reference, a finding and an evidence-based reason.")
            decision = {"receipt_id": identity, "ref": ref, "reason": reason.strip(), "finding": finding}
            if receipt["claim"]["kind"] == "isolated_draft":
                decision["draft_digest"] = fingerprint(receipt["claim"])
            log.append("adjudicated", decision)
        return Result(200, "Recorded owner finding. No release decision.")
    except (HTTPException, LookupError):
        return Result(409, "Check the receipt, evidence and prior owner finding.")


def command(book: StudyBook, action: str, digest: str) -> Result:
    """Compare-and-append under the same SQLite writer lock, including across processes."""
    try:
        with lab.transaction(book.journal, write=True) as log:
            for lock in log.events:
                if lock["kind"] != "candidate":
                    continue
                review = lab.review(log, lock)
                key = "rollback_digest" if action == "rollback" else "review_digest"
                if not digest or review.get(key) != digest:
                    continue
                allowed = {"pending": {"approve", "reject", "revise"},
                           "approved": {"activate"}, "active": {"rollback"}}
                lab.require(action in allowed.get(review["status"], set()))
                if action != "rollback":
                    lab.check_source(book, log, review["receipt_id"])
                log.append(action, {"candidate_id": review["candidate_id"], "digest": digest})
                return Result(200, f"Recorded owner action: {action}.")
    except (HTTPException, LookupError):
        return Result(409, "Review or evidence changed. No action recorded.")
    return Result(409, "No matching owner review.")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", required=True, type=Path)
    parser.add_argument("--archive", type=Path)
    commands = parser.add_subparsers(dest="action", required=True)
    for action in ("approve", "reject", "revise", "activate", "rollback"):
        commands.add_parser(action).add_argument("digest")
    judge = commands.add_parser("adjudicate")
    judge.add_argument("receipt")
    judge.add_argument("finding", choices=["confirmed", "not_supported", "unresolved"])
    judge.add_argument("--ref", required=True)
    judge.add_argument("--reason", required=True)
    args = parser.parse_args(argv)
    if not args.db.is_file():
        parser.error("Specify the existing journal for the reviewed study.")
    archive = FilingArchive(args.archive) if args.archive is not None else None
    book = StudyBook(Journal(args.db, archive))
    # Register offline replay only. No server is started or exposed.
    followup.install(APIRouter(), book, args.db.parent)
    if args.action == "adjudicate":
        result = adjudicate(book, args.receipt, args.finding, args.ref, args.reason)
    else:
        result = command(book, args.action, args.digest)
    print(result.message)
    return int(result.status_code != 200)


if __name__ == "__main__":
    raise SystemExit(main())
