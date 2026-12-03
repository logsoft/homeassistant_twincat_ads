"""Schemas for the symbol browser (options flow)."""

from collections.abc import Mapping, Sequence
from typing import Any

import probatio

from custom_components.twincat_ads.api import BrowseEntry, BrowseNode, PlcKind
from custom_components.twincat_ads.const import (
    CONF_CYCLE_MS,
    CONF_MAX,
    CONF_MIN,
    CONF_OFFSET,
    CONF_PATH,
    CONF_SCALE,
    CONF_STATE_CLASS,
    CONF_STEP,
    DEFAULT_CYCLE_MS,
    MAX_CYCLE_MS,
    MIN_CYCLE_MS,
)
from custom_components.twincat_ads.utils import PLATFORMS_BY_KIND, WRITABLE_PLATFORMS
from homeassistant.components.binary_sensor import BinarySensorDeviceClass
from homeassistant.components.sensor import SensorDeviceClass, SensorStateClass
from homeassistant.const import CONF_DEVICE_CLASS, CONF_NAME, CONF_PLATFORM, CONF_UNIT_OF_MEASUREMENT
from homeassistant.helpers import selector

CONF_NODE = "node"
CONF_SEARCH = "search"
CONF_VALUES = "values"
MAX_NAME_LENGTH = 100
BROWSE_PAGE_SIZE = 100
NODE_UP = "up"
NODE_FOLDER = "folder:"
NODE_PAGE = "page:"
NODE_VALUE = "value:"

_ANY_NUMBER = selector.NumberSelector(selector.NumberSelectorConfig(mode=selector.NumberSelectorMode.BOX, step="any"))


def _select(options: Sequence[str], translation_key: str | None = None) -> selector.SelectSelector:
    config = selector.SelectSelectorConfig(options=list(options), mode=selector.SelectSelectorMode.DROPDOWN)
    if translation_key is None:
        config["sort"] = True
    else:
        config["translation_key"] = translation_key
    return selector.SelectSelector(config)


def get_search_schema() -> probatio.Schema:
    """Build the search form."""
    return probatio.Schema({probatio.Optional(CONF_SEARCH, default=""): selector.TextSelector()})


def get_pick_schema(entries: Sequence[BrowseEntry]) -> probatio.Schema:
    """Build the list of matches to pick from."""
    options = [
        selector.SelectOptionDict(
            value=entry.path,
            label=f"{entry.path} ({entry.plc_type.name}){' – ' + entry.comment if entry.comment else ''}",
        )
        for entry in entries
    ]
    return probatio.Schema(
        {
            probatio.Required(CONF_PATH): selector.SelectSelector(
                selector.SelectSelectorConfig(options=options, mode=selector.SelectSelectorMode.LIST),
            ),
        },
    )


def get_browse_schema(
    node: BrowseNode, page: int, *, at_root: bool, added: Mapping[str, Mapping[str, Any]]
) -> probatio.Schema:
    """
    Build one level of the tree: up, the folders, then the values, a page at a time.

    `added` maps the lower-case paths of the values already added to their stored settings.

    Returns:
        The probatio schema.

    """
    children: list[selector.SelectOptionDict] = [_folder_option(child) for child in node.folders]
    children += [_value_option(child, child.entry, added) for child in node.leaves if child.entry is not None]
    pages = max(1, -(-len(children) // BROWSE_PAGE_SIZE))
    options: list[selector.SelectOptionDict] = []
    if not at_root:
        options.append(selector.SelectOptionDict(value=NODE_UP, label=f"⬆ .. ({node.path})"))
    if page > 0:
        options.append(selector.SelectOptionDict(value=f"{NODE_PAGE}{page - 1}", label=f"⬅ {page}/{pages}"))
    options += children[page * BROWSE_PAGE_SIZE : (page + 1) * BROWSE_PAGE_SIZE]
    if page + 1 < pages:
        options.append(selector.SelectOptionDict(value=f"{NODE_PAGE}{page + 1}", label=f"➡ {page + 2}/{pages}"))
    return probatio.Schema(
        {
            probatio.Required(CONF_NODE): selector.SelectSelector(
                selector.SelectSelectorConfig(options=options, mode=selector.SelectSelectorMode.LIST),
            ),
        },
    )


def _folder_option(child: BrowseNode) -> selector.SelectOptionDict:
    details = f" ({child.type_name})" if child.type_name else ""
    comment = f" – {child.comment}" if child.comment else ""
    label = f"📁 {child.name}{details} [{child.values}]{comment}"
    return selector.SelectOptionDict(value=f"{NODE_FOLDER}{child.name.lower()}", label=label)


def _value_option(
    child: BrowseNode, entry: BrowseEntry, added: Mapping[str, Mapping[str, Any]]
) -> selector.SelectOptionDict:
    label = f"{child.name} ({entry.plc_type.name}){' 🔒' if entry.read_only else ''}"
    if (stored := added.get(entry.path.lower())) is not None:
        label = f"✓ {label} → {stored.get(CONF_NAME) or entry.path}"
    elif entry.comment:
        label += f" – {entry.comment}"
    return selector.SelectOptionDict(value=f"{NODE_VALUE}{child.name.lower()}", label=label)


def get_remove_schema(values: Mapping[str, Mapping[str, Any]]) -> probatio.Schema:
    """Build the list of added values to remove."""
    options = [
        selector.SelectOptionDict(value=value_id, label=f"{data.get(CONF_NAME) or data[CONF_PATH]} ({data[CONF_PATH]})")
        for value_id, data in values.items()
    ]
    return probatio.Schema(
        {
            probatio.Required(CONF_VALUES): selector.SelectSelector(
                selector.SelectSelectorConfig(options=options, multiple=True, mode=selector.SelectSelectorMode.LIST),
            ),
        },
    )


def get_configure_schema(entry: BrowseEntry) -> probatio.Schema:
    """
    Build the settings form for one value; the fields depend on its type.

    Returns:
        The probatio schema.

    """
    kind = entry.plc_type.kind
    platforms = [
        platform for platform in PLATFORMS_BY_KIND[kind] if not (entry.read_only and platform in WRITABLE_PLATFORMS)
    ]
    fields: dict[Any, Any] = {
        probatio.Required(CONF_NAME, default=entry.path): selector.TextSelector(),
        probatio.Required(CONF_PLATFORM, default=platforms[0]): _select(platforms, "platform"),
        probatio.Required(CONF_CYCLE_MS, default=DEFAULT_CYCLE_MS): selector.NumberSelector(
            selector.NumberSelectorConfig(
                min=MIN_CYCLE_MS,
                max=MAX_CYCLE_MS,
                step=1,
                mode=selector.NumberSelectorMode.BOX,
                unit_of_measurement="ms",
            ),
        ),
    }
    if kind == PlcKind.BOOL:
        fields[probatio.Optional(CONF_DEVICE_CLASS)] = _select([cls.value for cls in BinarySensorDeviceClass])
    elif kind in {PlcKind.INT, PlcKind.FLOAT}:
        fields |= {
            probatio.Optional(CONF_UNIT_OF_MEASUREMENT): selector.TextSelector(),
            probatio.Optional(CONF_DEVICE_CLASS): _select([cls.value for cls in SensorDeviceClass]),
            probatio.Optional(CONF_STATE_CLASS): _select([cls.value for cls in SensorStateClass]),
            probatio.Required(CONF_SCALE, default=1.0): _ANY_NUMBER,
            probatio.Required(CONF_OFFSET, default=0.0): _ANY_NUMBER,
            probatio.Optional(CONF_MIN): _ANY_NUMBER,
            probatio.Optional(CONF_MAX): _ANY_NUMBER,
            probatio.Optional(CONF_STEP): _ANY_NUMBER,
        }
    return probatio.Schema(fields)


__all__ = [
    "BROWSE_PAGE_SIZE",
    "CONF_NODE",
    "CONF_SEARCH",
    "CONF_VALUES",
    "MAX_NAME_LENGTH",
    "NODE_FOLDER",
    "NODE_PAGE",
    "NODE_UP",
    "NODE_VALUE",
    "get_browse_schema",
    "get_configure_schema",
    "get_pick_schema",
    "get_remove_schema",
    "get_search_schema",
]
