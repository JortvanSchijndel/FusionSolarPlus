"""Shared fixtures for FusionSolar Plus V3 tests."""

try:
    import httpx2

    httpx2.alias_httpx()
except (ImportError, RuntimeError):
    pass

try:
    import homeassistant.components.logger as ha_logger

    if not hasattr(ha_logger, "_clear_logger_overwrites"):
        ha_logger._clear_logger_overwrites = lambda *args, **kwargs: None
except (ImportError, AttributeError):
    pass

try:
    import habluetooth.util as habluetooth_util

    if not hasattr(habluetooth_util, "recover_adapter"):
        habluetooth_util.recover_adapter = lambda *args, **kwargs: None
except ImportError:
    pass


import json
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest

# Import config_flow to ensure it registers with Home Assistant's flow handler
from custom_components.fusionsolarplus import config_flow  # noqa: F401

FIXTURES_DIR = Path(__file__).parent / "fixtures"


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    """Enable custom integrations defined in the repo for all tests."""
    yield


def load_fixture(name: str) -> dict:
    """Load a JSON fixture file by name."""
    return json.loads((FIXTURES_DIR / name).read_text())


@pytest.fixture
def mock_session():
    """Return a mock aiohttp.ClientSession."""
    session = MagicMock()
    session.closed = False
    session.close = AsyncMock()
    session.cookie_jar = MagicMock()
    session.cookie_jar.clear = MagicMock()
    session.request = AsyncMock()
    return session


@pytest.fixture
def mock_client(mock_session):
    """Return a mock FusionSolarHttpClient backed by a mock session."""
    from custom_components.fusionsolarplus.api.fusionsolar_web.http_client import (
        FusionSolarHttpClient,
    )

    client = FusionSolarHttpClient(mock_session, "region01eu5")
    return client


@pytest.fixture
def mock_auth(mock_client):
    """Return a mock FusionSolarAuth."""
    auth = MagicMock()
    auth.login = AsyncMock()
    auth.logout = AsyncMock()
    auth.keep_alive = AsyncMock(return_value="mock-roarand")
    auth.is_session_active = AsyncMock(return_value=True)
    auth.company_id = "NE=12345"
    auth._client = mock_client
    return auth
