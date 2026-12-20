"""Operator commands for Forecast Lab. Inputs are local JSON, never executable."""

import argparse
import os
import sys
from pathlib import Path
from uuid import UUID

from ..journal import IntegrityError, Journal, SubmissionConflict, canonical
from . import archive, signals, strategies
from .service import Lab


def _read(value):
    return archive.decode(Path(value[1:]).read_bytes() if value.startswith("@") else value.encode())


def _command(args, lab):
    if args.command == "monitor":
        from . import monitor
        return monitor.check(lab, practice=args.practice)
    if args.command == "develop":
        from . import development
        return development.run(lab, str(args.identity) if args.identity else None,
                               split=args.split, details=args.details)
    if args.command == "catalog":
        return lab.catalog()
    if args.command == "vectorbt":
        return strategies.compare(lab, str(args.identity), args.quotes, args.symbols, args.benchmark)
    if args.command == "trials":
        return strategies.trials(lab, str(args.identity))
    if args.command == "import":
        data = archive.decode(args.file.read_bytes())
        if args.signals:
            data = signals.enrich(data,archive.decode(args.signals.read_bytes()))
        return {"dataset_id":lab.ingest(data)}
    if args.command == "pilot":
        from .acceptance import verify_pilot
        return verify_pilot(args.file, lab.root,book=lab.ledger)
    if args.command in ("preview","confirm"):
        draft = _read(args.draft)
        if args.command == "preview":
            return lab.preview(draft)
        return lab.submit(draft,args.digest,str(args.identity))
    return {"read":lab.read,"interrupt":lab.interrupt,"reproduce":lab.reproduce}[args.command](str(args.identity))


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db",type=Path,default=Path(os.getenv("RESEARCH_DB",".local/research.sqlite3")))
    sub=parser.add_subparsers(dest="command",required=True)
    sub.add_parser("catalog")
    monitor = sub.add_parser("monitor", help="Check the latest eligible quarterly development run")
    monitor.add_argument("--practice", action="store_true", help="Check only fictional receipts")
    study = sub.add_parser("develop", help="Compare quarterly price adjustments without registration")
    study.add_argument("identity", nargs="?", type=UUID, help="Completed development run; default: practice")
    study.add_argument("--split", help="First signal date of second development period")
    study.add_argument("--details", action="store_true", help="Include forecast stages and individual errors")
    comparison = sub.add_parser("vectorbt", help="Compare a completed pilot run with buy and hold")
    comparison.add_argument("identity", type=UUID)
    comparison.add_argument("--quotes", type=Path, required=True, help="Frozen Yahoo chart directory")
    comparison.add_argument("--symbols", nargs="+", required=True)
    comparison.add_argument("--benchmark", required=True)
    for name in ("read","reproduce","interrupt","trials"):
        sub.add_parser(name).add_argument("identity",type=UUID)
    for name in ("pilot","import"):
        command=sub.add_parser(name)
        command.add_argument("file",type=Path)
        if name=="import":
            command.add_argument("--signals",type=Path)
    for name in ("preview","confirm"):
        command=sub.add_parser(name)
        command.add_argument("draft",help="JSON or @path to reviewed JSON")
        if name=="confirm":
            command.add_argument("digest")
            command.add_argument("identity",type=UUID)
    args=parser.parse_args(argv)
    try:
        result=_command(args,Lab(Journal(args.db)))
        print(canonical(result))
    except (IntegrityError,SubmissionConflict,ValueError,TypeError,LookupError,OSError,ArithmeticError):
        print("Check forecast evidence, request, dates and saved receipts.",file=sys.stderr)
        return 1
    return 0


if __name__=="__main__":
    raise SystemExit(main())
