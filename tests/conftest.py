"""Shared fixtures for the twincat_ads tests."""

import asyncio
from collections.abc import AsyncGenerator, Callable, Generator
import logging
import time
from typing import Any

import pytest
from pytest_homeassistant.common import MockConfigEntry

from custom_components.twincat_ads.const import (
    CONF_AMS_NET_ID,
    CONF_AMS_PORT,
    CONF_LOCAL_NET_ID,
    CONF_MAX,
    CONF_MIN,
    CONF_PATH,
    CONF_PLC_TYPE,
    CONF_SCALE,
    CONF_STEP,
    DOMAIN,
    OPT_VALUES,
)
from homeassistant.const import CONF_HOST, CONF_NAME, CONF_PLATFORM, CONF_PORT, CONF_UNIT_OF_MEASUREMENT
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from .api.fake_plc import PLC_NET_ID, FakePlc  # noqa: TID251 - A shared test helper, not production code.

LOCAL_NET_ID = "127.0.0.1.1.1"

VALUES: dict[str, dict[str, Any]] = {
    "enable": {CONF_PATH: "MAIN.bEnable", CONF_PLC_TYPE: "BOOL", CONF_PLATFORM: "switch", CONF_NAME: "Enable"},
    "running": {
        CONF_PATH: "MAIN.stMotor.bRun",
        CONF_PLC_TYPE: "BOOL",
        CONF_PLATFORM: "binary_sensor",
        CONF_NAME: "Motor running",
    },
    "temperature": {
        CONF_PATH: "MAIN.fTemperature",
        CONF_PLC_TYPE: "REAL",
        CONF_PLATFORM: "sensor",
        CONF_NAME: "Temperature",
        CONF_UNIT_OF_MEASUREMENT: "°C",
    },
    "speed": {
        CONF_PATH: "MAIN.stMotor.nSpeed",
        CONF_PLC_TYPE: "INT",
        CONF_PLATFORM: "number",
        CONF_NAME: "Speed",
        CONF_SCALE: 0.1,
        CONF_MIN: 0,
        CONF_MAX: 300,
        CONF_STEP: 0.1,
    },
    "message": {CONF_PATH: "MAIN.sMessage", CONF_PLC_TYPE: "STRING(80)", CONF_PLATFORM: "sensor", CONF_NAME: "Message"},
}


@pytest.fixture(autouse=True)
def fail_on_deprecation_report(caplog: pytest.LogCaptureFixture) -> Generator[None]:
    """Fail a test when Home Assistant logs a deprecation this integration caused."""
    yield
    reports = [
        message
        for record in [*caplog.get_records("setup"), *caplog.get_records("call")]
        if record.levelno >= logging.WARNING
        and DOMAIN in (message := record.getMessage())
        and message.startswith(("Detected that custom integration", "The deprecated"))
    ]
    assert not reports, "\n".join(reports)


@pytest.fixture
async def mock_api(socket_enabled: None) -> AsyncGenerator[FakePlc]:
    """Run a fake PLC on a free local port; it is the data source the integration talks to."""
    plc = FakePlc()
    await plc.start()
    yield plc
    await plc.stop()


def entry_data(plc: FakePlc) -> dict[str, Any]:
    """Return config entry data that points at `plc`."""
    return {
        CONF_HOST: "127.0.0.1",
        CONF_PORT: plc.port,
        CONF_AMS_NET_ID: str(plc.net_id),
        CONF_AMS_PORT: plc.ams_port,
        CONF_LOCAL_NET_ID: LOCAL_NET_ID,
    }


@pytest.fixture
def config_entry(request: pytest.FixtureRequest, mock_api: FakePlc) -> MockConfigEntry:
    """Return a config entry for the fake PLC; parametrize it indirectly to replace its values."""
    return MockConfigEntry(
        domain=DOMAIN,
        title=f"Plc30 App {PLC_NET_ID}",
        unique_id=str(PLC_NET_ID),
        data=entry_data(mock_api),
        options={OPT_VALUES: getattr(request, "param", VALUES)},
    )


@pytest.fixture
async def init_integration(
    hass: HomeAssistant,
    mock_api: FakePlc,
    config_entry: MockConfigEntry,
) -> AsyncGenerator[MockConfigEntry]:
    """
    Set up the integration from a config entry and unload it afterwards.

    Returns:
        The config entry, now loaded.

    """
    config_entry.add_to_hass(hass)
    await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    yield config_entry
    await hass.config_entries.async_unload(config_entry.entry_id)
    await hass.async_block_till_done()


def entity_id(hass: HomeAssistant, platform: str, value_id: str) -> str:
    """Look the entity of a value up by its unique ID."""
    found = er.async_get(hass).async_get_entity_id(platform, DOMAIN, f"{PLC_NET_ID}_{value_id}")
    assert found is not None
    return found


def state(hass: HomeAssistant, platform: str, value_id: str) -> str:
    """Return the state of a value's entity."""
    current = hass.states.get(entity_id(hass, platform, value_id))
    assert current is not None
    return current.state


async def settle(hass: HomeAssistant, until: Callable[[], bool] | None = None) -> None:
    """
    Let localhost I/O and the background tasks it starts run, until `until` holds or about a second passed.

    Reader and reconnect tasks are not tracked by async_block_till_done, and the frozen clock of `freezer` stops
    asyncio.sleep, so this steps the loop with short real pauses instead.
    """
    for _ in range(500):
        await asyncio.sleep(0)
        time.sleep(0.002)  # noqa: ASYNC251 - Gives the kernel time to deliver localhost data.
        await hass.async_block_till_done()
        if until is not None and until():
            return
    assert until is None, "condition not reached"
