"""Exceptions raised by the ADS client."""

from .const import ADS_ERROR_TEXT


class AdsError(Exception):
    """Base class for every error the ADS client raises."""


class AdsConnectionError(AdsError):
    """The PLC cannot be reached, or the connection was lost."""


class AdsTimeoutError(AdsConnectionError):
    """The PLC did not answer in time."""


class AdsProtocolError(AdsError):
    """A frame or payload from the PLC is malformed."""


class AdsValueError(AdsError):
    """A value cannot be encoded for, or decoded from, a PLC type."""


class AdsDeviceError(AdsError):
    """The PLC answered with an ADS error code."""

    def __init__(self, code: int) -> None:
        """Keep the ADS error code and build a readable message."""
        self.code = code
        super().__init__(f"ADS error 0x{code:X}: {ADS_ERROR_TEXT.get(code, 'unknown error')}")


__all__ = [
    "AdsConnectionError",
    "AdsDeviceError",
    "AdsError",
    "AdsProtocolError",
    "AdsTimeoutError",
    "AdsValueError",
]
