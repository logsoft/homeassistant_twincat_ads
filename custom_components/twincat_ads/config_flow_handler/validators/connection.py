"""Connection validation for the config flow."""

from typing import Any

from custom_components.twincat_ads.api import AdsConnectionError, AdsError, AmsNetId, DeviceInfo
from custom_components.twincat_ads.const import CONF_AMS_NET_ID, CONF_AMS_PORT, CONF_LOCAL_NET_ID
from custom_components.twincat_ads.coordinator import ads_error_key, create_client
from homeassistant.const import CONF_HOST, CONF_PORT


class ConnectionValidationError(Exception):
    """The connection settings do not work; `key` names the form error."""

    def __init__(self, key: str) -> None:
        """Keep the translation key of the form error."""
        super().__init__(key)
        self.key = key


def normalize_input(user_input: dict[str, Any]) -> dict[str, Any]:
    """
    Clean up the submitted connection settings.

    Returns:
        The settings with a trimmed host, canonical NetIds and integer ports.

    Raises:
        ConnectionValidationError: If a NetId or the host is invalid.

    """
    host = str(user_input[CONF_HOST]).strip()
    if not host or any(character.isspace() or character in "/?#@" for character in host):
        raise ConnectionValidationError("invalid_host")
    try:
        target = AmsNetId.parse(str(user_input[CONF_AMS_NET_ID]))
        local = AmsNetId.parse(str(user_input[CONF_LOCAL_NET_ID]))
    except ValueError as err:
        raise ConnectionValidationError("invalid_net_id") from err
    if target == local:
        raise ConnectionValidationError("same_net_id")
    return {
        CONF_HOST: host,
        CONF_AMS_NET_ID: str(target),
        CONF_AMS_PORT: int(user_input[CONF_AMS_PORT]),
        CONF_LOCAL_NET_ID: str(local),
        CONF_PORT: int(user_input[CONF_PORT]),
    }


async def validate_connection(data: dict[str, Any]) -> DeviceInfo:
    """
    Connect, read the device info and the state, and disconnect.

    Returns:
        The device info of the PLC runtime.

    Raises:
        ConnectionValidationError: With `cannot_connect`, `no_route` or `port_not_found`.

    """
    client = create_client(data)
    try:
        await client.connect()
    except AdsError as err:
        raise ConnectionValidationError("cannot_connect") from err
    try:
        info = await client.read_device_info()
        await client.read_state()
    except AdsConnectionError as err:
        # TwinCAT closes the connection of a client it has no route for.
        raise ConnectionValidationError("no_route") from err
    except AdsError as err:
        raise ConnectionValidationError(ads_error_key(err)) from err
    finally:
        await client.close()
    return info


__all__ = ["ConnectionValidationError", "normalize_input", "validate_connection"]
