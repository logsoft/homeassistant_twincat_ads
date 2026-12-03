"""
Options flow for twincat_ads: the symbol browser.

Browse: walk the PLC's symbols as a tree; a value not yet added is added, an added one (marked ✓) is edited.
Search: find a value by path or comment, or type a full path. Each saved change reloads the entry, which subscribes
the new set of values.
"""

from typing import Any

from custom_components.twincat_ads.api import (
    AdsError,
    BrowseEntry,
    BrowseNode,
    build_tree,
    is_valid_symbol_path,
    resolve_by_ads_type,
    resolve_plc_type,
)
from custom_components.twincat_ads.api.symbols import SYMBOL_FLAG_READ_ONLY
from custom_components.twincat_ads.const import (
    CONF_CYCLE_MS,
    CONF_PATH,
    CONF_PLC_TYPE,
    CONF_READ_ONLY,
    LOGGER,
    MAX_VALUES,
    OPT_VALUES,
    SEARCH_LIMIT,
)
from custom_components.twincat_ads.utils import ValueConfig, ValueConfigError
from homeassistant import config_entries
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import CONF_NAME, CONF_PLATFORM
from homeassistant.util.ulid import ulid_now

from .schemas import get_browse_schema, get_configure_schema, get_pick_schema, get_remove_schema, get_search_schema
from .schemas.options import (
    CONF_NODE,
    CONF_SEARCH,
    CONF_VALUES,
    MAX_NAME_LENGTH,
    NODE_FOLDER,
    NODE_PAGE,
    NODE_UP,
    NODE_VALUE,
)


class TwincatAdsOptionsFlow(config_entries.OptionsFlowWithReload):
    """Browse the PLC's symbols and manage the values shown in Home Assistant."""

    def __init__(self) -> None:
        """Start without a selection."""
        self._matches: list[BrowseEntry] = []
        self._selected: BrowseEntry | None = None
        self._edit_id: str | None = None
        self._tree: BrowseNode | None = None
        self._folder: list[str] = []
        self._page = 0

    @property
    def _values(self) -> dict[str, dict[str, Any]]:
        return {key: dict(value) for key, value in self.config_entry.options.get(OPT_VALUES, {}).items()}

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> config_entries.ConfigFlowResult:
        """
        Offer browsing, searching, or removing values.

        Returns:
            The menu.

        """
        menu = ["browse", "search"]
        if self._values:
            menu.append("remove_value")
        return self.async_show_menu(step_id="init", menu_options=menu)

    async def async_step_browse(self, user_input: dict[str, Any] | None = None) -> config_entries.ConfigFlowResult:
        """
        Walk the PLC's symbols one level at a time; picking a value adds it, or edits it when it is already added.

        Without a connection the tree holds only the values already added, so they stay editable.

        Returns:
            The current level, the settings form for the picked value, or an abort.

        """
        if self._tree is None:
            try:
                self._tree = await self._async_build_tree()
            except AdsError as err:
                LOGGER.debug("Symbol upload failed: %s", err)
                return self.async_abort(reason="cannot_connect")
            if not self._tree.children:
                return self.async_abort(reason="not_connected" if not self._connected else "no_symbols")
        node = self._tree.find(self._folder) or self._tree
        if user_input is not None:
            choice = str(user_input[CONF_NODE])
            if choice == NODE_UP:
                self._folder, self._page = self._folder[:-1], 0
            elif choice.startswith(NODE_PAGE):
                self._page = int(choice.removeprefix(NODE_PAGE))
            elif choice.startswith(NODE_FOLDER) and choice.removeprefix(NODE_FOLDER) in node.children:
                self._folder, self._page = [*self._folder, choice.removeprefix(NODE_FOLDER)], 0
            elif choice.startswith(NODE_VALUE) and (child := node.children.get(choice.removeprefix(NODE_VALUE))):
                if child.entry is not None:
                    return await self._async_select(child.entry)
            node = self._tree.find(self._folder) or self._tree
        added = {str(data[CONF_PATH]).lower(): data for data in self._values.values()}
        return self.async_show_form(
            step_id="browse",
            data_schema=get_browse_schema(node, self._page, at_root=not self._folder, added=added),
            description_placeholders={"path": node.path or "PLC", "count": str(node.values)},
        )

    @property
    def _connected(self) -> bool:
        return self.config_entry.state is ConfigEntryState.LOADED

    async def _async_build_tree(self) -> BrowseNode:
        entries: list[BrowseEntry] = []
        folders: dict[str, tuple[str, str]] = {}
        if self._connected:
            browser = await self.config_entry.runtime_data.coordinator.async_get_browser()
            entries, folders = browser.entries, browser.folders
        added = [
            BrowseEntry(str(data[CONF_PATH]), plc_type, "", read_only=bool(data.get(CONF_READ_ONLY)))
            for data in self._values.values()
            if (plc_type := resolve_plc_type(str(data.get(CONF_PLC_TYPE, "")))) is not None
        ]
        # Added values the PLC no longer lists (typed paths, an older program) still appear, after the PLC's own.
        return await self.hass.async_add_executor_job(build_tree, [*entries, *added], folders)

    async def _async_select(self, entry: BrowseEntry) -> config_entries.ConfigFlowResult:
        """Edit the value with this path if it is already added, otherwise add it."""
        wanted = entry.path.lower()
        for value_id, stored in self._values.items():
            if str(stored[CONF_PATH]).lower() == wanted:
                return await self._async_edit(value_id, stored)
        if len(self._values) >= MAX_VALUES:
            return self.async_abort(reason="too_many_values")
        self._selected = entry
        return await self.async_step_configure()

    async def _async_edit(self, value_id: str, stored: dict[str, Any]) -> config_entries.ConfigFlowResult:
        plc_type = resolve_plc_type(str(stored.get(CONF_PLC_TYPE, "")))
        if plc_type is None:
            return self.async_abort(reason="unsupported_value")
        self._edit_id = value_id
        self._selected = BrowseEntry(stored[CONF_PATH], plc_type, "", read_only=bool(stored.get(CONF_READ_ONLY)))
        return await self.async_step_configure()

    async def async_step_search(self, user_input: dict[str, Any] | None = None) -> config_entries.ConfigFlowResult:
        """
        Search the PLC's symbols by path or comment.

        Returns:
            The search form, the list of matches, or an abort.

        """
        if len(self._values) >= MAX_VALUES:
            return self.async_abort(reason="too_many_values")
        if not self._connected:
            return self.async_abort(reason="not_connected")
        errors: dict[str, str] = {}
        if user_input is not None:
            text = str(user_input.get(CONF_SEARCH, "")).strip()
            try:
                self._matches = await self._async_search(text)
            except AdsError as err:
                LOGGER.debug("Symbol search failed: %s", err)
                errors["base"] = "cannot_connect"
            else:
                if len(self._matches) == 1 and self._matches[0].path.lower() == text.lower():
                    return await self._async_select(self._matches[0])
                if self._matches:
                    return await self.async_step_pick()
                errors[CONF_SEARCH] = "no_match"
        return self.async_show_form(
            step_id="search",
            data_schema=self.add_suggested_values_to_schema(get_search_schema(), user_input or {}),
            errors=errors,
        )

    async def _async_search(self, text: str) -> list[BrowseEntry]:
        coordinator = self.config_entry.runtime_data.coordinator
        browser = await coordinator.async_get_browser()
        matches = browser.search(text, SEARCH_LIMIT)
        if matches or not is_valid_symbol_path(text):
            return matches
        # A path the upload does not list (e.g. deeper than the browser expands) can still be typed in full.
        try:
            info = await coordinator.client.read_symbol_info(text)
        except AdsError:
            return []
        plc_type = resolve_plc_type(info.type_name, info.size) or resolve_by_ads_type(info.data_type, info.size)
        read_only = bool(info.flags & SYMBOL_FLAG_READ_ONLY)
        return [BrowseEntry(text, plc_type, info.comment, read_only=read_only)] if plc_type else []

    async def async_step_pick(self, user_input: dict[str, Any] | None = None) -> config_entries.ConfigFlowResult:
        """
        Pick one of the matches.

        Returns:
            The list, or the settings form for the picked value.

        """
        if user_input is not None:
            wanted = user_input[CONF_PATH]
            if (selected := next((entry for entry in self._matches if entry.path == wanted), None)) is not None:
                return await self._async_select(selected)
        return self.async_show_form(
            step_id="pick",
            data_schema=get_pick_schema(self._matches),
            description_placeholders={"count": str(len(self._matches)), "limit": str(SEARCH_LIMIT)},
        )

    async def async_step_remove_value(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        """
        Remove values; their entities go on the reload that follows.

        Returns:
            The list, or the saved options.

        """
        values = self._values
        if user_input is not None:
            for value_id in user_input.get(CONF_VALUES, []):
                values.pop(value_id, None)
            return self.async_create_entry(data={**self.config_entry.options, OPT_VALUES: values})
        return self.async_show_form(step_id="remove_value", data_schema=get_remove_schema(values))

    async def async_step_configure(self, user_input: dict[str, Any] | None = None) -> config_entries.ConfigFlowResult:
        """
        Choose how the selected value appears, then save it.

        Returns:
            The settings form, or the saved options.

        """
        entry = self._selected
        if entry is None:
            return self.async_abort(reason="unsupported_value")
        values = self._values
        errors: dict[str, str] = {}
        if user_input is not None:
            value_id = self._edit_id or ulid_now()
            stored = _clean(user_input) | {
                CONF_PATH: entry.path,
                CONF_PLC_TYPE: entry.plc_type.name,
                CONF_READ_ONLY: entry.read_only,
            }
            if len(str(stored.get(CONF_NAME, ""))) > MAX_NAME_LENGTH:
                errors[CONF_NAME] = "name_too_long"
            elif any(
                data.get(CONF_PATH, "").lower() == entry.path.lower() for key, data in values.items() if key != value_id
            ):
                errors["base"] = "already_added"
            else:
                try:
                    ValueConfig.from_options(value_id, stored)
                except ValueConfigError as err:
                    errors["base"] = str(err) if str(err) in _CHECK_ERRORS else "invalid_settings"
                else:
                    values[value_id] = stored
                    return self.async_create_entry(data={**self.config_entry.options, OPT_VALUES: values})

        suggested = user_input or (values.get(self._edit_id, {}) if self._edit_id else {})
        return self.async_show_form(
            step_id="configure",
            data_schema=self.add_suggested_values_to_schema(get_configure_schema(entry), suggested),
            errors=errors,
            description_placeholders={"path": entry.path, "type": entry.plc_type.name},
        )


_CHECK_ERRORS = frozenset(
    {"platform_not_supported", "invalid_cycle", "invalid_scale", "invalid_range", "invalid_step", "range_outside_type"}
)


def _clean(user_input: dict[str, Any]) -> dict[str, Any]:
    """Drop empty optional fields and store whole numbers where the field is one."""
    cleaned = {key: value for key, value in user_input.items() if value not in (None, "")}
    if CONF_CYCLE_MS in cleaned:
        cleaned[CONF_CYCLE_MS] = int(cleaned[CONF_CYCLE_MS])
    if CONF_PLATFORM in cleaned:
        cleaned[CONF_PLATFORM] = str(cleaned[CONF_PLATFORM])
    return cleaned


__all__ = ["TwincatAdsOptionsFlow"]
