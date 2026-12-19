"""Dated, local SEC risk sections. Never fetch or return the prose."""

import re
from urllib.parse import urlsplit

from lxml import html

from .pilot_facts import age


_RISK = frozenset("adverse decline default disruption impairment litigation loss losses "
                  "shortage uncertainty volatility".split())


def _density(raw, form):
    parser = html.HTMLParser(encoding="utf-8", no_network=True, recover=True)
    root = html.fromstring(raw, parser=parser)
    for el in root.xpath('//head|//script|//style|//*[name()="ix:header"]'):
        el.tail = " " + (el.tail or "")
        el.drop_tree()
    text = " ".join(" ".join(root.itertext()).lower().split())
    stop = r"\bitem\s+1b\b" if form == "10-K" else r"\bitem\s+2\b"
    # Skip table-of-contents entries and short references to another filing.
    sections = re.findall(r"\bitem\s+1a\b[\W_]{0,15}risk factors\b(.*?)" + stop, text)
    words = re.findall("[a-z]+", max(sections, key=len, default=""))
    if len(words) >= 100:
        return sum(w in _RISK for w in words) / len(words)


def documents(archive, symbol, cik, recent):
    result = []
    for form in ("10-K", "10-Q", "20-F", "40-F"):
        name = f"sec/{symbol}.{form}.htm.gz"
        if name not in archive.receipts and not (archive.root / name).exists():
            continue
        raw = archive.read(name)
        path = urlsplit(archive.receipts[name]["url"]).path
        matches = []
        for i, kind in enumerate(recent["form"]):
            if kind != form:
                continue
            accession = recent["accessionNumber"][i]
            document = recent["primaryDocument"][i]
            if path == f"/Archives/edgar/data/{cik}/{accession.replace('-', '')}/{document}":
                matches.append((i, accession))
        if len(matches) != 1:
            raise ValueError("Unmatched SEC document")
        if form in ("10-K", "10-Q"):
            i, accession = matches[0]
            result.append(dict(source=name, filed=recent["filingDate"][i],
                               period=recent["reportDate"][i], accession=accession,
                               form=form, density=_density(raw, form)))
    return result


def available(documents, cut):
    return max((d for d in documents if d["filed"] < cut and d["density"] is not None
                and 0 <= age(cut, d["period"]) <= (450 if d["form"] == "10-K" else 150)),
               key=lambda d: d["filed"], default=None)
