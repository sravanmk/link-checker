"""Command-line entry point: ``linkcheck https://example.com``."""

from __future__ import annotations

import argparse
import asyncio
import sys
from collections.abc import Sequence

from . import DEFAULT_USER_AGENT, __version__
from .crawler import Crawler
from .report import FORMATS, render

EXIT_OK = 0
EXIT_BROKEN = 1
EXIT_ERROR = 2


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="linkcheck",
        description="Crawl a website and report broken links, redirect chains and images missing alt text.",
        epilog="Exit codes: 0 = no broken links, 1 = broken links found, 2 = usage or fatal error.",
    )
    parser.add_argument("url", help="start URL, e.g. https://example.com")
    parser.add_argument("--max-pages", type=int, default=200, metavar="N", help="maximum same-site pages to crawl (default: 200)")
    parser.add_argument("--depth", type=int, default=3, metavar="N", help="maximum link depth from the start page (default: 3)")
    parser.add_argument("--concurrency", type=int, default=10, metavar="N", help="maximum simultaneous requests (default: 10)")
    parser.add_argument("--timeout", type=float, default=10.0, metavar="SECONDS", help="per-request timeout in seconds (default: 10)")
    parser.add_argument("--format", choices=FORMATS, default="text", help="report format (default: text)")
    parser.add_argument("-o", "--output", metavar="FILE", help="write the report to FILE instead of stdout")
    parser.add_argument(
        "--external",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="check the status of links to other hosts (default: on)",
    )
    parser.add_argument(
        "--robots",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="respect the site's robots.txt (default: on)",
    )
    parser.add_argument("--user-agent", default=DEFAULT_USER_AGENT, metavar="UA", help="User-Agent header to send")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        crawler = Crawler(
            args.url,
            max_pages=args.max_pages,
            depth=args.depth,
            concurrency=args.concurrency,
            timeout=args.timeout,
            check_external=args.external,
            respect_robots=args.robots,
            user_agent=args.user_agent,
        )
    except ValueError as exc:
        parser.error(str(exc))

    try:
        result = asyncio.run(crawler.run())
    except KeyboardInterrupt:
        print("linkcheck: interrupted", file=sys.stderr)
        return 130

    start = result.start_result
    if start is None:
        print(f"linkcheck: {crawler.start_url} is disallowed by robots.txt (use --no-robots to override)", file=sys.stderr)
        return EXIT_ERROR
    if not start.ok:
        reason = start.error or f"HTTP {start.status}"
        print(f"linkcheck: could not fetch start URL {crawler.start_url}: {reason}", file=sys.stderr)
        return EXIT_ERROR

    report = render(result, args.format)
    if args.output:
        with open(args.output, "w", encoding="utf-8", newline="") as fh:
            fh.write(report)
        print(f"linkcheck: wrote {args.format} report to {args.output}", file=sys.stderr)
    else:
        sys.stdout.write(report)

    return EXIT_BROKEN if result.broken else EXIT_OK


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
