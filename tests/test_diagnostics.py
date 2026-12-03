"""Diagnostics redact the network identity and report the connection."""

import pytest
from pytest_homeassistant.common import MockConfigEntry

from custom_components.twincat_ads.diagnostics import async_get_config_entry_diagnostics
from homeassistant.core import HomeAssistant

from .conftest import VALUES  # noqa: TID251 - A shared test helper, not production code.

pytestmark = pytest.mark.integration


async def test_diagnostics(hass: HomeAssistant, init_integration: MockConfigEntry) -> None:
    """Host and local NetId are redacted; values and connection counters are included."""
    diagnostics = await async_get_config_entry_diagnostics(hass, init_integration)
    assert diagnostics["entry"]["data"]["host"] == "**REDACTED**"
    assert diagnostics["entry"]["data"]["local_net_id"] == "**REDACTED**"
    assert diagnostics["plc"] == {"name": "Plc30 App", "version": "3.1.4026"}
    assert diagnostics["connection"]["connected"] is True
    assert diagnostics["connection"]["protocol_errors"] == 0
    assert {value["id"] for value in diagnostics["values"]} == set(VALUES)
    assert all(value["available"] for value in diagnostics["values"])
    assert diagnostics["missing_values"] == []
