import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))

from fixture_server import FixtureServers  # noqa: E402


@pytest.fixture(scope="session")
def servers():
    with FixtureServers() as running:
        yield running


@pytest.fixture
def site(servers):
    """Base URL of the fixture site (no trailing slash); request log is reset per test."""
    servers.site.requests.clear()
    servers.external.requests.clear()
    return servers.site_url
