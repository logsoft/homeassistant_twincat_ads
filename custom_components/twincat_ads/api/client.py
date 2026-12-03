"""
Asyncio ADS client for one TwinCAT target over AMS/TCP.

One TCP connection, one reader task. Requests are matched to responses by invoke ID; device notifications are
dispatched to the callback registered for their handle. The client does not reconnect by itself — the owner
calls `connect()` again after `on_connection_lost`.
"""

import asyncio
from collections.abc import Callable
import contextlib
from dataclasses import dataclass
import itertools
import logging
import struct

from .const import (
    AMS_TCP_HEADER_SIZE,
    AMS_TCP_PORT,
    MAX_SYMBOL_NAME_LENGTH,
    STATE_FLAG_RESPONSE,
    STATE_FLAGS_REQUEST,
    AdsState,
    Command,
    IndexGroup,
    TransMode,
)
from .exceptions import AdsConnectionError, AdsDeviceError, AdsError, AdsProtocolError, AdsTimeoutError, AdsValueError
from .protocol import (
    AmsHeader,
    AmsNetId,
    Reader,
    build_frame,
    parse_ams_packet,
    parse_notification_stream,
    parse_tcp_header,
)
from .symbols import SymbolBrowser, SymbolInfo, parse_datatype_upload, parse_symbol_entry, parse_symbol_upload

_LOGGER = logging.getLogger(__name__)

DEFAULT_TIMEOUT = 5.0
UPLOAD_TIMEOUT = 30.0
CLOSE_TIMEOUT = 2.0
SOURCE_PORT = 30000
MAX_PENDING = 256
SYMBOL_INFO_READ_LENGTH = 0xFFFF

_PATH_CHARACTERS = frozenset("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_.[],-")

type NotificationCallback = Callable[[bytes, int], None]
type ResponseHook = Callable[[bytes], None]


@dataclass(frozen=True, slots=True)
class DeviceInfo:
    """Answer of ReadDeviceInfo."""

    name: str
    version: int
    revision: int
    build: int

    @property
    def version_string(self) -> str:
        """Return `version.revision.build`."""
        return f"{self.version}.{self.revision}.{self.build}"


@dataclass(frozen=True, slots=True)
class _Notification:
    index_group: int
    index_offset: int
    size: int
    callback: NotificationCallback


class AdsClient:
    """ADS client for one AMS target (NetId + port) behind one host."""

    def __init__(
        self,
        host: str,
        target_net_id: AmsNetId,
        target_port: int,
        source_net_id: AmsNetId,
        *,
        tcp_port: int = AMS_TCP_PORT,
        source_port: int = SOURCE_PORT,
        timeout: float = DEFAULT_TIMEOUT,
        on_connection_lost: Callable[[Exception | None], None] | None = None,
    ) -> None:
        """Store the address; nothing connects until `connect()`."""
        self._host = host
        self._tcp_port = tcp_port
        self._target_net_id = target_net_id
        self._target_port = target_port
        self._source_net_id = source_net_id
        self._source_port = source_port
        self._timeout = timeout
        self._on_connection_lost = on_connection_lost
        self._writer: asyncio.StreamWriter | None = None
        self._reader_task: asyncio.Task[None] | None = None
        self._pending: dict[int, tuple[int, asyncio.Future[bytes], ResponseHook | None]] = {}
        self._invoke_ids = itertools.count(1)
        self._notifications: dict[int, _Notification] = {}
        self._closing = False
        self.protocol_errors = 0

    @property
    def connected(self) -> bool:
        """Return whether the TCP connection is up."""
        return self._writer is not None and not self._writer.is_closing()

    async def connect(self) -> None:
        """
        Open the TCP connection and start reading.

        Raises:
            AdsConnectionError: If the host cannot be reached.
            AdsTimeoutError: If connecting takes too long.

        """
        if self.connected:
            return
        self._closing = False
        try:
            async with asyncio.timeout(self._timeout):
                reader, writer = await asyncio.open_connection(self._host, self._tcp_port)
        except TimeoutError as err:
            msg = f"Timeout connecting to {self._host}"
            raise AdsTimeoutError(msg) from err
        except OSError as err:
            msg = f"Cannot connect to {self._host}: {err.strerror or err}"
            raise AdsConnectionError(msg) from err
        self._writer = writer
        self._notifications.clear()
        self._reader_task = asyncio.create_task(self._read_loop(reader, writer), name=f"ads-reader-{self._host}")

    async def close(self) -> None:
        """Delete every notification (best effort), then close the connection."""
        self._closing = True
        if self.connected and self._notifications:
            try:
                async with asyncio.timeout(CLOSE_TIMEOUT):
                    for handle in list(self._notifications):
                        await self.delete_notification(handle)
            except TimeoutError, AdsError:
                _LOGGER.debug("Could not delete all notifications on close")
        await self._shutdown()

    async def _shutdown(self) -> None:
        task, self._reader_task = self._reader_task, None
        if task is not None and task is not asyncio.current_task():
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
        self._teardown(None)

    def _teardown(self, exc: Exception | None) -> None:
        writer, self._writer = self._writer, None
        if writer is not None:
            writer.close()
        for _command, future, _hook in self._pending.values():
            if not future.done():
                future.set_exception(AdsConnectionError("Connection closed"))
        self._pending.clear()
        self._notifications.clear()
        if writer is not None and not self._closing and self._on_connection_lost is not None:
            self._on_connection_lost(exc)

    async def _read_loop(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        error: Exception | None = None
        try:
            while True:
                length = parse_tcp_header(await reader.readexactly(AMS_TCP_HEADER_SIZE))
                header, payload = parse_ams_packet(await reader.readexactly(length))
                self._dispatch(header, payload)
        except asyncio.IncompleteReadError, ConnectionError, OSError:
            _LOGGER.debug("Connection to %s closed", self._host)
            error = AdsConnectionError("Connection closed by the PLC")
        except AdsProtocolError as err:
            self.protocol_errors += 1
            _LOGGER.warning("Closing the connection to %s after a malformed frame: %s", self._host, err)
            error = err
        finally:
            if self._reader_task is asyncio.current_task():
                self._reader_task = None
            if self._writer is writer:
                self._teardown(error)
            else:
                # A newer connection replaced this one; close only what belongs to this reader.
                writer.close()

    def _dispatch(self, header: AmsHeader, payload: bytes) -> None:
        if header.source_net_id != self._target_net_id or header.target_net_id != self._source_net_id:
            _LOGGER.debug("Dropping a frame from %s to %s", header.source_net_id, header.target_net_id)
            return
        if header.target_port != self._source_port or header.source_port != self._target_port:
            return
        if header.command == Command.DEVICE_NOTIFICATION and not header.state_flags & STATE_FLAG_RESPONSE:
            self._dispatch_notification(payload)
            return
        if not header.state_flags & STATE_FLAG_RESPONSE:
            return
        pending = self._pending.pop(header.invoke_id, None)
        if pending is None:
            _LOGGER.debug("Dropping a response to unknown invoke ID %d", header.invoke_id)
            return
        command, future, hook = pending
        if future.done():
            return
        if header.command != command:
            future.set_exception(AdsProtocolError(f"Response to command {header.command}, expected {command}"))
        elif header.error_code:
            future.set_exception(AdsDeviceError(header.error_code))
        else:
            try:
                if hook is not None:
                    hook(payload)
            except AdsError as err:
                future.set_exception(err)
            else:
                future.set_result(payload)

    def _dispatch_notification(self, payload: bytes) -> None:
        try:
            samples = parse_notification_stream(payload)
        except AdsProtocolError as err:
            self.protocol_errors += 1
            _LOGGER.debug("Ignoring a malformed notification: %s", err)
            return
        for sample in samples:
            notification = self._notifications.get(sample.handle)
            if notification is None or len(sample.data) != notification.size:
                continue
            try:
                notification.callback(sample.data, sample.timestamp)
            except Exception:
                _LOGGER.exception("Error in the notification callback for handle %d", sample.handle)

    async def _request(
        self,
        command: Command,
        payload: bytes = b"",
        *,
        timeout: float | None = None,
        hook: ResponseHook | None = None,
    ) -> Reader:
        if not self.connected or self._writer is None:
            msg = "Not connected"
            raise AdsConnectionError(msg)
        if len(self._pending) >= MAX_PENDING:
            msg = "Too many requests in flight"
            raise AdsConnectionError(msg)
        invoke_id = self._next_invoke_id()
        future: asyncio.Future[bytes] = asyncio.get_running_loop().create_future()
        self._pending[invoke_id] = (command, future, hook)
        header = AmsHeader(
            target_net_id=self._target_net_id,
            target_port=self._target_port,
            source_net_id=self._source_net_id,
            source_port=self._source_port,
            command=command,
            state_flags=STATE_FLAGS_REQUEST,
            length=len(payload),
            error_code=0,
            invoke_id=invoke_id,
        )
        try:
            self._writer.write(build_frame(header, payload))
            async with asyncio.timeout(timeout or self._timeout):
                await self._writer.drain()
                response = await future
        except TimeoutError as err:
            msg = f"No answer from {self._host} to command {command.name}"
            raise AdsTimeoutError(msg) from err
        except (ConnectionError, OSError) as err:
            msg = f"Connection to {self._host} lost"
            raise AdsConnectionError(msg) from err
        finally:
            self._pending.pop(invoke_id, None)
        reader = Reader(response)
        if result := reader.u32():
            raise AdsDeviceError(result)
        return reader

    def _next_invoke_id(self) -> int:
        while True:
            invoke_id = next(self._invoke_ids) & 0xFFFF_FFFF
            if invoke_id == 0:
                self._invoke_ids = itertools.count(1)
                continue
            if invoke_id not in self._pending:
                return invoke_id

    async def read_device_info(self) -> DeviceInfo:
        """Read the name and version of the ADS device."""
        reader = await self._request(Command.READ_DEVICE_INFO)
        version, revision, build = reader.u8(), reader.u8(), reader.u16()
        name = reader.take(16).split(b"\x00", 1)[0].decode("cp1252", errors="replace").strip()
        return DeviceInfo(name, version, revision, build)

    async def read_state(self) -> tuple[AdsState | int, int]:
        """Read the ADS state and the device state."""
        reader = await self._request(Command.READ_STATE)
        ads_state, device_state = reader.u16(), reader.u16()
        try:
            return AdsState(ads_state), device_state
        except ValueError:
            return ads_state, device_state

    async def read(self, index_group: int, index_offset: int, length: int, *, timeout: float | None = None) -> bytes:
        """
        Read `length` bytes.

        Returns:
            The data; never longer than requested.

        Raises:
            AdsProtocolError: If the PLC returns more data than requested.

        """
        reader = await self._request(
            Command.READ, struct.pack("<III", index_group, index_offset, length), timeout=timeout
        )
        data = reader.take(reader.u32())
        if len(data) > length:
            msg = "The PLC returned more data than requested"
            raise AdsProtocolError(msg)
        return data

    async def write(self, index_group: int, index_offset: int, data: bytes) -> None:
        """Write raw bytes."""
        await self._request(Command.WRITE, struct.pack("<III", index_group, index_offset, len(data)) + data)

    async def read_write(self, index_group: int, index_offset: int, read_length: int, data: bytes) -> bytes:
        """
        Write `data` and read up to `read_length` bytes back in one request.

        Returns:
            The data read.

        Raises:
            AdsProtocolError: If the PLC returns more data than requested.

        """
        payload = struct.pack("<IIII", index_group, index_offset, read_length, len(data)) + data
        reader = await self._request(Command.READ_WRITE, payload)
        result = reader.take(reader.u32())
        if len(result) > read_length:
            msg = "The PLC returned more data than requested"
            raise AdsProtocolError(msg)
        return result

    async def read_symbol_info(self, path: str) -> SymbolInfo:
        """
        Look a symbol path up on the PLC (ADSIGRP_SYM_INFOBYNAMEEX).

        Returns:
            Its address, size and type.

        """
        data = await self.read_write(
            IndexGroup.SYM_INFOBYNAMEEX, 0, SYMBOL_INFO_READ_LENGTH, encode_symbol_path(path) + b"\x00"
        )
        return parse_symbol_entry(Reader(data))

    async def read_symbol_version(self) -> int:
        """Read the symbol version, which changes on every download or online change."""
        return Reader(await self.read(IndexGroup.SYM_VERSION, 0, 1)).u8()

    async def upload_symbols(self) -> SymbolBrowser:
        """Upload the symbol table and the data types."""
        info = Reader(await self.read(IndexGroup.SYM_UPLOADINFO2, 0, 24))
        symbol_count, symbol_size, type_count, type_size = info.u32(), info.u32(), info.u32(), info.u32()
        symbols = await self.read(IndexGroup.SYM_UPLOAD, 0, symbol_size, timeout=UPLOAD_TIMEOUT)
        types = await self.read(IndexGroup.SYM_DT_UPLOAD, 0, type_size, timeout=UPLOAD_TIMEOUT) if type_size else b""
        return SymbolBrowser(parse_symbol_upload(symbols, symbol_count), parse_datatype_upload(types, type_count))

    async def add_notification(
        self,
        index_group: int,
        index_offset: int,
        size: int,
        callback: NotificationCallback,
        *,
        mode: TransMode = TransMode.SERVER_ON_CHANGE,
        cycle_ms: int = 100,
        max_delay_ms: int = 0,
    ) -> int:
        """
        Subscribe to a value. The PLC sends the current value right away, then according to `mode`.

        Returns:
            The notification handle.

        """
        payload = struct.pack(
            "<IIIIII16x", index_group, index_offset, size, mode, max_delay_ms * 10_000, cycle_ms * 10_000
        )

        def register(response: bytes) -> None:
            # Registered while the response is dispatched, so a sample sent right behind it is not lost.
            reader = Reader(response)
            if reader.u32() == 0:
                self._notifications[reader.u32()] = _Notification(index_group, index_offset, size, callback)

        reader = await self._request(Command.ADD_DEVICE_NOTIFICATION, payload, hook=register)
        return reader.u32()

    async def delete_notification(self, handle: int) -> None:
        """Unsubscribe; the handle is forgotten even if the PLC no longer knows it."""
        self._notifications.pop(handle, None)
        await self._request(Command.DEL_DEVICE_NOTIFICATION, struct.pack("<I", handle))


def encode_symbol_path(path: str) -> bytes:
    """
    Encode a symbol path for a by-name request.

    Returns:
        The encoded path.

    Raises:
        AdsValueError: If the path is empty, too long, or contains characters a symbol name cannot have.

    """
    if not is_valid_symbol_path(path):
        msg = f"Invalid symbol path: {path!r}"
        raise AdsValueError(msg)
    return path.encode("ascii")


def is_valid_symbol_path(path: str) -> bool:
    """
    Check that a path only uses identifier characters, dots, brackets, commas and minus signs.

    Returns:
        True when the path is acceptable.

    """
    return bool(path) and len(path) <= MAX_SYMBOL_NAME_LENGTH and set(path) <= _PATH_CHARACTERS
