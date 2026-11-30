"""sitelinkcheck - crawl a website and report broken links, redirects and missing alt text."""

__version__ = "1.0.0"

DEFAULT_USER_AGENT = f"linkcheck/{__version__.rsplit('.', 1)[0]} (+https://github.com/sravanmk/link-checker)"

__all__ = ["__version__", "DEFAULT_USER_AGENT"]
