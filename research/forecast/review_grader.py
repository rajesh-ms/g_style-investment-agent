"""Frozen fictional annotations, never part of a reviewer's evidence."""


def validate(rubric, factors):
    if rubric is None:
        return
    if not isinstance(rubric, dict) or rubric.keys() != {"support", "contradiction"}:
        raise ValueError("Invalid review rubric.")
    seen = set()
    for refs in rubric.values():
        if not isinstance(refs, list):
            raise ValueError("Expected a list of factor IDs.")
        for ref in refs:
            if not isinstance(ref, str) or ref not in factors or ref in seen:
                raise ValueError("Ineligible or repeated rubric reference.")
            seen.add(ref)


def grade(views, rubric):
    quality = {"disagreement": len({v["side"] for v in views if not v["abstain"]}) > 1,
               "abstentions": sum(v["abstain"] for v in views),
               "unsupported_claims": None, "missed_contradictions": None}
    if rubric is None or not views:
        return quality
    unsupported = missed = 0
    for view in views:
        pro, con = set(rubric["support"]), set(rubric["contradiction"])
        if view["side"] == "bear":
            pro, con = con, pro
        unsupported += len(set(view["support"]) - pro) + len(set(view["contradiction"]) - con)
        missed += len(con - set(view["contradiction"]))
    return {**quality, "unsupported_claims": unsupported, "missed_contradictions": missed}
