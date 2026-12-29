"""FusionSolar Web API."""

from .auth import FusionSolarAuth
from .captcha_solver import FusionSolarCaptchaSolver
from .exceptions import (
    AuthenticationException,
    CaptchaRequiredException,
    FusionSolarException,
    FusionSolarRateLimit,
)
from .http_client import FusionSolarHttpClient

__all__ = [
    "AuthenticationException",
    "CaptchaRequiredException",
    "FusionSolarAuth",
    "FusionSolarCaptchaSolver",
    "FusionSolarException",
    "FusionSolarHttpClient",
    "FusionSolarRateLimit",
]
