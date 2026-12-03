"""Tests for the asyncio ADS client against the fake PLC."""

import asyncio
from collections.abc import AsyncGenerator
import struct

import pytest

from custom_components.twincat_ads.api import (
    AdsClient,
    AdsConnectionError,
    AdsDeviceError,
    AdsState,
    AdsTimeoutError,
    AdsValueError,
    AmsNetId,
    IndexGroup,
    encode_symbol_path,
)
from custom_components.twincat_ads.api.const import Command
from custom_components.twincat_ads.api.protocol import AmsHeader, build_frame

from .fake_plc import MEMORY_GROUP, PLC_NET_ID, FakePlc  # noqa: TID251 - A shared test helper, not production code.

pytestmark = [pytest.mark.unit, pytest.mark.enable_socket]

LOCAL_NET_ID = AmsNetId.parse("127.0.0.1.1.1")


@pytest.fixture
async def plc() -> AsyncGenerator[FakePlc]:
    """Run a fake PLC on a free port."""
    fake = FakePlc()
    await fake.start()
    yield fake
    await fake.stop()


@pytest.fixture
async def client(plc: FakePlc) -> AsyncGenerator[AdsClient]:
    """Return a connected client."""
    ads = AdsClient("127.0.0.1", PLC_NET_ID, 851, LOCAL_NET_ID, tcp_port=plc.port, timeout=1)
    await ads.connect()
    yield ads
    await ads.close()


async def test_device_info_and_state(client: AdsClient, plc: FakePlc) -> None:
    """Device info and state decode."""
    info = await client.read_device_info()
    assert (info.name, info.version_string) == ("Plc30 App", "3.1.4026")
    assert await client.read_state() == (AdsState.RUN, 0)
    plc.ads_state = 99
    assert await client.read_state() == (99, 0)


async def test_read_write_by_symbol(client: AdsClient, plc: FakePlc) -> None:
    """Look a member up by name, read it, write it."""
    info = await client.read_symbol_info("MAIN.stMotor.nSpeed")
    assert (info.index_group, info.size, info.type_name) == (MEMORY_GROUP, 2, "INT")
    assert await client.read(info.index_group, info.index_offset, info.size) == struct.pack("<h", 1500)
    await client.write(info.index_group, info.index_offset, struct.pack("<h", 900))
    assert plc.get_value("MAIN.stMotor.nSpeed") == struct.pack("<h", 900)


async def test_device_errors(client: AdsClient, plc: FakePlc) -> None:
    """An unknown symbol and an injected AMS error surface as AdsDeviceError with the code."""
    with pytest.raises(AdsDeviceError) as err:
        await client.read_symbol_info("MAIN.nope")
    assert err.value.code == 0x710
    plc.fail_next[Command.READ_STATE] = 0x7
    with pytest.raises(AdsDeviceError, match="route"):
        await client.read_state()
    assert await client.read_state() == (AdsState.RUN, 0)


async def test_invalid_path_never_sent(client: AdsClient) -> None:
    """Paths with characters a symbol cannot have are refused locally."""
    for path in ["", "MAIN.x;DROP", "MAIN.ä", "a" * 256]:
        with pytest.raises(AdsValueError):
            await client.read_symbol_info(path)
    assert encode_symbol_path("MAIN.arr[1,2]") == b"MAIN.arr[1,2]"


async def test_upload(client: AdsClient) -> None:
    """The upload builds the browser."""
    browser = await client.upload_symbols()
    assert len(browser.entries) == 13
    assert await client.read_symbol_version() == 1


async def test_notifications(client: AdsClient, plc: FakePlc) -> None:
    """The initial sample right behind the response is not lost; changes follow; delete stops them."""
    received: list[bytes] = []
    info = await client.read_symbol_info("MAIN.nCount")
    handle = await client.add_notification(
        info.index_group, info.index_offset, info.size, lambda d, _: received.append(d)
    )
    await asyncio.sleep(0.05)
    assert received == [struct.pack("<h", 42)]
    plc.set_value("MAIN.nCount", struct.pack("<h", 43))
    plc.set_value("MAIN.fTemperature", struct.pack("<f", 1.0))
    await asyncio.sleep(0.05)
    assert received == [struct.pack("<h", 42), struct.pack("<h", 43)]
    await client.delete_notification(handle)
    assert plc.subscription_count == 0
    plc.set_value("MAIN.nCount", struct.pack("<h", 44))
    await asyncio.sleep(0.05)
    assert len(received) == 2


async def test_failing_callback_keeps_connection(client: AdsClient, plc: FakePlc) -> None:
    """An exception in one callback is logged and the others still run."""
    received: list[bytes] = []

    def broken(_data: bytes, _timestamp: int) -> None:
        raise RuntimeError

    await client.add_notification(MEMORY_GROUP, 2, 2, broken)
    await client.add_notification(MEMORY_GROUP, 2, 2, lambda d, _: received.append(d))
    plc.set_value("MAIN.nCount", struct.pack("<h", 1))
    await asyncio.sleep(0.05)
    assert client.connected
    assert received[-1] == struct.pack("<h", 1)


async def test_symbol_version_notification(client: AdsClient, plc: FakePlc) -> None:
    """An online change is visible through the symbol version notification."""
    versions: list[int] = []
    await client.add_notification(IndexGroup.SYM_VERSION, 0, 1, lambda d, _: versions.append(d[0]))
    plc.online_change()
    await asyncio.sleep(0.05)
    assert versions == [1, 2]


async def test_timeout(client: AdsClient, plc: FakePlc) -> None:
    """A request the PLC never answers times out, and the pending slot is freed."""
    plc.silent.add(Command.READ_STATE)
    with pytest.raises(AdsTimeoutError):
        await client.read_state()
    assert client._pending == {}  # noqa: SLF001 - The leak this guards against is internal.


async def test_connection_lost(plc: FakePlc) -> None:
    """A dropped connection fails pending requests and reports the loss once."""
    lost: list[Exception | None] = []
    client = AdsClient("127.0.0.1", PLC_NET_ID, 851, LOCAL_NET_ID, tcp_port=plc.port, on_connection_lost=lost.append)
    await client.connect()
    plc.silent.add(Command.READ_STATE)
    request = asyncio.create_task(client.read_state())
    await asyncio.sleep(0.05)
    plc.drop_connections()
    with pytest.raises(AdsConnectionError):
        await request
    await asyncio.sleep(0.05)
    assert not client.connected
    assert len(lost) == 1
    with pytest.raises(AdsConnectionError):
        await client.read_state()
    plc.silent.clear()
    await client.connect()
    assert await client.read_state() == (AdsState.RUN, 0)
    await client.close()
    assert len(lost) == 1


async def test_missing_route(plc: FakePlc) -> None:
    """A PLC without a route closes the connection; the request fails, not hangs."""
    plc.allowed_net_ids = {AmsNetId.parse("1.1.1.1.1.1")}
    client = AdsClient("127.0.0.1", PLC_NET_ID, 851, LOCAL_NET_ID, tcp_port=plc.port, timeout=1)
    await client.connect()
    with pytest.raises(AdsConnectionError):
        await client.read_device_info()
    await client.close()


async def test_connect_errors(plc: FakePlc) -> None:
    """Refused connections raise AdsConnectionError; connect is idempotent."""
    await plc.stop()
    client = AdsClient("127.0.0.1", PLC_NET_ID, 851, LOCAL_NET_ID, tcp_port=plc.port, timeout=1)
    with pytest.raises(AdsConnectionError):
        await client.connect()
    with pytest.raises(AdsConnectionError):
        await client.read_state()


async def _raw_server(answer: bytes) -> tuple[asyncio.Server, int]:
    async def serve(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        await reader.read(100)
        writer.write(answer)
        await writer.drain()
        await reader.read()
        writer.close()

    server = await asyncio.start_server(serve, "127.0.0.1", 0)
    return server, server.sockets[0].getsockname()[1]


@pytest.mark.parametrize(
    "answer",
    [
        struct.pack("<HI", 0x1000, 32),
        struct.pack("<HI", 0, 40) + b"\x00" * 40,
    ],
)
async def test_malformed_frame_closes_connection(answer: bytes) -> None:
    """A frame that breaks the framing ends the connection instead of desynchronising it."""
    server, port = await _raw_server(answer)
    lost: list[Exception | None] = []
    client = AdsClient(
        "127.0.0.1", PLC_NET_ID, 851, LOCAL_NET_ID, tcp_port=port, timeout=1, on_connection_lost=lost.append
    )
    await client.connect()
    with pytest.raises(AdsConnectionError):
        await client.read_state()
    assert client.protocol_errors == 1
    assert len(lost) == 1
    server.close()
    await server.wait_closed()


async def test_foreign_and_unexpected_frames_are_dropped() -> None:
    """Responses from another NetId, to another port, or to an unknown invoke ID are ignored."""

    def frame(source: AmsNetId, target_port: int, invoke_id: int) -> bytes:
        header = AmsHeader(LOCAL_NET_ID, target_port, source, 851, Command.READ_STATE, 5, 8, 0, invoke_id)
        return build_frame(header, struct.pack("<IHH", 0, 5, 0))

    answer = frame(AmsNetId.parse("9.9.9.9.1.1"), 30000, 1) + frame(PLC_NET_ID, 30001, 1) + frame(PLC_NET_ID, 30000, 99)
    server, port = await _raw_server(answer)
    client = AdsClient("127.0.0.1", PLC_NET_ID, 851, LOCAL_NET_ID, tcp_port=port, timeout=0.3)
    await client.connect()
    with pytest.raises(AdsTimeoutError):
        await client.read_state()
    assert client.connected
    await client.close()
    server.close()
    await server.wait_closed()


async def test_short_symbol_version_is_a_protocol_error(client: AdsClient) -> None:
    """Zero bytes for the symbol version raise AdsProtocolError, not IndexError."""
    from unittest.mock import AsyncMock, patch  # noqa: PLC0415 - Only this test patches.

    from custom_components.twincat_ads.api import AdsProtocolError  # noqa: PLC0415

    with patch.object(client, "read", AsyncMock(return_value=b"")), pytest.raises(AdsProtocolError):
        await client.read_symbol_version()
