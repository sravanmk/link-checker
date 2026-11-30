# link-checker

[![tests](https://github.com/sravanmk/link-checker/actions/workflows/ci.yml/badge.svg)](https://github.com/sravanmk/link-checker/actions/workflows/ci.yml)

A fast Python CLI that crawls a website and reports **broken links**, **redirect chains** and **images missing alt text**, as a readable terminal report, JSON or CSV.

```console
$ linkcheck https://example.com --max-pages 200 --depth 3 --format text
```

## Features

- **Async and concurrent.** Built on `httpx`, with a configurable cap on simultaneous requests.
- **Stays on your site.** Only same-host pages are crawled. External links are *checked* but never followed: `HEAD` first, falling back to `GET` when a server rejects or mishandles `HEAD`.
- **Full redirect chains.** Every hop is reported with its status code, e.g. `[301] /old -> [302] /new -> [200] /about`.
- **Accessibility check.** Flags `<img>` tags with no `alt` attribute. An empty `alt=""` is treated as intentional, since it marks decorative images.
- **Checks more than anchors.** Images, stylesheets, scripts, icons and iframes are checked as well.
- **Polite by default.** Respects `robots.txt` (via `urllib.robotparser`) and identifies itself as `linkcheck/1.0 (+https://github.com/sravanmk/link-checker)`.
- **CI-friendly.** Exits non-zero when broken links are found, and can write JSON or CSV for further processing.
- **Light on dependencies.** It needs only `httpx`. HTML is parsed with the standard library's `html.parser`.

## Install

```bash
pip install git+https://github.com/sravanmk/link-checker
```

Requires Python 3.10+. The command is `linkcheck` and the import package is `sitelinkcheck`.

## Usage

```bash
linkcheck https://example.com                              # text report to stdout
linkcheck https://example.com --depth 1 --no-external      # quick check of internal links only
linkcheck https://example.com --format json > report.json
linkcheck https://example.com --format csv --output report.csv
```

| Option | Default | Description |
| --- | --- | --- |
| `url` | (required) | Start URL. Pages on the same host (and port) are crawled. |
| `--max-pages N` | `200` | Maximum number of same-site pages to fetch and parse. |
| `--depth N` | `3` | How many clicks away from the start page to crawl. `0` = only the start page (its links are still checked). |
| `--concurrency N` | `10` | Maximum simultaneous requests. |
| `--timeout SECONDS` | `10` | Per-request timeout. |
| `--format text\|json\|csv` | `text` | Report format. |
| `-o, --output FILE` | stdout | Write the report to a file. |
| `--external / --no-external` | on | Check the status of links to other hosts. |
| `--robots / --no-robots` | on | Respect the crawled site's `robots.txt`. |
| `--user-agent UA` | `linkcheck/1.0 (+https://github.com/sravanmk/link-checker)` | User-Agent header. |
| `--version` | | Print the version and exit. |

What counts as an issue:

| Type | Meaning |
| --- | --- |
| `broken` | Status 4xx/5xx, or a network error (`connection error`, `timeout`, `too many redirects`). |
| `redirect` | The link works but goes through one or more redirects. Update it to point at the final URL. |
| `missing-alt` | An `<img>` without an `alt` attribute. |

Every issue records the page it was found on, the link URL, the status or error, and the redirect chain.

## Sample output

This is real output from running against the fixture site that the test suite uses (`python tests/fixture_server.py` serves it on ports 8000 and 8001, with port 8001 standing in for an external site):

```console
$ linkcheck http://127.0.0.1:8000/
linkcheck report for http://127.0.0.1:8000/
Crawled 7 page(s), checked 16 unique URL(s) in 0.05s

Broken links (3)
----------------
  404    /missing.html
         found on: /
  410    http://127.0.0.1:8001/gone
         found on: /
  404    /does-not-exist-deep.html
         found on: /docs/deeper.html

Redirects (1)
-------------
  301    /old-page
         chain:   [301] /old-page -> [302] /new-page -> [200] /about.html
         found on: /

Images missing alt text (1)
---------------------------
  /img/banner.png
         found on: /

Skipped by robots.txt (1)
  /private/secret.html

Summary: 3 broken, 1 redirect(s), 1 image(s) missing alt text
$ echo $?
1
```

CSV (one row per occurrence):

```console
$ linkcheck http://127.0.0.1:8000/ --format csv --depth 1
type,page,url,status,error,redirect_chain
broken,http://127.0.0.1:8000/,http://127.0.0.1:8000/missing.html,404,,
broken,http://127.0.0.1:8000/,http://127.0.0.1:8001/gone,410,,
redirect,http://127.0.0.1:8000/,http://127.0.0.1:8000/old-page,200,,[301] http://127.0.0.1:8000/old-page -> [302] http://127.0.0.1:8000/new-page -> [200] http://127.0.0.1:8000/about.html
missing-alt,http://127.0.0.1:8000/,http://127.0.0.1:8000/img/banner.png,,,
```

JSON output has the shape `{"start_url", "elapsed_seconds", "summary", "issues": [...], "pages", "skipped_robots"}`. Each issue has `type`, `page`, `url`, `status`, `error` and `redirect_chain` (a list of `{"url", "status"}` hops).

## Using it in CI

| Exit code | Meaning |
| --- | --- |
| `0` | No broken links. Redirects and missing alt text are reported but do not fail the run. |
| `1` | At least one broken link was found. |
| `2` | Usage error, or the start URL could not be fetched or is blocked by `robots.txt`. |

GitHub Actions example that checks a deployed docs site and keeps the CSV as an artifact:

```yaml
- name: Check links
  run: |
    pip install git+https://github.com/sravanmk/link-checker
    linkcheck https://docs.example.com --depth 5 --format csv --output links.csv
- uses: actions/upload-artifact@v4
  if: always()
  with:
    name: link-report
    path: links.csv
```

## Use as a library

```python
import asyncio
from sitelinkcheck.crawler import crawl
from sitelinkcheck.report import render

result = asyncio.run(crawl("https://example.com", max_pages=50, check_external=False))
print(len(result.broken), "broken links")
print(render(result, "json"))
```

## How it works

1. Fetch `robots.txt` for the start host. A 4xx means everything is allowed, a 5xx means nothing is.
2. Crawl breadth-first, one depth level at a time. Each level's pages are fetched concurrently with `GET`, then parsed for `<a>`, `<area>`, `<img>`, `<link>`, `<script>`, `<iframe>` and `<source>` URLs. URLs are resolved against the page (honouring `<base>`), fragments are stripped, and `mailto:`, `tel:`, `javascript:` and `data:` links are skipped.
3. Every referenced URL that was not crawled as a page (external links, assets, pages beyond the depth or page limit) is checked once with `HEAD`. If that errors or returns a status that servers often get wrong for `HEAD`, such as 405, it falls back to a streamed `GET`, so bodies are not downloaded.
4. The results are joined back to the pages that referenced them.

## Development

```bash
git clone https://github.com/sravanmk/link-checker
cd link-checker
python3 -m venv .venv && .venv/bin/pip install -e '.[dev]'
.venv/bin/pytest -v
```

The tests never touch the internet. They start the fixture site from `tests/site/` with `http.server` in a background thread. The site has a broken link, a redirect chain, an image without alt text, a `robots.txt` rule and a HEAD-hostile "external" server. Network errors and redirect loops are covered with `httpx.MockTransport`.

## License

MIT, see [LICENSE](LICENSE).
