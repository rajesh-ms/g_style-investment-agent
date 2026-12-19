"""Closed vocabulary and provider requests for forecast review v1."""

from ..journal import canonical


FACTORS = """
mom trend long vol rsi growth margin capital roa flow liquidity
lag1 lag2 lag3 lag4 tech_benchmark tech_relative tech_sector tech_drawdown
tech_vol_change tech_reversal macro_rate macro_rate_change macro_inflation
macro_spread fund_surprise fund_pe fund_cash_flow fund_guidance
text_sentiment text_risk_change text_novelty text_conflict fund_cash_trend
""".split()

QUESTIONS = {
    "single": "Which case is stronger for next quarter? Choose its side or abstain.",
    "bull": "What supports an increase next quarter? Test the strongest bullish case.",
    "bear": "What supports a decline next quarter? Test the strongest bearish case.",
    "challenge": "Challenge the bull's leading factor (target) with the strongest bearish evidence.",
    "reply": "Reassess the bullish case in reply to the bear's objection (target).",
}
CHANGES = ["support reverses", "contradiction strengthens", "new supporting evidence"]


def observations(row):
    if {"y", "actual"} & row.keys() or not isinstance(row.get("features"), dict):
        raise ValueError("Expected an unscored feature row.")
    factors, missing = {}, []
    for index, name in enumerate(FACTORS, 1):
        value = row["features"].get(name)
        if value is None:
            missing.append(name)
            continue
        if type(value) not in (int, float):
            raise ValueError("Expected a numeric factor.")
        pivot = 50 if name == "rsi" else 0
        state = "above" if value > pivot else "below" if value < pivot else "at"
        factors[f"F{index:02}"] = {"factor": name, "state": state, "pivot": pivot}
    if row["reason"] is not None or row["price"] is None:
        factors.clear()
    return factors, missing


def request(factors, missing, turn, target=None):
    question = {"factors": factors, "missing": missing, "turn": turn, "task": QUESTIONS[turn]}
    if turn in ("challenge", "reply"):
        question["target"] = target
    sides = ["bull", "bear"] if turn == "single" else [
        "bear" if turn in ("bear", "challenge") else "bull"
    ]
    refs = {"type": "array", "items": {"type": "string", "enum": list(factors)}}
    fields = {"side": {"type": "string", "enum": sides}, "abstain": {"type": "boolean"},
              "support": refs, "contradiction": refs,
              "change_if": {"type": "string", "enum": CHANGES}}
    return {
        "model": "gpt-6.3-astra", "question": canonical(question), "name": "review_factors",
        "prompt": ("Use only the supplied factor states relative to their pivots. Cite unique IDs "
                   "for and against your side, strongest first. Never cite an ID in both lists. "
                   "Abstain if and only if support is empty. Choose what would change the view. "
                   "A null target means no supporting claim. No external facts, prices or actions."),
        "parameters": {"type": "object", "properties": fields, "required": list(fields),
                       "additionalProperties": False},
    }


def outbound(factors, missing):
    # Enumerate every permitted follow-up before the first call, including abstention.
    return [request(factors, missing, turn, target) for turn in QUESTIONS
            for target in ([None, *factors] if turn in ("challenge", "reply") else [None])]
