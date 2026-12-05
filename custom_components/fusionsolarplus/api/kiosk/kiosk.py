"""Huawei FusionSolar Kiosk API client.

Fetches public plant KPIs from a shared FusionSolar Kiosk URL without
requiring account credentials, trying ``station-kiosk-file`` first and falling
back to the legacy ``getRealTimeKpi`` POST endpoint.
"""

import html
import json
import logging
import re
from typing import Any
from urllib.parse import urlparse

import aiohttp

_LOGGER = logging.getLogger(__name__)


class FusionSolarKioskException(Exception):
    """Base exception for FusionSolar Kiosk operations."""


class FusionSolarKioskUrlError(FusionSolarKioskException):
    """Exception raised when the Kiosk URL is malformed or lacks a valid key."""


class FusionSolarKioskConnectionError(FusionSolarKioskException):
    """Exception raised when network connection to the Kiosk endpoint fails."""


class FusionSolarKioskAuthError(FusionSolarKioskException):
    """Exception raised when the Kiosk endpoint returns an error or invalid token."""


def parse_kiosk_url(url: str) -> tuple[str, str]:
    """Parse a FusionSolar Kiosk URL to extract the base host and kiosk token (kk).

    Supports formats like:
      - https://region01eu5.fusionsolar.huawei.com/pvmswebsite/nologin/assets/build/index.html#/kiosk?kk=XYZ
      - https://eu5.fusionsolar.huawei.com/kiosk/index.html#/kiosk?kk=XYZ
      - https://uni001eu5.fusionsolar.huawei.com/rest/pvms/web/kiosk/v1/station-kiosk-file?kk=XYZ
    """
    clean_url = url.strip()
    parsed = urlparse(clean_url)
    if not parsed.scheme or not parsed.netloc:
        raise FusionSolarKioskUrlError("Invalid URL: missing scheme or hostname")

    host = f"{parsed.scheme}://{parsed.netloc}"

    match = re.search(r"[?&]kk=([^&#]+)", clean_url)
    if not match:
        raise FusionSolarKioskUrlError(
            "Invalid Kiosk URL: missing 'kk' parameter in URL"
        )

    kk = match.group(1).strip()
    if not kk:
        raise FusionSolarKioskUrlError("Invalid Kiosk URL: empty 'kk' parameter")

    return host, kk


def _safe_float(val: Any) -> float | None:
    """Convert value to float safely, returning None for empty or invalid data."""
    if val in (None, "", "-", "--", "N/A", "n/a"):
        return None
    try:
        return float(val)
    except (TypeError, ValueError):
        return None


class FusionSolarKiosk:
    """Client for Huawei FusionSolar Kiosk endpoints."""

    def __init__(self, session: aiohttp.ClientSession, kiosk_url: str) -> None:
        """Initialize the Kiosk client."""
        self._session = session
        self.kiosk_url = kiosk_url.strip()
        self.host, self.kiosk_id = parse_kiosk_url(self.kiosk_url)
        self.plant_name: str | None = None

    async def async_get_data(self) -> dict[str, Any]:
        """Fetch current KPI metrics from the Kiosk API."""
        headers = {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/124.0.0.0 Safari/537.36"
            ),
            "Accept": "application/json, text/plain, */*",
        }

        # Try the modern station-kiosk-file endpoint first
        url_file = f"{self.host}/rest/pvms/web/kiosk/v1/station-kiosk-file"
        params = {"kk": self.kiosk_id}

        raw_resp = None
        try:
            async with self._session.get(
                url_file,
                params=params,
                headers=headers,
                timeout=aiohttp.ClientTimeout(total=20),
            ) as response:
                if response.status == 200:
                    raw_resp = await response.json(content_type=None)
                elif response.status != 404:
                    _LOGGER.warning(
                        "Kiosk station-kiosk-file returned HTTP %s for %s",
                        response.status,
                        self.kiosk_id,
                    )
        except (aiohttp.ClientError, TimeoutError) as err:
            _LOGGER.debug(
                "Primary station-kiosk-file endpoint failed (%s), trying fallback", err
            )

        # Fallback to legacy getRealTimeKpi endpoint if station-kiosk-file didn't succeed
        if not raw_resp or not raw_resp.get("success"):
            url_legacy = f"{self.host}/kiosk/getRealTimeKpi"
            try:
                async with self._session.post(
                    url_legacy,
                    json={"kk": self.kiosk_id},
                    headers=headers,
                    timeout=aiohttp.ClientTimeout(total=20),
                ) as response:
                    if response.status == 200:
                        raw_resp = await response.json(content_type=None)
            except (aiohttp.ClientError, TimeoutError) as err:
                raise FusionSolarKioskConnectionError(
                    f"Failed to connect to FusionSolar Kiosk endpoint: {err}"
                ) from err

        if not raw_resp:
            raise FusionSolarKioskConnectionError(
                "No response received from FusionSolar Kiosk endpoint"
            )

        if not raw_resp.get("success") and raw_resp.get("failCode") != 0:
            error_data = raw_resp.get("data")
            raise FusionSolarKioskAuthError(
                f"Kiosk endpoint returned error: {error_data}"
            )

        raw_data = raw_resp.get("data")
        if not raw_data:
            raise FusionSolarKioskException("Empty data payload in Kiosk response")

        if isinstance(raw_data, str):
            try:
                clean_data = html.unescape(raw_data)
                data_dict = json.loads(clean_data)
            except (json.JSONDecodeError, TypeError) as err:
                raise FusionSolarKioskException(
                    f"Failed to parse inner Kiosk JSON payload: {err}"
                ) from err
        elif isinstance(raw_data, dict):
            data_dict = raw_data
        else:
            raise FusionSolarKioskException(
                f"Unexpected Kiosk data type: {type(raw_data)}"
            )

        # Extract plant name if present in the response
        self.plant_name = (
            data_dict.get("stationName")
            or data_dict.get("plantName")
            or data_dict.get("stationOverview", {}).get("stationName")
        )

        real_kpi = data_dict.get("realKpi") or {}

        def _first_present(*keys: str) -> Any:
            """Return the first non-None value from ``real_kpi`` among ``keys``."""
            for k in keys:
                if k in real_kpi and real_kpi[k] is not None:
                    return real_kpi[k]
            return None

        # Values dictionary mapping directly to PlantEntityDescription keys
        values = {
            "realTimePower": _safe_float(
                _first_present("realTimePower", "curPower", "power")
            ),
            "dailyEnergy": _safe_float(
                _first_present("dailyEnergy", "dailyCapacity", "dayEnergy")
            ),
            "monthEnergy": _safe_float(
                _first_present("monthEnergy", "monthCapacity", "monthlyEnergy")
            ),
            "yearEnergy": _safe_float(
                _first_present("yearEnergy", "yearCapacity", "yearlyEnergy")
            ),
            "cumulativeEnergy": _safe_float(
                _first_present("cumulativeEnergy", "totalEnergy", "cumulativeCapacity")
            ),
        }

        return values
