"""Extract links and images from HTML using the standard library parser."""

from __future__ import annotations

from dataclasses import dataclass
from html.parser import HTMLParser

from .urls import normalize_url


@dataclass(frozen=True)
class Link:
    """A reference found on a page."""

    url: str
    kind: str  # "a" | "img" | "link" | "script" | "iframe" | "source"
    has_alt: bool = True  # only meaningful for images


@dataclass
class PageLinks:
    links: list[Link]

    @property
    def anchors(self) -> list[Link]:
        return [link for link in self.links if link.kind == "a"]

    @property
    def images(self) -> list[Link]:
        return [link for link in self.links if link.kind == "img"]


# tag -> attribute holding the URL
_URL_ATTRS = {
    "a": "href",
    "area": "href",
    "img": "src",
    "link": "href",
    "script": "src",
    "iframe": "src",
    "source": "src",
}

# <link rel=...> values that point at something worth checking
_CHECKED_LINK_RELS = {"stylesheet", "icon", "shortcut", "apple-touch-icon", "canonical", "manifest"}


class _Extractor(HTMLParser):
    def __init__(self, base_url: str) -> None:
        super().__init__(convert_charrefs=True)
        self.base_url = base_url
        self.links: list[Link] = []
        self._seen_base = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr = dict(attrs)
        if tag == "base" and not self._seen_base and attr.get("href"):
            resolved = normalize_url(attr["href"], self.base_url)
            if resolved:
                self.base_url = resolved
                self._seen_base = True
            return

        name = _URL_ATTRS.get(tag)
        if name is None:
            return
        if tag == "link":
            rels = set((attr.get("rel") or "").lower().split())
            if not rels & _CHECKED_LINK_RELS:
                return
        if tag == "a" and "download" in attr and not attr.get("href"):
            return

        url = normalize_url(attr.get(name), self.base_url)
        if url is None:
            return
        kind = "a" if tag == "area" else tag
        has_alt = True
        if tag == "img":
            # alt="" is valid for decorative images; only a *missing* attribute is an issue.
            has_alt = "alt" in attr
        self.links.append(Link(url=url, kind=kind, has_alt=has_alt))

    handle_startendtag = handle_starttag


def extract_links(html: str, base_url: str) -> PageLinks:
    """Parse ``html`` and return every checkable reference, resolved against ``base_url``.

    The order of appearance is preserved; duplicates are kept so callers can decide.
    """
    parser = _Extractor(base_url)
    parser.feed(html)
    parser.close()
    return PageLinks(links=parser.links)
