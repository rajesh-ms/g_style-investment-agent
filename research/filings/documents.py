"""Parse local evidence as inert text. A missing citation never proves a claim."""

from lxml import etree, html

from .models import Amendment, InvalidSet


class InvalidEvidence(InvalidSet):
    """The archived documents do not substantiate a reviewed fact or event."""


def html_tree(data: bytes):
    try:
        root = html.fromstring(data, parser=html.HTMLParser(no_network=True))
    except (etree.ParserError, etree.XMLSyntaxError) as exc:
        raise InvalidEvidence("Unreadable document") from exc
    for node in root.xpath("//script|//style|//noscript|//template"):
        node.drop_tree()
    return root


def text(node) -> str:
    return " ".join(node.text_content().split())


def reviewed_note(event: Amendment, data: bytes) -> str:
    passage = " ".join(event.note.split())
    if text(html_tree(data)).count(passage) != 1:
        raise InvalidEvidence("Missing or ambiguous explanatory note")
    return passage
