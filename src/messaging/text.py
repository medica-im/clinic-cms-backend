"""A message body as stored: plain text, its links noted, never made clickable."""
import re
import unicodedata
from dataclasses import dataclass
from urllib.parse import urlsplit

# Bidi embeddings, overrides and isolates, and the direction marks: invisible,
# and able to make a link read as another one. Other format characters stay:
# the zero-width joiner holds emoji sequences together.
_DIRECTION_CONTROLS = dict.fromkeys(
    map(ord, "‪‫‬‭‮⁦⁧⁨⁩‎‏؜")
)
_URL = re.compile(r"\bhttps?://[^\s<>\"'()\[\]]+", re.IGNORECASE)
_TRAILING = ".,;:!?"


@dataclass(frozen=True)
class Link:
    url: str
    host: str
    # What the reader is shown: an international host in its xn-- form.
    host_ascii: str


def clean_body(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n").translate(_DIRECTION_CONTROLS)
    text = "".join(c for c in text if c in "\n\t" or unicodedata.category(c) != "Cc")
    return unicodedata.normalize("NFC", text).strip()


def clean_name(text: str) -> str:
    """A name a sender typed: one line, no direction or control characters."""
    text = text.translate(_DIRECTION_CONTROLS)
    text = "".join(" " if c.isspace() else c for c in text if c.isspace() or unicodedata.category(c) != "Cc")
    return unicodedata.normalize("NFC", " ".join(text.split()))


def _ascii(host: str) -> str:
    try:
        return host.encode("idna").decode("ascii")
    except UnicodeError:
        return host


def links_in(text: str) -> list[Link]:
    links = []
    for match in _URL.finditer(text):
        url = match.group().rstrip(_TRAILING)
        host = urlsplit(url).hostname
        if host:
            links.append(Link(url=url, host=host, host_ascii=_ascii(host)))
    return links
