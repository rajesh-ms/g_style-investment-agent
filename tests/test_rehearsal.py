"""Exercise the acceptance gate with the bundled fictional archive."""

import json

import pytest

from test_private_filings import reconcile


@pytest.mark.parametrize("replacement", ["repeat", "before", "late"])
def test_rehearsal_must_cross_the_amendment_boundary(manifest, tmp_path, replacement):
    worksheet = manifest.parent / "expected.json"
    expected = json.loads(worksheet.read_text("utf-8"))
    cases = expected["cases"]
    if replacement == "late":
        cases[-1]["at"] = "2025-05-03T05:00:01Z"
    else:
        cases[-1] = cases[-2].copy()
        if replacement == "before":
            cases[-1]["at"] = "2025-05-03T04:59:58Z"
    worksheet.write_text(json.dumps(expected), encoding="utf-8")
    with pytest.raises(AssertionError):
        reconcile(manifest.parent, tmp_path)
