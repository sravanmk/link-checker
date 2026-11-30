import httpx
import pytest

from sitelinkcheck.crawler import Crawler, crawl


def issue_map(result, kind):
    return {issue.url: issue for issue in result.by_kind(kind)}


async def test_full_crawl_of_fixture_site(site, servers):
    ext = servers.external_url
    result = await Crawler(site + "/").run()

    assert result.start_result.ok
    assert set(result.pages) == {
        f"{site}/",
        f"{site}/about.html",
        f"{site}/old-page",
        f"{site}/missing.html",
        f"{site}/docs/guide.html",
        f"{site}/docs/deep.html",
        f"{site}/docs/deeper.html",
    }

    broken = issue_map(result, "broken")
    assert set(broken) == {f"{site}/missing.html", f"{ext}/gone", f"{site}/does-not-exist-deep.html"}
    assert broken[f"{site}/missing.html"].status == 404
    assert broken[f"{site}/missing.html"].page == f"{site}/"
    assert broken[f"{ext}/gone"].status == 410

    redirects = issue_map(result, "redirect")
    assert list(redirects) == [f"{site}/old-page"]
    chain = redirects[f"{site}/old-page"].chain
    assert [(hop.url, hop.status) for hop in chain] == [
        (f"{site}/old-page", 301),
        (f"{site}/new-page", 302),
        (f"{site}/about.html", 200),
    ]

    missing_alt = result.missing_alt
    assert [(i.page, i.url) for i in missing_alt] == [(f"{site}/", f"{site}/img/banner.png")]

    # mailto:, tel:, javascript: and #fragments never become requests
    assert not any(url.startswith(("mailto", "tel", "javascript")) for url in result.results)
    # assets and external links are checked too
    assert result.results[f"{site}/style.css"].ok
    assert result.results[f"{site}/img/logo.png"].ok
    assert result.results[f"{ext}/ok"].ok


async def test_external_links_are_checked_but_never_crawled(site, servers):
    await Crawler(site + "/").run()
    methods = {path: [] for _, path, _ in servers.external.requests}
    for method, path, _ in servers.external.requests:
        methods[path].append(method)
    assert methods["/ok"] == ["HEAD"]
    # HEAD answered 405, so we retried with GET and the link counts as fine
    assert methods["/head-not-allowed"] == ["HEAD", "GET"]


async def test_head_405_falls_back_to_get_and_is_not_reported(site, servers):
    result = await Crawler(site + "/").run()
    assert result.results[f"{servers.external_url}/head-not-allowed"].status == 200
    assert f"{servers.external_url}/head-not-allowed" not in issue_map(result, "broken")


async def test_no_external(site, servers):
    result = await Crawler(site + "/", check_external=False).run()
    assert servers.external.requests == []
    assert result.skipped_external == 3
    assert all(issue.url.startswith(site) for issue in result.issues)


async def test_depth_zero_only_fetches_start_page(site):
    result = await Crawler(site + "/", depth=0, check_external=False).run()
    assert result.pages == [f"{site}/"]
    # links on the start page are still checked
    assert f"{site}/missing.html" in issue_map(result, "broken")
    assert f"{site}/does-not-exist-deep.html" not in result.results


async def test_depth_limits_how_far_links_are_followed(site):
    result = await Crawler(site + "/", depth=1, check_external=False).run()
    assert f"{site}/docs/guide.html" in result.pages
    assert f"{site}/docs/deep.html" not in result.pages
    # ...but the link to deep.html found on guide.html is still checked
    assert result.results[f"{site}/docs/deep.html"].ok


async def test_max_pages_caps_the_crawl(site):
    result = await Crawler(site + "/", max_pages=2, check_external=False).run()
    assert len(result.pages) == 2
    assert result.pages[0] == f"{site}/"


async def test_crawl_helper_and_concurrency_one(site):
    result = await crawl(site + "/", concurrency=1, check_external=False)
    assert len(result.broken) == 2


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"start_url": "mailto:x@example.com"}, "not an http"),
        ({"max_pages": 0}, "max_pages"),
        ({"depth": -1}, "depth"),
        ({"concurrency": 0}, "concurrency"),
    ],
)
def test_invalid_options(kwargs, message):
    options = {"start_url": "https://example.com"} | kwargs
    with pytest.raises(ValueError, match=message):
        Crawler(options.pop("start_url"), **options)


# -- MockTransport tests: error handling without any sockets -------------------


def mock_site(routes):
    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        action = routes.get(url)
        if action is None:
            return httpx.Response(404)
        if isinstance(action, Exception):
            raise type(action)(str(action), request=request)
        return action(request)

    return httpx.MockTransport(handler)


def html(body):
    return lambda request: httpx.Response(200, html=body)


async def test_network_errors_are_reported_as_broken():
    transport = mock_site(
        {
            "https://site.test/": html(
                '<a href="https://down.test/">down</a><a href="https://slow.test/">slow</a>'
            ),
            "https://down.test/": httpx.ConnectError("refused"),
            "https://slow.test/": httpx.ReadTimeout("timed out"),
        }
    )
    result = await Crawler("https://site.test/", respect_robots=False, transport=transport).run()
    errors = {issue.url: issue.error for issue in result.broken}
    assert errors == {"https://down.test/": "connection error", "https://slow.test/": "timeout"}


async def test_redirect_loop_is_broken():
    def loop(request):
        target = "/b" if request.url.path == "/a" else "/a"
        return httpx.Response(302, headers={"Location": target})

    transport = mock_site(
        {
            "https://site.test/": html('<a href="https://other.test/a">loop</a>'),
            "https://other.test/a": loop,
            "https://other.test/b": loop,
        }
    )
    result = await Crawler("https://site.test/", respect_robots=False, transport=transport).run()
    assert [(i.url, i.error) for i in result.broken] == [("https://other.test/a", "too many redirects")]


async def test_non_html_pages_are_not_parsed():
    transport = mock_site(
        {
            "https://site.test/": html('<a href="/data.txt">data</a>'),
            "https://site.test/data.txt": lambda r: httpx.Response(
                200, text='<a href="/should-not-be-found">x</a>', headers={"content-type": "text/plain"}
            ),
        }
    )
    result = await Crawler("https://site.test/", respect_robots=False, transport=transport).run()
    assert "https://site.test/should-not-be-found" not in result.results
    assert result.issues == []


async def test_redirect_to_another_host_is_not_crawled():
    transport = mock_site(
        {
            "https://site.test/": html('<a href="/moved">moved</a>'),
            "https://site.test/moved": lambda r: httpx.Response(301, headers={"Location": "https://elsewhere.test/"}),
            "https://elsewhere.test/": html('<a href="/secret">nope</a>'),
        }
    )
    result = await Crawler("https://site.test/", respect_robots=False, transport=transport).run()
    assert "https://elsewhere.test/secret" not in result.results
    assert [i.kind for i in result.issues] == ["redirect"]
