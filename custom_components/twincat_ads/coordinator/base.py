"""
Coordinator for one TwinCAT PLC.

Values arrive as ADS device notifications (on change, sampled at each value's interval) and are dispatched to the one
entity that shows them. The periodic update is only a health check: it reconnects when needed and reports a PLC that
is not in RUN. A symbol version change (download or online change) re-resolves every value.
"""

import asyncio
from collections.abc import Mapping
from functools import partial
from typing import TYPE_CHECKING, Any

from custom_components.twincat_ads.api import (
    ADS_ERROR_MISSING_ROUTE,
    ADS_ERROR_SYMBOL_NOT_FOUND,
    ADS_ERROR_TARGET_PORT_NOT_FOUND,
    AdsClient,
    AdsDeviceError,
    AdsError,
    AdsProtocolError,
    AdsState,
    AdsTimeoutError,
    AdsValueError,
    AmsNetId,
    DeviceInfo,
    IndexGroup,
    SymbolBrowser,
    resolve_by_ads_type,
    resolve_plc_type,
)
from custom_components.twincat_ads.const import (
    CONF_AMS_NET_ID,
    CONF_AMS_PORT,
    CONF_LOCAL_NET_ID,
    DOMAIN,
    HEALTH_CHECK_INTERVAL,
    LOGGER,
    OPT_VALUES,
    RECONNECT_DELAY,
)
from custom_components.twincat_ads.utils import ValueConfig, ValueConfigError
from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.core import CALLBACK_TYPE, callback
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

if TYPE_CHECKING:
    from custom_components.twincat_ads.data import TwincatAdsConfigEntry
    from homeassistant.core import HomeAssistant

_NOT_FOUND_CODES = frozenset({ADS_ERROR_SYMBOL_NOT_FOUND, 0x070C})


def create_client(data: Mapping[str, Any], **kwargs: Any) -> AdsClient:
    """
    Build the ADS client from config entry data.

    Returns:
        The client, not yet connected.

    """
    return AdsClient(
        data[CONF_HOST],
        AmsNetId.parse(data[CONF_AMS_NET_ID]),
        data[CONF_AMS_PORT],
        AmsNetId.parse(data[CONF_LOCAL_NET_ID]),
        tcp_port=data[CONF_PORT],
        **kwargs,
    )


def ads_error_key(err: AdsError) -> str:
    """
    Map an ADS error to the translation key that explains it.

    Returns:
        `no_route`, `port_not_found` or `cannot_connect`.

    """
    if isinstance(err, AdsDeviceError):
        if err.code == ADS_ERROR_MISSING_ROUTE:
            return "no_route"
        if err.code == ADS_ERROR_TARGET_PORT_NOT_FOUND:
            return "port_not_found"
    return "cannot_connect"


class TwincatAdsDataUpdateCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Keep one connection to the PLC and push value changes to their entities."""

    config_entry: TwincatAdsConfigEntry

    def __init__(self, hass: HomeAssistant, config_entry: TwincatAdsConfigEntry) -> None:
        """Set up the coordinator; nothing connects until the first refresh."""
        super().__init__(
            hass,
            LOGGER,
            name=DOMAIN,
            config_entry=config_entry,
            update_interval=HEALTH_CHECK_INTERVAL,
            always_update=False,
        )
        self.client = create_client(config_entry.data, on_connection_lost=self._handle_connection_lost)
        self.values: dict[str, ValueConfig] = {}
        for value_id, options in config_entry.options.get(OPT_VALUES, {}).items():
            try:
                self.values[value_id] = ValueConfig.from_options(value_id, options)
            except (ValueConfigError, TypeError, ValueError) as err:
                LOGGER.warning("Ignoring the stored value %s: %s", value_id, err)
        self.data = {}
        self.device_info: DeviceInfo | None = None
        self.connections = 0
        self._addresses: dict[str, tuple[int, int]] = {}
        self._missing: set[str] = set()
        self._value_listeners: dict[str, list[CALLBACK_TYPE]] = {}
        self._symbol_version: int | None = None
        self._browser: SymbolBrowser | None = None
        self._browser_version: int | None = None
        self._reconnect_task: asyncio.Task[None] | None = None

    async def _async_update_data(self) -> dict[str, Any]:
        """
        Connect if needed, then check that the PLC runs.

        Returns:
            The current values; they change through notifications, not here.

        Raises:
            UpdateFailed: If the PLC cannot be reached or is not in RUN.

        """
        try:
            if not self.client.connected:
                await self._async_connect()
            ads_state, _device_state = await self.client.read_state()
        except AdsError as err:
            if isinstance(err, AdsTimeoutError):
                # A half-open TCP connection never errors by itself; drop it so the next check reconnects.
                await self.client.close()
            raise UpdateFailed(
                translation_domain=DOMAIN,
                translation_key=ads_error_key(err),
                translation_placeholders={"error": str(err)},
            ) from err
        if ads_state != AdsState.RUN:
            raise UpdateFailed(
                translation_domain=DOMAIN,
                translation_key="plc_not_running",
                translation_placeholders={"state": getattr(ads_state, "name", str(ads_state))},
            )
        return self.data

    async def _async_connect(self) -> None:
        self._addresses.clear()
        self._symbol_version = None
        await self.client.connect()
        try:
            self.device_info = await self.client.read_device_info()
            await self.client.add_notification(IndexGroup.SYM_VERSION, 0, 1, self._handle_symbol_version)
            for value in self.values.values():
                await self._async_subscribe(value)
        except AdsError:
            await self.client.close()
            raise
        self.connections += 1

    async def _async_subscribe(self, value: ValueConfig) -> None:
        """Subscribe one value; a problem with this value marks only it unavailable, never the whole PLC."""
        try:
            info = await self.client.read_symbol_info(value.path)
            plc_type = resolve_plc_type(info.type_name, info.size) or resolve_by_ads_type(info.data_type, info.size)
            if plc_type is None or not plc_type.same_codec(value.plc_type):
                self._report_missing(value, f"now has type {info.type_name}, configured as {value.plc_type.name}")
                return
            await self.client.add_notification(
                info.index_group,
                info.index_offset,
                value.plc_type.size,
                partial(self._handle_sample, value),
                cycle_ms=value.cycle_ms,
            )
        except AdsDeviceError as err:
            reason = "not found on the PLC" if err.code in _NOT_FOUND_CODES else str(err)
            self._report_missing(value, reason)
            return
        except (AdsProtocolError, AdsValueError) as err:
            self._report_missing(value, str(err))
            return
        self._missing.discard(value.value_id)
        self._addresses[value.value_id] = (info.index_group, info.index_offset)

    def _report_missing(self, value: ValueConfig, reason: str) -> None:
        if value.value_id not in self._missing:
            self._missing.add(value.value_id)
            LOGGER.warning("%s (%s) is unavailable: %s", value.name, value.path, reason)

    @callback
    def _handle_sample(self, value: ValueConfig, data: bytes, _timestamp: int) -> None:
        try:
            decoded = value.plc_type.decode(data)
        except AdsValueError:
            return
        self.data[value.value_id] = decoded
        for update in list(self._value_listeners.get(value.value_id, ())):
            update()

    @callback
    def _handle_symbol_version(self, data: bytes, _timestamp: int) -> None:
        version = data[0]
        if self._symbol_version is None:
            self._symbol_version = version
            return
        if version != self._symbol_version:
            LOGGER.info("The PLC program changed; resolving every value again")
            self._symbol_version = version
            self._browser = None
            self._schedule_reconnect(close_first=True, delay=0)

    @callback
    def _handle_connection_lost(self, _err: Exception | None) -> None:
        self._addresses.clear()
        self.async_set_update_error(UpdateFailed(translation_domain=DOMAIN, translation_key="connection_lost"))
        self._schedule_reconnect(close_first=False, delay=RECONNECT_DELAY)

    def _schedule_reconnect(self, *, close_first: bool, delay: float) -> None:
        if self._reconnect_task is not None and not self._reconnect_task.done():
            return
        self._reconnect_task = self.config_entry.async_create_background_task(
            self.hass, self._async_reconnect(close_first=close_first, delay=delay), f"{DOMAIN}_reconnect"
        )

    async def _async_reconnect(self, *, close_first: bool, delay: float) -> None:
        if close_first:
            await self.client.close()
        if delay:
            await asyncio.sleep(delay)
        await self.async_refresh()

    async def async_shutdown(self) -> None:
        """Stop the health check, then unsubscribe and disconnect."""
        await super().async_shutdown()
        if self._reconnect_task is not None:
            self._reconnect_task.cancel()
        await self.client.close()

    @callback
    def async_add_value_listener(self, value_id: str, update: CALLBACK_TYPE) -> CALLBACK_TYPE:
        """
        Call `update` whenever the value changes.

        Returns:
            A function that removes the listener.

        """
        listeners = self._value_listeners.setdefault(value_id, [])
        listeners.append(update)

        @callback
        def remove() -> None:
            listeners.remove(update)

        return remove

    def is_value_available(self, value_id: str) -> bool:
        """
        Check that the value is subscribed and has been received.

        Returns:
            True when the entity has something current to show.

        """
        return value_id in self._addresses and value_id in self.data

    @property
    def missing_values(self) -> list[str]:
        """Return the IDs of values the PLC does not offer as configured."""
        return sorted(self._missing)

    async def async_write_value(self, value_id: str, native_value: Any) -> None:
        """
        Write an entity value to the PLC.

        Raises:
            ServiceValidationError: If the value is not writable or does not fit its PLC type.
            HomeAssistantError: If the PLC cannot be reached or rejects the write.

        """
        value = self.values[value_id]
        placeholders = {"name": value.name, "value": str(native_value)}
        if not value.writable:
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="not_writable", translation_placeholders=placeholders
            )
        raw = native_value
        try:
            if value.numeric:
                raw = value.to_raw(float(native_value))
            data = value.plc_type.encode(raw)
        except (ValueConfigError, AdsValueError, TypeError, ValueError) as err:
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="invalid_value", translation_placeholders=placeholders
            ) from err
        address = self._addresses.get(value_id)
        if address is None:
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="value_unavailable", translation_placeholders=placeholders
            )
        try:
            await self.client.write(*address, data)
        except AdsError as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="write_failed",
                translation_placeholders={**placeholders, "error": str(err)},
            ) from err

    async def async_get_browser(self) -> SymbolBrowser:
        """
        Return the symbol browser, uploading the symbol table again only after the program changed.

        Returns:
            The browser, with its entries already flattened.

        """
        version = await self.client.read_symbol_version()
        if self._browser is None or self._browser_version != version:
            browser = await self.client.upload_symbols()
            await self.hass.async_add_executor_job(lambda: browser.entries)
            self._browser, self._browser_version = browser, version
        return self._browser
