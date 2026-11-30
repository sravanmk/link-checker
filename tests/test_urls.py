import pytest

from sitelinkcheck.urls import normalize_url, same_site

BASE = "https://example.com/docs/guide.html"


@pytest.mark.parametrize(
    ("href", "expected"),
    [
        ("intro.html", "https://example.com/docs/intro.html"),
        ("../about", "https://example.com/about"),
        ("/contact", "https://example.com/contact"),
        ("//cdn.example.org/lib.js", "https://cdn.example.org/lib.js"),
        ("?page=2", "https://example.com/docs/guide.html?page=2"),
        ("intro.html#setup", "https://example.com/docs/intro.html"),
        ("  /padded  ", "https://example.com/padded"),
        ("HTTPS://Example.COM:443/Path", "https://example.com/Path"),
        ("http://example.com:80", "http://example.com/"),
        ("http://example.com:8080/x", "http://example.com:8080/x"),
    ],
)
def test_normalize_resolves_relative_urls(href, expected):
    assert normalize_url(href, BASE) == expected


@pytest.mark.parametrize(
    "href",
    [
        None,
        "",
        "   ",
        "#top",
        "mailto:hello@example.com",
        "tel:+15550100",
        "javascript:void(0)",
        "data:image/png;base64,AAAA",
        "ftp://files.example.com/a.zip",
        "http://example.com:notaport/",
        "http:///no-host",
    ],
)
def test_normalize_skips_uncheckable_links(href):
    assert normalize_url(href, BASE) is None


def test_normalize_absolute_without_base():
    assert normalize_url("https://Example.com") == "https://example.com/"


def test_normalize_keeps_query_but_drops_fragment():
    assert normalize_url("https://example.com/a?b=1#c") == "https://example.com/a?b=1"


def test_same_site_compares_host_and_port():
    assert same_site("https://example.com/a", "https://example.com/")
    assert not same_site("https://www.example.com/a", "https://example.com/")
    assert not same_site("http://127.0.0.1:8001/", "http://127.0.0.1:8000/")
