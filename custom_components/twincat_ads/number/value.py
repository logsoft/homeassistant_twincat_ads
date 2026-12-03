"""Number for a writable numeric PLC value."""

from custom_components.twincat_ads.coordinator import TwincatAdsDataUpdateCoordinator
from custom_components.twincat_ads.entity import TwincatAdsValueEntity
from custom_components.twincat_ads.utils import ValueConfig
from homeassistant.components.number import NumberDeviceClass, NumberEntity, NumberMode


class TwincatAdsNumber(NumberEntity, TwincatAdsValueEntity):
    """Shows and writes a number within the range configured in the browser."""

    _attr_mode = NumberMode.BOX

    def __init__(self, coordinator: TwincatAdsDataUpdateCoordinator, value: ValueConfig) -> None:
        """Initialize the number."""
        super().__init__(coordinator, value)
        self._attr_native_unit_of_measurement = value.unit
        if value.device_class in set(NumberDeviceClass):
            self._attr_device_class = NumberDeviceClass(value.device_class)
        if value.min_value is not None:
            self._attr_native_min_value = value.min_value
        if value.max_value is not None:
            self._attr_native_max_value = value.max_value
        if value.step is not None:
            self._attr_native_step = value.step

    @property
    def native_value(self) -> float | None:
        """Return the PLC value."""
        raw = self.native_raw
        return raw if isinstance(raw, int | float) and not isinstance(raw, bool) else None

    async def async_set_native_value(self, value: float) -> None:
        """Write the value; Home Assistant has already checked it against min and max."""
        await self._async_write(value)
