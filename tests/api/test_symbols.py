"""Tests for the symbol and data type uploads and the browser index."""

import pytest

from custom_components.twincat_ads.api import AdsProtocolError, SymbolBrowser
from custom_components.twincat_ads.api.symbols import (
    MAX_ARRAY_ELEMENTS,
    MAX_DEPTH,
    parse_datatype_upload,
    parse_symbol_upload,
)

from .fake_plc import ADST_BIGTYPE, ADST_INT16, FakePlc, encode_datatype_entry, encode_symbol_entry  # noqa: TID251 - A shared test helper, not production code.

pytestmark = pytest.mark.unit


def _browser() -> SymbolBrowser:
    symbols, types = FakePlc().symbol_upload()
    return SymbolBrowser(parse_symbol_upload(symbols, 8), parse_datatype_upload(types, 2))


def test_flatten_structs_and_arrays() -> None:
    """Struct members and array elements become their own paths; trailing entry data is skipped."""
    paths = {entry.path: entry.plc_type.name for entry in _browser().entries}
    assert paths == {
        "MAIN.bEnable": "BOOL",
        "MAIN.nCount": "INT",
        "MAIN.fTemperature": "REAL",
        "MAIN.fSetpoint": "LREAL",
        "MAIN.sMessage": "STRING(80)",
        "MAIN.stMotor.bRun": "BOOL",
        "MAIN.stMotor.nSpeed": "INT",
        "MAIN.stMotor.fTemp": "REAL",
        "MAIN.arrValues[0]": "INT",
        "MAIN.arrValues[1]": "INT",
        "MAIN.arrValues[2]": "INT",
        "MAIN.arrValues[3]": "INT",
        "GVL.nReadOnly": "UDINT",
    }


def test_read_only_flag_and_comment() -> None:
    """Flags and comments are kept."""
    browser = _browser()
    entry = browser.find("gvl.nreadonly")
    assert entry is not None
    assert entry.read_only
    assert entry.comment == "Firmware"
    assert browser.find("MAIN.missing") is None


def test_search_matches_every_word_in_path_or_comment() -> None:
    """Search is case-insensitive, needs every word, and respects the limit."""
    browser = _browser()
    assert [e.path for e in browser.search("oven", 10)] == ["MAIN.fSetpoint", "MAIN.fTemperature"]
    assert [e.path for e in browser.search("MOTOR speed", 10)] == ["MAIN.stMotor.nSpeed"]
    assert len(browser.search("main", 3)) == 3
    assert len(browser.search("", 100)) == 13


def test_array_from_type_text_and_multi_dimensional() -> None:
    """An array type missing from the upload is parsed from its name, row-major, capped."""
    symbols = parse_symbol_upload(
        encode_symbol_entry("M.a", "ARRAY [1..2, -1..0] OF INT", "", group=1, offset=0, size=8, data_type=2)
        + encode_symbol_entry("M.big", "ARRAY [0..999] OF INT", "", group=1, offset=0, size=2000, data_type=2)
        + encode_symbol_entry("M.bad", "ARRAY [5..1] OF INT", "", group=1, offset=0, size=2, data_type=2),
        3,
    )
    paths = [entry.path for entry in SymbolBrowser(symbols, {}).entries]
    assert paths[:4] == ["M.a[1,-1]", "M.a[1,0]", "M.a[2,-1]", "M.a[2,0]"]
    assert len(paths) == 4 + MAX_ARRAY_ELEMENTS


def test_alias_and_unknown_types() -> None:
    """Aliases resolve through the upload or the ADS type ID; unknown structs and references are skipped."""
    symbols = parse_symbol_upload(
        encode_symbol_entry("M.alias", "T_Count", "", group=1, offset=0, size=2, data_type=ADST_INT16)
        + encode_symbol_entry("M.enum", "E_Mode", "", group=1, offset=0, size=2, data_type=ADST_INT16)
        + encode_symbol_entry("M.unknown", "ST_Unknown", "", group=1, offset=0, size=8, data_type=ADST_BIGTYPE)
        + encode_symbol_entry("M.ref", "INT", "", group=1, offset=0, size=2, data_type=2, flags=1 << 2),
        4,
    )
    types = parse_datatype_upload(encode_datatype_entry("E_Mode", "INT", size=2, data_type=ADST_INT16), 1)
    entries = {entry.path: entry.plc_type.name for entry in SymbolBrowser(symbols, types).entries}
    assert entries == {"M.alias": "INT", "M.enum": "INT"}


def test_self_referencing_types_stop_at_depth() -> None:
    """A type that contains itself cannot recurse forever."""
    loop = encode_datatype_entry("ST_Loop", "", size=2, subs=(encode_datatype_entry("x", "ST_Loop", size=2),))
    symbols = parse_symbol_upload(encode_symbol_entry("M.l", "ST_Loop", "", group=1, offset=0, size=2, data_type=65), 1)
    assert SymbolBrowser(symbols, parse_datatype_upload(loop, 1)).entries == []


def test_nested_datatype_depth_limit() -> None:
    """Nesting deeper than MAX_DEPTH in the upload itself is a protocol error."""
    entry = encode_datatype_entry("leaf", "INT", size=2)
    for level in range(MAX_DEPTH + 2):
        entry = encode_datatype_entry(f"level{level}", "", size=2, subs=(entry,))
    with pytest.raises(AdsProtocolError):
        parse_datatype_upload(entry, 1)


def test_corrupt_entry_lengths() -> None:
    """An entry length outside the data is refused."""
    entry = bytearray(encode_symbol_entry("M.x", "INT", "", group=1, offset=0, size=2, data_type=2))
    entry[0] = 200
    with pytest.raises(AdsProtocolError):
        parse_symbol_upload(bytes(entry), 1)
    entry[0] = 4
    with pytest.raises(AdsProtocolError):
        parse_symbol_upload(bytes(entry), 1)


def test_walk_budget_stops_exponential_types() -> None:
    """Nested arrays of a struct without readable members stop at the step budget instead of 64^8 iterations."""
    types = encode_datatype_entry("ST_Empty", "", size=1)
    previous = "ST_Empty"
    for level in range(MAX_DEPTH):
        name = f"ST_L{level}"
        types += encode_datatype_entry(
            name, "", size=64, subs=(encode_datatype_entry("a", f"ARRAY [0..63] OF {previous}", size=64),)
        )
        previous = name
    symbols = parse_symbol_upload(
        encode_symbol_entry("M.deep", previous, "", group=1, offset=0, size=64, data_type=65), 1
    )
    browser = SymbolBrowser(symbols, parse_datatype_upload(types, MAX_DEPTH + 1))
    assert browser.entries == []
    assert browser.truncated


def test_upload_count_larger_than_data() -> None:
    """A symbol count larger than the data stops at the end of the data."""
    data = encode_symbol_entry("M.x", "INT", "", group=1, offset=0, size=2, data_type=2)
    assert len(parse_symbol_upload(data, 0xFFFFFFFF)) == 1
    assert parse_datatype_upload(b"", 100) == {}


def test_search_sorts_before_limiting() -> None:
    """With more matches than the limit, the alphabetically first ones are returned."""
    data = b"".join(
        encode_symbol_entry(f"MAIN.v{index:03d}", "INT", "", group=1, offset=0, size=2, data_type=2)
        for index in range(300, 0, -1)
    )
    browser = SymbolBrowser(parse_symbol_upload(data, 300), {})
    assert [entry.path for entry in browser.search("main", 2)] == ["MAIN.v001", "MAIN.v002"]
