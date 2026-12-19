import json
import subprocess
import sys

import pytest

from research.filings import FilingArchive, InvalidSet, import_set


def test_import_freezes_reviewed_bytes(manifest, archive):
    instance = manifest.parent / "second.xml"
    second = json.loads(manifest.read_text())["filings"][1]
    expected_digest = second["documents"]["instance"]["sha256"]
    assert import_set(manifest, archive) == "example-02"
    original = instance.read_bytes()
    instance.unlink()
    store = FilingArchive(archive)
    assert store.read_blob(expected_digest) == original
    assert store.load("example-02").issuer == "EXAMPLE-02"


@pytest.mark.parametrize("mismatch", ["issuer", "filer", "accession", "form"])
def test_index_identity_cannot_be_supplied_by_unrelated_text(
    imported, revise, amend_manifest, mismatch
):
    if mismatch == "issuer":
        amend_manifest(lambda data: data.update(issuer="EXAMPLE-01"))
    else:
        original, changed = {
            "filer": ("CIK: 9999999902", "CIK: 9999999901"),
            "accession": ("9999999902-24-000001", "9999999902-24-000099"),
            "form": ("Form 10-K", "Form 10-Q"),
        }[mismatch]
        revise("first-index.htm", original, changed)
        revise("first-index.htm", "</body>", f"<p>See also {original}</p></body>")
    with pytest.raises(InvalidSet):
        imported()


@pytest.mark.parametrize("problem", [
    "missing", "escape", "alias", "digest", "block", "review", "date", "offset", "cik",
    "index", "form", "listing", "binding", "url", "duplicate", "roles", "set_id",
])
def test_import_rejects_invalid_set(manifest, archive, revise, problem):
    data = json.loads(manifest.read_text())
    first = data["filings"][0]
    doc = first["documents"]["instance"]
    match problem:
        case "missing":
            (manifest.parent / doc["path"]).unlink()
        case "escape":
            (manifest.parent.parent / "copy.xml").write_bytes((manifest.parent / doc["path"]).read_bytes())
            doc["path"] = "../copy.xml"
        case "alias":
            doc["path"] = "./first.xml"
        case "digest":
            doc["sha256"] = "a" * 64
        case "block":
            revise("first.htm", "EXAMPLE-02 annual report", "Your Request Originates from an Undeclared Automated Tool")
        case "review":
            del data["review"]["retention"]
        case "date":
            first["filed"] = "2024-02-16"
        case "offset":
            first["accepted"] = "2024-02-15T09:00:00-04:00"
        case "cik":
            first["cik"] = "9999999901"
        case "index":
            revise("first-index.htm", "9999999902-24-000001", "9999999902-24-000090")
        case "form":
            revise("first-index.htm", "10-K", "10-Q")
        case "listing":
            revise("first-index.htm", "first.xml", "other.xml")
        case "binding":
            first["primary_hash"] = doc["sha256"]
        case "url":
            doc["url"] = "https://example.invalid/first.xml"
        case "duplicate":
            manifest.write_text(manifest.read_text().replace('"approved": true', '"approved": false, "approved": true'))
        case "roles":
            del first["documents"]["primary"]
        case "set_id":
            data["set_id"] = "../outside"
    if problem not in {"block", "index", "form", "listing", "duplicate"}:
        manifest.write_text(json.dumps(data))
    with pytest.raises(InvalidSet):
        import_set(manifest, archive)
    assert not (archive / "sets/example-02.json").exists()


def test_changed_set_preserves_original(manifest, archive, revise):
    import_set(manifest, archive)
    import_set(manifest, archive)
    store = FilingArchive(archive)
    original = store.load("example-02")
    revise("amendment.htm", "annual report amendment", "amended report")
    with pytest.raises(InvalidSet):
        import_set(manifest, archive)
    assert store.load("example-02") == original
    assert b"annual report amendment" in store.read_blob(original.filings[2].primary_hash)


def test_import_cli(manifest, archive):
    command = [sys.executable, "-m", "research.filings", "import", manifest, "--archive", archive]
    success = subprocess.run(command, capture_output=True, text=True)
    assert success.returncode == 0 and "example-02" in success.stdout
    (manifest.parent / "second.xml").unlink()
    assert subprocess.run(command, capture_output=True).returncode != 0


@pytest.mark.parametrize(("filename", "before", "after"), [
    ("second.xml", "</xbrl>", ""),
    ("second.htm", "Total revenues", "Missing row"),
    ("amendment.htm", "unchanged", "revised"),
])
def test_incomplete_reviewed_evidence_never_becomes_selectable(
    manifest, archive, revise, filename, before, after
):
    revise(filename, before, after)
    with pytest.raises(InvalidSet):
        import_set(manifest, archive)
    assert not (archive / "sets/example-02.json").exists()
