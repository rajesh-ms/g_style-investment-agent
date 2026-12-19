"""Application boundary shared by loopback HTTP and the local operator."""

from collections import Counter
from datetime import datetime
from threading import Lock
from time import monotonic
from uuid import uuid4

from ..journal import IntegrityError, SubmissionConflict, canonical
from ..studies import fingerprint
from . import archive, dates, example, experiment, ledger, metrics, models, report, review, shadow, strategies
from .evidence import signal_reason


_SETTLEMENTS = {"intake", "resolve", "correct"}
_FORECASTS = {"run", "holdout", "shadow", "resolve", "correct"}
_REPORTS = _FORECASTS | {"review"}


def _is_report(record):
    return record["action"] in _REPORTS and record["status"] in {"completed", "failed", "interrupted"}


def _request(record, report_only):
    spec = record["request"]
    if report_only and record["action"] in _SETTLEMENTS:
        return dict(action=record["action"], dataset_id=record["dataset_id"], parent_id=spec["parent_id"],
                    cuts=sorted({c["cut"] for c in record["result"].get("cases", [])}))
    return spec["draft"] if record["status"] == "completed" else spec.get("draft", spec)


class Lab:
    def __init__(self, journal, *, clock=None):
        self.root = journal.path.parent / "forecast" / journal.path.stem
        self.ledger = ledger.Ledger(journal, clock=clock)
        self.simulated = clock is not None
        self.progress = {}
        self.locks = [Lock() for _ in range(32)]

    def data(self, key):
        return example.dataset() if key == "example" else archive.load(self.root, key)

    def ingest(self, data):
        """Record target exposure even if that dataset is later removed."""
        archive.validate(data)
        identity = str(uuid4())
        entry = dict(action="import",dataset_id=fingerprint(data),space=_space(data),
                     targets=sorted({o["end"] for o in data["outcomes"]}))
        with self.ledger.writer(identity):
            self.ledger.begin(identity,entry)
            try:
                key = archive.save(self.root,data)
            except Exception:
                self.ledger.finish(identity,{"reason":"Import failed."},"failed")
                raise
            self.ledger.finish(identity,{"dataset_id":key})
            return key

    def _listing(self, key):
        # Discovery only. The preview, fit and verification always reload and
        # validate the full snapshot independently of this small cache.
        index = self.root / "index" / key
        if key != "example" and index.is_file() and not index.is_symlink():
            try:
                cached = archive.decode(index.read_bytes())
                if cached["info"]["id"] == key and fingerprint(cached["info"]) == cached["digest"]:
                    return cached["info"]
            except (KeyError, ValueError, TypeError, OSError):
                pass
        data = self.data(key)
        info = dict(id=key,name=data["name"],mode=data["mode"],
                    cuts=sorted({r["cut"] for r in data["rows"]}),
                    symbols=len({r["symbol"] for r in data["rows"]}))
        if key != "example":
            index.parent.mkdir(parents=True,exist_ok=True)
            try:
                with index.open("x", encoding="utf-8") as cache:
                    cache.write(canonical({"info":info,"digest":fingerprint(info)}))
            except FileExistsError:
                pass
        return info

    def catalog(self):
        datasets = [self._listing(k) for k in ["example", *(p.stem for p in sorted(self.root.glob("*.json")))]]
        entries = self.ledger.records(detail=lambda r: r["action"] == "review" and r["status"] == "completed")
        records = []
        for r in reversed(entries.values()):
            if not _is_report(r):
                continue
            item = {k: r[k] for k in ("id", "action", "status", "created_at", "dataset_id")}
            if status := r.get("result", {}).get("status"):
                item["review_status"] = status
            records.append(item)
        return dict(datasets=datasets, records=records, progress=list(self.progress.values()))

    def _review_input(self, draft):
        parent = self.read(draft["parent_id"])
        if parent["action"] not in _FORECASTS or parent["status"] != "completed":
            raise ValueError("Select a completed forecast.")
        key = experiment.case_key(draft)
        if not any(experiment.case_key(r) == key for r in parent["result"]["cases"]):
            raise ValueError("Wrong review parent.")
        data = self.data(parent["dataset_id"])
        row = next(r for r in data["rows"] if experiment.case_key(r) == key)
        return parent, data, dict(row, reason=signal_reason(row))

    def _prepare(self, draft):
        action = draft["action"]
        outbound, peer, parent_digest = None, None, None
        if action not in _REPORTS | {"reserve", "reject", "intake"}:
            raise ValueError("Unknown experiment action.")
        if action in _SETTLEMENTS:
            parent = self.read(draft["parent_id"])
            expected = "resolve" if action == "correct" else "shadow"
            if parent["status"] != "completed" or parent["action"] != expected:
                raise ValueError("Select a matching forecast receipt.")
            if action == "correct" and not draft.get("reason","").strip():
                raise ValueError("Document the correction.")
            key = parent["dataset_id"]
            parent_digest = parent["digest"]
            data = self.data(key)
            rows = parent["result"]["cases"]
            cuts = [rows[0]["cut"]]
        elif action == "review":
            parent, data, row = self._review_input(draft)
            key = parent["dataset_id"]
            parent_digest = parent["digest"]
            peer = review.preview(row,draft["mode"])
            outbound = peer["outbound"] or None
            rows, cuts = [row], [row["cut"]]
        else:
            key, cuts = draft["dataset_id"], draft["cuts"]
            data = self.data(key)
            rows = [r for r in data["rows"] if r["cut"] in cuts]
            if not cuts or cuts != sorted({r["cut"] for r in rows}):
                raise ValueError("Review available dates.")
        mode = data["mode"]
        warning = {
            "fictional":"Practice only. All inputs and outcomes are fictional.",
            "reconstruction":"Historical reconstruction. Survivor selection and revised prices may bias results.",
            "as_of":"Reviewed data. Historical scores are separate from registered forward results.",
        }[mode]
        if outbound:
            warning += " Confirming sends the displayed factors through Copilot, potentially off-device."
        coverage = Counter()
        for row in rows:
            for feature in row.get("signal_gaps", {}):
                coverage.setdefault(feature, 0)
            for feature, value in row.get("features", {}).items():
                coverage[feature] += int(not signal_reason(row) and value is not None)
        preview = dict(mode=mode,cutoffs=[dates.window(c)["cutoff"] for c in cuts],
                       rows=len(rows),gaps=sum(bool(signal_reason(r)) for r in rows),
                       feature_coverage=dict(coverage),
                       cost=None if outbound else "0",outbound=outbound,warning=warning)
        policy = fingerprint(models.manifest())
        spec = dict(**draft, policy=policy, snapshot=key if key!="example" else fingerprint(data),
                    parent_digest=parent_digest, review_digest=peer["preview_digest"] if peer else None)
        spec["dataset_id"] = key
        spec["cuts"] = cuts
        spec["space"] = _space(data)
        if action == "shadow":
            spec["cohort"] = "simulated" if self.simulated else "forward"
        if action in ("intake", "resolve"):
            spec["intakes"] = _intakes(self.ledger.records(),draft["parent_id"])
            preview["intakes"] = len(spec["intakes"])
        preview["preview_digest"] = fingerprint([spec,preview])
        return preview, spec, data, rows

    def preview(self, draft):
        return self._prepare(draft)[0]

    def interrupt(self, identity):
        """Operator recovery after the writer has stopped. No automatic redispatch."""
        def guard(entries, now):
            if entries[identity]["action"].startswith("monthly:"):
                raise LookupError(identity)

        with self.ledger.writer(identity):
            self.ledger.finish(identity, {"reason": "Interrupted. Review a new submission."},
                               "interrupted", check=guard)
        return self.read(identity)

    def _settle(self, spec, rows, now, data):
        parent = self.ledger.read(spec["parent_id"])
        cohort = parent["result"]["cohort"]
        instruments = None
        if cohort == "forward":
            if self.simulated:
                raise ValueError("Use the original clock environment.")
            instruments = {row["symbol"]: row.get("instrument", row["symbol"])
                           for row in data["rows"] if row["cut"] == rows[0]["cut"]}
        admitted = []
        for identity,digest in spec.get("intakes",{}).items():
            record = self.ledger.read(identity)
            if (record["digest"] != digest or record["request"]["parent_id"] != parent["id"]
                    or record["status"] != "completed" or record["action"] != "intake"):
                raise IntegrityError
            quotes = record["request"]["observations"]
            shadow.intake(rows, quotes, datetime.fromisoformat(record["created_at"]), instruments=instruments)
            admitted.extend(quotes)
        if spec["action"] == "intake":
            shadow.intake(rows, spec["observations"], now, instruments=instruments)
            if {q["symbol"] for q in admitted} & {q["symbol"] for q in spec["observations"]}:
                raise ValueError("Observation already admitted.")
            return {"count":len(spec["observations"]),"cohort":cohort,"parent_digest":parent["digest"]}, []
        correction = spec["action"] == "correct"
        if correction:
            if not any(r["status"] == "resolved" for r in rows):
                raise ValueError("No settled scores.")
            rows = [{**r, "status":"pending", "actual":None} if r["status"] == "resolved" else r for r in rows]
        revised = shadow.resolve(rows, spec["observations"], now, admitted=admitted,
                                 correction=correction, instruments=instruments)
        if correction and all(a["actual"]==b["actual"] for a,b in zip(revised,parent["result"]["cases"])):
            raise ValueError("No change in closing prices.")
        result = dict(cohort=cohort,cases=revised,summary=experiment.score(revised),
                      manifest=models.manifest(),parent_digest=parent["digest"])
        return result, [*admitted, *spec["observations"]]

    def submit(self, draft, digest, identity, *, report_only=False):
        with self.locks[hash(identity)%len(self.locks)], self.ledger.writer(identity):
            previous = self.ledger.records().get(identity)
            if previous:
                req = previous["request"]
                if req.get("draft") != draft or req.get("preview_digest") != digest:
                    raise SubmissionConflict
                return self.read(identity, report_only=report_only)
            preview, spec, data, rows = self._prepare(draft)
            if digest != preview["preview_digest"]:
                raise SubmissionConflict
            spec.update(draft=draft,preview_digest=digest)
            action = spec["action"]
            if action in {"reserve", "holdout"}:
                if data["mode"] == "reconstruction":
                    raise ValueError("Reconstruction is already seen.")
                final = sorted({r["cut"] for r in data["rows"] if r["cut"] >= spec["cuts"][0]})
                if spec["cuts"] != final or any(
                    dates.window(a)["end"][:7] != b[:7] for a, b in zip(final, final[1:])
                ):
                    raise ValueError("Reserve a contiguous terminal interval.")
            guard = None
            finish_guard = None
            if action in _SETTLEMENTS:
                def guard(entries, now):
                    _check_settlement(entries, spec)
            elif action == "shadow":
                if len(spec["cuts"]) != 1:
                    raise ValueError("Register one signal cohort.")
                def guard(entries, now):
                    shadow.eligible(data, spec["cuts"][0], now, simulated=self.simulated)
                    end = dates.window(spec["cuts"][0])["end"]
                    if any(e["action"] == "import" and e["request"]["space"] == spec["space"]
                           and any(target >= end for target in e["request"]["targets"]) for e in entries.values()):
                        raise ValueError("Later evidence imported.")
                    for path in self.root.glob("*.json"):
                        other = self.data(path.stem)
                        if _space(other)==spec["space"] and any(o["end"]>=end for o in other["outcomes"]):
                            raise ValueError("Later evidence archived.")
                    if any(e["action"] == "shadow" and e["request"]["cuts"] == spec["cuts"]
                           and e["request"]["cohort"]==spec["cohort"] and e["status"] in ("running","completed")
                           for e in entries.values()):
                        raise SubmissionConflict
                def finish_guard(entries, now):
                    shadow.eligible(data,spec["cuts"][0],now,simulated=self.simulated)
            if not self.ledger.begin(identity,spec,check=guard):
                return self.read(identity, report_only=report_only)
            def progress(done,total):
                self.progress[identity] = dict(id=identity,status="running",done=done,total=total)
            start = monotonic()
            progress(0,len(spec.get("cuts",[None])))
            try:
                if action == "review":
                    result = review.run(rows[0],spec["mode"],spec["review_digest"])
                elif action in _SETTLEMENTS:
                    when = datetime.fromisoformat(self.ledger.read(identity)["created_at"])
                    result, _ = self._settle(spec, rows, when, data)
                elif action == "reserve":
                    result = {"locked":True}
                elif action == "reject":
                    result = {"reason":draft["reason"]}
                else:
                    result = experiment.evaluate(data,spec["cuts"],progress=progress,holdout=action=="holdout")
                    result["elapsed_ms"] = round((monotonic()-start)*1000)
                    if action == "shadow":
                        _require_pending_point(result)
                        result["cohort"] = spec["cohort"]
                    if action == "holdout":
                        result["cohort"] = "holdout"
                    if action == "run" and ledger.seen(self.ledger.records(),spec["cuts"],space=spec["space"]):
                        result["cohort"] = "already seen"
                self.ledger.finish(identity,result,"rejected" if action=="reject" else "completed",check=finish_guard)
            except Exception:
                self.ledger.finish(identity,{"reason":"Execution failed; check evidence and retry with a new review.",
                                             "done":self.progress[identity]["done"]},"failed")
                raise
            finally:
                self.progress.pop(identity,None)
            return self.read(identity, report_only=report_only)

    def read(self, identity, *, report_only=False):
        record = self.ledger.read(identity)
        if report_only and not _is_report(record):
            raise LookupError(identity)
        spec = record["request"]
        if record["status"] != "completed":
            return {**record, "mode": "unavailable", "request": _request(record, report_only)}
        if record["action"] == "vectorbt":
            parent = self.read(spec["parent_id"])
            strategies.verify(self.root, record, parent, self.data(parent["dataset_id"]))
            return {**record, "mode": parent["mode"]}
        data = self.data(record["dataset_id"])
        result = record["result"]
        settlements = []
        if record["dataset_id"] == "example" and spec["snapshot"] != fingerprint(data):
            raise IntegrityError
        if spec["policy"] != fingerprint(models.manifest()):
            raise IntegrityError
        if record["action"] == "review":
            parent, _, row = self._review_input(spec)
            if parent["digest"] != spec["parent_digest"]:
                raise IntegrityError
            try:
                review.verify(row,result)
            except ValueError as exc:
                raise IntegrityError from exc
            if report_only:
                record["cutoff"] = dates.window(spec["cut"])["cutoff"]
        elif record["action"] in _SETTLEMENTS:
            parent = self.read(spec["parent_id"])
            if parent["digest"] != spec["parent_digest"]:
                raise IntegrityError
            try:
                received = datetime.fromisoformat(record["created_at"])
                rebuilt, settlements = self._settle(spec, parent["result"]["cases"], received, data)
            except (KeyError, TypeError, ValueError) as exc:
                raise IntegrityError from exc
            if rebuilt != result:
                raise IntegrityError
        elif record["action"] in _FORECASTS:
            try:
                cases = result["cases"]
                experiment.verify_cases(data, spec["cuts"], cases, legacy="models" not in result["windows"][0])
                if record["action"] == "shadow":
                    _verify_registration(record, data)
            except (KeyError, IndexError, TypeError, ValueError) as exc:
                raise IntegrityError from exc
            if result["manifest"] != models.manifest() or metrics.summarize(cases) != result["summary"]:
                raise IntegrityError
        if report_only and record["action"] in _FORECASTS:
            report.annotate(result["cases"], data, settlements)
            if record["action"] == "run" and (linked := strategies.linked_reports(self, record, data)):
                record["strategy_reports"] = linked
        return {**record, "request": _request(record, report_only), "mode": result.get("cohort", data["mode"]),
                "evidence_mode": data["mode"], "basis": "as_traded" if report_only and settlements else data.get("basis")}

    def reproduce(self, identity):
        stored = self.read(identity)
        if stored["action"] not in ("run","holdout","shadow") or stored["status"] != "completed":
            raise ValueError("Only a complete forecast can be refitted.")
        # Early v1 receipts ignored notes even when the source export contained them.
        annotated = any("attributions" in case for case in stored["result"]["cases"])
        fresh = experiment.evaluate(self.data(stored["dataset_id"]), stored["request"]["cuts"],
                                    holdout=stored["action"] == "holdout", include_attributions=annotated,
                                    legacy="models" not in stored["result"]["windows"][0])
        if any(fingerprint(value) != fingerprint(stored["result"][key]) for key,value in fresh.items()):
            raise IntegrityError
        return {"id":identity,"matched":True}


def _require_pending_point(result):
    if not any(case["status"] == "pending" and case["predictions"]["flat"]["point"] == case["price"]
               and case["price"] is not None for case in result["cases"]):
        raise ValueError("Registration requires a pending forecast with a starting price.")


def _verify_registration(record, data):
    spec = record["request"]
    cut, = spec["cuts"]
    if (spec["snapshot"] != fingerprint(data) or spec["space"] != _space(data)
            or spec["cohort"] != record["result"]["cohort"]):
        raise IntegrityError
    for field in ("created_at", "finished_at"):
        origin = shadow.eligible(data, cut, datetime.fromisoformat(record[field]),
                                 simulated=spec["cohort"] == "simulated")
        if origin != spec["cohort"]:
            raise IntegrityError
    _require_pending_point(record["result"])


def _check_settlement(entries, spec):
    parent_id = spec["parent_id"]
    for entry in entries.values():
        if entry["action"] not in _SETTLEMENTS or entry["request"]["parent_id"] != parent_id:
            continue
        if entry["status"] == "running" or (entry["status"] == "completed" and entry["action"] != "intake"):
            raise ValueError("Cohort already submitted.")
    if spec["action"] != "correct" and _intakes(entries, parent_id) != spec["intakes"]:
        raise SubmissionConflict
    if entries[parent_id]["digest"] != spec["parent_digest"]:
        raise SubmissionConflict


def _intakes(entries, parent_id):
    return {key:r["digest"] for key,r in entries.items()
            if r["action"]=="intake" and r["status"]=="completed" and r["request"]["parent_id"]==parent_id}


def _space(data):
    return "practice" if data["mode"]=="fictional" else "real"
