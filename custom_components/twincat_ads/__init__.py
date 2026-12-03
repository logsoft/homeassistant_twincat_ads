"""
Read and write Beckhoff TwinCAT PLC variables over ADS.

For more details about this integration, please refer to:
https://github.com/logsoft/homeassistant_twincat_ads
"""

from typing import TYPE_CHECKING

from homeassistant.const import CONF_PLATFORM, Platform
from homeassistant.helpers import device_registry as dr, entity_registry as er

from .const import DOMAIN, MANUFACTURER, OPT_VALUES
from .coordinator import TwincatAdsDataUpdateCoordinator
from .data import TwincatAdsData

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

    from .data import TwincatAdsConfigEntry

PLATFORMS: list[Platform] = [
    Platform.BINARY_SENSOR,
    Platform.NUMBER,
    Platform.SENSOR,
    Platform.SWITCH,
]


async def async_setup_entry(
    hass: HomeAssistant,
    entry: TwincatAdsConfigEntry,
) -> None:
    """Connect to the PLC, subscribe every configured value, then forward every platform."""
    coordinator = TwincatAdsDataUpdateCoordinator(hass, entry)
    entry.async_on_unload(coordinator.client.close)
    await coordinator.async_config_entry_first_refresh()

    device_info = coordinator.device_info
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={(DOMAIN, str(entry.unique_id))},
        name=entry.title,
        manufacturer=MANUFACTURER,
        model=device_info.name if device_info and device_info.name else "TwinCAT PLC",
        sw_version=device_info.version_string if device_info else None,
    )
    entry.runtime_data = TwincatAdsData(coordinator=coordinator, device_id=device.id)

    _async_remove_stale_entities(hass, entry, coordinator)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)


async def async_unload_entry(
    hass: HomeAssistant,
    entry: TwincatAdsConfigEntry,
) -> None:
    """Unload a config entry; the coordinator disconnects through its own shutdown."""
    await hass.config_entries.async_unload_platforms_or_raise(entry, PLATFORMS)


def _async_remove_stale_entities(
    hass: HomeAssistant,
    entry: TwincatAdsConfigEntry,
    coordinator: TwincatAdsDataUpdateCoordinator,
) -> None:
    """Remove the registry entries of values the user removed, or now shows on another platform."""
    # From the stored options, not the parsed values: a value that fails to parse keeps its entity registry entry.
    expected = {
        f"{entry.unique_id}_{value_id}": data.get(CONF_PLATFORM)
        for value_id, data in entry.options.get(OPT_VALUES, {}).items()
    }
    registry = er.async_get(hass)
    for registry_entry in er.async_entries_for_config_entry(registry, entry.entry_id):
        stored = expected.get(registry_entry.unique_id, registry_entry.domain)
        if registry_entry.unique_id not in expected or stored not in {None, registry_entry.domain}:
            registry.async_remove(registry_entry.entity_id)
