"""Private acceptance is deliberately separate from model fitting."""

import json
import os
from pathlib import Path

import pytest


def test_changed_oracle_is_not_a_match():
    from research.forecast.acceptance import reconcile
    actual = dict(symbol="AAA",cut="2026-06-18",end="2026-09-30",price=10,actual=11,
                  predictions={m:{"point":10} for m in ("flat","technical","sec","combined")})
    expected = {("AAA","2026-06-18"):dict(price=10,actual=11,forecast=[10,10,10,10.01])}
    with pytest.raises(ValueError):
        reconcile([actual],expected,{})
    expected[("AAA","2026-06-18")]["forecast"][-1]=10
    assert reconcile([actual],expected,{})["matched"] == 1


def test_wrong_abstention_reason_blocks_parity():
    from research.forecast.acceptance import reconcile
    bad=dict(symbol="AAA",cut="2026-03-18",end="2026-06-30",price=100,actual=80,
             status="abstained",reason="Missing close")
    expected={("AAA","2026-03-18"):dict(bad,reason="Fewer than two usable SEC ratios")}
    with pytest.raises(ValueError):
        reconcile([bad],{},expected)


@pytest.mark.skipif(not os.environ.get("RESEARCH_FORECAST_CHECK"), reason="Private pilot inputs")
def test_private_refit(tmp_path):
    from research.forecast.acceptance import verify_pilot
    config=Path(os.environ["RESEARCH_FORECAST_CHECK"])
    manifest=json.loads(config.read_text(encoding="utf-8"))
    report=verify_pilot(config, tmp_path)
    assert report["matched"] == manifest["historical"]+manifest["pending"]
    assert report["pending"] == manifest["pending"]
    assert report["abstained"] == len(manifest["abstentions"])
