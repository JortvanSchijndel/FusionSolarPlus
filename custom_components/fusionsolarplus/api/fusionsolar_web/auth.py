"""Authentication and session management for the FusionSolar web API.

Implements Huawei's UniSSO login flow (RSA-OAEP SHA-384 password encryption,
multi-region 470 redirects, and INTL subdomain login), plus ``is-session-alive``,
``keep-alive`` (which refreshes the ``roarand`` CSRF token), and ``logout``.
"""

import asyncio
import base64
import logging
import os
import re
import time
import urllib.parse

from .captcha_solver import FusionSolarCaptchaSolver
from .exceptions import (
    AuthenticationException,
    FusionSolarException,
)
from .http_client import FusionSolarHttpClient

_LOGGER = logging.getLogger(__name__)


def get_secure_random() -> str:
    """Return a 16-byte cryptographic random nonce as a hex string."""
    return os.urandom(16).hex()


def encrypt_password(key_data: dict, password: str) -> str:
    """Encrypt ``password`` using the RSA-OAEP SHA-384 public key from ``/unisso/pubkey``.

    Huawei URL-encodes the password, splits it into 270-character chunks,
    encrypts each chunk with OAEP-SHA384, joins Base64 chunks with
    ``"00000001"``, and appends ``key_data["version"]``.
    """
    from cryptography.hazmat.backends import default_backend
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import padding

    if not key_data.get("enableEncrypt"):
        return password

    try:
        public_key = serialization.load_pem_public_key(
            key_data["pubKey"].encode(), backend=default_backend()
        )
    except Exception as e:
        _LOGGER.error("Failed to load public key: %s", e)
        raise FusionSolarException("Failed to load public key for encryption") from e

    try:
        value_encode = urllib.parse.quote(password)
        encrypt_value = ""

        for i in range(len(value_encode) // 270 + 1):
            current_value = value_encode[i * 270 : (i + 1) * 270]
            if not current_value:
                continue

            encrypt_value_current = public_key.encrypt(
                current_value.encode(),
                padding.OAEP(
                    mgf=padding.MGF1(algorithm=hashes.SHA384()),
                    algorithm=hashes.SHA384(),
                    label=None,
                ),
            )

            if encrypt_value != "":
                encrypt_value += "00000001"

            encrypt_value += base64.b64encode(encrypt_value_current).decode("utf-8")

        return encrypt_value + key_data["version"]
    except Exception as e:
        _LOGGER.error("Failed to encrypt password: %s", e)
        raise FusionSolarException("Failed to encrypt password") from e


class FusionSolarAuth:
    """Handle authentication and session for FusionSolar."""

    def __init__(
        self,
        client: FusionSolarHttpClient,
        username: str,
        password: str,
        captcha_solver: FusionSolarCaptchaSolver | None = None,
    ):
        """Initialize the auth handler."""
        self._client = client
        self._username = username
        self._password = password
        self._captcha_solver = captcha_solver or FusionSolarCaptchaSolver()

        # Determine login subdomain (e.g. region01eu5 -> 01eu5)
        subdomain = client.subdomain
        if subdomain.startswith("region"):
            self._login_subdomain = subdomain[8:]
        elif subdomain.startswith("uni"):
            self._login_subdomain = subdomain[6:]
        else:
            self._login_subdomain = subdomain

        self._company_id = None
        self._captcha_verify_code = None

    @property
    def company_id(self) -> str | None:
        """Return the company ID."""
        return self._company_id

    async def login(self) -> None:
        """Log in to FusionSolar."""
        _LOGGER.debug("Logging into Huawei Fusion Solar API")

        # Clear stale cookies and headers from previous session
        if hasattr(self._client.session, "cookie_jar"):
            self._client.session.cookie_jar.clear()
        self._client.roarand = None

        await self._perform_login()
        await self.keep_alive()
        await self._fetch_company_info()

    async def _perform_login(self, allow_captcha_retry: bool = True) -> None:
        """Perform the actual login flow."""
        if self._is_intl_subdomain():
            await self._login_intl()
            return

        # Get public key
        key_url = (
            f"https://{self._login_subdomain}.fusionsolar.huawei.com/unisso/pubkey"
        )
        key_data = await self._client.get(key_url)

        if not isinstance(key_data, dict):
            _LOGGER.error("Failed to retrieve valid public key, got: %s", key_data)
            raise AuthenticationException(
                f"Invalid region or Huawei server error: {self._client.subdomain}"
            )

        # Decide login URL
        url = f"https://{self._login_subdomain}.fusionsolar.huawei.com/unisso/v2/validateUser.action"
        params = {}
        password = self._password

        if key_data.get("enableEncrypt"):
            url = f"https://{self._login_subdomain}.fusionsolar.huawei.com/unisso/v3/validateUser.action"
            params["timeStamp"] = key_data["timeStamp"]
            params["nonce"] = get_secure_random()
            password = encrypt_password(key_data, self._password)
        else:
            params["decision"] = 1
            params["service"] = (
                f"https://{self._client.subdomain}.fusionsolar.huawei.com/unisess/v1/auth?service=/netecowebext/home/index.html#/LOGIN"
            )

        json_data = {
            "organizationName": "",
            "username": self._username,
            "password": password,
        }

        if self._captcha_verify_code:
            json_data["verifycode"] = self._captcha_verify_code
            self._captcha_verify_code = None

        login_response = await self._client.post(url, params=params, json=json_data)

        # Handle multi-region / 470 success
        if login_response.get("errorCode") == "470":
            await self._handle_multi_region(login_response, key_data)
            return

        # Check for errors
        error_msg = login_response.get("errorMsg")
        if error_msg:
            if (
                "incorrect verification code" in error_msg.lower()
                and allow_captcha_retry
            ):
                await self._solve_and_retry_login()
                return
            raise AuthenticationException(f"Failed to login: {error_msg}")

        # Follow redirect URL if provided
        payload = login_response.get("payload", {})
        redirect_url = payload.get("redirectURL")
        if redirect_url:
            if redirect_url.startswith("/"):
                redirect_url = f"https://{self._client.subdomain}.fusionsolar.huawei.com{redirect_url}"
            redirect_resp = await self._client.get(
                redirect_url, allow_redirects=False, raw_response=True
            )
            try:
                if redirect_resp.status not in (200, 302):
                    redirect_resp.raise_for_status()
            finally:
                redirect_resp.release()

    async def _handle_multi_region(self, login_response: dict, key_data: dict) -> None:
        """Handle the 470 multi-region login response."""
        resp_multi = login_response.get("respMultiRegionName") or []
        if len(resp_multi) < 2:
            raise FusionSolarException(
                f"Unexpected multi-region response: {login_response}"
            )

        if not isinstance(resp_multi[1], str) or not resp_multi[1].startswith("/"):
            # Region selection required
            multi_region_name = self._client.subdomain
            multi_region_name = multi_region_name.removesuffix("eu5")

            if (
                multi_region_name.startswith("region")
                and multi_region_name != "region05"
            ):
                pattern = r"(region0?)(\d{1,2})"
                multi_region_name = re.sub(
                    pattern, lambda m: f"region{int(m.group(2)):03d}", multi_region_name
                )

            # Retry with multiRegionName
            url = f"https://{self._login_subdomain}.fusionsolar.huawei.com/unisso/v2/validateUser.action"
            params = {}
            password = self._password

            if key_data.get("enableEncrypt"):
                url = f"https://{self._login_subdomain}.fusionsolar.huawei.com/unisso/v3/validateUser.action"
                params = {
                    "timeStamp": key_data["timeStamp"],
                    "nonce": get_secure_random(),
                }
                password = encrypt_password(key_data, self._password)
            else:
                params["decision"] = 1
                params["service"] = (
                    f"https://{self._client.subdomain}.fusionsolar.huawei.com/unisess/v1/auth?service=/netecowebext/home/index.html#/LOGIN"
                )

            await self._check_and_solve_captcha()

            json_data = {
                "organizationName": "",
                "username": self._username,
                "password": password,
                "multiRegionName": multi_region_name,
            }
            if self._captcha_verify_code:
                json_data["verifycode"] = self._captcha_verify_code
                self._captcha_verify_code = None

            login_response = await self._client.post(url, params=params, json=json_data)
            resp_multi = login_response.get("respMultiRegionName") or []

        if len(resp_multi) < 2 or not resp_multi[1].startswith("/"):
            raise FusionSolarException(
                f"Failed to resolve multi-region login: {login_response}"
            )

        target_url = (
            f"https://{self._login_subdomain}.fusionsolar.huawei.com{resp_multi[1]}"
        )
        await self._client.get(target_url)

    async def _check_and_solve_captcha(self) -> bool:
        """Check if captcha is required and solve it."""
        config_url = (
            f"https://{self._login_subdomain}.fusionsolar.huawei.com/unisso/config"
        )
        data = await self._client.get(config_url)

        if data.get("showVerifyCode"):
            captcha_url = f"https://{self._login_subdomain}.fusionsolar.huawei.com/unisso/verifycode"
            params = {"timestamp": int(time.time() * 1000)}
            image_bytes = await self._client.get(captcha_url, params=params)

            loop = asyncio.get_running_loop()
            self._captcha_verify_code = await loop.run_in_executor(
                None, self._captcha_solver.solve_captcha, image_bytes
            )

            # Pre-validate
            valid_url = f"https://{self._login_subdomain}.fusionsolar.huawei.com/unisso/preValidVerifycode"
            text = await self._client.post(
                valid_url, data={"verifycode": self._captcha_verify_code, "index": 0}
            )
            if isinstance(text, bytes):
                text = text.decode("utf-8")
            if text != "success":
                _LOGGER.error(
                    "Captcha pre-validation failed. Server returned: %s", text
                )
                raise AuthenticationException("Captcha pre-validation failed")
            return True
        return False

    async def _solve_and_retry_login(self) -> None:
        """Solve captcha and retry login."""
        _LOGGER.info("Captcha required, attempting to solve")
        if await self._check_and_solve_captcha():
            await self._perform_login(allow_captcha_retry=False)
        else:
            raise AuthenticationException("Captcha required but not found")

    def _is_intl_subdomain(self) -> bool:
        """Return True if the subdomain uses the INTL/LA5 UIDM login endpoint."""
        return self._client.subdomain in ["intl", "la5"]

    async def _login_intl(self) -> None:
        """Login flow for INTL subdomain."""
        url = f"https://{self._client.subdomain}.fusionsolar.huawei.com/rest/dp/uidm/unisso/v1/validate-user"
        params = {"service": "/"}
        json_data = {
            "username": self._username,
            "password": self._password,
            "verifycode": self._captcha_verify_code or "",
        }
        headers = {"App-Id": "smartpvms"}

        data = await self._client.post(
            url, params=params, json=json_data, headers=headers
        )

        if data.get("code") != 0:
            error_msg = data.get("payload", {}).get("exceptionMessage", "Unknown error")
            raise AuthenticationException(f"INTL login failed: {error_msg}")

        redirect_url = data.get("payload", {}).get("redirectURL")
        if redirect_url:
            if redirect_url.startswith("/"):
                redirect_url = f"https://{self._client.subdomain}.fusionsolar.huawei.com{redirect_url}"
            await self._client.get(redirect_url, allow_redirects=False)

    async def _fetch_company_info(self) -> None:
        """Fetch company ID and validate session."""
        url = "/rest/neteco/web/organization/v2/company/current"
        params = {"_": int(time.time() * 1000)}

        try:
            data = await self._client.get(url, params=params)
        except FusionSolarException as e:
            # Handle the specific 400/500 errors if needed, but client already logs them
            raise AuthenticationException(f"Failed to fetch company info: {e}") from e

        if "data" not in data or "moDn" not in data["data"]:
            raise AuthenticationException("Failed to retrieve company info")

        self._company_id = data["data"]["moDn"]

    async def is_session_active(self) -> bool:
        """Check if the session is still active."""
        url = "/rest/dpcloud/auth/v1/is-session-alive"
        try:
            data = await self._client.get(url)
            return data.get("code") == 0
        except Exception:  # noqa: BLE001
            return False

    async def keep_alive(self) -> str | None:
        """Send keep-alive request."""
        url = "/rest/dpcloud/auth/v1/keep-alive"
        data = await self._client.get(url)

        if data.get("code") != 0:
            raise FusionSolarException("Keep-alive failed")

        payload = data.get("payload")
        if payload:
            self._client.roarand = payload
            return payload
        return None

    async def logout(self) -> None:
        """Log out."""
        url = "/unisess/v1/logout"
        params = {"service": f"https://{self._client.subdomain}.fusionsolar.huawei.com"}
        try:
            await self._client.get(url, params=params)
        finally:
            if hasattr(self._client.session, "cookie_jar"):
                self._client.session.cookie_jar.clear()
            self._client.roarand = None
