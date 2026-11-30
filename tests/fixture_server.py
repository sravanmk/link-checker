"""A tiny local website used by the tests (and for the README sample output).

Two servers are started on 127.0.0.1 with random ports:

* the *site* serves ``tests/site/`` plus a couple of redirect routes;
* the *external* server plays the role of third-party sites.

Run ``python tests/fixture_server.py`` to serve it manually on ports 8000/8001.
"""

from __future__ import annotations

import mimetypes
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

SITE_ROOT = Path(__file__).parent / "site"

SITE_REDIRECTS = {
    "/old-page": (301, "/new-page"),
    "/new-page": (302, "/about.html"),
}


class _Quiet(BaseHTTPRequestHandler):
    server_version = "fixture/1.0"

    def log_message(self, format, *args):  # noqa: A002 - silence request logging
        pass

    def _send(self, status: int, body: bytes = b"", content_type: str = "text/plain", headers=None) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        for key, value in (headers or {}).items():
            self.send_header(key, value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _record(self) -> None:
        self.server.requests.append((self.command, self.path, self.headers.get("User-Agent")))


class SiteHandler(_Quiet):
    def do_GET(self) -> None:
        self._record()
        path = self.path.split("?", 1)[0]
        if path in SITE_REDIRECTS:
            status, target = SITE_REDIRECTS[path]
            return self._send(status, headers={"Location": target})
        if path.endswith("/"):
            path += "index.html"
        file = (SITE_ROOT / path.lstrip("/")).resolve()
        if SITE_ROOT.resolve() not in file.parents or not file.is_file():
            return self._send(404, b"not found")
        body = file.read_bytes()
        content_type = mimetypes.guess_type(file.name)[0] or "application/octet-stream"
        if content_type == "text/html":
            body = body.replace(b"{{EXTERNAL}}", self.server.external_url.encode())
            content_type = "text/html; charset=utf-8"
        self._send(200, body, content_type)

    do_HEAD = do_GET


class ExternalHandler(_Quiet):
    def do_GET(self) -> None:
        self._record()
        if self.path == "/ok":
            return self._send(200, b"ok")
        if self.path == "/redirect":
            return self._send(301, headers={"Location": "/ok"})
        if self.path == "/head-not-allowed":
            if self.command == "HEAD":
                return self._send(405)
            return self._send(200, b"fine with GET")
        if self.path == "/gone":
            return self._send(410, b"gone")
        return self._send(404, b"not found")

    do_HEAD = do_GET


class FixtureServers:
    """Context manager that runs the site and the external server in threads."""

    def __init__(self, site_port: int = 0, external_port: int = 0) -> None:
        self.external = ThreadingHTTPServer(("127.0.0.1", external_port), ExternalHandler)
        self.site = ThreadingHTTPServer(("127.0.0.1", site_port), SiteHandler)
        for server in (self.external, self.site):
            server.requests = []
            server.daemon_threads = True
        self.site.external_url = self.external_url
        self._threads: list[threading.Thread] = []

    @property
    def site_url(self) -> str:
        return f"http://127.0.0.1:{self.site.server_address[1]}"

    @property
    def external_url(self) -> str:
        return f"http://127.0.0.1:{self.external.server_address[1]}"

    def __enter__(self) -> "FixtureServers":
        for server in (self.external, self.site):
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            self._threads.append(thread)
        return self

    def __exit__(self, *exc) -> None:
        for server in (self.site, self.external):
            server.shutdown()
            server.server_close()


if __name__ == "__main__":  # pragma: no cover
    import time

    with FixtureServers(site_port=8000, external_port=8001) as servers:
        print(f"site:     {servers.site_url}/")
        print(f"external: {servers.external_url}/")
        try:
            while True:
                time.sleep(1)
        except KeyboardInterrupt:
            pass
