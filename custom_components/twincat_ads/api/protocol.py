"""
AMS/TCP framing and bounds-checked parsing.

Wire layout (little endian), from Beckhoff's `AmsHeader.h`:

    AMS/TCP header  reserved u16 (0) | length u32 (AMS header + payload)
    AMS header      target NetId 6 | target port u16 | source NetId 6 | source port u16 |
                    command u16 | state flags u16 | payload length u32 | error code u32 | invoke id u32

Every read from PLC data goes through `Reader`, which raises `AdsProtocolError` instead of reading past the end.
"""

from dataclasses import dataclass
import struct

from .const import AMS_HEADER_SIZE, AMS_TCP_HEADER_SIZE, MAX_FRAME_SIZE
from .exceptions import AdsProtocolError

_TCP_HEADER = struct.Struct("<HI")
_AMS_HEADER = struct.Struct("<6sH6sHHHIII")
_U8 = struct.Struct("<B")
_U16 = struct.Struct("<H")
_U32 = struct.Struct("<I")
_U64 = struct.Struct("<Q")


@dataclass(frozen=True, slots=True)
class AmsNetId:
    """An AMS NetId such as `192.168.1.10.1.1`."""

    octets: bytes

    def __post_init__(self) -> None:
        """Reject anything that is not exactly six bytes."""
        if len(self.octets) != 6:
            msg = "An AMS NetId has exactly six bytes"
            raise ValueError(msg)

    @classmethod
    def parse(cls, text: str) -> AmsNetId:
        """
        Parse the dotted form strictly: six decimal parts, each 0-255.

        Returns:
            The NetId.

        Raises:
            ValueError: If the text is not a valid AMS NetId.

        """
        parts = text.strip().split(".")
        if len(parts) != 6 or not all(part.isascii() and part.isdigit() and len(part) <= 3 for part in parts):
            msg = f"Invalid AMS NetId: {text!r}"
            raise ValueError(msg)
        values = [int(part) for part in parts]
        if any(value > 255 for value in values):
            msg = f"Invalid AMS NetId: {text!r}"
            raise ValueError(msg)
        return cls(bytes(values))

    def __str__(self) -> str:
        """Return the dotted form."""
        return ".".join(str(octet) for octet in self.octets)


@dataclass(frozen=True, slots=True)
class AmsHeader:
    """A parsed AMS header."""

    target_net_id: AmsNetId
    target_port: int
    source_net_id: AmsNetId
    source_port: int
    command: int
    state_flags: int
    length: int
    error_code: int
    invoke_id: int


class Reader:
    """Sequential little-endian reader that never reads past its end."""

    __slots__ = ("_data", "_end", "_pos")

    def __init__(self, data: bytes, start: int = 0, end: int | None = None) -> None:
        """Read `data[start:end]`."""
        self._data = data
        self._pos = start
        self._end = len(data) if end is None else end
        if not 0 <= start <= self._end <= len(data):
            msg = "Reader bounds outside the data"
            raise AdsProtocolError(msg)

    @property
    def position(self) -> int:
        """Return the absolute position in the underlying data."""
        return self._pos

    @property
    def remaining(self) -> int:
        """Return the number of unread bytes."""
        return self._end - self._pos

    def take(self, size: int) -> bytes:
        """
        Read `size` raw bytes.

        Returns:
            The bytes.

        Raises:
            AdsProtocolError: If fewer bytes remain.

        """
        if size < 0 or size > self.remaining:
            msg = f"Truncated data: need {size} bytes, {self.remaining} left"
            raise AdsProtocolError(msg)
        start = self._pos
        self._pos += size
        return self._data[start : self._pos]

    def skip(self, size: int) -> None:
        """Skip `size` bytes."""
        self.take(size)

    def sub(self, size: int) -> Reader:
        """
        Split off the next `size` bytes as a reader of their own and move past them.

        Returns:
            A reader bounded to those bytes.

        """
        start = self._pos
        self.take(size)
        return Reader(self._data, start, self._pos)

    def u8(self) -> int:
        """Read an unsigned 8-bit integer."""
        return _U8.unpack(self.take(1))[0]

    def u16(self) -> int:
        """Read an unsigned 16-bit integer."""
        return _U16.unpack(self.take(2))[0]

    def u32(self) -> int:
        """Read an unsigned 32-bit integer."""
        return _U32.unpack(self.take(4))[0]

    def u64(self) -> int:
        """Read an unsigned 64-bit integer."""
        return _U64.unpack(self.take(8))[0]

    def cstring(self, length: int) -> str:
        """
        Read a string of `length` bytes followed by its NUL terminator.

        Returns:
            The decoded string (Windows-1252, as TwinCAT stores names).

        Raises:
            AdsProtocolError: If the terminator is missing.

        """
        raw = self.take(length)
        if self.take(1) != b"\x00":
            msg = "String terminator missing"
            raise AdsProtocolError(msg)
        return raw.decode("cp1252", errors="replace")


def parse_tcp_header(data: bytes) -> int:
    """
    Parse an AMS/TCP header.

    Returns:
        The length of the AMS packet that follows.

    Raises:
        AdsProtocolError: If the header is not an ADS command frame or the length is out of range.

    """
    if len(data) != AMS_TCP_HEADER_SIZE:
        msg = "AMS/TCP header has the wrong size"
        raise AdsProtocolError(msg)
    reserved, length = _TCP_HEADER.unpack(data)
    if reserved != 0:
        msg = f"Unexpected AMS/TCP command 0x{reserved:04X}"
        raise AdsProtocolError(msg)
    if not AMS_HEADER_SIZE <= length <= MAX_FRAME_SIZE:
        msg = f"AMS packet length {length} out of range"
        raise AdsProtocolError(msg)
    return length


def parse_ams_packet(packet: bytes) -> tuple[AmsHeader, bytes]:
    """
    Split an AMS packet into its header and payload.

    Returns:
        The header and the payload.

    Raises:
        AdsProtocolError: If the payload length in the header does not match the packet.

    """
    if len(packet) < AMS_HEADER_SIZE:
        msg = "AMS packet shorter than its header"
        raise AdsProtocolError(msg)
    fields = _AMS_HEADER.unpack_from(packet)
    header = AmsHeader(
        target_net_id=AmsNetId(fields[0]),
        target_port=fields[1],
        source_net_id=AmsNetId(fields[2]),
        source_port=fields[3],
        command=fields[4],
        state_flags=fields[5],
        length=fields[6],
        error_code=fields[7],
        invoke_id=fields[8],
    )
    payload = packet[AMS_HEADER_SIZE:]
    if header.length != len(payload):
        msg = f"AMS payload length {header.length} does not match the {len(payload)} bytes received"
        raise AdsProtocolError(msg)
    return header, payload


def build_frame(header: AmsHeader, payload: bytes) -> bytes:
    """
    Build a complete AMS/TCP frame.

    Returns:
        The bytes to send.

    """
    ams = _AMS_HEADER.pack(
        header.target_net_id.octets,
        header.target_port,
        header.source_net_id.octets,
        header.source_port,
        header.command,
        header.state_flags,
        len(payload),
        header.error_code,
        header.invoke_id,
    )
    return _TCP_HEADER.pack(0, len(ams) + len(payload)) + ams + payload


@dataclass(frozen=True, slots=True)
class NotificationSample:
    """One value delivered by a device notification."""

    handle: int
    timestamp: int
    data: bytes


def parse_notification_stream(payload: bytes) -> list[NotificationSample]:
    """
    Parse the payload of a DEVICE_NOTIFICATION request.

    Layout: length u32 | stamps u32 | per stamp: FILETIME u64, samples u32 | per sample: handle u32, size u32, data.

    Returns:
        Every sample in the stream, in order.

    Raises:
        AdsProtocolError: If the stream is malformed.

    """
    reader = Reader(payload)
    length = reader.u32()
    if length != reader.remaining:
        msg = f"Notification length {length} does not match the {reader.remaining} bytes received"
        raise AdsProtocolError(msg)
    samples: list[NotificationSample] = []
    for _ in range(reader.u32()):
        timestamp = reader.u64()
        for _ in range(reader.u32()):
            handle = reader.u32()
            size = reader.u32()
            samples.append(NotificationSample(handle, timestamp, reader.take(size)))
    if reader.remaining:
        msg = f"{reader.remaining} unexpected bytes after the notification samples"
        raise AdsProtocolError(msg)
    return samples
