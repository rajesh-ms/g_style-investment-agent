"""Validate a reviewed submission locally and publish its catalog entry last."""

import os
import re
from hashlib import sha256
from pathlib import Path
from tempfile import NamedTemporaryFile

from .documents import html_tree, reviewed_note, text
from .facts import resolve_annual
from .models import SET_ID, AnnualFiling, Filing, InvalidSet, ReviewedSet, parse_manifest


def _child(root: Path, name: str) -> Path:
    path = root / name
    if path.is_symlink() or path.is_junction() or path.resolve().parent != root.resolve():
        raise InvalidSet("Unexpected archive path")
    return path


def _read(path: Path) -> bytes:
    try:
        if not path.is_file() or path.stat().st_nlink != 1:
            raise InvalidSet("Missing or aliased document")
        return path.read_bytes()
    except OSError as exc:
        raise InvalidSet("Document unavailable") from exc


def _publish(path: Path, payload: bytes):
    """The hard link publishes a complete file atomically without replacing a peer."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, delete=False) as temp:
        temp.write(payload)
    try:
        os.link(temp.name, path)
    except FileExistsError:
        if _read(path) != payload:
            raise InvalidSet("Existing archive record differs; use a new set ID")
    finally:
        Path(temp.name).unlink()


def validate_index(filing: Filing, data: bytes, issuer: str):
    index = html_tree(data)
    titles = index.xpath("//title")
    forms = index.xpath("//*[@id='formName']") or index.xpath("//h1")
    companies = index.xpath("//*[contains(concat(' ', normalize-space(@class), ' '), ' companyName ')]")
    filers = [text(node) for node in companies or index.xpath("//p") if "(Filer)" in text(node)]
    if (len(titles) != 1
            or not re.fullmatch(rf"(?:EDGAR )?Filing Documents for {filing.accession}", text(titles[0]))
            or len(forms) != 1 or not re.match(rf"Form\s+{filing.form}(?![\w/])", text(forms[0]))
            or len(filers) != 1 or not re.fullmatch(
                rf"{re.escape(issuer)}\s*\(Filer\)\s*CIK\s*:\s*0*{int(filing.cik)}"
                r"(?:\s*\(see all company filings\))?", filers[0], re.IGNORECASE)):
        raise InvalidSet("Index identity mismatch")
    for label, expected in {
        "Filing Date": filing.filed.isoformat(),
        "Accepted": filing.accepted.strftime("%Y-%m-%d %H:%M:%S"),
        "Period of Report": filing.period_end.isoformat(),
    }.items():
        nodes = index.xpath("//div[normalize-space(.)=$label]/following-sibling::*[1]", label=label)
        if len(nodes) != 1 or text(nodes[0]) != expected or filing.accepted.microsecond:
            raise InvalidSet("Index date mismatch")
    for role, doc in filing.documents.items():
        if role == "index":
            continue
        expected_type = filing.form if role == "primary" else "XML"
        rows = index.xpath("//tr[.//a[normalize-space(.)=$name]]", name=doc.path)
        if len(rows) != 1 or expected_type not in [text(td) for td in rows[0].xpath("./td")]:
            raise InvalidSet("Document not listed under the expected role")


class FilingArchive:
    def __init__(self, root: Path):
        self.root = root.resolve()

    def _blob(self, digest: str) -> Path:
        if not re.fullmatch("[0-9a-f]{64}", digest):
            raise InvalidSet("Invalid digest")
        return _child(_child(self.root, "blobs"), digest)

    def _catalog(self, set_id: str) -> Path:
        if not re.fullmatch(SET_ID, set_id):
            raise InvalidSet("Invalid set ID")
        return _child(_child(self.root, "sets"), f"{set_id}.json")

    def read_blob(self, sha256: str) -> bytes:
        data = _read(self._blob(sha256))
        if _digest(data) != sha256:
            raise InvalidSet("Archive content differs from its digest")
        return data

    def load(self, set_id: str) -> ReviewedSet:
        catalog = self._catalog(set_id)
        raw = _read(catalog)
        if _read(_child(catalog.parent, f"{set_id}.sha256")) != _digest(raw).encode("ascii"):
            raise InvalidSet("Catalog differs from the reviewed import")
        reviewed = parse_manifest(raw)
        if reviewed.set_id != set_id:
            raise InvalidSet("Wrong catalog entry")
        return reviewed

    def _publish_reviewed(self, reviewed: ReviewedSet, blobs: dict[str, bytes]) -> None:
        catalog = self._catalog(reviewed.set_id)
        raw = reviewed.model_dump_json().encode()
        if catalog.exists() and _read(catalog) != raw:
            raise InvalidSet("Existing catalog differs; use a new set ID")
        for digest, payload in blobs.items():
            _publish(self._blob(digest), payload)
        pin = _child(catalog.parent, f"{reviewed.set_id}.sha256")
        _publish(pin, _digest(raw).encode("ascii"))
        _publish(catalog, raw)


def _digest(data: bytes) -> str:
    return sha256(data).hexdigest()


def import_set(manifest_path: Path, archive_root: Path) -> str:
    reviewed = parse_manifest(_read(_child(manifest_path.parent, manifest_path.name)))
    store = FilingArchive(archive_root)
    blobs = {}
    for filing in reviewed.filings:
        for role, doc in filing.documents.items():
            data = _read(_child(manifest_path.parent, doc.path))
            if not data or _digest(data) != doc.sha256:
                raise InvalidSet("Missing or changed source bytes")
            if b"undeclared automated tool" in data.lower() or b"request rate threshold exceeded" in data.lower():
                raise InvalidSet("Access notice instead of filing")
            if role == "index":
                validate_index(filing, data, reviewed.issuer)
            blobs[doc.sha256] = data
        if isinstance(filing, AnnualFiling):
            resolve_annual(filing, blobs[filing.documents["instance"].sha256],
                           blobs[filing.primary_hash], new_import=True)
        else:
            reviewed_note(filing, blobs[filing.primary_hash])
    try:
        store._publish_reviewed(reviewed, blobs)
    except OSError as exc:
        raise InvalidSet("Could not publish the archive") from exc
    return reviewed.set_id
