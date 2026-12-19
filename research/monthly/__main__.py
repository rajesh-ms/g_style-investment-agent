"""Operator-only monthly selection and paper accounting."""

import argparse
import os
import sys
from pathlib import Path

from ..forecast.archive import decode
from ..journal import IntegrityError, Journal, SubmissionConflict, canonical
from . import Desk, example


def _run(desk, args):
    command = args.command
    if command == "history":
        return dict(records=desk.history())
    if command == "read":
        return desk.read(args.identity)
    if command == "interrupt":
        return desk.interrupt(args.identity)
    if command == "import":
        return dict(dataset_id=desk.ingest(args.file.read_bytes()))
    if command == "demo":
        data = desk.ingest(example.dataset(args.count, args.months))
        study = desk.develop(data, example.policy(args.count, args.months))
        saved = desk.evaluate(study["id"]) if study["result"]["complete"] else study
    elif command == "develop":
        saved = desk.develop(args.dataset, decode(args.policy.read_bytes()))
    elif command == "evaluate":
        saved = desk.evaluate(args.identity)
    elif command == "register":
        saved = desk.register(args.dataset, args.cut, size=args.size, top=args.top,
                              previous=args.previous, candidate=args.candidate)
    else:
        saved = desk.settle(args.identity, args.dataset, correction=command == "correct")
    return dict(id=saved["id"], mode=saved["mode"], decision=saved["result"]["decision"],
                url=f"/?tool=monthly&record={saved['id']}")


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--db", type=Path, default=Path(os.getenv("RESEARCH_DB", ".local/research.sqlite3")))
    sub = cli.add_subparsers(dest="command", required=True)
    demo = sub.add_parser("demo")
    demo.add_argument("--count", type=int, default=12)
    demo.add_argument("--months", type=int, default=16)
    sub.add_parser("history")
    sub.add_parser("import").add_argument("file", type=Path)
    develop = sub.add_parser("develop")
    develop.add_argument("dataset")
    develop.add_argument("policy", type=Path)
    register = sub.add_parser("register")
    register.add_argument("dataset")
    register.add_argument("cut")
    register.add_argument("--size", type=int, default=500)
    register.add_argument("--top", type=int, default=50)
    register.add_argument("--previous")
    register.add_argument("--candidate")
    for name in ("evaluate", "settle", "correct", "read", "interrupt"):
        command = sub.add_parser(name)
        command.add_argument("identity")
        if name in ("settle", "correct"):
            command.add_argument("dataset")
    args = cli.parse_args(argv)
    try:
        print(canonical(_run(Desk(Journal(args.db)), args)))
    except (ValueError, OSError, IntegrityError, SubmissionConflict, LookupError, TypeError, ArithmeticError):
        print("Check monthly data, eligibility and dates. Inspect history before retrying.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
