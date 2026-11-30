"""Async crawler: fetches same-site pages and checks every link it finds."""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field

import httpx

from . import DEFAULT_USER_AGENT
from .extract import extract_links
from .robots import Robots
from .urls import normalize_url, same_site

HTML_TYPES = ("text/html", "application/xhtml+xml")

# Status codes for which a HEAD answer is not trusted and we retry with GET.
_HEAD_RETRY_STATUSES = {400, 403, 404, 405, 406, 429, 500, 501, 502, 503}


@dataclass
class Hop:
    """One response in a redirect chain."""

    url: str
    status: int


@dataclass
class LinkResult:
    """Outcome of requesting a single URL."""

    url: str
    status: int | None = None
    error: str | None = None
    chain: list[Hop] = field(default_factory=list)  # empty when there was no redirect

    @property
    def ok(self) -> bool:
        return self.error is None and self.status is not None and self.status < 400

    @property
    def redirected(self) -> bool:
        return bool(self.chain)

    @property
    def final_url(self) -> str:
        return self.chain[-1].url if self.chain else self.url


@dataclass
class Issue:
    """A problem found while crawling, tied to the page it appeared on."""

    kind: str  # "broken" | "redirect" | "missing-alt"
    page: str
    url: str
    status: int | None = None
    error: str | None = None
    chain: list[Hop] = field(default_factory=list)


@dataclass
class CrawlResult:
    start_url: str
    pages: list[str] = field(default_factory=list)
    results: dict[str, LinkResult] = field(default_factory=dict)
    issues: list[Issue] = field(default_factory=list)
    skipped_robots: list[str] = field(default_factory=list)
    skipped_external: int = 0
    elapsed: float = 0.0

    def by_kind(self, kind: str) -> list[Issue]:
        return [issue for issue in self.issues if issue.kind == kind]

    @property
    def broken(self) -> list[Issue]:
        return self.by_kind("broken")

    @property
    def redirects(self) -> list[Issue]:
        return self.by_kind("redirect")

    @property
    def missing_alt(self) -> list[Issue]:
        return self.by_kind("missing-alt")

    @property
    def start_result(self) -> LinkResult | None:
        return self.results.get(self.start_url)


def _describe_error(exc: Exception) -> str:
    if isinstance(exc, httpx.TooManyRedirects):
        return "too many redirects"
    if isinstance(exc, httpx.TimeoutException):
        return "timeout"
    if isinstance(exc, httpx.ConnectError):
        return "connection error"
    if isinstance(exc, httpx.UnsupportedProtocol):
        return "unsupported protocol"
    return type(exc).__name__


def _chain(response: httpx.Response) -> list[Hop]:
    if not response.history:
        return []
    hops = [Hop(str(r.url), r.status_code) for r in response.history]
    hops.append(Hop(str(response.url), response.status_code))
    return hops


class Crawler:
    """Breadth-first crawler for a single site.

    * Pages on the same host as ``start_url`` are fetched with GET and parsed
      for links, up to ``max_pages`` pages and ``depth`` hops from the start.
    * Every other link (external links, images, assets, pages beyond the
      limits) is only *checked*: HEAD first, falling back to GET.
    * ``robots.txt`` of the crawled site is respected for both.
    """

    def __init__(
        self,
        start_url: str,
        *,
        max_pages: int = 200,
        depth: int = 3,
        concurrency: int = 10,
        timeout: float = 10.0,
        check_external: bool = True,
        respect_robots: bool = True,
        user_agent: str = DEFAULT_USER_AGENT,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        normalized = normalize_url(start_url)
        if normalized is None:
            raise ValueError(f"not an http(s) URL: {start_url!r}")
        if max_pages < 1:
            raise ValueError("max_pages must be >= 1")
        if depth < 0:
            raise ValueError("depth must be >= 0")
        if concurrency < 1:
            raise ValueError("concurrency must be >= 1")
        self.start_url = normalized
        self.max_pages = max_pages
        self.depth = depth
        self.concurrency = concurrency
        self.timeout = timeout
        self.check_external = check_external
        self.respect_robots = respect_robots
        self.user_agent = user_agent
        self._transport = transport
        self._robots = Robots.allow_all(user_agent)

    # -- HTTP helpers -------------------------------------------------------

    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            headers={"User-Agent": self.user_agent},
            timeout=self.timeout,
            follow_redirects=True,
            max_redirects=10,
            limits=httpx.Limits(max_connections=self.concurrency),
            transport=self._transport,
        )

    async def _fetch_page(self, client: httpx.AsyncClient, url: str) -> tuple[LinkResult, str | None, str]:
        """GET a page. Returns (result, html or None, final URL)."""
        async with self._sem:
            try:
                response = await client.get(url)
            except httpx.HTTPError as exc:
                return LinkResult(url, error=_describe_error(exc)), None, url
        result = LinkResult(url, status=response.status_code, chain=_chain(response))
        content_type = response.headers.get("content-type", "").split(";")[0].strip().lower()
        html = response.text if result.ok and content_type in HTML_TYPES else None
        return result, html, str(response.url)

    async def _check(self, client: httpx.AsyncClient, url: str) -> LinkResult:
        """HEAD a URL, falling back to a streamed GET if HEAD fails or looks wrong."""
        async with self._sem:
            head_error: str | None = None
            try:
                response = await client.head(url)
                if response.status_code not in _HEAD_RETRY_STATUSES:
                    return LinkResult(url, status=response.status_code, chain=_chain(response))
            except httpx.TooManyRedirects as exc:
                return LinkResult(url, error=_describe_error(exc))
            except httpx.HTTPError as exc:
                head_error = _describe_error(exc)
                if head_error in ("connection error", "unsupported protocol"):
                    return LinkResult(url, error=head_error)
            try:
                async with client.stream("GET", url) as response:
                    return LinkResult(url, status=response.status_code, chain=_chain(response))
            except httpx.HTTPError as exc:
                return LinkResult(url, error=_describe_error(exc) if head_error is None else head_error)

    # -- crawl --------------------------------------------------------------

    async def run(self) -> CrawlResult:
        started = time.perf_counter()
        crawl = CrawlResult(start_url=self.start_url)
        self._sem = asyncio.Semaphore(self.concurrency)
        # (page, url, kind, has_alt) in discovery order, de-duplicated
        refs: dict[tuple[str, str, str], bool] = {}
        crawled: set[str] = set()

        async with self._client() as client:
            if self.respect_robots:
                self._robots = await Robots.fetch(client, self.start_url, self.user_agent)

            frontier = [self.start_url]
            for level in range(self.depth + 1):
                batch: list[str] = []
                for url in frontier:
                    if url in crawled or len(crawled) + len(batch) >= self.max_pages:
                        continue
                    if not self._robots.can_fetch(url):
                        if url not in crawl.skipped_robots:
                            crawl.skipped_robots.append(url)
                        continue
                    if url not in batch:
                        batch.append(url)
                if not batch:
                    break
                crawled.update(batch)

                fetched = await asyncio.gather(*(self._fetch_page(client, url) for url in batch))
                next_frontier: list[str] = []
                for url, (result, html, final_url) in zip(batch, fetched):
                    crawl.results[url] = result
                    crawl.pages.append(url)
                    if html is None or not same_site(final_url, self.start_url):
                        continue
                    crawled.add(final_url)
                    for link in extract_links(html, final_url).links:
                        key = (url, link.url, link.kind)
                        refs[key] = refs.get(key, True) and link.has_alt
                        if link.kind == "a" and level < self.depth and same_site(link.url, self.start_url):
                            next_frontier.append(link.url)
                frontier = next_frontier

            # Check everything that was referenced but not fetched as a page.
            to_check: list[str] = []
            for _page, url, _kind in refs:
                if url in crawl.results or url in to_check:
                    continue
                if same_site(url, self.start_url):
                    if not self._robots.can_fetch(url):
                        if url not in crawl.skipped_robots:
                            crawl.skipped_robots.append(url)
                        continue
                elif not self.check_external:
                    crawl.skipped_external += 1
                    continue
                to_check.append(url)
            checked = await asyncio.gather(*(self._check(client, url) for url in to_check))
            for result in checked:
                crawl.results[result.url] = result

        crawl.issues = self._issues(refs, crawl.results)
        crawl.elapsed = time.perf_counter() - started
        return crawl

    @staticmethod
    def _issues(refs: dict[tuple[str, str, str], bool], results: dict[str, LinkResult]) -> list[Issue]:
        issues: list[Issue] = []
        for (page, url, kind), has_alt in refs.items():
            if kind == "img" and not has_alt:
                issues.append(Issue("missing-alt", page, url))
            result = results.get(url)
            if result is None:
                continue
            if not result.ok:
                issues.append(Issue("broken", page, url, result.status, result.error, result.chain))
            elif result.redirected:
                issues.append(Issue("redirect", page, url, result.status, None, result.chain))
        order = {"broken": 0, "redirect": 1, "missing-alt": 2}
        issues.sort(key=lambda i: (order[i.kind], i.page, i.url))
        return issues


async def crawl(start_url: str, **options) -> CrawlResult:
    """Convenience wrapper: ``await crawl("https://example.com", max_pages=50)``."""
    return await Crawler(start_url, **options).run()
