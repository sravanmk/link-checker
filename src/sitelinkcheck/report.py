"""Render a :class:`CrawlResult` as text, JSON or CSV."""

from __future__ import annotations

import csv
import io
import json
from urllib.parse import urlsplit

from .crawler import CrawlResult, Hop, Issue

FORMATS = ("text", "json", "csv")


def _status_label(issue: Issue) -> str:
    if issue.error:
        return issue.error
    if issue.chain:
        return str(issue.chain[0].status)
    return str(issue.status) if issue.status is not None else ""


def _short(url: str, root: str) -> str:
    """Show same-site URLs as paths to keep the text report readable."""
    parts, root_parts = urlsplit(url), urlsplit(root)
    if (parts.scheme, parts.netloc) == (root_parts.scheme, root_parts.netloc):
        return url[len(f"{parts.scheme}://{parts.netloc}"):] or "/"
    return url


def _group_by_url(issues: list[Issue]) -> list[list[Issue]]:
    """Group issues that share a URL (same link found on several pages), keeping order."""
    groups: dict[str, list[Issue]] = {}
    for issue in issues:
        groups.setdefault(issue.url, []).append(issue)
    return list(groups.values())


def format_chain(chain: list[Hop], root: str | None = None) -> str:
    shorten = (lambda u: _short(u, root)) if root else (lambda u: u)
    return " -> ".join(f"[{hop.status}] {shorten(hop.url)}" for hop in chain)


def summary(result: CrawlResult) -> dict[str, int]:
    return {
        "pages_crawled": len(result.pages),
        "links_checked": len(result.results),
        "broken": len(result.broken),
        "redirects": len(result.redirects),
        "missing_alt": len(result.missing_alt),
        "skipped_robots": len(result.skipped_robots),
        "skipped_external": result.skipped_external,
    }


def render_text(result: CrawlResult) -> str:
    root = result.start_url
    s = summary(result)
    out = [
        f"linkcheck report for {root}",
        f"Crawled {s['pages_crawled']} page(s), checked {s['links_checked']} unique URL(s) "
        f"in {result.elapsed:.2f}s",
    ]

    sections = [
        ("Broken links", result.broken),
        ("Redirects", result.redirects),
        ("Images missing alt text", result.missing_alt),
    ]
    for title, issues in sections:
        if not issues:
            continue
        groups = _group_by_url(issues)
        heading = f"{title} ({len(groups)})"
        out += ["", heading, "-" * len(heading)]
        for group in groups:
            first = group[0]
            if first.kind == "missing-alt":
                out.append(f"  {_short(first.url, root)}")
            else:
                out.append(f"  {_status_label(first):<6} {_short(first.url, root)}")
            if first.chain:
                out.append(f"         chain:   {format_chain(first.chain, root)}")
            pages = ", ".join(_short(issue.page, root) for issue in group)
            out.append(f"         found on: {pages}")

    if result.skipped_robots:
        out += ["", f"Skipped by robots.txt ({len(result.skipped_robots)})"]
        out += [f"  {_short(url, root)}" for url in result.skipped_robots]

    if not result.issues:
        out += ["", "No issues found."]
    out += [
        "",
        f"Summary: {s['broken']} broken, {s['redirects']} redirect(s), "
        f"{s['missing_alt']} image(s) missing alt text",
    ]
    return "\n".join(out) + "\n"


def _issue_dict(issue: Issue) -> dict:
    return {
        "type": issue.kind,
        "page": issue.page,
        "url": issue.url,
        "status": issue.status,
        "error": issue.error,
        "redirect_chain": [{"url": hop.url, "status": hop.status} for hop in issue.chain],
    }


def render_json(result: CrawlResult) -> str:
    data = {
        "start_url": result.start_url,
        "elapsed_seconds": round(result.elapsed, 3),
        "summary": summary(result),
        "issues": [_issue_dict(issue) for issue in result.issues],
        "pages": result.pages,
        "skipped_robots": result.skipped_robots,
    }
    return json.dumps(data, indent=2) + "\n"


CSV_FIELDS = ["type", "page", "url", "status", "error", "redirect_chain"]


def render_csv(result: CrawlResult) -> str:
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(CSV_FIELDS)
    for issue in result.issues:
        writer.writerow(
            [
                issue.kind,
                issue.page,
                issue.url,
                "" if issue.status is None else issue.status,
                issue.error or "",
                format_chain(issue.chain),
            ]
        )
    return buffer.getvalue()


def render(result: CrawlResult, fmt: str) -> str:
    renderers = {"text": render_text, "json": render_json, "csv": render_csv}
    try:
        return renderers[fmt](result)
    except KeyError:
        raise ValueError(f"unknown format {fmt!r}; choose from {', '.join(FORMATS)}") from None
