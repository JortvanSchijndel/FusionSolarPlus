"""Tests for FusionSolarAuth."""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from custom_components.fusionsolarplus.api.fusionsolar_web.auth import (
    FusionSolarAuth,
    get_secure_random,
)
from custom_components.fusionsolarplus.api.fusionsolar_web.exceptions import (
    AuthenticationException,
    FusionSolarException,
)


@pytest.fixture
def mock_client():
    client = MagicMock()
    client.subdomain = "region01eu5"
    client.roarand = None
    client.session = MagicMock()
    client.session.cookie_jar = MagicMock()
    client.session.cookie_jar.clear = MagicMock()
    client.get = AsyncMock()
    client.post = AsyncMock()
    return client


@pytest.fixture
def mock_solver():
    solver = MagicMock()
    solver.solve_captcha = MagicMock(return_value="abcd")
    return solver


@pytest.fixture
def auth(mock_client, mock_solver):
    return FusionSolarAuth(
        client=mock_client,
        username="testuser@example.com",
        password="secretpassword",
        captcha_solver=mock_solver,
    )


class TestAuthSubdomainAndInit:
    """Test subdomain extraction and initialization."""

    def test_region_subdomain_extraction(self, mock_client):
        mock_client.subdomain = "region01eu5"
        auth = FusionSolarAuth(mock_client, "u", "p")
        assert auth._login_subdomain == "eu5"

    def test_uni_subdomain_extraction(self, mock_client):
        mock_client.subdomain = "uni001eu5"
        auth = FusionSolarAuth(mock_client, "u", "p")
        assert auth._login_subdomain == "eu5"

    def test_intl_subdomain_detection(self, mock_client):
        mock_client.subdomain = "intl"
        auth = FusionSolarAuth(mock_client, "u", "p")
        assert auth._is_intl_subdomain() is True
        assert auth._login_subdomain == "intl"

    def test_get_secure_random(self):
        rand = get_secure_random()
        assert isinstance(rand, str)
        assert len(rand) == 32  # 16 bytes hex


class TestAuthLoginFlow:
    """Test login execution, encrypt vs unencrypted, and redirects."""

    @pytest.mark.asyncio
    async def test_successful_unencrypted_login(self, auth, mock_client):
        # 1. Pubkey
        pubkey_resp = {"enableEncrypt": False, "pubKey": None, "timeStamp": "123"}
        # 2. Redirect response
        redirect_resp = MagicMock()
        redirect_resp.status = 200
        redirect_resp.release = MagicMock()
        # 3. Keep alive
        keep_alive_resp = {"code": 0, "payload": "new-roarand"}
        # 4. Company info
        company_resp = {"data": {"moDn": "NE=12345"}}

        mock_client.get.side_effect = [
            pubkey_resp,
            redirect_resp,
            keep_alive_resp,
            company_resp,
        ]
        # Validate user POST
        login_resp = {"errorCode": "0", "payload": {"redirectURL": "/rest/redirect"}}
        mock_client.post.return_value = login_resp

        await auth.login()

        assert mock_client.roarand == "new-roarand"
        assert auth.company_id == "NE=12345"
        mock_client.session.cookie_jar.clear.assert_called_once()

    @pytest.mark.asyncio
    async def test_invalid_pubkey_raises_auth_exception(self, auth, mock_client):
        mock_client.get.return_value = "Not A Dict / Server Error"

        with pytest.raises(AuthenticationException) as exc_info:
            await auth.login()
        assert "Invalid region or Huawei server error" in str(exc_info.value)

    @pytest.mark.asyncio
    async def test_login_failure_with_error_msg(self, auth, mock_client):
        pubkey_resp = {"enableEncrypt": False}
        login_resp = {"errorMsg": "Incorrect username or password"}

        mock_client.get.return_value = pubkey_resp
        mock_client.post.return_value = login_resp

        with pytest.raises(AuthenticationException) as exc_info:
            await auth.login()
        assert "Incorrect username or password" in str(exc_info.value)

    @pytest.mark.asyncio
    async def test_login_encrypted_v3_invokes_encryption(self, auth, mock_client):
        pubkey_resp = {
            "enableEncrypt": True,
            "pubKey": "-----BEGIN PUBLIC KEY-----\nMIIBIjANBgkqhkiG9w0BAQEFAAOCAQ8AMIIBCgKCAQEA123\n-----END PUBLIC KEY-----",
            "timeStamp": "1730000000",
            "version": "v1",
        }
        login_resp = {"errorCode": "0", "payload": {}}
        keep_alive_resp = {"code": 0, "payload": "roar"}
        company_resp = {"data": {"moDn": "NE=999"}}

        mock_client.get.side_effect = [pubkey_resp, keep_alive_resp, company_resp]
        mock_client.post.return_value = login_resp

        with patch(
            "custom_components.fusionsolarplus.api.fusionsolar_web.auth.encrypt_password",
            return_value="encrypted-pass-v1",
        ) as mock_encrypt:
            await auth.login()
            mock_encrypt.assert_called_once()
            _, kwargs = mock_client.post.call_args
            assert kwargs["json"]["password"] == "encrypted-pass-v1"


class TestAuthMultiRegionAndCaptcha:
    """Test multi-region 470 redirect and captcha solving."""

    @pytest.mark.asyncio
    async def test_multi_region_470_second_stage_redirect(self, auth, mock_client):
        pubkey_resp = {"enableEncrypt": False}
        config_resp = {"showVerifyCode": False}
        login_resp_1 = {
            "errorCode": "470",
            "respMultiRegionName": ["region01", "select_region"],
        }
        login_resp_2 = {
            "errorCode": "470",
            "respMultiRegionName": [
                "region01",
                "/rest/dp/web/v1/auth/on-sso?ticket=ST-123",
            ],
        }
        target_resp = MagicMock()
        keep_alive_resp = {"code": 0, "payload": "tok"}
        company_resp = {"data": {"moDn": "NE=111"}}

        mock_client.get.side_effect = [
            pubkey_resp,
            config_resp,  # inside _handle_multi_region -> _check_and_solve_captcha
            target_resp,  # target_url get
            keep_alive_resp,
            company_resp,
        ]
        mock_client.post.side_effect = [login_resp_1, login_resp_2]

        await auth.login()
        assert auth.company_id == "NE=111"

    @pytest.mark.asyncio
    async def test_captcha_solving_and_prevalidation_success(
        self, auth, mock_client, mock_solver
    ):
        config_resp = {"showVerifyCode": True}
        image_bytes = b"fake-png-bytes"
        mock_client.get.side_effect = [config_resp, image_bytes]
        mock_client.post.return_value = "success"

        res = await auth._check_and_solve_captcha()

        assert res is True
        mock_solver.solve_captcha.assert_called_once_with(image_bytes)
        assert auth._captcha_verify_code == "abcd"

    @pytest.mark.asyncio
    async def test_captcha_prevalidation_failure_raises_auth_exception(
        self, auth, mock_client, mock_solver
    ):
        config_resp = {"showVerifyCode": True}
        mock_client.get.side_effect = [config_resp, b"fake-image"]
        mock_client.post.return_value = "fail"

        with pytest.raises(AuthenticationException) as exc_info:
            await auth._check_and_solve_captcha()
        assert "Captcha pre-validation failed" in str(exc_info.value)


class TestAuthSessionLifecycle:
    """Test session keep-alive, is_alive check, company fetch, and logout."""

    @pytest.mark.asyncio
    async def test_is_session_active_true(self, auth, mock_client):
        mock_client.get.return_value = {"code": 0}
        assert await auth.is_session_active() is True

    @pytest.mark.asyncio
    async def test_is_session_active_false(self, auth, mock_client):
        mock_client.get.return_value = {"code": 401}
        assert await auth.is_session_active() is False

    @pytest.mark.asyncio
    async def test_is_session_active_on_exception(self, auth, mock_client):
        mock_client.get.side_effect = Exception("Network down")
        assert await auth.is_session_active() is False

    @pytest.mark.asyncio
    async def test_keep_alive_failure_raises_fusionsolar_exception(
        self, auth, mock_client
    ):
        mock_client.get.return_value = {"code": -1, "message": "Expired"}
        with pytest.raises(FusionSolarException):
            await auth.keep_alive()

    @pytest.mark.asyncio
    async def test_fetch_company_info_missing_moDn_raises(self, auth, mock_client):
        mock_client.get.return_value = {"data": {}}
        with pytest.raises(AuthenticationException):
            await auth._fetch_company_info()

    @pytest.mark.asyncio
    async def test_logout_clears_session_and_roarand(self, auth, mock_client):
        mock_client.roarand = "some-token"
        mock_client.get.return_value = {}

        await auth.logout()

        mock_client.session.cookie_jar.clear.assert_called_once()
        assert mock_client.roarand is None
