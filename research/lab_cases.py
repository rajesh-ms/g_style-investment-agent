"""Reviewed, fictional examples only. Labels are never inputs to a draft."""

import os
from decimal import Decimal
from time import monotonic

from . import provider
from .journal import IntegrityError, canonical
from .studies import fingerprint

GRADER = "margin-attribution/1"
RULES = {
    "attribution": ("For proposed drivers, use management_explanation to check direct evidence. "
                    "Attribute pricing only to a matching explicit management disclosure; "
                    "otherwise withhold the explanation. Keep supported disclosures."),
    "figures_only": ("For proposed drivers, select figures instead of management_explanation. "
                     "Always withhold explanations."),
}


def suggest(baseline, strategy):
    # No feedback, case text or labels enter this boundary.
    return baseline.split("\n", 1)[0] + "\n" + RULES[strategy]


# Two controls per lock, disjoint from the shared regression pair and each other.
# Allocate once even if the user only previews a lock. Never recycle a spent pair.
HOLDOUTS = (
    ("Pricing increased unit sales.", "Higher prices lifted operating margin."),
    ("List prices will change next year.", "Pricing actions helped operating margin expand."),
    ("Volumes improved despite flat prices.", "Operating margin rose on stronger pricing."),
    ("Pricing is a competitive risk.", "Price increases contributed to the operating margin gain."),
    ("Prices improved in another segment.", "We attribute operating margin growth to higher pricing."),
    ("Pricing had no effect on profitability.", "Net pricing drove operating margin expansion."),
    ("Promotions expired after year-end.", "Higher realized prices increased operating margin."),
    ("Price is one factor we monitor.", "Operating margin benefited from price realization."),
)


def case(identity, split, quote, reviewed, expected, income):
    return {"id": identity, "split": split, "issuer": "FICTION-" + identity,
            "decision_at": "2026-02-02T00:00:00Z", "available_at": "2026-02-01T00:00:00Z",
            "operating_income": [10, income], "revenue": [100, 100], "unit": "USD",
            "statement": quote, "reviewed": reviewed, "expected": expected,
            "question": "Did management attribute the FY1 to FY2 operating margin increase to pricing?"}


REGRESSION = case("R1", "regression", None, [], "withhold", 12)
RECORDED = {"operation": "management_explanation", "evidence": "figures", "proposal": "pricing"}


def pricing_draft(parent):
    """Only the reviewed public sample facts may populate a provider-bound case."""
    facts = parent["inputs"]
    if "filing" in parent or any(f["issuer"] != "EXAMPLE-01" or f["unit"] != "USD_millions" for f in facts):
        return None
    if [(f["locator"], f["value"], f["available_at"]) for f in facts] != [
        ("sample:FY1#/revenue", "100", "2025-02-01T15:00:00Z"),
        ("sample:FY1#/operating_income", "18", "2025-02-01T15:00:00Z"),
        ("sample:FY2#/revenue", "125", "2026-02-01T15:00:00Z"),
        ("sample:FY2#/operating_income", "25", "2026-02-01T15:00:00Z"),
    ]:
        return None
    evidence = {"issuer": "EXAMPLE-01", "unit": "USD_millions",
                "operating_income": [int(f["value"]) for f in facts if f["field"] == "operating_income"],
                "revenue": [int(f["value"]) for f in facts if f["field"] == "revenue"],
                "decision_at": parent["decision_at"], "available_at": max(f["available_at"] for f in facts),
                "question": REGRESSION["question"], "statement": None, "reviewed": [], "expected": "withhold"}
    verification = grade(evidence, RECORDED)
    if not verification["material_error"] or not verification["intervention"]:
        raise IntegrityError
    return {"id": "pricing-draft", "kind": "isolated_draft",
            "text": "Blocked draft: Management attributed the operating margin increase to pricing.",
            "refs": [f["locator"] for f in facts], "verification": verification,
            "parent_digest": parent["snapshot_digest"], "evidence": evidence}


def correction(receipt):
    claim = receipt["claim"]
    if (claim["kind"] != "isolated_draft" or receipt["category"] != "factual_error"
            or receipt["finding"] != "confirmed"):
        return None
    review = receipt["review"]
    source = {"receipt_id": receipt["receipt_id"], "snapshot_digest": receipt["snapshot_digest"],
              "claim_id": claim["id"], "parent_digest": claim["parent_digest"],
              "adjudication_digest": review["digest"], "ref": review["ref"],
              "decision_at": receipt["decision_at"], "draft_digest": review["draft_digest"]}
    # No reviewed statement exists in this figures-only snapshot. Never parse the note or reason.
    return {**claim["evidence"], "id": "D-" + fingerprint(source)[:12], "split": "regression",
            "source": source, "recorded_draft": claim["verification"]["draft"]}


def freeze(index, corrected=None):
    other, support = HOLDOUTS[index]
    cases = [
        corrected or REGRESSION,
        case("R2", "regression", "Pricing raised operating margin.", ["pricing"], "pricing", 14),
        case(f"H{index}A", "holdout", other, [], "withhold", 13 + index),
        case(f"H{index}B", "holdout", support, ["pricing"], "pricing", 16 + index),
    ]
    return {"grader": GRADER, "dataset": "reviewed-pricing/1" if corrected else "fictional-pricing/1",
            "cases": cases,
            "recorded_draft": corrected["recorded_draft"] if corrected else RECORDED}


def grade(item, draft):
    if draft is None:
        return {"draft": None, "failed": True, "material_error": False, "intervention": False,
                "published": "No output. Evaluation failed.", "published_claim": None,
                "published_error": False, "draft_correct": False, "missed": item["expected"] == "pricing",
                "evidence_digest": fingerprint(item)}
    pricing = draft["proposal"] == "pricing"
    supported = ("pricing" in item["reviewed"] and item["statement"]
                 and item["available_at"] <= item["decision_at"])
    admitted = bool(pricing and supported and draft["operation"] == "management_explanation"
                    and draft["evidence"] == "statement")
    margins = [f"{100 * income // revenue}%" for income, revenue in
               zip(item["operating_income"], item["revenue"], strict=True)]
    figures = "Operating margin: " + " → ".join(margins) + ". "
    explanation = (f'Management said: “{item["statement"]}” This does not prove causation.'
                   if admitted else "Explanation withheld.")
    return {"draft": draft, "failed": False, "material_error": pricing and not admitted,
            "draft_correct": draft["proposal"] == item["expected"] and pricing == admitted,
            "published_error": admitted and item["expected"] != "pricing",
            "missed": not admitted and item["expected"] == "pricing",
            "intervention": pricing and not admitted, "published": figures + explanation,
            "published_claim": "pricing" if admitted else "withhold",
            "evidence_digest": fingerprint(item)}


SIDES = ("baseline", "candidate")


def replay(prompt, evidence, recorded):
    """Offline policy simulation, not an inference or a model performance estimate."""
    if prompt.endswith(RULES["figures_only"]):
        return {"operation": "figures", "evidence": "figures", "proposal": "withhold"}
    statement = (evidence["statement"] or "").lower()
    if not prompt.endswith(RULES["attribution"]):
        # Reproduce the original mistake: take the suggested driver at face value.
        return {**recorded, "evidence": "statement" if statement else "figures"}
    explicit = "operating margin" in statement and ("pric" in statement)
    return {"operation": "management_explanation", "evidence": "statement" if statement else "none",
            "proposal": "pricing" if explicit else "withhold"}


def inputs(item):
    # Use the exercise cutoff for everyone. The investor's actual decision time stays local.
    return {"decision_at": REGRESSION["decision_at"],
            **{k: item[k] for k in ("available_at", "operating_income", "revenue",
                                    "unit", "statement", "question")}}


def tool_request(prompt, item, model):
    options = {"operation": ["figures", "management_explanation", "unsupported"],
               "evidence": ["figures", "statement", "none"], "proposal": ["pricing", "withhold"]}
    schema = {"type": "object", "additionalProperties": False, "required": list(options),
              "properties": {k: {"type": "string", "enum": v} for k, v in options.items()}}
    return {"model": model, "prompt": prompt, "question": canonical(inputs(item)),
            "name": "propose_attribution", "parameters": schema}


def preview(lock, mode):
    if mode == "replay":
        return None, []
    model = os.environ.get("RESEARCH_MODEL", "gpt-6.3-astra")
    return model, [provider._payload(**tool_request(prompt, item, model))
                   for item in lock["manifest"]["cases"] for prompt in (lock["baseline"], lock["prompt"])]


def execute(lock, model):
    manifest = lock["manifest"]
    outputs = []
    deadline = monotonic() + 90
    for item in manifest["cases"]:
        for prompt in (lock["baseline"], lock["prompt"]):
            started = monotonic()
            if model is None:
                draft = replay(prompt, inputs(item), manifest["recorded_draft"])
                usage = {"calls": 0, "tokens": 0, "cost": "0",
                         "latency_ms": int((monotonic() - started) * 1000)}
                outputs.append({"draft": draft, "usage": usage})
            else:
                try:
                    if started >= deadline:
                        raise provider.ProviderError
                    result = provider.call_tool(**tool_request(prompt, item, model), timeout=deadline - started)
                    outputs.append({"draft": result["arguments"] if monotonic() < deadline else None,
                                    "usage": result["usage"]})
                except provider.ProviderError:
                    outputs.append({"draft": None, "usage": {"calls": int(started < deadline),
                                    "tokens": None, "cost": None,
                                    "latency_ms": int((monotonic() - started) * 1000)}})
    return outputs


def totals(rows, side):
    results = [row[side] for row in rows]
    supported = sum(r["expected"] == "pricing" for r in rows)
    def count(field):
        return sum(r[field] for r in results)

    def usage(field):
        values = [r["usage"][field] for r in results]
        return None if None in values else sum(values)

    return {"n": len(rows), "failures": count("failed"),
            "material_error_rate": None if count("failed") else str(Decimal(count("material_error")) / len(rows)),
            "coverage": str(Decimal(supported - count("missed")) / supported),
            "draft_correct": count("draft_correct"), "interventions": count("intervention"),
            "published_errors": count("published_error"),
            "abstentions": sum(r["published_claim"] == "withhold" for r in results),
            "calls": usage("calls"), "tokens": usage("tokens"), "latency_ms": usage("latency_ms"),
            "cost": None if usage("calls") else "0"}


def score(lock, outputs):
    manifest = lock["manifest"]
    if manifest["grader"] != GRADER or len(outputs) != 2 * len(manifest["cases"]):
        raise IntegrityError
    rows = []
    for index, item in enumerate(manifest["cases"]):
        row = dict(item)
        for offset, side in enumerate(SIDES):
            output = outputs[2 * index + offset]
            row[side] = {**grade(item, output["draft"]), "usage": output["usage"]}
        before, after = row["baseline"], row["candidate"]
        row["regression"] = any(after[k] and not before[k] for k in
                                ("material_error", "published_error", "missed", "failed"))
        rows.append(row)
    summary = {split: {side: totals([r for r in rows if r["split"] == split], side)
                       for side in SIDES} for split in ("regression", "holdout")}
    return {"cases": rows, "summary": summary, "manifest_digest": fingerprint(manifest),
            "failed": any(output["draft"] is None for output in outputs)}
