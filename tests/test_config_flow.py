"""The config flow: connection test, errors, unique ID and reconfigure."""

from typing import Any
from unittest.mock import patch

import pytest
from pytest_homeassistant.common import MockConfigEntry

from custom_components.twincat_ads.api import AmsNetId
from custom_components.twincat_ads.api.const import Command
from custom_components.twincat_ads.const import CONF_AMS_NET_ID, CONF_LOCAL_NET_ID, DOMAIN
from homeassistant.config_entries import SOURCE_USER
from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.exceptions import HomeAssistantError

from .api.fake_plc import PLC_NET_ID, FakePlc  # noqa: TID251 - A shared test helper, not production code.
from .conftest import entry_data  # noqa: TID251 - A shared test helper, not production code.

pytestmark = pytest.mark.integration


@pytest.fixture(autouse=True)
def no_setup() -> Any:
    """Keep the flow tests to the flow; setting up the entry is tested elsewhere."""
    with patch("custom_components.twincat_ads.async_setup_entry", return_value=None):
        yield


async def _start(hass: HomeAssistant) -> dict[str, Any]:
    return await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})


async def test_user_flow_creates_entry(hass: HomeAssistant, mock_api: FakePlc) -> None:
    """A reachable PLC creates an entry named after its runtime, unique by its NetId."""
    result = await _start(hass)
    assert result["type"] is FlowResultType.FORM
    data = entry_data(mock_api) | {CONF_HOST: " 127.0.0.1 ", CONF_AMS_NET_ID: "5.1.2.3.1.1 "}
    result = await hass.config_entries.flow.async_configure(result["flow_id"], data)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == f"Plc30 App {PLC_NET_ID}"
    assert result["data"] == entry_data(mock_api)
    assert result["result"].unique_id == str(PLC_NET_ID)


async def test_suggests_local_net_id(hass: HomeAssistant) -> None:
    """The local NetId is suggested from Home Assistant's own IPv4 address."""
    with patch(
        "custom_components.twincat_ads.config_flow_handler.config_flow.network.async_get_source_ip",
        return_value="192.168.1.5",
    ):
        result = await _start(hass)
    schema = result["data_schema"].schema
    defaults = {str(key): key.default() for key in schema if callable(getattr(key, "default", None))}
    assert defaults[CONF_LOCAL_NET_ID] == "192.168.1.5.1.1"


async def test_no_suggestion_without_ipv4(hass: HomeAssistant) -> None:
    """Without an enabled IPv4 adapter the form still opens, just without a suggested local NetId."""
    with patch(
        "custom_components.twincat_ads.config_flow_handler.config_flow.network.async_get_source_ip",
        side_effect=HomeAssistantError,
    ):
        result = await _start(hass)
    assert result["type"] is FlowResultType.FORM


@pytest.mark.parametrize(
    ("change", "error"),
    [
        ({CONF_AMS_NET_ID: "1.2.3"}, "invalid_net_id"),
        ({CONF_LOCAL_NET_ID: "1.2.3.4.5.256"}, "invalid_net_id"),
        ({CONF_LOCAL_NET_ID: "5.1.2.3.1.1"}, "same_net_id"),
        ({CONF_HOST: "plc/../x"}, "invalid_host"),
        ({CONF_HOST: "  "}, "invalid_host"),
    ],
)
async def test_input_errors(hass: HomeAssistant, mock_api: FakePlc, change: dict[str, Any], error: str) -> None:
    """Malformed input is refused before anything connects."""
    result = await _start(hass)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], entry_data(mock_api) | change)
    assert result["errors"] == {"base": error}


async def test_connection_errors(hass: HomeAssistant, mock_api: FakePlc) -> None:
    """Each failure mode gets its own explanation, and the form keeps what was typed."""
    result = await _start(hass)
    flow_id = result["flow_id"]

    mock_api.allowed_net_ids = {AmsNetId.parse("9.9.9.9.1.1")}
    result = await hass.config_entries.flow.async_configure(flow_id, entry_data(mock_api))
    assert result["errors"] == {"base": "no_route"}

    mock_api.allowed_net_ids = None
    mock_api.fail_next[Command.READ_DEVICE_INFO] = 0x6
    result = await hass.config_entries.flow.async_configure(flow_id, entry_data(mock_api))
    assert result["errors"] == {"base": "port_not_found"}

    mock_api.fail_next[Command.READ_STATE] = 0x7
    result = await hass.config_entries.flow.async_configure(flow_id, entry_data(mock_api))
    assert result["errors"] == {"base": "no_route"}

    with patch(
        "custom_components.twincat_ads.config_flow_handler.config_flow.validate_connection",
        side_effect=RuntimeError,
    ):
        result = await hass.config_entries.flow.async_configure(flow_id, entry_data(mock_api))
    assert result["errors"] == {"base": "unknown"}

    port = mock_api.port
    await mock_api.stop()
    result = await hass.config_entries.flow.async_configure(flow_id, entry_data(mock_api) | {CONF_PORT: port})
    assert result["errors"] == {"base": "cannot_connect"}


async def test_already_configured(hass: HomeAssistant, mock_api: FakePlc) -> None:
    """The same PLC (NetId) cannot be added twice, whatever host it is reached by."""
    MockConfigEntry(domain=DOMAIN, unique_id=str(PLC_NET_ID), data=entry_data(mock_api)).add_to_hass(hass)
    result = await _start(hass)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], entry_data(mock_api))
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


async def test_reconfigure(hass: HomeAssistant, mock_api: FakePlc) -> None:
    """The address of the same PLC can change; another PLC is refused."""
    entry = MockConfigEntry(
        domain=DOMAIN, unique_id=str(PLC_NET_ID), data=entry_data(mock_api) | {CONF_HOST: "10.0.0.9"}
    )
    entry.add_to_hass(hass)

    result = await entry.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], entry_data(mock_api))
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    assert entry.data[CONF_HOST] == "127.0.0.1"

    other = FakePlc(net_id=AmsNetId.parse("5.9.9.9.1.1"))
    await other.start()
    try:
        result = await entry.start_reconfigure_flow(hass)
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], entry_data(other) | {CONF_AMS_NET_ID: "5.9.9.9.1.1"}
        )
    finally:
        await other.stop()
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "wrong_plc"
