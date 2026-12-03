"""Config flow for twincat_ads — user setup and reconfigure."""

import ipaddress
from typing import Any

from custom_components.twincat_ads.const import CONF_AMS_NET_ID, CONF_LOCAL_NET_ID, DOMAIN, LOGGER
from homeassistant import config_entries
from homeassistant.components import network
from homeassistant.exceptions import HomeAssistantError

from .options_flow import TwincatAdsOptionsFlow
from .schemas import get_connection_schema
from .validators import ConnectionValidationError, normalize_input, validate_connection


class TwincatAdsConfigFlowHandler(config_entries.ConfigFlow, domain=DOMAIN):
    """Set up one TwinCAT PLC runtime; its AMS NetId is the unique ID."""

    VERSION = 1

    @staticmethod
    def async_get_options_flow(
        config_entry: config_entries.ConfigEntry,
    ) -> TwincatAdsOptionsFlow:
        """
        Return the options flow, which is the symbol browser.

        Returns:
            The options flow instance.

        """
        return TwincatAdsOptionsFlow()

    async def async_step_user(
        self,
        user_input: dict[str, Any] | None = None,
    ) -> config_entries.ConfigFlowResult:
        """
        Ask for the PLC address and test it.

        Returns:
            The form, or the created config entry.

        """
        errors: dict[str, str] = {}
        if user_input is not None:
            data, title, errors = await self._async_validate(user_input)
            if not errors:
                await self.async_set_unique_id(data[CONF_AMS_NET_ID])
                self._abort_if_unique_id_configured()
                return self.async_create_entry(title=title, data=data)

        defaults = user_input or await self._async_defaults()
        return self.async_show_form(
            step_id="user",
            data_schema=get_connection_schema(defaults),
            errors=errors,
        )

    async def async_step_reconfigure(
        self,
        user_input: dict[str, Any] | None = None,
    ) -> config_entries.ConfigFlowResult:
        """
        Change the address of the same PLC.

        Returns:
            The form, or the abort that follows the entry update.

        """
        entry = self._get_reconfigure_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            data, _title, errors = await self._async_validate(user_input)
            if not errors:
                await self.async_set_unique_id(data[CONF_AMS_NET_ID])
                self._abort_if_unique_id_mismatch(reason="wrong_plc")
                return self.async_update_reload_and_abort(entry, data_updates=data)

        return self.async_show_form(
            step_id="reconfigure",
            data_schema=get_connection_schema(user_input or entry.data),
            errors=errors,
        )

    async def _async_validate(self, user_input: dict[str, Any]) -> tuple[dict[str, Any], str, dict[str, str]]:
        """
        Normalize the input and connect once.

        Returns:
            The data to store, the entry title, and the form errors (empty when it worked).

        """
        try:
            data = normalize_input(user_input)
            info = await validate_connection(data)
        except ConnectionValidationError as err:
            return {}, "", {"base": err.key}
        except Exception:  # noqa: BLE001 - Anything unexpected still has to reach the form.
            LOGGER.exception("Unexpected exception while testing the PLC connection")
            return {}, "", {"base": "unknown"}
        name = info.name or "TwinCAT PLC"
        return data, f"{name} {data[CONF_AMS_NET_ID]}", {}

    async def _async_defaults(self) -> dict[str, Any]:
        """
        Suggest this host's NetId: its IP address followed by `.1.1`, as TwinCAT itself proposes.

        Returns:
            The suggested form values.

        """
        try:
            source_ip = await network.async_get_source_ip(self.hass)
            address = ipaddress.ip_address(source_ip)
        except HomeAssistantError, OSError, ValueError:
            return {}
        if not isinstance(address, ipaddress.IPv4Address):
            return {}
        return {CONF_LOCAL_NET_ID: f"{source_ip}.1.1"}


__all__ = ["TwincatAdsConfigFlowHandler"]
