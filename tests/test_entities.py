"""Writes from switch and number entities, and how invalid writes are refused."""

import struct

import pytest
from pytest_homeassistant.common import MockConfigEntry

from custom_components.twincat_ads.api.const import Command
from homeassistant.components.number import ATTR_VALUE, SERVICE_SET_VALUE
from homeassistant.const import ATTR_ENTITY_ID, SERVICE_TURN_OFF, SERVICE_TURN_ON, STATE_OFF
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError

from .api.fake_plc import FakePlc  # noqa: TID251 - A shared test helper, not production code.
from .conftest import entity_id, settle, state  # noqa: TID251 - A shared test helper, not production code.

pytestmark = pytest.mark.integration


async def test_switch_writes_and_follows_the_plc(
    hass: HomeAssistant, init_integration: MockConfigEntry, mock_api: FakePlc
) -> None:
    """Turning off writes FALSE; the state comes from the PLC's notification."""
    switch = entity_id(hass, "switch", "enable")
    await hass.services.async_call("switch", SERVICE_TURN_OFF, {ATTR_ENTITY_ID: switch}, blocking=True)
    assert mock_api.get_value("MAIN.bEnable") == b"\x00"
    await settle(hass, lambda: state(hass, "switch", "enable") == STATE_OFF)
    await hass.services.async_call("switch", SERVICE_TURN_ON, {ATTR_ENTITY_ID: switch}, blocking=True)
    assert mock_api.get_value("MAIN.bEnable") == b"\x01"


async def test_number_writes_scaled_value(
    hass: HomeAssistant, init_integration: MockConfigEntry, mock_api: FakePlc
) -> None:
    """150.5 with scale 0.1 is written as the INT 1505."""
    number = entity_id(hass, "number", "speed")
    await hass.services.async_call(
        "number", SERVICE_SET_VALUE, {ATTR_ENTITY_ID: number, ATTR_VALUE: 150.5}, blocking=True
    )
    assert mock_api.get_value("MAIN.stMotor.nSpeed") == struct.pack("<h", 1505)
    await settle(hass, lambda: state(hass, "number", "speed") == "150.5")


async def test_number_rejects_values_the_plc_type_cannot_hold(
    hass: HomeAssistant, init_integration: MockConfigEntry, mock_api: FakePlc
) -> None:
    """Out of the configured range, or between two INT steps: refused before anything is sent."""
    number = entity_id(hass, "number", "speed")
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            "number", SERVICE_SET_VALUE, {ATTR_ENTITY_ID: number, ATTR_VALUE: 301}, blocking=True
        )
    with pytest.raises(ServiceValidationError) as err:
        await hass.services.async_call(
            "number", SERVICE_SET_VALUE, {ATTR_ENTITY_ID: number, ATTR_VALUE: 150.55}, blocking=True
        )
    assert err.value.translation_key == "invalid_value"
    assert mock_api.writes == []


async def test_write_failure_is_reported(
    hass: HomeAssistant, init_integration: MockConfigEntry, mock_api: FakePlc
) -> None:
    """An ADS error on write reaches the user as a translated error."""
    mock_api.fail_next[Command.WRITE] = 0x704
    with pytest.raises(HomeAssistantError) as err:
        await hass.services.async_call(
            "switch", SERVICE_TURN_OFF, {ATTR_ENTITY_ID: entity_id(hass, "switch", "enable")}, blocking=True
        )
    assert err.value.translation_key == "write_failed"
    assert "0x704" in str(err.value.translation_placeholders)


async def test_write_while_disconnected(
    hass: HomeAssistant, init_integration: MockConfigEntry, mock_api: FakePlc
) -> None:
    """A value without an address (connection lost) is not written."""
    coordinator = init_integration.runtime_data.coordinator
    coordinator._addresses.clear()  # noqa: SLF001 - Simulates the moment between losing and restoring the link.
    with pytest.raises(HomeAssistantError) as err:
        await coordinator.async_write_value("enable", False)
    assert err.value.translation_key == "value_unavailable"


async def test_read_only_value_is_never_written(
    hass: HomeAssistant, init_integration: MockConfigEntry, mock_api: FakePlc
) -> None:
    """The coordinator refuses writes for sensor values even when called directly."""
    coordinator = init_integration.runtime_data.coordinator
    with pytest.raises(ServiceValidationError) as err:
        await coordinator.async_write_value("temperature", 20)
    assert err.value.translation_key == "not_writable"
    assert mock_api.writes == []
