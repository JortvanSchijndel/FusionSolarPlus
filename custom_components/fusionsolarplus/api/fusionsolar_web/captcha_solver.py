"""Captcha solver for FusionSolar."""

import logging
import os
import tempfile
import time

from .exceptions import FusionSolarException, FusionSolarRateLimit

_LOGGER = logging.getLogger(__name__)


class FusionSolarCaptchaSolver:
    """Class to solve FusionSolar captchas using external services."""

    def __init__(self):
        """Initialize the solver."""
        self.last_rate_limit = 0

    RATE_LIMIT_COOLDOWN = 2 * 60 * 60  # 2-hour cooldown

    @staticmethod
    def solve_captcha_rest(img_bytes: bytes) -> str:
        """Send captcha image bytes to external services via gradio_client."""
        try:
            from gradio_client import Client, handle_file
        except ImportError:
            raise FusionSolarException(
                "gradio_client is not installed. Run: pip install gradio_client"
            )

        # Write bytes to a temp file since handle_file expects a path or URL
        with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tmp:
            tmp.write(img_bytes)
            tmp_path = tmp.name

        try:
            # Try multiple endpoints, the currently running one first
            endpoints = [
                ("Nischay103/captcha_recognition", "/predict", "input", {}),
                ("eoeooe/starrednt4", "/recognize_captcha", "input", {}),
                (
                    "NeerajCodz/image-captcha-solver",
                    "/predict",
                    "input",
                    {"mdl": "anuashok/ocr-captcha-v3"},
                ),
            ]

            errors = []
            for name, api_name, input_key, extra_params in endpoints:
                try:
                    _LOGGER.debug("Trying captcha endpoint: %s", name)
                    client = Client(name)
                    params = {input_key: handle_file(tmp_path)}
                    params.update(extra_params)

                    result = client.predict(**params, api_name=api_name)
                    _LOGGER.debug("Captcha solved by %s: %s", name, result)
                    return str(result).strip().upper()
                except Exception as e:  # noqa: BLE001
                    _LOGGER.warning("Captcha endpoint %s failed: %s", name, e)
                    errors.append(f"{name}: {e}")

            raise FusionSolarException(
                f"All captcha solving endpoints failed ({'; '.join(errors)})"
            )
        finally:
            if os.path.exists(tmp_path):
                os.remove(tmp_path)

    def solve_captcha(self, img_bytes: bytes) -> str:
        """Solve captcha with rate limiting check."""
        if time.time() - self.last_rate_limit < self.RATE_LIMIT_COOLDOWN:
            raise FusionSolarRateLimit(
                "Captcha solving temporarily disabled due to rate limiting. Try again later."
            )

        try:
            return self.solve_captcha_rest(img_bytes)
        except FusionSolarRateLimit:
            raise
        except Exception as e:  # noqa: BLE001
            _LOGGER.error("Captcha solving failed: %s", e)
            self.last_rate_limit = time.time()
            raise FusionSolarRateLimit(
                f"Captcha API failed, please try again in 2 hours: {e}"
            )
