"""PLC data types this client can decode and encode, with range checks for writes."""

from dataclasses import dataclass
from enum import StrEnum
import math
import re
import struct

from .exceptions import AdsValueError

MAX_STRING_LENGTH = 4096
DEFAULT_STRING_LENGTH = 80
REAL_MAX = 3.4028234663852886e38

_STRING_RE = re.compile(r"^(W?STRING)\s*(?:[(\[]\s*(\d+)\s*[)\]])?$")


class PlcKind(StrEnum):
    """How a PLC value is represented in Home Assistant."""

    BOOL = "bool"
    INT = "int"
    FLOAT = "float"
    STRING = "string"


@dataclass(frozen=True, slots=True)
class PlcType:
    """A primitive PLC type with its codec."""

    name: str
    kind: PlcKind
    size: int
    fmt: str = ""
    min_value: float = 0
    max_value: float = 0

    def same_codec(self, other: PlcType) -> bool:
        """
        Compare the wire format, ignoring the name: an alias such as DWORD and UDINT decode the same way.

        Returns:
            True when both types read and write the same bytes the same way.

        """
        return (self.kind, self.size, self.fmt, self.name.startswith("WSTRING")) == (
            other.kind,
            other.size,
            other.fmt,
            other.name.startswith("WSTRING"),
        )

    def decode(self, data: bytes) -> bool | int | float | str | None:
        """
        Decode a raw value.

        Returns:
            The value; None for a non-finite float, which has no meaningful state.

        Raises:
            AdsValueError: If the data has the wrong size.

        """
        if len(data) != self.size:
            msg = f"{self.name} needs {self.size} bytes, got {len(data)}"
            raise AdsValueError(msg)
        match self.kind:
            case PlcKind.BOOL:
                return data[0] != 0
            case PlcKind.STRING:
                return _decode_string(self.name, data)
            case PlcKind.FLOAT:
                value = struct.unpack(self.fmt, data)[0]
                if not math.isfinite(value):
                    return None
                # A REAL carries about 7 significant digits; more would only show float32 noise.
                return float(f"{value:.7g}") if self.size == 4 else value
            case _:
                return struct.unpack(self.fmt, data)[0]

    def encode(self, value: object) -> bytes:
        """
        Encode a value for writing, checking type and range first.

        Returns:
            The raw bytes.

        Raises:
            AdsValueError: If the value does not fit this type.

        """
        match self.kind:
            case PlcKind.BOOL:
                if not isinstance(value, bool):
                    msg = f"{self.name} needs a boolean"
                    raise AdsValueError(msg)
                return b"\x01" if value else b"\x00"
            case PlcKind.STRING:
                return self._encode_string(value)
            case PlcKind.FLOAT:
                return self._encode_float(value)
            case _:
                return self._encode_int(value)

    def _encode_int(self, value: object) -> bytes:
        if isinstance(value, float) and value.is_integer():
            value = int(value)
        if isinstance(value, bool) or not isinstance(value, int):
            msg = f"{self.name} needs an integer"
            raise AdsValueError(msg)
        if not self.min_value <= value <= self.max_value:
            msg = f"{value} is outside the {self.name} range {self.min_value:.0f}..{self.max_value:.0f}"
            raise AdsValueError(msg)
        return struct.pack(self.fmt, value)

    def _encode_float(self, value: object) -> bytes:
        if isinstance(value, bool) or not isinstance(value, int | float):
            msg = f"{self.name} needs a number"
            raise AdsValueError(msg)
        number = float(value)
        if not math.isfinite(number) or not self.min_value <= number <= self.max_value:
            msg = f"{value} is outside the {self.name} range"
            raise AdsValueError(msg)
        return struct.pack(self.fmt, number)

    def _encode_string(self, value: object) -> bytes:
        if not isinstance(value, str):
            msg = f"{self.name} needs a string"
            raise AdsValueError(msg)
        wide = self.name.startswith("WSTRING")
        char_size = 2 if wide else 1
        try:
            raw = value.encode("utf-16-le" if wide else "cp1252")
        except UnicodeEncodeError as err:
            msg = f"{self.name} cannot hold these characters"
            raise AdsValueError(msg) from err
        if "\x00" in value or len(raw) > self.size - char_size:
            msg = f"The text does not fit into {self.name}"
            raise AdsValueError(msg)
        return raw.ljust(self.size, b"\x00")


def _decode_string(name: str, data: bytes) -> str:
    if name.startswith("WSTRING"):
        text = data.decode("utf-16-le", errors="replace")
        return text.split("\x00", 1)[0]
    return data.split(b"\x00", 1)[0].decode("cp1252", errors="replace")


def _int(name: str, fmt: str, size: int, *, signed: bool) -> PlcType:
    bits = size * 8
    low, high = (-(2 ** (bits - 1)), 2 ** (bits - 1) - 1) if signed else (0, 2**bits - 1)
    return PlcType(name, PlcKind.INT, size, fmt, low, high)


_BASE_TYPES: dict[str, PlcType] = {
    "BOOL": PlcType("BOOL", PlcKind.BOOL, 1),
    "BYTE": _int("BYTE", "<B", 1, signed=False),
    "USINT": _int("USINT", "<B", 1, signed=False),
    "SINT": _int("SINT", "<b", 1, signed=True),
    "WORD": _int("WORD", "<H", 2, signed=False),
    "UINT": _int("UINT", "<H", 2, signed=False),
    "INT": _int("INT", "<h", 2, signed=True),
    "DWORD": _int("DWORD", "<I", 4, signed=False),
    "UDINT": _int("UDINT", "<I", 4, signed=False),
    "DINT": _int("DINT", "<i", 4, signed=True),
    "LWORD": _int("LWORD", "<Q", 8, signed=False),
    "ULINT": _int("ULINT", "<Q", 8, signed=False),
    "LINT": _int("LINT", "<q", 8, signed=True),
    "TIME": _int("TIME", "<I", 4, signed=False),
    "TOD": _int("TOD", "<I", 4, signed=False),
    "TIME_OF_DAY": _int("TIME_OF_DAY", "<I", 4, signed=False),
    "DATE": _int("DATE", "<I", 4, signed=False),
    "DT": _int("DT", "<I", 4, signed=False),
    "DATE_AND_TIME": _int("DATE_AND_TIME", "<I", 4, signed=False),
    "LTIME": _int("LTIME", "<Q", 8, signed=False),
    "REAL": PlcType("REAL", PlcKind.FLOAT, 4, "<f", -REAL_MAX, REAL_MAX),
    "LREAL": PlcType("LREAL", PlcKind.FLOAT, 8, "<d", -math.inf, math.inf),
}

# ADS data type IDs (ADST_*) for symbols whose type name is an alias missing from the datatype upload.
_ADST_TYPES: dict[int, str] = {
    2: "INT",
    3: "DINT",
    4: "REAL",
    5: "LREAL",
    16: "SINT",
    17: "USINT",
    18: "UINT",
    19: "UDINT",
    20: "LINT",
    21: "ULINT",
    33: "BOOL",
}
_ADST_STRING = 30
_ADST_WSTRING = 31


def resolve_plc_type(type_name: str, size: int | None = None) -> PlcType | None:
    """
    Find the codec for a PLC type name.

    Args:
        type_name: The name as TwinCAT reports it, such as `INT` or `STRING(80)`.
        size: The symbol size in bytes, if known; a mismatch means the type is not what its name says.

    Returns:
        The type, or None if it is not a supported primitive.

    """
    name = type_name.strip().upper()
    plc_type = _BASE_TYPES.get(name)
    if plc_type is None and (match := _STRING_RE.match(name)):
        length = int(match.group(2)) if match.group(2) else DEFAULT_STRING_LENGTH
        if not 0 < length <= MAX_STRING_LENGTH:
            return None
        kind = match.group(1)
        char_size = 2 if kind == "WSTRING" else 1
        plc_type = PlcType(f"{kind}({length})", PlcKind.STRING, (length + 1) * char_size)
    if plc_type is None or (size is not None and size != plc_type.size):
        return None
    return plc_type


def resolve_by_ads_type(data_type: int, size: int) -> PlcType | None:
    """
    Find the codec from an ADS data type ID, for alias types whose definition is unknown.

    Returns:
        The type, or None if the ID is not a supported primitive or the size does not match.

    """
    if data_type == _ADST_STRING and size > 1:
        return resolve_plc_type(f"STRING({size - 1})", size)
    if data_type == _ADST_WSTRING and size > 2 and size % 2 == 0:
        return resolve_plc_type(f"WSTRING({size // 2 - 1})", size)
    name = _ADST_TYPES.get(data_type)
    return resolve_plc_type(name, size) if name else None
