"""Tests for AMS framing, NetIds, the bounds-checked reader and notification parsing."""

import contextlib
import random
import struct

import pytest

from custom_components.twincat_ads.api import AdsProtocolError, AmsNetId
from custom_components.twincat_ads.api.const import MAX_FRAME_SIZE
from custom_components.twincat_ads.api.protocol import (
    AmsHeader,
    Reader,
    build_frame,
    parse_ams_packet,
    parse_notification_stream,
    parse_tcp_header,
)
from custom_components.twincat_ads.api.symbols import parse_datatype_upload, parse_symbol_upload

from .fake_plc import FakePlc  # noqa: TID251 - A shared test helper, not production code.

pytestmark = pytest.mark.unit

NET_A = AmsNetId.parse("10.0.0.1.1.1")
NET_B = AmsNetId.parse("5.1.2.3.1.1")


@pytest.mark.parametrize("text", ["192.168.1.10.1.1", " 1.2.3.4.5.6 ", "0.0.0.0.0.0", "255.255.255.255.255.255"])
def test_net_id_round_trip(text: str) -> None:
    """Valid NetIds parse and print back."""
    assert str(AmsNetId.parse(text)) == text.strip()


@pytest.mark.parametrize(
    "text",
    ["", "1.2.3.4.5", "1.2.3.4.5.6.7", "1.2.3.4.5.256", "a.b.c.d.e.f", "1.2.3.4.5.-1", "1..3.4.5.6", "١.2.3.4.5.6"],
)
def test_net_id_rejects_invalid(text: str) -> None:
    """Anything but six decimal octets is refused."""
    with pytest.raises(ValueError, match="AMS NetId"):
        AmsNetId.parse(text)


def test_net_id_needs_six_bytes() -> None:
    """The constructor checks the length too."""
    with pytest.raises(ValueError, match="six bytes"):
        AmsNetId(b"\x01\x02")


def test_frame_round_trip() -> None:
    """A built frame parses back to the same header and payload."""
    header = AmsHeader(NET_B, 851, NET_A, 30000, 2, 4, 3, 0, 77)
    frame = build_frame(header, b"abc")
    assert parse_tcp_header(frame[:6]) == len(frame) - 6
    parsed, payload = parse_ams_packet(frame[6:])
    assert parsed == header
    assert payload == b"abc"


@pytest.mark.parametrize(
    "data",
    [
        b"\x00\x00\x10\x00\x00",
        struct.pack("<HI", 1, 32),
        struct.pack("<HI", 0, 31),
        struct.pack("<HI", 0, MAX_FRAME_SIZE + 1),
    ],
)
def test_tcp_header_rejected(data: bytes) -> None:
    """Short headers, router commands and lengths out of range are protocol errors."""
    with pytest.raises(AdsProtocolError):
        parse_tcp_header(data)


def test_packet_length_mismatch() -> None:
    """The payload length in the AMS header must match what arrived."""
    frame = build_frame(AmsHeader(NET_B, 851, NET_A, 30000, 2, 4, 0, 0, 1), b"abcd")
    with pytest.raises(AdsProtocolError):
        parse_ams_packet(frame[6:-1])
    with pytest.raises(AdsProtocolError):
        parse_ams_packet(frame[6:20])


def test_reader_bounds() -> None:
    """The reader refuses to read past its end, and sub-readers stay inside their parent."""
    reader = Reader(b"\x01\x02\x03\x04\x05")
    sub = reader.sub(3)
    assert sub.u16() == 0x0201
    with pytest.raises(AdsProtocolError):
        sub.u16()
    assert reader.remaining == 2
    with pytest.raises(AdsProtocolError):
        reader.take(-1)
    with pytest.raises(AdsProtocolError):
        reader.sub(3)
    with pytest.raises(AdsProtocolError):
        Reader(b"abc", 2, 5)
    with pytest.raises(AdsProtocolError):
        Reader(b"ab\x01").cstring(2)


def _stream(*stamps: tuple[int, list[tuple[int, bytes]]]) -> bytes:
    body = struct.pack("<I", len(stamps))
    for timestamp, samples in stamps:
        body += struct.pack("<QI", timestamp, len(samples))
        body += b"".join(struct.pack("<II", handle, len(data)) + data for handle, data in samples)
    return struct.pack("<I", len(body)) + body


def test_notification_stream() -> None:
    """Several stamps with several samples come out in order."""
    samples = parse_notification_stream(_stream((5, [(1, b"\x01"), (2, b"ab")]), (6, [(3, b"")])))
    assert [(s.handle, s.timestamp, s.data) for s in samples] == [(1, 5, b"\x01"), (2, 5, b"ab"), (3, 6, b"")]


@pytest.mark.parametrize(
    "payload",
    [
        b"",
        struct.pack("<I", 4),
        _stream((5, [(1, b"\x01")]))[:-1],
        _stream((5, [(1, b"\x01")])) + b"\x00",
        struct.pack("<II", 4, 0xFFFFFFFF),
        struct.pack("<II", 16, 1) + struct.pack("<QI", 0, 0xFFFFFFFF),
    ],
)
def test_notification_stream_rejected(payload: bytes) -> None:
    """Truncated, padded or lying streams raise instead of looping or reading past the end."""
    with pytest.raises(AdsProtocolError):
        parse_notification_stream(payload)


def _mutations(data: bytes, rng: random.Random, count: int) -> list[bytes]:
    out = []
    for _ in range(count):
        mutated = bytearray(data)
        match rng.randrange(4):
            case 0:
                mutated = mutated[: rng.randrange(len(mutated) + 1)]
            case 1:
                for _ in range(rng.randint(1, 8)):
                    mutated[rng.randrange(len(mutated))] = rng.randrange(256)
            case 2:
                position = rng.randrange(len(mutated) - 4)
                mutated[position : position + 4] = struct.pack("<I", rng.choice([0, 1, 0xFFFF, 0xFFFFFFFF]))
            case _:
                mutated = bytearray(rng.randbytes(rng.randrange(200)))
        out.append(bytes(mutated))
    return out


def test_fuzz_parsers_only_raise_protocol_errors() -> None:
    """Random corruption of real uploads and streams never escapes as anything but AdsProtocolError."""
    rng = random.Random(4026)
    symbols, types = FakePlc().symbol_upload()
    stream = _stream((5, [(1, b"\x01\x02"), (2, b"abc")]))
    frame = build_frame(AmsHeader(NET_B, 851, NET_A, 30000, 2, 5, 8, 0, 1), b"\x00" * 8)
    for data in _mutations(symbols, rng, 2500):
        with contextlib.suppress(AdsProtocolError):
            parse_symbol_upload(data, 8)
    for data in _mutations(types, rng, 2500):
        with contextlib.suppress(AdsProtocolError):
            parse_datatype_upload(data, 2)
    for data in _mutations(stream, rng, 2500):
        with contextlib.suppress(AdsProtocolError):
            parse_notification_stream(data)
    for data in _mutations(frame, rng, 2500):
        with contextlib.suppress(AdsProtocolError):
            parse_tcp_header(data[:6])
            parse_ams_packet(data[6:])
