"""Switch for a writable BOOL PLC value."""

from typing import Any

from custom_components.twincat_ads.entity import TwincatAdsValueEntity
from homeassistant.components.switch import SwitchEntity


class TwincatAdsSwitch(SwitchEntity, TwincatAdsValueEntity):
    """Shows and writes a BOOL value; the state follows the PLC's notification, never an assumption."""

    @property
    def is_on(self) -> bool | None:
        """Return the PLC value."""
        raw = self.native_raw
        return raw if isinstance(raw, bool) else None

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Write TRUE."""
        await self._async_write(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Write FALSE."""
        await self._async_write(False)
