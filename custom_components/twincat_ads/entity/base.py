"""Base entity for one PLC value."""

from typing import Any

from custom_components.twincat_ads.const import DOMAIN
from custom_components.twincat_ads.coordinator import TwincatAdsDataUpdateCoordinator
from custom_components.twincat_ads.utils import ValueConfig
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity


class TwincatAdsValueEntity(CoordinatorEntity[TwincatAdsDataUpdateCoordinator]):
    """
    An entity showing one PLC value.

    The unique ID is `{PLC AMS NetId}_{value ID}`; the value ID is generated when the value is added and never changes.
    The name is the one the user gave the value in the browser, so it is set directly instead of translated.
    """

    _attr_has_entity_name = True

    def __init__(self, coordinator: TwincatAdsDataUpdateCoordinator, value: ValueConfig) -> None:
        """Initialize the entity for `value`."""
        super().__init__(coordinator)
        self.ads_value = value
        entry = coordinator.config_entry
        self._attr_unique_id = f"{entry.unique_id}_{value.value_id}"
        self._attr_name = value.name
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, str(entry.unique_id))})

    @property
    def available(self) -> bool:
        """Return whether the PLC is reachable and the value has been received."""
        return super().available and self.coordinator.is_value_available(self.ads_value.value_id)

    @property
    def native_raw(self) -> Any:
        """Return the value as the PLC holds it, converted to the entity's unit."""
        return self.ads_value.to_native(self.coordinator.data.get(self.ads_value.value_id))

    async def async_added_to_hass(self) -> None:
        """Subscribe to this value's changes."""
        await super().async_added_to_hass()
        self.async_on_remove(
            self.coordinator.async_add_value_listener(self.ads_value.value_id, self.async_write_ha_state)
        )

    async def _async_write(self, native_value: Any) -> None:
        await self.coordinator.async_write_value(self.ads_value.value_id, native_value)
