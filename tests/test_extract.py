from sitelinkcheck.extract import extract_links

BASE = "https://example.com/blog/post.html"


def urls(page):
    return [link.url for link in page.links]


def test_extracts_anchors_and_images_resolved_against_page():
    html = """
    <a href="next.html">Next</a>
    <a href="/">Home</a>
    <img src="pic.jpg" alt="A picture">
    """
    page = extract_links(html, BASE)
    assert [l.url for l in page.anchors] == [
        "https://example.com/blog/next.html",
        "https://example.com/",
    ]
    assert [l.url for l in page.images] == ["https://example.com/blog/pic.jpg"]


def test_skips_fragments_and_non_http_schemes():
    html = """
    <a href="#comments">Comments</a>
    <a href="mailto:me@example.com">Mail</a>
    <a href="tel:123">Call</a>
    <a href="javascript:alert(1)">JS</a>
    <a>No href</a>
    <a href="real.html#section">Real</a>
    """
    assert urls(extract_links(html, BASE)) == ["https://example.com/blog/real.html"]


def test_missing_alt_is_detected_but_empty_alt_is_fine():
    html = """
    <img src="a.png">
    <img src="b.png" alt="">
    <img src="c.png" alt="described"/>
    <img src="d.png" ALT="upper-case attribute">
    """
    images = extract_links(html, BASE).images
    assert [(img.url.rsplit("/", 1)[1], img.has_alt) for img in images] == [
        ("a.png", False),
        ("b.png", True),
        ("c.png", True),
        ("d.png", True),
    ]


def test_base_tag_changes_resolution():
    html = '<head><base href="https://cdn.example.com/assets/"></head><a href="x.html">x</a>'
    assert urls(extract_links(html, BASE)) == ["https://cdn.example.com/assets/x.html"]


def test_checks_assets_but_not_every_link_rel():
    html = """
    <link rel="stylesheet" href="/site.css">
    <link rel="preconnect" href="https://fonts.example.com">
    <link rel="icon" href="/favicon.ico">
    <script src="/app.js"></script>
    <iframe src="https://video.example.com/embed/1"></iframe>
    """
    assert urls(extract_links(html, BASE)) == [
        "https://example.com/site.css",
        "https://example.com/favicon.ico",
        "https://example.com/app.js",
        "https://video.example.com/embed/1",
    ]


def test_area_tags_count_as_anchors_and_entities_are_decoded():
    html = '<map><area href="/a?x=1&amp;y=2"></map>'
    page = extract_links(html, BASE)
    assert [l.url for l in page.anchors] == ["https://example.com/a?x=1&y=2"]


def test_tolerates_broken_markup():
    html = "<a href='ok.html'>unterminated <img src=x.png <p>"
    assert "https://example.com/blog/ok.html" in urls(extract_links(html, BASE))
