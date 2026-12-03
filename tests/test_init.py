"""Setup, push updates, reconnects and unload of a PLC entry."""

import struct
from unittest.mock import AsyncMock, patch

from freezegun.api import FrozenDateTimeFactory
import pytest
from pytest_homeassistant.common import MockConfigEntry, async_fire_time_changed

from custom_components.twincat_ads.api import AdsTimeoutError
from custom_components.twincat_ads.api.const import Command
from custom_components.twincat_ads.const import DOMAIN, HEALTH_CHECK_INTERVAL
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import STATE_OFF, STATE_ON, STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er

from .api.fake_plc import PLC_NET_ID, FakePlc  # noqa: TID251 - A shared test helper, not production code.
from .conftest import VALUES, settle, state  # noqa: TID251 - A shared test helper, not production code.

pytestmark = pytest.mark.integration


async def test_setup_creates_device_and_entities(hass: HomeAssistant, init_integration: MockConfigEntry) -> None:
    """The PLC is one device; each value is one entity with the PLC's current value."""
    assert init_integration.state is ConfigEntryState.LOADED
    devices = dr.async_entries_for_config_entry(dr.async_get(hass), init_integration.entry_id)
    assert len(devices) == 1
    assert (devices[0].manufacturer, devices[0].model, devices[0].sw_version) == ("Beckhoff", "Plc30 App", "3.1.4026")
    entities = er.async_entries_for_config_entry(er.async_get(hass), init_integration.entry_id)
    assert {entry.device_id for entry in entities} == {devices[0].id}
    assert len(entities) == len(VALUES)
    assert state(hass, "switch", "enable") == STATE_ON
    assert state(hass, "binary_sensor", "running") == STATE_OFF
    assert state(hass, "sensor", "temperature") == "21.5"
    assert state(hass, "number", "speed") == "150.0"
    assert state(hass, "sensor", "message") == "Ready"


async def test_values_are_pushed(hass: HomeAssistant, init_integration: MockConfigEntry, mock_api: FakePlc) -> None:
    """A change in the PLC reaches the entity without polling."""
    mock_api.set_value("MAIN.fTemperature", struct.pack("<f", 22.25))
    mock_api.set_value("MAIN.sMessage", b"Running")
    await settle(hass, lambda: state(hass, "sensor", "message") == "Running")
    assert state(hass, "sensor", "temperature") == "22.25"
    assert state(hass, "sensor", "message") == "Running"


async def test_unload_disconnects(hass: HomeAssistant, init_integration: MockConfigEntry, mock_api: FakePlc) -> None:
    """Unloading deletes the notifications and closes the connection."""
    assert mock_api.subscription_count == len(VALUES) + 1
    await hass.config_entries.async_unload(init_integration.entry_id)
    await settle(hass, lambda: mock_api.subscription_count == 0)
    assert init_integration.state is ConfigEntryState.NOT_LOADED


async def test_setup_retries_when_plc_unreachable(
    hass: HomeAssistant, config_entry: MockConfigEntry, mock_api: FakePlc
) -> None:
    """An unreachable PLC leaves the entry waiting for a retry."""
    await mock_api.stop()
    config_entry.add_to_hass(hass)
    await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    assert config_entry.state is ConfigEntryState.SETUP_RETRY


async def test_setup_retries_when_plc_stopped(
    hass: HomeAssistant, config_entry: MockConfigEntry, mock_api: FakePlc
) -> None:
    """A PLC that is not in RUN leaves the entry waiting, and the connection is closed again."""
    mock_api.ads_state = 6
    config_entry.add_to_hass(hass)
    await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    assert config_entry.state is ConfigEntryState.SETUP_RETRY
    await settle(hass, lambda: mock_api.subscription_count == 0)


async def test_connection_loss_and_reconnect(
    hass: HomeAssistant, init_integration: MockConfigEntry, mock_api: FakePlc
) -> None:
    """A dropped connection makes the entities unavailable, then the coordinator reconnects."""
    coordinator = init_integration.runtime_data.coordinator
    with patch("custom_components.twincat_ads.coordinator.base.RECONNECT_DELAY", 0):
        mock_api.drop_connections()
        await settle(hass, lambda: state(hass, "sensor", "temperature") == "21.5" and coordinator.connections == 2)
    assert mock_api.subscription_count == len(VALUES) + 1
    assert mock_api.subscription_count == len(VALUES) + 1


async def test_connection_loss_while_plc_down(
    hass: HomeAssistant, init_integration: MockConfigEntry, mock_api: FakePlc, freezer: FrozenDateTimeFactory
) -> None:
    """While the PLC stays away the entities are unavailable; the health check brings them back."""
    with patch("custom_components.twincat_ads.coordinator.base.RECONNECT_DELAY", 0):
        await mock_api.stop()
        await settle(hass, lambda: state(hass, "sensor", "temperature") == STATE_UNAVAILABLE)
    await mock_api.start(port=mock_api.port)
    freezer.tick(HEALTH_CHECK_INTERVAL)
    async_fire_time_changed(hass)
    await settle(hass, lambda: state(hass, "sensor", "temperature") == "21.5")


async def test_plc_stop_makes_entities_unavailable(
    hass: HomeAssistant, init_integration: MockConfigEntry, mock_api: FakePlc, freezer: FrozenDateTimeFactory
) -> None:
    """The health check reports a PLC that left RUN."""
    mock_api.ads_state = 6
    freezer.tick(HEALTH_CHECK_INTERVAL)
    async_fire_time_changed(hass)
    await settle(hass, lambda: state(hass, "sensor", "temperature") == STATE_UNAVAILABLE)
    mock_api.ads_state = 5
    freezer.tick(HEALTH_CHECK_INTERVAL)
    async_fire_time_changed(hass)
    await settle(hass, lambda: state(hass, "sensor", "temperature") == "21.5")


async def test_online_change_resubscribes(
    hass: HomeAssistant, init_integration: MockConfigEntry, mock_api: FakePlc
) -> None:
    """A new symbol version resolves every value again on a fresh connection."""
    coordinator = init_integration.runtime_data.coordinator
    mock_api.online_change()
    await settle(hass, lambda: coordinator.connections == 2 and mock_api.subscription_count == len(VALUES) + 1)
    mock_api.set_value("MAIN.fTemperature", struct.pack("<f", 30.0))
    await settle(hass, lambda: state(hass, "sensor", "temperature") == "30.0")


@pytest.mark.parametrize(
    "config_entry",
    [
        {
            "gone": {"path": "MAIN.nRemoved", "plc_type": "INT", "platform": "sensor"},
            "retyped": {"path": "MAIN.nCount", "plc_type": "REAL", "platform": "sensor"},
            "broken": {"path": "MAIN.x;y", "plc_type": "INT", "platform": "sensor"},
            "ok": {"path": "MAIN.nCount", "plc_type": "INT", "platform": "sensor"},
        }
    ],
    indirect=True,
)
async def test_missing_and_changed_values(
    hass: HomeAssistant, init_integration: MockConfigEntry, caplog: pytest.LogCaptureFixture
) -> None:
    """A value the PLC lacks or retyped is unavailable; an invalid stored value is skipped."""
    assert init_integration.state is ConfigEntryState.LOADED
    assert state(hass, "sensor", "gone") == STATE_UNAVAILABLE
    assert state(hass, "sensor", "retyped") == STATE_UNAVAILABLE
    assert state(hass, "sensor", "ok") == "42"
    assert er.async_get(hass).async_get_entity_id("sensor", DOMAIN, f"{PLC_NET_ID}_broken") is None
    setup_log = " ".join(record.getMessage() for record in caplog.get_records("setup"))
    assert "not found on the PLC" in setup_log
    assert "configured as REAL" in setup_log
    assert init_integration.runtime_data.coordinator.missing_values == ["gone", "retyped"]


async def test_removed_values_lose_their_entities(
    hass: HomeAssistant, config_entry: MockConfigEntry, mock_api: FakePlc
) -> None:
    """Registry entries of values no longer configured are removed on setup."""
    config_entry.add_to_hass(hass)
    registry = er.async_get(hass)
    stale = registry.async_get_or_create("sensor", DOMAIN, f"{PLC_NET_ID}_old", config_entry=config_entry)
    await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    assert registry.async_get(stale.entity_id) is None
    await hass.config_entries.async_unload(config_entry.entry_id)
    await hass.async_block_till_done()


async def test_nan_is_unknown(hass: HomeAssistant, init_integration: MockConfigEntry, mock_api: FakePlc) -> None:
    """A non-finite REAL has no meaningful state."""
    mock_api.set_value("MAIN.fTemperature", struct.pack("<f", float("nan")))
    await settle(hass, lambda: state(hass, "sensor", "temperature") == STATE_UNKNOWN)


async def test_one_failing_value_does_not_take_the_plc_offline(
    hass: HomeAssistant, config_entry: MockConfigEntry, mock_api: FakePlc
) -> None:
    """An ADS error while subscribing one value marks only that value unavailable."""
    mock_api.fail_next[Command.READ_WRITE] = 0x722
    config_entry.add_to_hass(hass)
    await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    assert config_entry.state is ConfigEntryState.LOADED
    assert state(hass, "switch", "enable") == STATE_UNAVAILABLE
    assert state(hass, "sensor", "temperature") == "21.5"
    assert config_entry.runtime_data.coordinator.missing_values == ["enable"]
    await hass.config_entries.async_unload(config_entry.entry_id)
    await hass.async_block_till_done()


async def test_health_check_timeout_drops_the_connection(
    hass: HomeAssistant, init_integration: MockConfigEntry, mock_api: FakePlc, freezer: FrozenDateTimeFactory
) -> None:
    """A health check without an answer closes the connection, so the next one reconnects."""
    coordinator = init_integration.runtime_data.coordinator
    # The frozen clock stops asyncio.timeout, so the timeout itself is simulated.
    with patch.object(coordinator.client, "read_state", AsyncMock(side_effect=AdsTimeoutError("no answer"))):
        freezer.tick(HEALTH_CHECK_INTERVAL)
        async_fire_time_changed(hass)
        await settle(hass, lambda: not coordinator.client.connected and not coordinator.last_update_success)
    freezer.tick(HEALTH_CHECK_INTERVAL)
    async_fire_time_changed(hass)
    await settle(hass, lambda: coordinator.connections == 2 and state(hass, "sensor", "temperature") == "21.5")


@pytest.mark.parametrize(
    "config_entry",
    [{**VALUES, "broken": {"path": "MAIN.nCount", "plc_type": "INT", "platform": "switch"}}],
    indirect=True,
)
async def test_unparsable_value_keeps_its_registry_entry(
    hass: HomeAssistant, config_entry: MockConfigEntry, mock_api: FakePlc
) -> None:
    """A stored value that fails validation is skipped but its entity registry entry survives."""
    config_entry.add_to_hass(hass)
    registry = er.async_get(hass)
    kept = registry.async_get_or_create("switch", DOMAIN, f"{PLC_NET_ID}_broken", config_entry=config_entry)
    await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    assert registry.async_get(kept.entity_id) is not None
    await hass.config_entries.async_unload(config_entry.entry_id)
    await hass.async_block_till_done()
