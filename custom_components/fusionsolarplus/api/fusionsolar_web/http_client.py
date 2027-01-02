"""HTTP client wrapper for the FusionSolar web API.

Manages base URL construction per regional subdomain, injects browser-like
headers and the ``roarand`` CSRF token obtained from ``keep-alive``, and maps
Huawei's auth-error payloads (including HTTP 400/500 with ``authen.failed``)
to ``AuthenticationException``.
"""

import json
import logging
from typing import Any

import aiohttp

from .exceptions import (
    AuthenticationException,
    FusionSolarException,
    PermissionDeniedException,
)

_LOGGER = logging.getLogger(__name__)


def _error_reason(body: Any) -> str | None:
    """Return the portal's explanation from an error reply, if there is one."""
    try:
        data = json.loads(body)
    except (ValueError, TypeError):
        return None
    if not isinstance(data, dict):
        return None
    for key in ("descArgs", "reasonArgs", "message", "description", "exceptionId"):
        value = data.get(key)
        for text in value if isinstance(value, list) else [value]:
            if isinstance(text, str) and text.strip():
                return " ".join(text.split())[:200]
    return None


class FusionSolarHttpClient:
    """Base HTTP client for FusionSolar API."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        subdomain: str,
        owns_session: bool = False,
    ):
        """Initialize the client."""
        self.session = session
        self.subdomain = subdomain
        self.owns_session = owns_session
        self.roarand: str | None = None
        self.user_agent = (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/119.0.0.0 Safari/537.36"
        )
        self.accept_header = "application/json, text/plain, */*"

    def _get_url(self, path: str) -> str:
        """Construct the full URL."""
        if path.startswith("http"):
            return path

        return f"https://{self.subdomain}.fusionsolar.huawei.com{path}"

    async def close(self) -> None:
        """Close the underlying session if owned by client."""
        if self.owns_session and self.session and not self.session.closed:
            await self.session.close()

    async def request(
        self,
        method: str,
        path: str,
        **kwargs: Any,
    ) -> Any:
        """Make an HTTP request with automatic header management."""
        url = self._get_url(path)

        raw_response = kwargs.pop("raw_response", False)

        headers = kwargs.get("headers", {})
        headers["User-Agent"] = self.user_agent
        headers["Accept"] = self.accept_header
        if self.roarand:
            headers["roarand"] = self.roarand

        kwargs["headers"] = headers
        if "timeout" not in kwargs:
            kwargs["timeout"] = aiohttp.ClientTimeout(total=30, connect=10)

        _LOGGER.debug("Request: %s %s", method, url)

        # We need to manually handle the response context manager if returning raw response
        resp = await self.session.request(method, url, **kwargs)

        if raw_response:
            return resp

        try:
            body = await resp.read()

            # A missing role is not an expired session: logging in again is useless.
            if resp.status in (401, 403) and b"dphomemgrservice.common.0006" in body:
                _LOGGER.debug("No permission for %s %s", method, path)
                raise PermissionDeniedException(
                    "this FusionSolar account has no permission for it"
                )

            if resp.status in (401, 403, 406) or (
                resp.status in (400, 500)
                and (
                    b"authen.failed" in body
                    or b"Query company failed" in body
                    or b"bad status" in body
                )
            ):
                _LOGGER.error("Auth-like HTTP error %s. Body: %s", resp.status, body)
                raise AuthenticationException(f"HTTP error {resp.status}")

            try:
                resp.raise_for_status()
            except aiohttp.ClientResponseError as err:
                _LOGGER.error(
                    "HTTP error %s: %s, Body: %s", resp.status, err.message, body
                )
                reason = _error_reason(body)
                raise FusionSolarException(
                    f"HTTP error: {resp.status}" + (f" ({reason})" if reason else "")
                )

            try:
                return json.loads(body)
            except (json.JSONDecodeError, UnicodeDecodeError, TypeError):
                return body
        finally:
            resp.release()

    async def get(self, path: str, **kwargs: Any) -> Any:
        """Perform a GET request."""
        return await self.request("GET", path, **kwargs)

    async def post(self, path: str, **kwargs: Any) -> Any:
        """Perform a POST request."""
        return await self.request("POST", path, **kwargs)
