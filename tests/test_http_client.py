"""Tests for FusionSolarHttpClient."""

from unittest.mock import AsyncMock, MagicMock

import aiohttp
import pytest

from custom_components.fusionsolarplus.api.fusionsolar_web.exceptions import (
    AuthenticationException,
    FusionSolarException,
)
from custom_components.fusionsolarplus.api.fusionsolar_web.http_client import (
    FusionSolarHttpClient,
)


@pytest.fixture
def mock_session():
    session = MagicMock()
    session.closed = False
    session.close = AsyncMock()
    return session


@pytest.fixture
def client(mock_session):
    return FusionSolarHttpClient(
        session=mock_session, subdomain="region01eu5", owns_session=True
    )


class TestHttpClientUrlAndHeaders:
    """Test URL formatting and headers."""

    def test_get_url_relative_path(self, client):
        url = client._get_url("/rest/test/path")
        assert url == "https://region01eu5.fusionsolar.huawei.com/rest/test/path"

    def test_get_url_absolute_path(self, client):
        url = client._get_url("https://other.domain.com/api")
        assert url == "https://other.domain.com/api"

    @pytest.mark.asyncio
    async def test_headers_injection(self, client, mock_session):
        mock_resp = MagicMock()
        mock_resp.status = 200
        mock_resp.read = AsyncMock(return_value=b'{"success": true}')
        mock_resp.release = MagicMock()
        mock_session.request = AsyncMock(return_value=mock_resp)

        await client.get("/api/test")

        mock_session.request.assert_called_once()
        _, kwargs = mock_session.request.call_args
        headers = kwargs.get("headers", {})
        assert "Mozilla" in headers["User-Agent"]
        assert "application/json" in headers["Accept"]
        assert "roarand" not in headers

    @pytest.mark.asyncio
    async def test_headers_with_roarand(self, client, mock_session):
        client.roarand = "test-token-12345"

        mock_resp = MagicMock()
        mock_resp.status = 200
        mock_resp.read = AsyncMock(return_value=b'{"success": true}')
        mock_resp.release = MagicMock()
        mock_session.request = AsyncMock(return_value=mock_resp)

        await client.get("/api/test")

        _, kwargs = mock_session.request.call_args
        assert kwargs["headers"]["roarand"] == "test-token-12345"


class TestHttpClientResponses:
    """Test response handling and error mapping."""

    @pytest.mark.asyncio
    async def test_json_parsing_success(self, client, mock_session):
        mock_resp = MagicMock()
        mock_resp.status = 200
        mock_resp.read = AsyncMock(return_value=b'{"code": 0, "data": {"foo": "bar"}}')
        mock_resp.release = MagicMock()
        mock_session.request = AsyncMock(return_value=mock_resp)

        res = await client.get("/api/test")
        assert res == {"code": 0, "data": {"foo": "bar"}}
        mock_resp.release.assert_called_once()

    @pytest.mark.asyncio
    async def test_non_json_returns_bytes(self, client, mock_session):
        mock_resp = MagicMock()
        mock_resp.status = 200
        raw_bytes = b"\x89PNG\r\n\x1a\nfakeimage"
        mock_resp.read = AsyncMock(return_value=raw_bytes)
        mock_resp.release = MagicMock()
        mock_session.request = AsyncMock(return_value=mock_resp)

        res = await client.get("/unisso/verifycode")
        assert res == raw_bytes

    @pytest.mark.asyncio
    async def test_raw_response_flag(self, client, mock_session):
        mock_resp = MagicMock()
        mock_resp.status = 302
        mock_session.request = AsyncMock(return_value=mock_resp)

        res = await client.get("/redirect", raw_response=True)
        assert res is mock_resp

    @pytest.mark.asyncio
    @pytest.mark.parametrize("status_code", [401, 403, 406])
    async def test_http_auth_status_codes_raise_auth_exception(
        self, client, mock_session, status_code
    ):
        mock_resp = MagicMock()
        mock_resp.status = status_code
        mock_resp.read = AsyncMock(return_value=b"Unauthorized")
        mock_resp.release = MagicMock()
        mock_session.request = AsyncMock(return_value=mock_resp)

        with pytest.raises(AuthenticationException):
            await client.get("/api/test")

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "body_fragment",
        [b"authen.failed", b"Query company failed", b"bad status"],
    )
    async def test_http_500_with_auth_failure_body_raises_auth_exception(
        self, client, mock_session, body_fragment
    ):
        mock_resp = MagicMock()
        mock_resp.status = 500
        mock_resp.read = AsyncMock(return_value=b"Error: " + body_fragment)
        mock_resp.release = MagicMock()
        mock_session.request = AsyncMock(return_value=mock_resp)

        with pytest.raises(AuthenticationException):
            await client.get("/api/test")

    @pytest.mark.asyncio
    async def test_http_500_general_error_raises_fusionsolar_exception(
        self, client, mock_session
    ):
        mock_resp = MagicMock()
        mock_resp.status = 500
        mock_resp.read = AsyncMock(return_value=b"Internal Server Error")
        mock_resp.raise_for_status = MagicMock(
            side_effect=aiohttp.ClientResponseError(
                request_info=MagicMock(),
                history=(),
                status=500,
                message="Internal Server Error",
            )
        )
        mock_resp.release = MagicMock()
        mock_session.request = AsyncMock(return_value=mock_resp)

        with pytest.raises(FusionSolarException) as exc_info:
            await client.get("/api/test")
        assert "HTTP error: 500" in str(exc_info.value)

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "body, expected",
        [
            (
                b'{"descArgs":["Time span of charge plan is conflicted"]}',
                "HTTP error: 500 (Time span of charge plan is conflicted)",
            ),
            (b'{"descArgs":null,"reasonArgs":[" "]}', "HTTP error: 500"),
            (b"[1]", "HTTP error: 500"),
            (b"\xff<html>", "HTTP error: 500"),
        ],
    )
    async def test_http_500_names_the_reason(
        self, client, mock_session, body, expected
    ):
        mock_resp = MagicMock(status=500, read=AsyncMock(return_value=body))
        mock_resp.raise_for_status = MagicMock(
            side_effect=aiohttp.ClientResponseError(
                request_info=MagicMock(), history=(), status=500, message="Error"
            )
        )
        mock_session.request = AsyncMock(return_value=mock_resp)
        with pytest.raises(FusionSolarException) as exc_info:
            await client.get("/api/test")
        assert str(exc_info.value) == expected

    @pytest.mark.asyncio
    async def test_http_404_raises_fusionsolar_exception(self, client, mock_session):
        mock_resp = MagicMock()
        mock_resp.status = 404
        mock_resp.read = AsyncMock(return_value=b"Not Found")
        mock_resp.raise_for_status = MagicMock(
            side_effect=aiohttp.ClientResponseError(
                request_info=MagicMock(), history=(), status=404, message="Not Found"
            )
        )
        mock_resp.release = MagicMock()
        mock_session.request = AsyncMock(return_value=mock_resp)

        with pytest.raises(FusionSolarException):
            await client.get("/api/nonexistent")

    @pytest.mark.asyncio
    async def test_post_shorthand(self, client, mock_session):
        mock_resp = MagicMock()
        mock_resp.status = 200
        mock_resp.read = AsyncMock(return_value=b'{"success": true}')
        mock_resp.release = MagicMock()
        mock_session.request = AsyncMock(return_value=mock_resp)

        res = await client.post("/api/submit", json={"data": 123})
        assert res == {"success": True}
        assert mock_session.request.call_args[0][0] == "POST"

    @pytest.mark.asyncio
    async def test_close_session(self, client, mock_session):
        mock_session.closed = False
        await client.close()
        mock_session.close.assert_called_once()

    @pytest.mark.asyncio
    async def test_close_already_closed_session(self, client, mock_session):
        mock_session.closed = True
        await client.close()
        mock_session.close.assert_not_called()
