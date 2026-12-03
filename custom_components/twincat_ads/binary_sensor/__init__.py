"""Binary sensor platform for twincat_ads."""

from typing import TYPE_CHECKING

from custom_components.twincat_ads.utils import entities_for_platform
from homeassistant.const import Platform

from .value import TwincatAdsBinarySensor

# Read-only platform: values are pushed by the coordinator.
PARALLEL_UPDATES = 0

if TYPE_CHECKING:
    from custom_components.twincat_ads.data import TwincatAdsConfigEntry
    from homeassistant.core import HomeAssistant
    from homeassistant.helpers.entity_platform import AddEntitiesCallback


async def async_setup_entry(
    hass: HomeAssistant,
    entry: TwincatAdsConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up one entity per configured value of this platform."""
    coordinator = entry.runtime_data.coordinator
    async_add_entities(
        TwincatAdsBinarySensor(coordinator, value)
        for value in entities_for_platform(coordinator.values, Platform.BINARY_SENSOR)
    )
