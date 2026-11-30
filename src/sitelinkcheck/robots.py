"""robots.txt handling built on :mod:`urllib.robotparser`."""

from __future__ import annotations

from urllib.parse import urlsplit, urlunsplit
from urllib.robotparser import RobotFileParser

import httpx


def robots_url_for(url: str) -> str:
    parts = urlsplit(url)
    return urlunsplit((parts.scheme, parts.netloc, "/robots.txt", "", ""))


class Robots:
    """robots.txt rules for a single site.

    Follows the usual conventions: a missing robots.txt (4xx) allows
    everything, a server error (5xx) disallows everything, and a network
    error allows everything (we would not be able to crawl anyway).
    """

    def __init__(self, user_agent: str, parser: RobotFileParser | None = None) -> None:
        self.user_agent = user_agent
        self._parser = parser

    @classmethod
    def from_text(cls, text: str, user_agent: str) -> "Robots":
        parser = RobotFileParser()
        parser.parse(text.splitlines())
        return cls(user_agent, parser)

    @classmethod
    def allow_all(cls, user_agent: str) -> "Robots":
        return cls(user_agent, None)

    @classmethod
    def disallow_all(cls, user_agent: str) -> "Robots":
        parser = RobotFileParser()
        parser.disallow_all = True
        return cls(user_agent, parser)

    @classmethod
    async def fetch(cls, client: httpx.AsyncClient, site_url: str, user_agent: str) -> "Robots":
        try:
            response = await client.get(robots_url_for(site_url))
        except httpx.HTTPError:
            return cls.allow_all(user_agent)
        if response.status_code >= 500:
            return cls.disallow_all(user_agent)
        if response.status_code >= 400:
            return cls.allow_all(user_agent)
        return cls.from_text(response.text, user_agent)

    def can_fetch(self, url: str) -> bool:
        if self._parser is None:
            return True
        # RobotFileParser matches on the product token, e.g. "linkcheck".
        token = self.user_agent.split("/", 1)[0].strip()
        return self._parser.can_fetch(token, url)
