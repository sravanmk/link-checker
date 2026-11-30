import httpx
import pytest

from sitelinkcheck import DEFAULT_USER_AGENT
from sitelinkcheck.crawler import Crawler
from sitelinkcheck.robots import Robots, robots_url_for

UA = DEFAULT_USER_AGENT


def test_robots_url_for():
    assert robots_url_for("https://example.com/a/b?c=1") == "https://example.com/robots.txt"


def test_rules_are_matched_for_our_user_agent():
    robots = Robots.from_text(
        "User-agent: linkcheck\nDisallow: /admin/\n\nUser-agent: *\nDisallow: /\n",
        UA,
    )
    assert robots.can_fetch("https://example.com/blog/")
    assert not robots.can_fetch("https://example.com/admin/users")


def test_wildcard_rules_apply_when_no_specific_group():
    robots = Robots.from_text("User-agent: *\nDisallow: /private/\n", UA)
    assert robots.can_fetch("https://example.com/")
    assert not robots.can_fetch("https://example.com/private/x.html")


def _client(handler):
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


@pytest.mark.parametrize(
    ("status", "allowed"),
    [(404, True), (410, True), (500, False), (503, False)],
)
async def test_fetch_status_conventions(status, allowed):
    async with _client(lambda request: httpx.Response(status)) as client:
        robots = await Robots.fetch(client, "https://example.com/", UA)
    assert robots.can_fetch("https://example.com/page") is allowed


async def test_fetch_network_error_allows_everything():
    def handler(request):
        raise httpx.ConnectError("refused", request=request)

    async with _client(handler) as client:
        robots = await Robots.fetch(client, "https://example.com/", UA)
    assert robots.can_fetch("https://example.com/page")


async def test_crawler_skips_disallowed_pages(site, servers):
    result = await Crawler(site + "/", check_external=False).run()
    secret = site + "/private/secret.html"
    assert secret in result.skipped_robots
    assert secret not in result.results
    assert not any(path.startswith("/private/") for _, path, _ in servers.site.requests)


async def test_crawler_can_ignore_robots(site):
    result = await Crawler(site + "/", check_external=False, respect_robots=False).run()
    assert site + "/private/secret.html" in result.pages
    assert result.skipped_robots == []
    # the page hidden behind robots.txt links to a missing page
    assert site + "/never-crawled.html" in {issue.url for issue in result.broken}


async def test_sends_polite_user_agent(site, servers):
    await Crawler(site + "/", depth=0).run()
    agents = {ua for _, _, ua in servers.site.requests + servers.external.requests}
    assert agents == {"linkcheck/1.0 (+https://github.com/sravanmk/link-checker)"}
