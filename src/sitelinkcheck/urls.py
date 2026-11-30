"""URL normalisation helpers."""

from __future__ import annotations

from urllib.parse import urljoin, urlsplit, urlunsplit

#: Schemes we can actually check over HTTP. Everything else (mailto:, tel:,
#: javascript:, data:, ftp:, ...) is skipped.
CHECKABLE_SCHEMES = frozenset({"http", "https"})

_DEFAULT_PORTS = {"http": 80, "https": 443}


def normalize_url(href: str | None, base: str | None = None) -> str | None:
    """Resolve ``href`` against ``base`` and return a canonical absolute URL.

    Returns ``None`` for links that should not be checked: empty values,
    pure fragments (``#top``) and non-HTTP schemes such as ``mailto:``.

    Normalisation rules:

    * relative URLs are resolved against ``base``
    * the fragment is dropped (``/page#section`` -> ``/page``)
    * scheme and host are lower-cased, default ports are removed
    * an empty path becomes ``/``
    """
    if href is None:
        return None
    href = href.strip()
    if not href or href.startswith("#"):
        return None

    absolute = urljoin(base, href) if base else href
    try:
        parts = urlsplit(absolute)
        port = parts.port
    except ValueError:  # e.g. invalid port number
        return None

    scheme = parts.scheme.lower()
    if scheme not in CHECKABLE_SCHEMES or not parts.hostname:
        return None

    host = parts.hostname.lower()
    if ":" in host:  # IPv6 literal
        host = f"[{host}]"
    if port is not None and port != _DEFAULT_PORTS[scheme]:
        host = f"{host}:{port}"
    userinfo = ""
    if parts.username:
        userinfo = parts.username
        if parts.password:
            userinfo += f":{parts.password}"
        userinfo += "@"

    path = parts.path or "/"
    return urlunsplit((scheme, userinfo + host, path, parts.query, ""))


def same_site(url: str, root: str) -> bool:
    """True when ``url`` lives on the same scheme-less host (and port) as ``root``."""
    return urlsplit(url).netloc.lower() == urlsplit(root).netloc.lower()
