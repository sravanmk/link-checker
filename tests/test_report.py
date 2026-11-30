import csv
import io
import json

import pytest

from sitelinkcheck.cli import main
from sitelinkcheck.crawler import CrawlResult, Hop, Issue
from sitelinkcheck.report import format_chain, render

ROOT = "https://example.com/"


@pytest.fixture
def result():
    chain = [Hop("https://example.com/old", 301), Hop("https://example.com/new", 200)]
    return CrawlResult(
        start_url=ROOT,
        pages=[ROOT, "https://example.com/about"],
        issues=[
            Issue("broken", ROOT, "https://example.com/missing", status=404),
            Issue("broken", "https://example.com/about", "https://example.com/missing", status=404),
            Issue("broken", ROOT, "https://down.example.org/", error="connection error"),
            Issue("redirect", ROOT, "https://example.com/old", status=200, chain=chain),
            Issue("missing-alt", "https://example.com/about", "https://example.com/hero.jpg"),
        ],
        skipped_robots=["https://example.com/admin/"],
        elapsed=0.5,
    )


def test_text_report_groups_pages_and_shortens_same_site_urls(result):
    text = render(result, "text")
    assert "linkcheck report for https://example.com/" in text
    assert "Broken links (2)" in text  # two distinct URLs
    assert "  404    /missing\n         found on: /, /about\n" in text
    assert "connection error https://down.example.org/" in text
    assert "chain:   [301] /old -> [200] /new" in text
    assert "Images missing alt text (1)" in text
    assert "Skipped by robots.txt (1)\n  /admin/" in text
    assert text.rstrip().endswith("Summary: 3 broken, 1 redirect(s), 1 image(s) missing alt text")


def test_text_report_when_clean():
    text = render(CrawlResult(start_url=ROOT, pages=[ROOT]), "text")
    assert "No issues found." in text
    assert "Broken links" not in text


def test_json_report(result):
    data = json.loads(render(result, "json"))
    assert data["summary"]["broken"] == 3
    assert data["summary"]["pages_crawled"] == 2
    assert data["issues"][0] == {
        "type": "broken",
        "page": ROOT,
        "url": "https://example.com/missing",
        "status": 404,
        "error": None,
        "redirect_chain": [],
    }
    redirect = next(i for i in data["issues"] if i["type"] == "redirect")
    assert redirect["redirect_chain"][0] == {"url": "https://example.com/old", "status": 301}


def test_csv_report(result):
    rows = list(csv.DictReader(io.StringIO(render(result, "csv"))))
    assert len(rows) == 5
    assert rows[0]["type"] == "broken" and rows[0]["status"] == "404"
    assert rows[2]["error"] == "connection error" and rows[2]["status"] == ""
    assert rows[3]["redirect_chain"] == "[301] https://example.com/old -> [200] https://example.com/new"


def test_format_chain_full_urls():
    assert format_chain([Hop("http://a/x", 302), Hop("http://b/y", 200)]) == "[302] http://a/x -> [200] http://b/y"


def test_unknown_format(result):
    with pytest.raises(ValueError, match="unknown format"):
        render(result, "xml")


# -- CLI ---------------------------------------------------------------------


def test_cli_exit_code_1_when_broken_links(site, capsys):
    code = main([site + "/", "--no-external"])
    out = capsys.readouterr().out
    assert code == 1
    assert "Broken links (2)" in out


def test_cli_exit_code_0_when_clean(site, capsys):
    code = main([site + "/about.html", "--depth", "0"])
    assert code == 0
    assert "No issues found." in capsys.readouterr().out


def test_cli_exit_code_2_when_start_url_fails(site, capsys):
    code = main([site + "/missing.html"])
    assert code == 2
    assert "HTTP 404" in capsys.readouterr().err


def test_cli_exit_code_2_when_start_url_blocked_by_robots(site, capsys):
    assert main([site + "/private/secret.html"]) == 2
    assert "robots.txt" in capsys.readouterr().err


def test_cli_writes_csv_to_file(site, tmp_path, capsys):
    out = tmp_path / "report.csv"
    code = main([site + "/", "--format", "csv", "--output", str(out), "--depth", "1"])
    assert code == 1
    rows = list(csv.DictReader(out.open()))
    assert {row["type"] for row in rows} == {"broken", "redirect", "missing-alt"}
    assert capsys.readouterr().out == ""


def test_cli_json_to_stdout(site, capsys):
    main([site + "/", "--format", "json", "--max-pages", "1"])
    data = json.loads(capsys.readouterr().out)
    assert data["summary"]["pages_crawled"] == 1


def test_cli_rejects_bad_url(capsys):
    with pytest.raises(SystemExit) as exc:
        main(["ftp://example.com"])
    assert exc.value.code == 2
