"""Fictional snapshots at the monthly ranking boundary."""

import json
from copy import deepcopy

import pytest

from research.monthly import ranking
from research.monthly.ranking import rank


def member(name, momentum=0, recent=0):
    return dict(id=name, momentum=momentum, recent=recent, volatility=.03, liquidity=1000)


def snapshot(*members, cut="2025-03-31"):
    hour = "22" if cut == "2025-03-31" else "23"
    return dict(cut=cut, cutoff=f"{cut}T{hour}:00:00Z", complete=True, members=list(members))


def outcome(returns, available_at="2025-03-03T15:00:00Z"):
    return dict(complete=True, returns=returns, available_at=available_at)


def test_momentum_skips_recent_month_and_breaks_average_rank_ties_by_id():
    current = snapshot(member("B", .2, .8), member("A", .2, -.5))
    order = rank(current, [], ["momentum"])["momentum"]
    assert [r["id"] for r in order] == ["A", "B"]
    assert [r["score"] for r in order] == [.5, .5]

    current["members"].append(member("C", -.1, 1))
    assert rank(current, [], ["momentum"]) == {"momentum": [
        {"id": "A", "score": .75}, {"id": "B", "score": .75}, {"id": "C", "score": 0},
    ]}


def test_settings_are_detached_and_identify_the_frozen_contest():
    policy = ranking.settings()
    assert list(policy) == ["momentum", "ridge_0.001", "ridge_0.01", "ridge_0.1",
                            "tree_2_50", "tree_2_150", "tree_3_50", "tree_3_150"]
    assert json.loads(json.dumps(policy, allow_nan=False)) == policy
    assert policy["ridge_0.01"]["penalty"] == .01
    for name, params in policy.items():
        if name.startswith("tree"):
            assert name == f"tree_{params['depth']}_{params['rounds']}"
            assert params["rate"] == .05
    policy["tree_2_50"]["rate"] = 1
    assert ranking.settings()["tree_2_50"]["rate"] == .05


def test_an_incomplete_roster_withholds_even_momentum():
    current = snapshot(member("A"), member("B"))
    current["complete"] = False
    assert rank(current, [], ["momentum", "ridge_0.1"]) == {"momentum": [], "ridge_0.1": []}


def test_nonfinite_features_cannot_win_a_rank_or_enter_a_fit():
    current = snapshot(member("A"), member("B", float("nan")))
    with pytest.raises(ValueError, match="finite"):
        rank(current, [], ["momentum"])
    prior = snapshot(member("A"), member("B", recent=float("inf")), cut="2025-01-31")
    with pytest.raises(ValueError, match="finite"):
        rank(snapshot(member("A"), member("B")), [(prior, outcome({"A": .1, "B": .3}))], ["ridge_0.1"])


@pytest.mark.parametrize("field", ["momentum", "recent", "volatility", "liquidity"])
def test_ridge_uses_date_local_percentiles_and_mean_loss_per_complete_month(field):
    def pair(low, high, cut):
        return snapshot(dict(member("B"), **{field: high}), dict(member("A"), **{field: low}), cut=cut)

    history = [(pair(2, 5, "2024-12-31"), outcome({"A": .1, "B": .5})),
               (pair(10, 11, "2025-01-31"), outcome({"B": -.3, "A": -.3}))]
    current = pair(7, 8, "2025-03-31")
    # Centered ranks ±.5, cohort excesses ±.2 and zero: cov=.05, variance=.25.
    result = rank(current, history, ["ridge_0.001", "ridge_0.01", "ridge_0.1"])
    for name, expected in [("ridge_0.001", .025/.251), ("ridge_0.01", .025/.26), ("ridge_0.1", .025/.35)]:
        assert [r["id"] for r in result[name]] == ["B", "A"]
        assert [r["score"] for r in result[name]] == pytest.approx([expected, -expected])


def test_only_prior_exited_cohorts_received_by_the_utc_cutoff_inform_fits():
    current = snapshot(member("C", 1), member("D"))
    prior = snapshot(member("A", 1), member("B"), cut="2025-01-31")
    settled = outcome({"A": .2, "B": 0}, "2025-03-31T22:00:00+00:00")
    models = ["ridge_0.1", "tree_2_50"]
    at_cutoff = rank(current, [(prior, settled)], models)
    assert at_cutoff["ridge_0.1"][0]["id"] == "C"
    excluded = [
        (prior, dict(settled, available_at="2025-03-31T22:00:00.000001Z")),
        (prior, dict(settled, available_at=None)),
        (dict(prior, cut=current["cut"]), settled),
        (dict(prior, cut="2025-04-30"), settled),
        (dict(prior, cut="2025-02-28", end="2025-04-01"), settled),
    ]
    assert rank(current, excluded, models) == {name: [] for name in models}
    assert rank(current, excluded + [(prior, settled)], models) == at_cutoff


def test_never_shrink_or_substitute_an_original_cohort():
    current = snapshot(member("C", 1), member("D"))
    prior = snapshot(member("A", 1), member("B"), cut="2025-01-31")
    settled = outcome({"A": .2, "B": 0})
    models = ["ridge_0.1", "tree_2_50"]
    for entry in [
        (dict(prior, complete=False), settled),
        (prior, dict(settled, complete=False)),
        (prior, outcome({"A": .2})),
        (prior, outcome({"A": .2, "D": 0})),
        (prior, outcome({"A": .2, "B": 0, "D": -.8})),
        (prior, outcome({"A": .2, "B": None})),
        (prior, outcome({"A": .2, "B": float("nan")})),
    ]:
        assert rank(current, [entry], models) == {name: [] for name in models}


def test_reject_weighting_a_month_twice_or_mixing_completed_roster_sizes():
    current = snapshot(member("C"), member("D"))
    prior = snapshot(member("A"), member("B"), cut="2025-01-31")
    settled = outcome({"A": .2, "B": 0})
    with pytest.raises(ValueError, match="duplicate"):
        rank(current, [(prior, settled)] * 2, ["ridge_0.1"])
    with pytest.raises(ValueError, match="size"):
        rank(snapshot(member("C")), [(prior, settled)], ["tree_2_50"])
    with pytest.raises(ValueError, match="duplicate"):
        rank(snapshot(member("C"), member("C")), [], ["momentum"])
    with pytest.raises(ValueError, match="duplicate"):
        rank(current, [(dict(prior, members=[member("A")] * 2), outcome({"A": .1}))], ["ridge_0.1"])


def test_tree_depth_and_rounds_learn_eight_equal_steps_at_five_percent():
    members = [member(f"S{i:02}", i // 2) for i in range(16)]
    prior = snapshot(*members, cut="2025-01-31")
    settled = outcome({m["id"]: m["momentum"] / 16 for m in members})
    models = ["tree_2_50", "tree_2_150", "tree_3_50", "tree_3_150"]
    current = snapshot(*reversed(members))
    orders = rank(current, [(prior, settled)], models)
    for rounds in (50, 150):
        deep = orders[f"tree_3_{rounds}"]
        shallow = orders[f"tree_2_{rounds}"]
        assert [r["id"] for r in deep[:2]] == ["S14", "S15"]
        # Depth three separates all eight leaves; each round leaves 95% of residual.
        assert deep[0]["score"] == pytest.approx(3.5 / 16 * (1 - .95 ** rounds))
        assert 0 < shallow[0]["score"] < deep[0]["score"]
    assert orders["tree_2_50"][0]["score"] < orders["tree_2_150"][0]["score"]


def test_unrepresentable_squared_error_only_withholds_the_failed_fit():
    members = [member(name, i) for i, name in enumerate("ABCD")]
    prior = snapshot(*members, cut="2025-01-31")
    settled = outcome({"A": 0, "B": 0, "C": 1e200, "D": 1e200})
    ranks = rank(snapshot(*members), [(prior, settled)], ["tree_2_50", "ridge_0.1", "momentum"])
    assert ranks["tree_2_50"] == []
    assert ranks["ridge_0.1"][0]["id"] == ranks["momentum"][0]["id"] == "D"
    json.dumps(ranks, allow_nan=False)


def test_shuffles_are_date_local_repeatable_and_leave_inputs_and_momentum_untouched():
    members = [member(name, i) for i, name in enumerate("ABCDEFGH")]
    current = snapshot(*members)
    history = [(snapshot(*members, cut="2024-12-31"), outcome(dict(zip("ABCDEFGH", range(8))))),
               (snapshot(*members, cut="2025-01-31"), outcome(dict(zip("ABCDEFGH", range(8, 24, 2)))))]
    models = ["momentum", "ridge_0.1", "tree_2_50"]
    original = deepcopy((current, history, models))
    real = rank(current, history, models)
    shuffled = rank(current, history, models, shuffle=0)
    other = rank(current, history, models, shuffle=1)
    assert shuffled["momentum"] == other["momentum"] == real["momentum"]
    for model in models[1:]:
        assert shuffled[model] != real[model]
        assert shuffled[model] != other[model]
    reordered = [(dict(s, members=s["members"][::-1]), o) for s, o in reversed(history)]
    assert rank(current, reordered, models[::-1], shuffle=0) == shuffled
    # Identical design matrices: the pooled ridge equals the mean of independent date fits.
    def scores(entries):
        rows = rank(current, entries, ["ridge_0.1"], shuffle=0)["ridge_0.1"]
        return {r["id"]: r["score"] for r in rows}

    first, second = scores(history[:1]), scores(history[1:])
    assert scores(history) == pytest.approx({k: (first[k] + second[k]) / 2 for k in first})
    assert (current, history, models) == original
