"""Content-addressed observation exports and append-only monthly trial receipts."""

import re
from hashlib import file_digest, sha256
from uuid import uuid4

from ..forecast.archive import decode, publish
from ..forecast.ledger import Ledger
from ..journal import IntegrityError, SubmissionConflict, canonical, utc
from ..market_review import instant
from ..studies import fingerprint


class Desk:
    def __init__(self, journal, clock=None):
        self.root = journal.path.parent / "monthly" / journal.path.stem
        self.ledger = Ledger(journal, clock=clock)
        self.simulated = clock is not None

    def ingest(self, data):
        from .universe import Market

        raw = data if isinstance(data, bytes) else canonical(data).encode()
        data = decode(raw)
        market = Market(data)
        if data["mode"] == "as_of":
            now = self.ledger.clock()
            if any(instant(r["retrieved_at"]) > now for group in ("bars", "listings") for r in data[group]):
                raise ValueError("Cannot archive future receipts as observed data.")
        key = sha256(raw).hexdigest()
        stamp = str(uuid4())
        request = dict(action="monthly:import", mode=data["mode"], dataset_id=key,
                       through=max((b["session"] for b in data["bars"]), default=""))
        if data["mode"] == "as_of":
            session = request["through"]
            if session and session == now.date().isoformat():
                rows = market.bars(session, session, utc(now))[session]
                request["daily_digest"] = fingerprint({i: r["digest"] for i, r in rows.items()})
            request["simulated"] = self.simulated
        self.ledger.begin(stamp, request)
        try:
            publish(self.root / f"{key}.json", raw)
        except Exception:
            self.ledger.finish(stamp, {}, "failed")
            raise
        self.ledger.finish(stamp, {})
        return key

    def data(self, key):
        if not isinstance(key, str) or not re.fullmatch("[0-9a-f]{64}", key):
            raise ValueError("Invalid monthly dataset ID.")
        path = self.root / f"{key}.json"
        try:
            raw = path.read_bytes()
            if path.is_symlink() or sha256(raw).hexdigest() != key:
                raise IntegrityError
            return decode(raw)
        except (OSError, ValueError) as exc:
            raise IntegrityError from exc

    def develop(self, dataset_id, policy):
        from . import study

        data = self.data(dataset_id)
        request = dict(action="monthly:develop", mode=data["mode"], dataset_id=dataset_id,
                       policy=policy, rules=study.rules())
        try:
            request["policy"] = study.validate(policy, data["mode"])
            if data["mode"] == "as_of" and not data["inactive_covered"]:
                raise ValueError("As-of trials need inactive listings.")
        except ValueError:
            self._rejected(request)
            raise

        def reserve(entries, now):
            for entry in entries.values():
                prior = entry["request"]
                if entry["status"] == "rejected" or entry["action"] != "monthly:develop":
                    continue
                if (prior["mode"] == "fictional") != (data["mode"] == "fictional"):
                    continue
                if prior["policy"]["cuts"][-1] >= policy["cuts"][0] and prior["policy"]["cuts"][0] <= policy["cuts"][-1]:
                    raise ValueError("These months are reserved or already examined.")

        return self._run(request, reserve, lambda: study.develop(data, request["policy"]))

    def evaluate(self, parent_id):
        from . import study

        parent = self.read(parent_id)
        if (parent["action"] != "develop" or parent["status"] != "completed"
                or not parent["result"]["complete"] or parent["rules"] != study.rules()):
            raise ValueError("Require a complete frozen development trial with unchanged rules.")
        request = dict(action="monthly:evaluate", mode=parent["mode"], dataset_id=parent["dataset_id"],
                       parent_id=parent_id, parent_digest=parent["digest"], rules=parent["rules"])

        def claim(entries, now):
            if any(e["action"] == "monthly:evaluate" and e["request"]["parent_id"] == parent_id
                   and e["status"] != "rejected" for e in entries.values()):
                raise ValueError("Locked dates already consumed.")

        return self._run(request, claim, lambda: study.evaluate(self.data(parent["dataset_id"]), parent["result"]))

    def register(self, dataset_id, cut, *, size=500, top=50, previous=None, candidate=None):
        from . import paper, study
        from .universe import window

        data = self.data(dataset_id)
        dates = window(cut)
        mode = "simulated" if self.simulated or data["mode"] == "fictional" else "forward"
        request = dict(action="monthly:register", dataset_id=dataset_id, mode=mode, cut=cut,
                       origin=data["mode"], size=size, top=top, rules=study.rules())
        prior = self.read(previous) if previous else None
        if prior:
            if prior["action"] != "register" or prior["mode"] != mode or prior["status"] != "completed":
                raise ValueError("Require the previous registration in this paper series.")
            if prior["rules"] != request["rules"]:
                raise ValueError("Cannot carry a paper account under changed rules.")
            request.update(parent_id=previous, parent_digest=prior["digest"])
        evaluation = self.read(candidate) if candidate else None
        if evaluation:
            request.update(candidate=candidate, candidate_digest=evaluation["digest"])

        def check(entries, now):
            paper.check_window(dates, now)
            if data["mode"] == "as_of" and not any(
                e["action"] == "monthly:import" and e["dataset_id"] == dataset_id
                and e["status"] == "completed" and e["request"].get("simulated") == self.simulated
                and instant(e["finished_at"]) <= instant(dates["cutoff"]) for e in entries.values()
            ):
                raise ValueError("No local capture of this dataset before the cutoff.")
            for e in entries.values():
                req = e["request"]
                if e["action"] == "monthly:import" and (req["mode"] == "fictional") == (data["mode"] == "fictional"):
                    if req["through"] >= dates["first"]:
                        raise ValueError("Execution data already exposed.")
                if (e["action"] == "monthly:register" and req["mode"] == mode and req["cut"] == cut
                        and e["status"] in {"running", "completed"}):
                    raise ValueError("Month already registered.")

        def freeze():
            captures = self.ledger.records().values() if prior else ()
            return paper.freeze(data, dates, size, top, prior, evaluation, captures=captures)

        return self._run(request, check, freeze,
                         lambda entries, now: paper.check_window(dates, now))

    def settle(self, parent_id, dataset_id, *, correction=False):
        from . import paper, study

        parent = self.read(parent_id)
        if (parent["status"] != "completed" or
                parent["action"] not in ({"settle", "correct"} if correction else {"register"})):
            raise ValueError("Choose the original registration or correct an existing settlement.")
        registration = parent
        while registration["action"] != "register":
            registration = self.read(registration["parent_id"])
        if registration["rules"] != study.rules():
            raise ValueError("Cannot settle a paper account under changed rules.")
        if registration["mode"] == "forward" and self.simulated:
            raise ValueError("A simulated clock cannot resolve a forward study.")
        request = dict(action="monthly:correct" if correction else "monthly:settle",
                       dataset_id=dataset_id, mode=registration["mode"], origin=registration["origin"],
                       parent_id=parent_id, parent_digest=parent["digest"])
        # Use original settlements in this chain, never an unrelated series or a later correction.
        entries = self.ledger.records(detail=lambda e: e["action"] == "monthly:settle")
        settled = {e["request"]["parent_id"]: e for e in entries.values()
                   if e["action"] == "monthly:settle" and e["status"] == "completed"}
        successor = next((e["id"] for e in entries.values() if e["action"] == "monthly:register"
                          and e["request"].get("parent_id") == registration["id"]
                          and e["status"] == "completed"), None)
        neighbors = {registration["parent_id"], successor} - {None}
        previous = registration["parent_id"]
        history = {}
        while previous:
            prior = entries[previous]["request"]
            if previous in settled:
                history[prior["cut"]] = settled[previous]
            previous = prior.get("parent_id")
        request["settlements"] = {e["id"]: e["digest"] for e in history.values()}
        if successor in settled:
            following = settled[successor]
            request["settlements"][following["id"]] = following["digest"]

        def check(entries, now):
            if any(e["action"] == request["action"] and e["request"].get("parent_id") == parent_id
                   and e["status"] in {"running", "completed"} for e in entries.values()):
                raise ValueError("Paper group already submitted.")
            if any(e["action"] == "monthly:settle" and e["request"]["parent_id"] in neighbors
                   and e["status"] in {"running", "completed"} and e["id"] not in request["settlements"]
                   for e in entries.values()):
                raise SubmissionConflict("Adjacent settlement changed. Retry after it completes.")

        def resolve():
            result = paper.settle(self.data(dataset_id), registration, self.ledger.clock(),
                                  self.read(successor) if successor else None,
                                  captures=entries.values(), correction=correction, history=history)
            for neighbor in neighbors & settled.keys():
                for day, digest in settled[neighbor]["result"]["auctions"].items():
                    if day in result["auctions"] and result["auctions"][day] != digest:
                        raise ValueError("Adjacent settlements disagree on the shared auction.")
            if correction:
                if result["execution_digest"] != parent["result"].get("execution_digest"):
                    raise ValueError("A correction cannot change settled execution.")
                if result["months"] == parent["result"]["months"]:
                    raise ValueError("A correction must change the observation.")
            return result

        return self._run(request, check, resolve)

    def _run(self, request, guard, compute, finish=None):
        key = str(uuid4())
        with self.ledger.writer(key):
            try:
                self.ledger.begin(key, request, check=guard)
            except ValueError:
                self._rejected(request)
                raise
            try:
                result = compute()
                if request.get("settlements") or result.get("daily_sources"):
                    self._verify_sources(dict(id=key, request=request, dataset_id=request["dataset_id"], result=result))
                self.ledger.finish(key, result, check=finish)
            except (KeyboardInterrupt, SystemExit):
                self.ledger.finish(key, {"reason": "Monthly trial interrupted."}, "interrupted")
                raise
            except Exception:
                self.ledger.finish(key, {"reason": "Monthly trial failed. Check inputs and timing."}, "failed")
                raise
        return self.read(key)

    def read(self, identity):
        entry = self.ledger.read(identity)
        req = entry["request"]
        if not entry["action"].startswith("monthly:") or entry["action"] == "monthly:import":
            raise LookupError(identity)
        if entry["status"] == "completed":
            self._verify_sources(entry)
        return self._header(entry) | dict(digest=entry["digest"], result=entry.get("result", {}),
                                          rules=req.get("rules"))

    def interrupt(self, identity):
        with self.ledger.writer(identity):
            if self.read(identity)["status"] != "running":
                raise SubmissionConflict("Only a stopped, unfinished monthly job can be interrupted.")
            self.ledger.finish(identity, {"reason": "Monthly trial interrupted."}, "interrupted")
        return self.read(identity)

    def _verify_archive(self, key):
        path = self.root / f"{key}.json"
        try:
            if not re.fullmatch("[0-9a-f]{64}", key) or path.is_symlink():
                raise IntegrityError
            with path.open("rb") as file:
                if file_digest(file, "sha256").hexdigest() != key:
                    raise IntegrityError
        except OSError as exc:
            raise IntegrityError from exc

    def _verify_sources(self, entry):
        pending, sources, visited = [entry], set(), set()
        entries = self.ledger.records(detail=lambda e: e["action"] in {
            "monthly:register", "monthly:settle", "monthly:correct"})
        while pending:
            current = pending.pop()
            if current["id"] in visited:
                continue
            visited.add(current["id"])
            sources.add(current["dataset_id"])
            sources.update(current.get("result", {}).get("daily_sources", {}).values())
            req = current["request"]
            links = dict(req.get("settlements", {}))
            for field, digest in (("parent_id", "parent_digest"), ("candidate", "candidate_digest")):
                if req.get(field):
                    links[req[field]] = req.get(digest)
            for identity, expected in links.items():
                source = entries.get(identity)
                if not source or source["status"] != "completed" or source["digest"] != expected:
                    raise IntegrityError
                pending.append(source)
        for source in sources:
            self._verify_archive(source)

    def _rejected(self, request):
        key = str(uuid4())
        self.ledger.begin(key, request)
        self.ledger.finish(key, {"reason": "Invalid or already exposed monthly experiment."}, "rejected")

    def history(self):
        return [self._header(entry) for entry in reversed(self.ledger.records().values())
                if entry["action"].startswith("monthly:") and entry["action"] != "monthly:import"]

    @staticmethod
    def _header(entry):
        return dict(id=entry["id"], action=entry["action"].split(":")[1],
                    status=entry["status"], mode=entry["request"]["mode"],
                    origin=entry["request"].get("origin"),
                    created_at=entry["created_at"], parent_id=entry["request"].get("parent_id"),
                    dataset_id=entry["dataset_id"])
