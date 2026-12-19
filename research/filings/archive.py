"""Validate a reviewed submission locally and publish its catalog entry last."""

import os
import re
from hashlib import sha256
from pathlib import Path
from tempfile import NamedTemporaryFile

from lxml import etree, html

from .models import SET_ID, Filing, InvalidSet, ReviewedSet, parse_manifest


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


def html_tree(data: bytes):
    try:
        root = html.fromstring(data, parser=html.HTMLParser(no_network=True))
    except (etree.ParserError, etree.XMLSyntaxError) as exc:
        raise InvalidSet("Unreadable document") from exc
    for node in root.xpath("//script|//style|//noscript|//template"):
        node.drop_tree()
    return root


def text(node) -> str:
    return " ".join(node.text_content().split())


def validate_index(filing: Filing, data: bytes):
    index = html_tree(data)
    body = " ".join(index.itertext())
    if (filing.accession not in body
            or not re.search(rf"CIK:\s*0*{int(filing.cik)}\b", body)
            or not re.search(rf"\bForm\s+{filing.form}(?![\w/])", body)):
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
        reviewed = parse_manifest(_read(self._catalog(set_id)))
        if reviewed.set_id != set_id:
            raise InvalidSet("Wrong catalog entry")
        return reviewed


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
                validate_index(filing, data)
            blobs[doc.sha256] = data
    try:
        for digest, payload in blobs.items():
            _publish(store._blob(digest), payload)
        _publish(store._catalog(reviewed.set_id), reviewed.model_dump_json().encode())
    except OSError as exc:
        raise InvalidSet("Could not publish the archive") from exc
    return reviewed.set_id
