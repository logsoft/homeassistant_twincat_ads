"""Binary sensor for a BOOL PLC value."""

from custom_components.twincat_ads.coordinator import TwincatAdsDataUpdateCoordinator
from custom_components.twincat_ads.entity import TwincatAdsValueEntity
from custom_components.twincat_ads.utils import ValueConfig
from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity


class TwincatAdsBinarySensor(BinarySensorEntity, TwincatAdsValueEntity):
    """Shows a BOOL value."""

    def __init__(self, coordinator: TwincatAdsDataUpdateCoordinator, value: ValueConfig) -> None:
        """Initialize the binary sensor."""
        super().__init__(coordinator, value)
        if value.device_class in set(BinarySensorDeviceClass):
            self._attr_device_class = BinarySensorDeviceClass(value.device_class)

    @property
    def is_on(self) -> bool | None:
        """Return the PLC value."""
        raw = self.native_raw
        return raw if isinstance(raw, bool) else None
