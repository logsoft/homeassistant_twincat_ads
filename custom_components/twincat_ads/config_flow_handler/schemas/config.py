"""Config flow schema for the user and reconfigure steps."""

from collections.abc import Mapping
from typing import Any

import probatio

from custom_components.twincat_ads.const import (
    CONF_AMS_NET_ID,
    CONF_AMS_PORT,
    CONF_LOCAL_NET_ID,
    DEFAULT_AMS_PORT,
    DEFAULT_TCP_PORT,
)
from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.helpers import selector

_TEXT = selector.TextSelector()
_PORT = selector.NumberSelector(
    selector.NumberSelectorConfig(min=1, max=65535, step=1, mode=selector.NumberSelectorMode.BOX),
)


def get_connection_schema(defaults: Mapping[str, Any]) -> probatio.Schema:
    """
    Build the schema for the connection form.

    Args:
        defaults: Values that pre-fill the form.

    Returns:
        The probatio schema.

    """
    return probatio.Schema(
        {
            probatio.Required(CONF_HOST, default=defaults.get(CONF_HOST, probatio.UNDEFINED)): _TEXT,
            probatio.Required(CONF_AMS_NET_ID, default=defaults.get(CONF_AMS_NET_ID, probatio.UNDEFINED)): _TEXT,
            probatio.Required(CONF_AMS_PORT, default=defaults.get(CONF_AMS_PORT, DEFAULT_AMS_PORT)): _PORT,
            probatio.Required(CONF_LOCAL_NET_ID, default=defaults.get(CONF_LOCAL_NET_ID, probatio.UNDEFINED)): _TEXT,
            probatio.Required(CONF_PORT, default=defaults.get(CONF_PORT, DEFAULT_TCP_PORT)): _PORT,
        },
    )


__all__ = ["get_connection_schema"]
