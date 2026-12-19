import json
import shutil
from hashlib import sha256
from pathlib import Path

import pytest


@pytest.fixture
def manifest(tmp_path):
    source = Path(__file__).parents[1] / "fixtures/filings/example-02"
    return shutil.copytree(source, tmp_path / "import") / "manifest.json"


@pytest.fixture
def archive(tmp_path):
    return tmp_path / "archive"


@pytest.fixture
def revise(manifest):
    """Simulate a fresh review of a fictional document after a deliberate edit."""
    def edit(name, before, after):
        path = manifest.parent / name
        original = path.read_bytes()
        assert before.encode() in original
        updated = original.replace(before.encode(), after.encode())
        path.write_bytes(updated)
        manifest.write_text(manifest.read_text().replace(
            sha256(original).hexdigest(), sha256(updated).hexdigest()
        ))
    return edit


@pytest.fixture
def amend_manifest(manifest):
    def edit(change):
        data = json.loads(manifest.read_text())
        change(data)
        manifest.write_text(json.dumps(data))
    return edit


@pytest.fixture
def imported(manifest, archive):
    from research.filings import FilingArchive, import_set

    def load():
        import_set(manifest, archive)
        return FilingArchive(archive)
    return load
