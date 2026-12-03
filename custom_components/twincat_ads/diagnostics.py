"""
Diagnostics support for twincat_ads.

https://contributors.home-assistant.io/core/integrations/diagnostics/
"""

from typing import TYPE_CHECKING, Any

from homeassistant.const import CONF_HOST
from homeassistant.helpers.redact import async_redact_data

from .const import CONF_LOCAL_NET_ID

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

    from .data import TwincatAdsConfigEntry

TO_REDACT = {CONF_HOST, CONF_LOCAL_NET_ID}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant,
    entry: TwincatAdsConfigEntry,
) -> dict[str, Any]:
    """
    Return diagnostics for a config entry.

    Returns:
        The redacted connection settings, the configured values and the connection state.

    """
    coordinator = entry.runtime_data.coordinator
    device_info = coordinator.device_info
    return {
        "entry": {
            "version": entry.version,
            "minor_version": entry.minor_version,
            "state": str(entry.state),
            "data": async_redact_data(entry.data, TO_REDACT),
        },
        "plc": {
            "name": device_info.name if device_info else None,
            "version": device_info.version_string if device_info else None,
        },
        "connection": {
            "connected": coordinator.client.connected,
            "connections": coordinator.connections,
            "protocol_errors": coordinator.client.protocol_errors,
            "last_update_success": coordinator.last_update_success,
            "last_exception": str(coordinator.last_exception) if coordinator.last_exception else None,
        },
        "values": [
            {
                "id": value.value_id,
                "path": value.path,
                "plc_type": value.plc_type.name,
                "platform": str(value.platform),
                "cycle_ms": value.cycle_ms,
                "available": coordinator.is_value_available(value.value_id),
            }
            for value in coordinator.values.values()
        ],
        "missing_values": coordinator.missing_values,
    }
