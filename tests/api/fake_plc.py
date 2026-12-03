"""
A fake TwinCAT PLC speaking ADS over AMS/TCP, for the tests and the development instance.

Run it for `script/develop`:  python -m tests.api.fake_plc --port 48898 --every 2
"""

import argparse
import asyncio
import contextlib
from dataclasses import dataclass, field
import logging
import math
import struct
import time

from custom_components.twincat_ads.api.const import STATE_FLAGS_RESPONSE, AdsState, Command, IndexGroup
from custom_components.twincat_ads.api.exceptions import AdsProtocolError
from custom_components.twincat_ads.api.protocol import AmsHeader, AmsNetId, build_frame, parse_ams_packet

_LOGGER = logging.getLogger(__name__)

PLC_NET_ID = AmsNetId.parse("5.1.2.3.1.1")
PLC_PORT = 851
MEMORY_GROUP = 0x4040
ADST_INT16, ADST_REAL32, ADST_REAL64, ADST_UINT32, ADST_STRING, ADST_BIT, ADST_BIGTYPE = 2, 4, 5, 19, 30, 33, 65
FLAG_READ_ONLY = 1 << 5
ERR_SYMBOL_NOT_FOUND = 0x710
ERR_INVALID_GROUP = 0x702
ERR_NOTIFY_HANDLE = 0x714


def encode_symbol_entry(
    name: str, type_name: str, comment: str, *, group: int, offset: int, size: int, data_type: int, flags: int = 0
) -> bytes:
    """Encode an AdsSymbolEntry."""
    body = (
        struct.pack("<IIIIIHHH", group, offset, size, data_type, flags, len(name), len(type_name), len(comment))
        + b"\x00".join(part.encode("cp1252") for part in (name, type_name, comment))
        + b"\x00"
    )
    return struct.pack("<I", len(body) + 4) + body


def encode_datatype_entry(
    name: str,
    type_name: str,
    *,
    size: int,
    offset: int = 0,
    data_type: int = ADST_BIGTYPE,
    comment: str = "",
    array: tuple[tuple[int, int], ...] = (),
    subs: tuple[bytes, ...] = (),
    trailer: bytes = b"",
) -> bytes:
    """Encode an AdsDatatypeEntry; `trailer` stands in for the optional data TwinCAT appends."""
    body = (
        struct.pack(
            "<IIIIIIIHHHHH",
            1,
            0,
            0,
            size,
            offset,
            data_type,
            0,
            len(name),
            len(type_name),
            len(comment),
            len(array),
            len(subs),
        )
        + b"\x00".join(part.encode("cp1252") for part in (name, type_name, comment))
        + b"\x00"
        + b"".join(struct.pack("<II", low & 0xFFFFFFFF, elements) for low, elements in array)
        + b"".join(subs)
        + trailer
    )
    return struct.pack("<I", len(body) + 4) + body


@dataclass
class FakeSymbol:
    """A variable in the fake PLC's memory."""

    name: str
    type_name: str
    offset: int
    size: int
    data_type: int
    comment: str = ""
    flags: int = 0


MOTOR_MEMBERS = (
    ("bRun", "BOOL", 0, 1, ADST_BIT),
    ("nSpeed", "INT", 2, 2, ADST_INT16),
    ("fTemp", "REAL", 4, 4, ADST_REAL32),
)

SYMBOLS = (
    FakeSymbol("MAIN.bEnable", "BOOL", 0, 1, ADST_BIT, "Enable the line"),
    FakeSymbol("MAIN.nCount", "INT", 2, 2, ADST_INT16, "Parts produced"),
    FakeSymbol("MAIN.fTemperature", "REAL", 4, 4, ADST_REAL32, "Oven temperature"),
    FakeSymbol("MAIN.fSetpoint", "LREAL", 8, 8, ADST_REAL64, "Oven setpoint"),
    FakeSymbol("MAIN.sMessage", "STRING(80)", 16, 81, ADST_STRING, "Status text"),
    FakeSymbol("MAIN.stMotor", "ST_Motor", 100, 8, ADST_BIGTYPE, "Conveyor motor"),
    FakeSymbol("MAIN.arrValues", "ARRAY [0..3] OF INT", 108, 8, ADST_INT16, "Values"),
    FakeSymbol("GVL.nReadOnly", "UDINT", 116, 4, ADST_UINT32, "Firmware", FLAG_READ_ONLY),
)
# Resolvable by name but missing from the symbol upload, like a variable the browser does not list.
HIDDEN = FakeSymbol("MAIN.nHidden", "DINT", 120, 4, 3, "Not uploaded")


@dataclass
class _Subscription:
    connection: _Connection
    group: int
    offset: int
    size: int
    last: bytes


@dataclass
class _Connection:
    writer: asyncio.StreamWriter
    net_id: AmsNetId
    port: int


@dataclass
class FakePlc:
    """An ADS server with a small symbol table, notifications and fault injection."""

    net_id: AmsNetId = PLC_NET_ID
    ams_port: int = PLC_PORT
    allowed_net_ids: set[AmsNetId] | None = None
    ads_state: int = AdsState.RUN
    symbol_version: int = 1
    memory: bytearray = field(default_factory=lambda: bytearray(256))
    writes: list[tuple[int, int, bytes]] = field(default_factory=list)
    fail_next: dict[int, int] = field(default_factory=dict)
    silent: set[int] = field(default_factory=set)
    port: int = 0
    _server: asyncio.Server | None = None
    _connections: list[_Connection] = field(default_factory=list)
    _subscriptions: dict[int, _Subscription] = field(default_factory=dict)
    _next_handle: int = 1

    def __post_init__(self) -> None:
        """Fill the memory with initial values."""
        self.set_value("MAIN.bEnable", b"\x01")
        self.set_value("MAIN.nCount", struct.pack("<h", 42))
        self.set_value("MAIN.fTemperature", struct.pack("<f", 21.5))
        self.set_value("MAIN.fSetpoint", struct.pack("<d", 180.0))
        self.set_value("MAIN.sMessage", b"Ready".ljust(81, b"\x00"))
        self.set_value("MAIN.stMotor.nSpeed", struct.pack("<h", 1500))
        self.set_value("GVL.nReadOnly", struct.pack("<I", 7))

    async def start(self, host: str = "127.0.0.1", port: int = 0) -> None:
        """Start listening; `port` 0 picks a free one."""
        self._server = await asyncio.start_server(self._serve, host, port)
        self.port = self._server.sockets[0].getsockname()[1]

    async def stop(self) -> None:
        """Stop listening and drop every client."""
        self.drop_connections()
        if self._server is not None:
            self._server.close()
            await self._server.wait_closed()

    def drop_connections(self) -> None:
        """Close every client connection, as a PLC reboot would."""
        for connection in self._connections:
            connection.writer.close()
        self._connections.clear()
        self._subscriptions.clear()

    @property
    def subscription_count(self) -> int:
        """Return the number of active notifications."""
        return len(self._subscriptions)

    def resolve(self, path: str) -> tuple[int, int, str, int] | None:
        """Resolve a path, struct member or array element to (offset, size, type, ADST)."""
        wanted = path.lower()
        for symbol in (*SYMBOLS, HIDDEN):
            base = symbol.name.lower()
            if wanted == base:
                return symbol.offset, symbol.size, symbol.type_name, symbol.data_type
            if symbol.type_name == "ST_Motor" and wanted.startswith(base + "."):
                for name, type_name, offset, size, adst in MOTOR_MEMBERS:
                    if wanted == f"{base}.{name.lower()}":
                        return symbol.offset + offset, size, type_name, adst
            if symbol.type_name.startswith("ARRAY") and wanted.startswith(base + "["):
                index = wanted[len(base) + 1 : -1]
                if index.isdigit() and int(index) < 4 and wanted.endswith("]"):
                    return symbol.offset + int(index) * 2, 2, "INT", ADST_INT16
        return None

    def set_value(self, path: str, data: bytes) -> None:
        """Write memory as the PLC program would, notifying subscribers of a change."""
        resolved = self.resolve(path)
        if resolved is None:
            raise KeyError(path)
        offset, size, _, _ = resolved
        self.memory[offset : offset + size] = data.ljust(size, b"\x00")[:size]
        self._notify_changes()

    def get_value(self, path: str) -> bytes:
        """Read memory."""
        resolved = self.resolve(path)
        if resolved is None:
            raise KeyError(path)
        offset, size, _, _ = resolved
        return bytes(self.memory[offset : offset + size])

    def online_change(self) -> None:
        """Bump the symbol version, as a download or online change does."""
        self.symbol_version = (self.symbol_version + 1) & 0xFF
        self._notify_changes()

    def symbol_upload(self) -> tuple[bytes, bytes]:
        """Return the symbol and data type uploads."""
        symbols = b"".join(
            encode_symbol_entry(
                s.name,
                s.type_name,
                s.comment,
                group=MEMORY_GROUP,
                offset=s.offset,
                size=s.size,
                data_type=s.data_type,
                flags=s.flags,
            )
            for s in SYMBOLS
        )
        motor = encode_datatype_entry(
            "ST_Motor",
            "",
            size=8,
            subs=tuple(
                encode_datatype_entry(name, type_name, size=size, offset=offset, data_type=adst)
                for name, type_name, offset, size, adst in MOTOR_MEMBERS
            ),
            trailer=b"\xaa" * 20,
        )
        array = encode_datatype_entry("ARRAY [0..3] OF INT", "INT", size=8, data_type=ADST_INT16, array=((0, 4),))
        return symbols, motor + array

    async def _serve(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        connection: _Connection | None = None
        try:
            while True:
                tcp = await reader.readexactly(6)
                length = struct.unpack("<HI", tcp)[1]
                header, payload = parse_ams_packet(await reader.readexactly(length))
                if self.allowed_net_ids is not None and header.source_net_id not in self.allowed_net_ids:
                    break
                if connection is None:
                    connection = _Connection(writer, header.source_net_id, header.source_port)
                    self._connections.append(connection)
                await self._handle(connection, header, payload)
        except asyncio.IncompleteReadError, ConnectionError, AdsProtocolError:
            pass
        finally:
            if connection in self._connections:
                self._connections.remove(connection)
            self._subscriptions = {h: s for h, s in self._subscriptions.items() if s.connection is not connection}
            writer.close()

    async def _handle(self, connection: _Connection, header: AmsHeader, payload: bytes) -> None:
        if header.command in self.silent:
            return
        if (error := self.fail_next.pop(header.command, 0)) != 0:
            self._send(connection, header, b"", error_code=error)
            return
        result, sample = self._answer(connection, header.command, payload)
        self._send(connection, header, result)
        if sample is not None:
            self._send_samples(connection, [sample])
        await connection.writer.drain()

    def _answer(self, connection: _Connection, command: int, payload: bytes) -> tuple[bytes, tuple[int, bytes] | None]:
        ok = struct.pack("<I", 0)
        match command:
            case Command.READ_DEVICE_INFO:
                return ok + struct.pack("<BBH", 3, 1, 4026) + b"Plc30 App".ljust(16, b"\x00"), None
            case Command.READ_STATE:
                return ok + struct.pack("<HH", self.ads_state, 0), None
            case Command.READ:
                group, offset, length = struct.unpack_from("<III", payload)
                data = self._read(group, offset, length)
                if data is None:
                    return struct.pack("<II", ERR_INVALID_GROUP, 0), None
                return ok + struct.pack("<I", len(data)) + data, None
            case Command.WRITE:
                group, offset, length = struct.unpack_from("<III", payload)
                data = payload[12 : 12 + length]
                if len(data) != length:
                    return struct.pack("<I", 0x705), None
                if group != MEMORY_GROUP or offset + length > len(self.memory):
                    return struct.pack("<I", ERR_INVALID_GROUP), None
                self.writes.append((group, offset, data))
                self.memory[offset : offset + length] = data
                self._notify_changes()
                return ok, None
            case Command.READ_WRITE:
                group, _offset, _read_length, write_length = struct.unpack_from("<IIII", payload)
                name = payload[16 : 16 + write_length].rstrip(b"\x00").decode()
                resolved = self.resolve(name) if group == IndexGroup.SYM_INFOBYNAMEEX else None
                if resolved is None:
                    return struct.pack("<II", ERR_SYMBOL_NOT_FOUND, 0), None
                offset, size, type_name, adst = resolved
                entry = encode_symbol_entry(
                    name, type_name, "", group=MEMORY_GROUP, offset=offset, size=size, data_type=adst
                )
                return ok + struct.pack("<I", len(entry)) + entry, None
            case Command.ADD_DEVICE_NOTIFICATION:
                group, offset, size = struct.unpack_from("<III", payload)
                current = self._read(group, offset, size)
                if current is None or len(current) != size:
                    return struct.pack("<II", ERR_INVALID_GROUP, 0), None
                handle = self._next_handle
                self._next_handle += 1
                self._subscriptions[handle] = _Subscription(connection, group, offset, size, current)
                return ok + struct.pack("<I", handle), (handle, current)
            case Command.DEL_DEVICE_NOTIFICATION:
                (handle,) = struct.unpack_from("<I", payload)
                if self._subscriptions.pop(handle, None) is None:
                    return struct.pack("<I", ERR_NOTIFY_HANDLE), None
                return ok, None
        return struct.pack("<I", 0x701), None

    def _read(self, group: int, offset: int, length: int) -> bytes | None:
        if group == MEMORY_GROUP:
            return bytes(self.memory[offset : offset + length]) if offset + length <= len(self.memory) else None
        if group == IndexGroup.SYM_VERSION:
            return bytes([self.symbol_version])
        symbols, types = self.symbol_upload()
        if group == IndexGroup.SYM_UPLOADINFO2:
            return struct.pack("<IIIIII", len(SYMBOLS), len(symbols), 2, len(types), 0, 0)
        if group == IndexGroup.SYM_UPLOAD:
            return symbols[:length]
        if group == IndexGroup.SYM_DT_UPLOAD:
            return types[:length]
        return None

    def _notify_changes(self) -> None:
        by_connection: dict[int, list[tuple[int, bytes]]] = {}
        for handle, subscription in self._subscriptions.items():
            current = self._read(subscription.group, subscription.offset, subscription.size)
            if current is not None and current != subscription.last:
                subscription.last = current
                by_connection.setdefault(id(subscription.connection), []).append((handle, current))
        for connection in self._connections:
            if samples := by_connection.get(id(connection)):
                self._send_samples(connection, samples)

    def _send(self, connection: _Connection, request: AmsHeader, payload: bytes, error_code: int = 0) -> None:
        header = AmsHeader(
            target_net_id=request.source_net_id,
            target_port=request.source_port,
            source_net_id=self.net_id,
            source_port=self.ams_port,
            command=request.command,
            state_flags=STATE_FLAGS_RESPONSE,
            length=len(payload),
            error_code=error_code,
            invoke_id=request.invoke_id,
        )
        connection.writer.write(build_frame(header, payload))

    def _send_samples(self, connection: _Connection, samples: list[tuple[int, bytes]]) -> None:
        stamp = int((time.time() + 11_644_473_600) * 10_000_000)
        body = struct.pack("<I", 1) + struct.pack("<QI", stamp, len(samples))
        body += b"".join(struct.pack("<II", handle, len(data)) + data for handle, data in samples)
        payload = struct.pack("<I", len(body)) + body
        header = AmsHeader(
            target_net_id=connection.net_id,
            target_port=connection.port,
            source_net_id=self.net_id,
            source_port=self.ams_port,
            command=Command.DEVICE_NOTIFICATION,
            state_flags=0x0004,
            length=len(payload),
            error_code=0,
            invoke_id=0,
        )
        connection.writer.write(build_frame(header, payload))


async def _run(host: str, port: int, every: float) -> None:
    plc = FakePlc()
    await plc.start(host, port)
    _LOGGER.warning("Fake PLC %s listening on port %d", plc.net_id, plc.port)
    step = 0
    with contextlib.suppress(asyncio.CancelledError):
        while True:
            await asyncio.sleep(every)
            step += 1
            plc.set_value("MAIN.fTemperature", struct.pack("<f", 180 + 5 * math.sin(step / 5)))
            plc.set_value("MAIN.nCount", struct.pack("<h", (42 + step) % 32768))


def main() -> None:
    """Run the fake PLC until interrupted."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1", help="address to listen on")
    parser.add_argument("--port", type=int, default=48898)
    parser.add_argument("--every", type=float, default=2.0, help="seconds between simulated value changes")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO)
    with contextlib.suppress(KeyboardInterrupt):
        asyncio.run(_run(args.host, args.port, args.every))


if __name__ == "__main__":
    main()
