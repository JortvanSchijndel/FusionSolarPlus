"""Exceptions for FusionSolar."""


class FusionSolarException(Exception):
    """Base class for all exceptions."""


class AuthenticationException(FusionSolarException):
    """Issues with the supplied username or password."""


class CaptchaRequiredException(FusionSolarException):
    """A captcha is required for the login flow to proceed."""


class FusionSolarRateLimit(FusionSolarException):
    """Exception raised when the rate limit exceeded."""
