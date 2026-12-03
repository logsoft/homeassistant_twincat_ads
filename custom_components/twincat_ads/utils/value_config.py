"""
The configuration of one PLC value, as stored in the entry's options, and its conversion rules.

`native = raw * scale + offset` for numbers; writes run the inverse and must land on a value the PLC type can hold.
"""

from collections.abc import Mapping
from dataclasses import dataclass
import math
from typing import Any

from custom_components.twincat_ads.api import PlcKind, PlcType, is_valid_symbol_path, resolve_plc_type
from custom_components.twincat_ads.const import (
    CONF_CYCLE_MS,
    CONF_MAX,
    CONF_MIN,
    CONF_OFFSET,
    CONF_PATH,
    CONF_PLATFORM,
    CONF_PLC_TYPE,
    CONF_READ_ONLY,
    CONF_SCALE,
    CONF_STATE_CLASS,
    CONF_STEP,
    DEFAULT_CYCLE_MS,
    MAX_CYCLE_MS,
    MIN_CYCLE_MS,
)
from homeassistant.const import CONF_DEVICE_CLASS, CONF_NAME, CONF_UNIT_OF_MEASUREMENT, Platform

PLATFORMS_BY_KIND: dict[PlcKind, tuple[Platform, ...]] = {
    PlcKind.BOOL: (Platform.BINARY_SENSOR, Platform.SWITCH),
    PlcKind.INT: (Platform.SENSOR, Platform.NUMBER),
    PlcKind.FLOAT: (Platform.SENSOR, Platform.NUMBER),
    PlcKind.STRING: (Platform.SENSOR,),
}
WRITABLE_PLATFORMS = frozenset({Platform.NUMBER, Platform.SWITCH})
_INTEGER_TOLERANCE = 1e-6


class ValueConfigError(ValueError):
    """Stored or submitted value settings are inconsistent."""


@dataclass(frozen=True, slots=True)
class ValueConfig:
    """One PLC value exposed as one entity."""

    value_id: str
    path: str
    plc_type: PlcType
    platform: Platform
    name: str
    cycle_ms: int = DEFAULT_CYCLE_MS
    scale: float = 1.0
    offset: float = 0.0
    unit: str | None = None
    device_class: str | None = None
    state_class: str | None = None
    min_value: float | None = None
    max_value: float | None = None
    step: float | None = None
    read_only: bool = False

    @property
    def writable(self) -> bool:
        """Return whether the entity may write to the PLC."""
        return self.platform in WRITABLE_PLATFORMS

    @property
    def numeric(self) -> bool:
        """Return whether the value is a number."""
        return self.plc_type.kind in {PlcKind.INT, PlcKind.FLOAT}

    @classmethod
    def from_options(cls, value_id: str, data: Mapping[str, Any]) -> ValueConfig:
        """
        Build and check a value from its stored options.

        Returns:
            The value.

        Raises:
            ValueConfigError: If the stored settings are inconsistent.

        """
        path = str(data.get(CONF_PATH, ""))
        if not is_valid_symbol_path(path):
            msg = f"invalid path {path!r}"
            raise ValueConfigError(msg)
        plc_type = resolve_plc_type(str(data.get(CONF_PLC_TYPE, "")))
        if plc_type is None:
            msg = f"unsupported type {data.get(CONF_PLC_TYPE)!r}"
            raise ValueConfigError(msg)
        try:
            platform = Platform(data.get(CONF_PLATFORM))
        except ValueError as err:
            msg = f"unknown platform {data.get(CONF_PLATFORM)!r}"
            raise ValueConfigError(msg) from err
        config = cls(
            value_id=value_id,
            path=path,
            plc_type=plc_type,
            platform=platform,
            name=str(data.get(CONF_NAME) or path),
            cycle_ms=int(data.get(CONF_CYCLE_MS, DEFAULT_CYCLE_MS)),
            scale=float(data.get(CONF_SCALE, 1.0)),
            offset=float(data.get(CONF_OFFSET, 0.0)),
            unit=data.get(CONF_UNIT_OF_MEASUREMENT) or None,
            device_class=data.get(CONF_DEVICE_CLASS) or None,
            state_class=data.get(CONF_STATE_CLASS) or None,
            min_value=_optional_float(data.get(CONF_MIN)),
            max_value=_optional_float(data.get(CONF_MAX)),
            step=_optional_float(data.get(CONF_STEP)),
            read_only=bool(data.get(CONF_READ_ONLY, False)),
        )
        config.check()
        return config

    def check(self) -> None:
        """
        Check that the settings fit together.

        Raises:
            ValueConfigError: With a translation key of the options flow as its message.

        """
        if self.platform not in PLATFORMS_BY_KIND[self.plc_type.kind] or (self.read_only and self.writable):
            raise ValueConfigError("platform_not_supported")
        if not MIN_CYCLE_MS <= self.cycle_ms <= MAX_CYCLE_MS:
            raise ValueConfigError("invalid_cycle")
        if not math.isfinite(self.scale) or self.scale == 0 or not math.isfinite(self.offset):
            raise ValueConfigError("invalid_scale")
        if self.platform == Platform.NUMBER:
            if self.min_value is None or self.max_value is None or not self.min_value < self.max_value:
                raise ValueConfigError("invalid_range")
            if self.step is None or not self.step > 0:
                raise ValueConfigError("invalid_step")
            for bound in (self.min_value, self.max_value):
                try:
                    self.to_raw(bound)
                except ValueConfigError as err:
                    raise ValueConfigError("range_outside_type") from err

    def to_native(self, raw: object) -> Any:
        """
        Convert a decoded PLC value to the entity value.

        Returns:
            The scaled number, or the value unchanged for booleans and text.

        """
        if not self.numeric or raw is None or isinstance(raw, bool) or not isinstance(raw, int | float):
            return raw
        if self.scale == 1 and self.offset == 0:
            return raw
        return raw * self.scale + self.offset

    def to_raw(self, native: float) -> int | float:
        """
        Convert an entity value back to what the PLC stores.

        Returns:
            The raw value, checked against the PLC type's range.

        Raises:
            ValueConfigError: If the value cannot be represented by the PLC type.

        """
        raw = (native - self.offset) / self.scale
        if not math.isfinite(raw):
            raise ValueConfigError("value_out_of_range")
        if self.plc_type.kind == PlcKind.INT:
            rounded = round(raw)
            if abs(raw - rounded) > _INTEGER_TOLERANCE:
                raise ValueConfigError("value_not_integral")
            raw = rounded
        if not math.isfinite(raw) or not self.plc_type.min_value <= raw <= self.plc_type.max_value:
            raise ValueConfigError("value_out_of_range")
        return raw


def _optional_float(value: object) -> float | None:
    if value is None or value == "":
        return None
    number = float(value)  # type: ignore[arg-type]
    if not math.isfinite(number):
        msg = "not a finite number"
        raise ValueConfigError(msg)
    return number


def entities_for_platform(values: Mapping[str, ValueConfig], platform: Platform) -> list[ValueConfig]:
    """
    Pick the configured values one platform shows.

    Returns:
        The values, in the order they were added.

    """
    return [value for value in values.values() if value.platform == platform]
