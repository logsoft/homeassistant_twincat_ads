"""The symbol browser: browse the tree or search, configure, edit and remove values."""

from typing import Any
from unittest.mock import patch

import pytest
from pytest_homeassistant.common import MockConfigEntry

from custom_components.twincat_ads.api.const import Command
from custom_components.twincat_ads.const import DOMAIN, OPT_VALUES
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import entity_registry as er

from .api.fake_plc import PLC_NET_ID, FakePlc  # noqa: TID251 - A shared test helper, not production code.
from .conftest import VALUES, settle, state  # noqa: TID251 - A shared test helper, not production code.

pytestmark = pytest.mark.integration


async def _menu(hass: HomeAssistant, entry: MockConfigEntry, step: str) -> dict[str, Any]:
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.MENU
    return await hass.config_entries.options.async_configure(result["flow_id"], {"next_step_id": step})


async def _configure(hass: HomeAssistant, flow_id: str, user_input: dict[str, Any]) -> dict[str, Any]:
    return await hass.config_entries.options.async_configure(flow_id, user_input)


def _new_value_id(entry: MockConfigEntry) -> str:
    return next(key for key in entry.options[OPT_VALUES] if key not in VALUES)


async def test_add_value_by_search_and_pick(hass: HomeAssistant, init_integration: MockConfigEntry) -> None:
    """Search by comment, pick from the list, show as sensor: the entity appears after the reload."""
    result = await _menu(hass, init_integration, "search")
    assert result["step_id"] == "search"
    result = await _configure(hass, result["flow_id"], {"search": "oven"})
    assert result["step_id"] == "pick"
    options = result["data_schema"].schema["path"].config["options"]
    assert [option["value"] for option in options] == ["MAIN.fSetpoint", "MAIN.fTemperature"]
    assert options[0]["label"] == "MAIN.fSetpoint (LREAL) – Oven setpoint"
    result = await _configure(hass, result["flow_id"], {"path": "MAIN.fSetpoint"})
    assert result["step_id"] == "configure"
    result = await _configure(
        hass,
        result["flow_id"],
        {
            "name": "Setpoint",
            "platform": "sensor",
            "cycle_ms": 1000,
            "scale": 1,
            "offset": 0,
            "unit_of_measurement": "",
        },
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    value_id = _new_value_id(init_integration)
    stored = init_integration.options[OPT_VALUES][value_id]
    assert stored == {
        "name": "Setpoint",
        "platform": "sensor",
        "cycle_ms": 1000,
        "scale": 1,
        "offset": 0,
        "path": "MAIN.fSetpoint",
        "plc_type": "LREAL",
        "read_only": False,
    }
    await settle(hass, lambda: _has_state(hass, "sensor", value_id, "180.0"))


def _has_state(hass: HomeAssistant, platform: str, value_id: str, expected: str) -> bool:
    entity = er.async_get(hass).async_get_entity_id(platform, DOMAIN, f"{PLC_NET_ID}_{value_id}")
    return entity is not None and (current := hass.states.get(entity)) is not None and current.state == expected


async def test_exact_path_skips_the_list(hass: HomeAssistant, init_integration: MockConfigEntry) -> None:
    """Typing a full path goes straight to the settings."""
    result = await _menu(hass, init_integration, "search")
    result = await _configure(hass, result["flow_id"], {"search": "main.arrvalues[2]"})
    assert result["step_id"] == "configure"
    assert result["description_placeholders"] == {"path": "MAIN.arrValues[2]", "type": "INT"}


async def test_path_missing_from_upload_can_be_typed(hass: HomeAssistant, init_integration: MockConfigEntry) -> None:
    """A path the upload does not list is looked up on the PLC directly."""
    result = await _menu(hass, init_integration, "search")
    result = await _configure(hass, result["flow_id"], {"search": "MAIN.nHidden"})
    assert result["step_id"] == "configure"
    assert result["description_placeholders"]["type"] == "DINT"


@pytest.mark.parametrize("search", ["nothing like this", "MAIN.nDoesNotExist", "a;b"])
async def test_no_match(hass: HomeAssistant, init_integration: MockConfigEntry, search: str) -> None:
    """A search without results stays on the form."""
    result = await _menu(hass, init_integration, "search")
    result = await _configure(hass, result["flow_id"], {"search": search})
    assert result["errors"] == {"search": "no_match"}


async def test_read_only_symbol_offers_no_writable_platform(
    hass: HomeAssistant, init_integration: MockConfigEntry
) -> None:
    """A read-only symbol can only become a sensor."""
    result = await _menu(hass, init_integration, "search")
    result = await _configure(hass, result["flow_id"], {"search": "GVL.nReadOnly"})
    platforms = result["data_schema"].schema["platform"].config["options"]
    assert platforms == ["sensor"]


@pytest.mark.parametrize(
    ("user_input", "error"),
    [
        ({"platform": "number", "cycle_ms": 500, "scale": 1, "offset": 0}, "invalid_range"),
        (
            {"platform": "number", "cycle_ms": 500, "scale": 1, "offset": 0, "min": 5, "max": 1, "step": 1},
            "invalid_range",
        ),
        (
            {"platform": "number", "cycle_ms": 500, "scale": 1, "offset": 0, "min": 0, "max": 9, "step": 0},
            "invalid_step",
        ),
        (
            {"platform": "number", "cycle_ms": 500, "scale": 1, "offset": 0, "min": 0, "max": 99999, "step": 1},
            "range_outside_type",
        ),
        ({"platform": "sensor", "cycle_ms": 500, "scale": 0, "offset": 0}, "invalid_scale"),
        (
            {"platform": "number", "cycle_ms": 500, "scale": 1e-300, "offset": 0, "min": 0, "max": 1e10, "step": 1},
            "range_outside_type",
        ),
    ],
)
async def test_configure_errors(
    hass: HomeAssistant, init_integration: MockConfigEntry, user_input: dict[str, Any], error: str
) -> None:
    """Inconsistent settings for an INT are explained, not stored."""
    result = await _menu(hass, init_integration, "search")
    result = await _configure(hass, result["flow_id"], {"search": "MAIN.nCount"})
    result = await _configure(hass, result["flow_id"], {"name": "Count"} | user_input)
    assert result["errors"] == {"base": error}


async def test_search_for_added_value_edits_it(hass: HomeAssistant, init_integration: MockConfigEntry) -> None:
    """Finding a value that is already added opens it for editing, and its name has a sane length."""
    result = await _menu(hass, init_integration, "search")
    result = await _configure(hass, result["flow_id"], {"search": "MAIN.fTemperature"})
    assert result["step_id"] == "configure"
    base = {"platform": "sensor", "cycle_ms": 500, "scale": 1, "offset": 0}
    result = await _configure(hass, result["flow_id"], base | {"name": "x" * 101})
    assert result["errors"] == {"name": "name_too_long"}
    result = await _configure(hass, result["flow_id"], base | {"name": "Oven"})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert set(init_integration.options[OPT_VALUES]) == set(VALUES)
    assert init_integration.options[OPT_VALUES]["temperature"]["name"] == "Oven"


def _choices(result: dict[str, Any]) -> list[str]:
    return [option["value"] for option in result["data_schema"].schema["node"].config["options"]]


def _labels(result: dict[str, Any]) -> list[str]:
    return [option["label"] for option in result["data_schema"].schema["node"].config["options"]]


async def test_browse_tree(hass: HomeAssistant, init_integration: MockConfigEntry) -> None:
    """The tree shows programs, then structs and arrays before plain values, and marks what is added."""
    result = await _menu(hass, init_integration, "browse")
    assert result["step_id"] == "browse"
    assert _choices(result) == ["folder:main", "folder:gvl"]
    assert result["description_placeholders"] == {"path": "PLC", "count": "13"}
    result = await _configure(hass, result["flow_id"], {"node": "folder:main"})
    assert _choices(result) == [
        "up",
        "folder:stmotor",
        "folder:arrvalues",
        "value:benable",
        "value:ncount",
        "value:ftemperature",
        "value:fsetpoint",
        "value:smessage",
    ]
    labels = _labels(result)
    assert labels[1] == "📁 stMotor (ST_Motor) [3] – Conveyor motor"
    assert labels[2] == "📁 arrValues (ARRAY [0..3] OF INT) [4] – Values"
    assert labels[3] == "✓ bEnable (BOOL) → Enable"
    assert labels[4] == "nCount (INT) – Parts produced"
    result = await _configure(hass, result["flow_id"], {"node": "folder:arrvalues"})
    assert _choices(result) == ["up", "value:[0]", "value:[1]", "value:[2]", "value:[3]"]
    assert result["description_placeholders"]["path"] == "MAIN.arrValues"
    result = await _configure(hass, result["flow_id"], {"node": "up"})
    result = await _configure(hass, result["flow_id"], {"node": "up"})
    assert _choices(result) == ["folder:main", "folder:gvl"]
    result = await _configure(hass, result["flow_id"], {"node": "folder:gvl"})
    assert _labels(result)[1] == "nReadOnly (UDINT) 🔒 – Firmware"


async def test_add_value_from_tree(hass: HomeAssistant, init_integration: MockConfigEntry) -> None:
    """Picking a value that is not added yet adds it."""
    result = await _menu(hass, init_integration, "browse")
    result = await _configure(hass, result["flow_id"], {"node": "folder:main"})
    result = await _configure(hass, result["flow_id"], {"node": "folder:arrvalues"})
    result = await _configure(hass, result["flow_id"], {"node": "value:[2]"})
    assert result["step_id"] == "configure"
    assert result["description_placeholders"] == {"path": "MAIN.arrValues[2]", "type": "INT"}
    result = await _configure(
        hass, result["flow_id"], {"name": "Value 2", "platform": "sensor", "cycle_ms": 500, "scale": 1, "offset": 0}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert init_integration.options[OPT_VALUES][_new_value_id(init_integration)]["path"] == "MAIN.arrValues[2]"


async def test_edit_value(hass: HomeAssistant, init_integration: MockConfigEntry, mock_api: FakePlc) -> None:
    """Picking an added value in the tree edits it, keeping its identity."""
    result = await _menu(hass, init_integration, "browse")
    result = await _configure(hass, result["flow_id"], {"node": "folder:main"})
    result = await _configure(hass, result["flow_id"], {"node": "value:ftemperature"})
    assert result["step_id"] == "configure"
    result = await _configure(
        hass, result["flow_id"], {"name": "Oven", "platform": "sensor", "cycle_ms": 500, "scale": 2, "offset": 1}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert init_integration.options[OPT_VALUES]["temperature"]["name"] == "Oven"
    await settle(hass, lambda: _has_state(hass, "sensor", "temperature", "44.0"))


async def test_remove_values(hass: HomeAssistant, init_integration: MockConfigEntry) -> None:
    """Removed values lose their entities."""
    result = await _menu(hass, init_integration, "remove_value")
    result = await _configure(hass, result["flow_id"], {"values": ["temperature", "message"]})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    await settle(hass, lambda: state(hass, "switch", "enable") == "on")
    registry = er.async_get(hass)
    assert registry.async_get_entity_id("sensor", DOMAIN, f"{PLC_NET_ID}_temperature") is None
    assert set(init_integration.options[OPT_VALUES]) == set(VALUES) - {"temperature", "message"}


@pytest.mark.parametrize("config_entry", [{}], indirect=True)
async def test_menu_without_values(hass: HomeAssistant, init_integration: MockConfigEntry) -> None:
    """Without values there is nothing to edit or remove."""
    result = await hass.config_entries.options.async_init(init_integration.entry_id)
    assert result["menu_options"] == ["browse", "search"]


async def test_search_while_plc_unreachable(
    hass: HomeAssistant, init_integration: MockConfigEntry, mock_api: FakePlc
) -> None:
    """A lost connection during the search is an error on the form."""
    result = await _menu(hass, init_integration, "search")
    mock_api.fail_next[Command.READ] = 0x7
    result = await _configure(hass, result["flow_id"], {"search": "oven"})
    assert result["errors"] == {"base": "cannot_connect"}


async def test_not_loaded(hass: HomeAssistant, config_entry: MockConfigEntry, mock_api: FakePlc) -> None:
    """Without a connection the browser cannot search."""
    await mock_api.stop()
    config_entry.add_to_hass(hass)
    await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    result = await _menu(hass, config_entry, "search")
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "not_connected"


async def test_browse_offline_shows_added_values(
    hass: HomeAssistant, config_entry: MockConfigEntry, mock_api: FakePlc
) -> None:
    """Without a connection the tree holds the added values, so they can still be edited."""
    await mock_api.stop()
    config_entry.add_to_hass(hass)
    await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    result = await _menu(hass, config_entry, "browse")
    assert _choices(result) == ["folder:main"]
    result = await _configure(hass, result["flow_id"], {"node": "folder:main"})
    assert _choices(result) == ["up", "folder:stmotor", "value:benable", "value:ftemperature", "value:smessage"]
    result = await _configure(hass, result["flow_id"], {"node": "value:smessage"})
    assert result["step_id"] == "configure"


@pytest.mark.parametrize("config_entry", [{}], indirect=True)
async def test_browse_offline_without_values(
    hass: HomeAssistant, config_entry: MockConfigEntry, mock_api: FakePlc
) -> None:
    """Without a connection and nothing added, there is nothing to browse."""
    await mock_api.stop()
    config_entry.add_to_hass(hass)
    await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    result = await _menu(hass, config_entry, "browse")
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "not_connected"


async def test_browse_upload_fails(hass: HomeAssistant, init_integration: MockConfigEntry, mock_api: FakePlc) -> None:
    """A lost connection while loading the tree aborts with a reason."""
    mock_api.fail_next[Command.READ] = 0x7
    result = await _menu(hass, init_integration, "browse")
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "cannot_connect"


async def test_browse_too_many_values(hass: HomeAssistant, init_integration: MockConfigEntry) -> None:
    """At the limit a new value is refused, while added ones stay editable."""
    with patch("custom_components.twincat_ads.config_flow_handler.options_flow.MAX_VALUES", len(VALUES)):
        result = await _menu(hass, init_integration, "browse")
        result = await _configure(hass, result["flow_id"], {"node": "folder:main"})
        assert (await _configure(hass, result["flow_id"], {"node": "value:benable"}))["step_id"] == "configure"
        result = await _menu(hass, init_integration, "browse")
        result = await _configure(hass, result["flow_id"], {"node": "folder:main"})
        result = await _configure(hass, result["flow_id"], {"node": "value:ncount"})
        assert result["type"] is FlowResultType.ABORT
        assert result["reason"] == "too_many_values"


async def test_platform_change_removes_old_entity(hass: HomeAssistant, init_integration: MockConfigEntry) -> None:
    """Showing a value on another platform leaves no orphaned entity behind on the old one."""
    registry = er.async_get(hass)
    unique_id = f"{PLC_NET_ID}_temperature"
    assert registry.async_get_entity_id("sensor", DOMAIN, unique_id) is not None
    result = await _menu(hass, init_integration, "search")
    result = await _configure(hass, result["flow_id"], {"search": "MAIN.fTemperature"})
    result = await _configure(
        hass,
        result["flow_id"],
        {
            "name": "Oven",
            "platform": "number",
            "cycle_ms": 500,
            "scale": 1,
            "offset": 0,
            "min": 0,
            "max": 300,
            "step": 1,
        },
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    await settle(hass, lambda: _has_state(hass, "number", "temperature", "21.5"))
    assert registry.async_get_entity_id("sensor", DOMAIN, unique_id) is None
