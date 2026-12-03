"""Tests for PLC type resolution and the value codecs."""

import math
import struct

import pytest

from custom_components.twincat_ads.api import AdsValueError, PlcKind, resolve_by_ads_type, resolve_plc_type

pytestmark = pytest.mark.unit


@pytest.mark.parametrize(
    ("name", "kind", "size"),
    [
        ("BOOL", PlcKind.BOOL, 1),
        ("int", PlcKind.INT, 2),
        ("UDINT", PlcKind.INT, 4),
        ("LINT", PlcKind.INT, 8),
        ("TIME", PlcKind.INT, 4),
        ("REAL", PlcKind.FLOAT, 4),
        ("LREAL", PlcKind.FLOAT, 8),
        ("STRING", PlcKind.STRING, 81),
        ("STRING(20)", PlcKind.STRING, 21),
        ("STRING[20]", PlcKind.STRING, 21),
        ("WSTRING(10)", PlcKind.STRING, 22),
    ],
)
def test_resolve(name: str, kind: PlcKind, size: int) -> None:
    """Known names resolve with their size."""
    plc_type = resolve_plc_type(name)
    assert plc_type is not None
    assert (plc_type.kind, plc_type.size) == (kind, size)


@pytest.mark.parametrize(
    ("name", "size"),
    [("ST_Motor", None), ("POINTER TO INT", None), ("INT", 4), ("STRING(0)", None), ("STRING(99999)", None)],
)
def test_resolve_rejects(name: str, size: int | None) -> None:
    """Structs, pointers, wrong sizes and absurd strings are not primitives."""
    assert resolve_plc_type(name, size) is None


@pytest.mark.parametrize(
    ("data_type", "size", "expected"),
    [(2, 2, "INT"), (33, 1, "BOOL"), (30, 11, "STRING(10)"), (31, 6, "WSTRING(2)"), (65, 8, None), (2, 4, None)],
)
def test_resolve_by_ads_type(data_type: int, size: int, expected: str | None) -> None:
    """Alias types fall back to the ADS type ID when the size agrees."""
    plc_type = resolve_by_ads_type(data_type, size)
    assert (plc_type.name if plc_type else None) == expected


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("BOOL", True),
        ("BOOL", False),
        ("SINT", -128),
        ("BYTE", 255),
        ("INT", -32768),
        ("UINT", 65535),
        ("DINT", 2**31 - 1),
        ("ULINT", 2**64 - 1),
        ("REAL", 1.5),
        ("LREAL", -1e300),
        ("STRING(5)", "Héllo"),
        ("WSTRING(5)", "温度"),
    ],
)
def test_round_trip(name: str, value: object) -> None:
    """Encoding then decoding returns the value."""
    plc_type = resolve_plc_type(name)
    assert plc_type is not None
    assert plc_type.decode(plc_type.encode(value)) == value


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("BOOL", 1),
        ("INT", 32768),
        ("INT", True),
        ("INT", 1.5),
        ("INT", "1"),
        ("UINT", -1),
        ("REAL", 1e39),
        ("REAL", math.nan),
        ("LREAL", math.inf),
        ("LREAL", "x"),
        ("STRING(3)", "four"),
        ("STRING(3)", "a\x00b"),
        ("STRING(3)", "温"),
        ("STRING(3)", 3),
    ],
)
def test_encode_rejects(name: str, value: object) -> None:
    """Out-of-range or wrongly typed values never reach the PLC."""
    plc_type = resolve_plc_type(name)
    assert plc_type is not None
    with pytest.raises(AdsValueError):
        plc_type.encode(value)


def test_integral_float_accepted_for_int() -> None:
    """A number entity sends 5.0 for an INT; that is 5."""
    plc_type = resolve_plc_type("INT")
    assert plc_type is not None
    assert plc_type.encode(5.0) == struct.pack("<h", 5)


def test_decode_checks_size_and_non_finite() -> None:
    """Wrong sizes raise; NaN decodes to None; strings stop at the terminator."""
    real = resolve_plc_type("REAL")
    string = resolve_plc_type("STRING(5)")
    assert real is not None
    assert string is not None
    with pytest.raises(AdsValueError):
        real.decode(b"\x00")
    assert real.decode(struct.pack("<f", math.nan)) is None
    assert real.decode(struct.pack("<f", 176.94)) == 176.94
    assert string.decode(b"ab\x00cd\x00") == "ab"


def test_same_codec_ignores_alias_names() -> None:
    """DWORD and UDINT, WORD and UINT read the same bytes; STRING and WSTRING or INT and UINT do not."""
    resolved = {name: resolve_plc_type(name) for name in ("DWORD", "UDINT", "WORD", "UINT", "INT")}
    assert all(resolved.values())
    assert resolved["DWORD"].same_codec(resolved["UDINT"])  # type: ignore[union-attr]
    assert resolved["WORD"].same_codec(resolved["UINT"])  # type: ignore[union-attr]
    assert not resolved["INT"].same_codec(resolved["UINT"])  # type: ignore[union-attr]
    string, wide = resolve_plc_type("STRING(21)"), resolve_plc_type("WSTRING(10)")
    assert string is not None
    assert wide is not None
    assert string.size == wide.size
    assert not string.same_codec(wide)
