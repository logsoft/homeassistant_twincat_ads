"""Sensor for a numeric or text PLC value."""

from custom_components.twincat_ads.coordinator import TwincatAdsDataUpdateCoordinator
from custom_components.twincat_ads.entity import TwincatAdsValueEntity
from custom_components.twincat_ads.utils import ValueConfig
from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorStateClass
from homeassistant.helpers.typing import StateType


class TwincatAdsSensor(SensorEntity, TwincatAdsValueEntity):
    """Shows a number (scaled) or a string."""

    def __init__(self, coordinator: TwincatAdsDataUpdateCoordinator, value: ValueConfig) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, value)
        if value.numeric:
            self._attr_native_unit_of_measurement = value.unit
            if value.device_class in set(SensorDeviceClass):
                self._attr_device_class = SensorDeviceClass(value.device_class)
            if value.state_class in set(SensorStateClass):
                self._attr_state_class = SensorStateClass(value.state_class)

    @property
    def native_value(self) -> StateType:
        """Return the PLC value."""
        raw = self.native_raw
        return raw if isinstance(raw, int | float | str) and not isinstance(raw, bool) else None
