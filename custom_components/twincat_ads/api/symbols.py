r"""
Symbol and data type uploads, flattened into a searchable list of readable values.

Entry layouts (little endian):

    AdsSymbolEntry    entryLength u32 | iGroup u32 | iOffs u32 | size u32 | dataType u32 | flags u32 |
                      nameLength u16 | typeLength u16 | commentLength u16 | name\0 | type\0 | comment\0 | ...
    AdsDatatypeEntry  entryLength u32 | version u32 | hashValue u32 | typeHashValue u32 | size u32 | offs u32 |
                      dataType u32 | flags u32 | nameLength u16 | typeLength u16 | commentLength u16 |
                      arrayDim u16 | subItems u16 | name\0 | type\0 | comment\0 |
                      arrayDim x (lBound u32, elements u32) | subItems x AdsDatatypeEntry | ...

`entryLength` bounds every entry; trailing data (GUIDs, attributes) is skipped by it.
"""

from collections.abc import Iterator
from dataclasses import dataclass, field
import itertools
import re

from .exceptions import AdsProtocolError
from .plc_types import PlcType, resolve_by_ads_type, resolve_plc_type
from .protocol import Reader

SYMBOL_HEADER_SIZE = 30
DATATYPE_HEADER_SIZE = 42
SYMBOL_FLAG_REFERENCE_TO = 1 << 2
SYMBOL_FLAG_READ_ONLY = 1 << 5

MAX_DEPTH = 8
MAX_ARRAY_ELEMENTS = 64
MAX_LEAVES = 50_000
MAX_WALK_STEPS = 500_000
MAX_ALIAS_CHAIN = 8

_ARRAY_RE = re.compile(r"^ARRAY\s*\[(?P<dims>[^\]]+)\]\s*OF\s+(?P<base>.+)$", re.IGNORECASE)
_UNSUPPORTED_PREFIXES = ("POINTER TO", "REFERENCE TO", "INTERFACE", "PVOID")
_DIM_RE = re.compile(r"^\s*(-?\d+)\s*\.\.\s*(-?\d+)\s*$")


@dataclass(frozen=True, slots=True)
class SymbolInfo:
    """One entry of the symbol table."""

    name: str
    index_group: int
    index_offset: int
    size: int
    data_type: int
    flags: int
    type_name: str
    comment: str


@dataclass(frozen=True, slots=True)
class DataTypeInfo:
    """One data type definition, or one member of a struct or function block."""

    name: str
    type_name: str
    size: int
    offset: int
    data_type: int
    flags: int
    comment: str
    array_dims: tuple[tuple[int, int], ...] = ()
    sub_items: tuple[DataTypeInfo, ...] = field(default=())


@dataclass(frozen=True, slots=True)
class BrowseEntry:
    """A readable value the browser can offer."""

    path: str
    plc_type: PlcType
    comment: str
    read_only: bool


def parse_symbol_entry(reader: Reader) -> SymbolInfo:
    """
    Parse one AdsSymbolEntry and move the reader to the next one.

    Returns:
        The symbol.

    Raises:
        AdsProtocolError: If the entry is malformed.

    """
    entry_length = reader.u32()
    if not SYMBOL_HEADER_SIZE <= entry_length <= reader.remaining + 4:
        msg = f"Corrupt symbol entry length {entry_length}"
        raise AdsProtocolError(msg)
    entry = reader.sub(entry_length - 4)
    index_group, index_offset, size, data_type, flags = (entry.u32() for _ in range(5))
    name_length, type_length, comment_length = entry.u16(), entry.u16(), entry.u16()
    return SymbolInfo(
        name=entry.cstring(name_length),
        index_group=index_group,
        index_offset=index_offset,
        size=size,
        data_type=data_type,
        flags=flags,
        type_name=entry.cstring(type_length),
        comment=entry.cstring(comment_length),
    )


def parse_symbol_upload(data: bytes, count: int) -> list[SymbolInfo]:
    """
    Parse the symbol upload.

    Returns:
        Up to `count` symbols.

    """
    reader = Reader(data)
    symbols: list[SymbolInfo] = []
    # The count comes from the PLC; stop at the end of the data instead of iterating up to 2^32 times.
    while len(symbols) < count and reader.remaining:
        symbols.append(parse_symbol_entry(reader))
    return symbols


def _parse_datatype_entry(reader: Reader, depth: int = 0) -> DataTypeInfo:
    if depth > MAX_DEPTH:
        msg = "Data type nesting too deep"
        raise AdsProtocolError(msg)
    entry_length = reader.u32()
    if not DATATYPE_HEADER_SIZE <= entry_length <= reader.remaining + 4:
        msg = f"Corrupt data type entry length {entry_length}"
        raise AdsProtocolError(msg)
    entry = reader.sub(entry_length - 4)
    _version, _hash, _type_hash, size, offset, data_type, flags = (entry.u32() for _ in range(7))
    name_length, type_length, comment_length, array_dim, sub_count = (entry.u16() for _ in range(5))
    name = entry.cstring(name_length)
    type_name = entry.cstring(type_length)
    comment = entry.cstring(comment_length)
    dims = tuple((entry.u32(), entry.u32()) for _ in range(array_dim))
    subs = tuple(_parse_datatype_entry(entry, depth + 1) for _ in range(sub_count))
    return DataTypeInfo(
        name=name,
        type_name=type_name,
        size=size,
        offset=offset,
        data_type=data_type,
        flags=flags,
        comment=comment,
        array_dims=tuple((_signed32(low), elements) for low, elements in dims),
        sub_items=subs,
    )


def parse_datatype_upload(data: bytes, count: int) -> dict[str, DataTypeInfo]:
    """
    Parse the data type upload.

    Returns:
        The data types by upper-case name (IEC identifiers are case-insensitive).

    """
    reader = Reader(data)
    types: dict[str, DataTypeInfo] = {}
    for _ in range(count):
        if not reader.remaining:
            break
        info = _parse_datatype_entry(reader)
        types.setdefault(info.name.strip().upper(), info)
    return types


def _parse_array_type(type_name: str) -> tuple[str, tuple[tuple[int, int], ...]] | None:
    """Parse `ARRAY [a..b, c..d] OF T` into the base type and (lower bound, elements) per dimension."""
    match = _ARRAY_RE.match(type_name.strip())
    if match is None:
        return None
    dims: list[tuple[int, int]] = []
    for part in match.group("dims").split(","):
        dim = _DIM_RE.match(part)
        if dim is None:
            return None
        low, high = int(dim.group(1)), int(dim.group(2))
        if high < low:
            return None
        dims.append((low, high - low + 1))
    return match.group("base"), tuple(dims)


def _signed32(value: int) -> int:
    return value - (1 << 32) if value & 0x8000_0000 else value


class SymbolBrowser:
    """Turns symbols and data types into the list of values the browser offers."""

    def __init__(self, symbols: list[SymbolInfo], types: dict[str, DataTypeInfo]) -> None:
        """Keep the uploads; `entries` flattens them on first use."""
        self._symbols = symbols
        self._types = types
        self._entries: list[BrowseEntry] | None = None
        self._budget = MAX_WALK_STEPS
        self.truncated = False
        self.folders: dict[str, tuple[str, str]] = {}
        """Type name and comment of each struct or array the walk expanded, by lower-case path."""

    @property
    def entries(self) -> list[BrowseEntry]:
        """Every readable leaf value, capped at MAX_LEAVES."""
        if self._entries is None:
            entries: list[BrowseEntry] = []
            for symbol in self._symbols:
                if symbol.flags & SYMBOL_FLAG_REFERENCE_TO:
                    continue
                read_only = bool(symbol.flags & SYMBOL_FLAG_READ_ONLY)
                leaves = self._walk(symbol.name, symbol.type_name, symbol.data_type, symbol.size, symbol.comment, 0)
                for path, plc_type, comment in leaves:
                    if len(entries) >= MAX_LEAVES:
                        self.truncated = True
                        break
                    entries.append(BrowseEntry(path, plc_type, comment, read_only))
                if self.truncated:
                    break
            self._entries = entries
        return self._entries

    def search(self, text: str, limit: int) -> list[BrowseEntry]:
        """
        Find values whose path or comment contains every word of `text`.

        Returns:
            Up to `limit` matches, sorted by path.

        """
        words = text.lower().split()
        matches = (
            entry
            for entry in self.entries
            if all(word in entry.path.lower() or word in entry.comment.lower() for word in words)
        )
        return sorted(matches, key=lambda entry: entry.path.lower())[:limit]

    def find(self, path: str) -> BrowseEntry | None:
        """
        Look a path up, ignoring case.

        Returns:
            The entry, or None.

        """
        wanted = path.lower()
        return next((entry for entry in self.entries if entry.path.lower() == wanted), None)

    def _walk(
        self, path: str, type_name: str, data_type: int, size: int, comment: str, depth: int
    ) -> Iterator[tuple[str, PlcType, str]]:
        # Every visited node costs one step, so nested arrays of structs without readable members cannot spin for
        # 64^8 iterations on a malformed or hostile upload.
        self._budget -= 1
        if depth > MAX_DEPTH or self._budget < 0:
            self.truncated = True
            return
        plc_type = resolve_plc_type(type_name, size)
        if plc_type is not None:
            yield path, plc_type, comment
            return
        upper = type_name.strip().upper()
        if upper.startswith(_UNSUPPORTED_PREFIXES):
            return
        info = self._resolve_alias(type_name)
        if info is None:
            if upper.startswith("ARRAY"):
                if (array := _parse_array_type(type_name)) is not None:
                    base, dims = array
                    self.folders.setdefault(path.lower(), (type_name, comment))
                    yield from self._walk_array(path, base, data_type, size, dims, comment, depth)
            elif (plc_type := resolve_by_ads_type(data_type, size)) is not None:
                yield path, plc_type, comment
            return
        if info.array_dims or info.sub_items:
            self.folders.setdefault(path.lower(), (type_name, comment))
        if info.array_dims:
            yield from self._walk_array(path, info.type_name, info.data_type, size, info.array_dims, comment, depth)
            return
        if info.sub_items:
            for item in info.sub_items:
                yield from self._walk(
                    f"{path}.{item.name}", item.type_name, item.data_type, item.size, item.comment, depth + 1
                )
            return
        plc_type = resolve_plc_type(info.type_name, size) or resolve_by_ads_type(info.data_type, size)
        if plc_type is not None:
            yield path, plc_type, comment

    def _resolve_alias(self, type_name: str) -> DataTypeInfo | None:
        info = self._types.get(type_name.strip().upper())
        for _ in range(MAX_ALIAS_CHAIN):
            if info is None or info.array_dims or info.sub_items or not info.type_name:
                return info
            if resolve_plc_type(info.type_name, info.size) is not None:
                return info
            next_info = self._types.get(info.type_name.strip().upper())
            if next_info is None:
                return info
            info = next_info
        return None

    def _walk_array(
        self,
        path: str,
        base: str,
        data_type: int,
        size: int,
        dims: tuple[tuple[int, int], ...],
        comment: str,
        depth: int,
    ) -> Iterator[tuple[str, PlcType, str]]:
        total = 1
        for _, elements in dims:
            total *= elements
        if total <= 0 or size % total:
            return
        element_size = size // total
        ranges = [range(low, low + elements) for low, elements in dims]
        for indices in itertools.islice(itertools.product(*ranges), MAX_ARRAY_ELEMENTS):
            index = ",".join(str(i) for i in indices)
            yield from self._walk(f"{path}[{index}]", base, data_type, element_size, comment, depth + 1)
