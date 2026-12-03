"""
ADS client package for twincat_ads — pure asyncio, no Home Assistant imports.

Exception hierarchy:
    AdsError (base)
    ├── AdsConnectionError (cannot connect, connection lost)
    │   └── AdsTimeoutError (no answer in time)
    ├── AdsDeviceError (the PLC answered with an ADS error code, carries `code`)
    ├── AdsProtocolError (malformed frame or payload)
    └── AdsValueError (a value does not fit its PLC type)

The coordinator maps them onto Home Assistant's exceptions.
"""

from .client import AdsClient, DeviceInfo, encode_symbol_path, is_valid_symbol_path
from .const import (
    ADS_ERROR_MISSING_ROUTE,
    ADS_ERROR_SYMBOL_NOT_FOUND,
    ADS_ERROR_TARGET_PORT_NOT_FOUND,
    AMS_PORT_TC2_PLC1,
    AMS_PORT_TC3_PLC1,
    AMS_TCP_PORT,
    AdsState,
    IndexGroup,
    TransMode,
)
from .exceptions import AdsConnectionError, AdsDeviceError, AdsError, AdsProtocolError, AdsTimeoutError, AdsValueError
from .plc_types import PlcKind, PlcType, resolve_by_ads_type, resolve_plc_type
from .protocol import AmsNetId
from .symbols import BrowseEntry, SymbolBrowser, SymbolInfo
from .tree import BrowseNode, build_tree, split_path

__all__ = [
    "ADS_ERROR_MISSING_ROUTE",
    "ADS_ERROR_SYMBOL_NOT_FOUND",
    "ADS_ERROR_TARGET_PORT_NOT_FOUND",
    "AMS_PORT_TC2_PLC1",
    "AMS_PORT_TC3_PLC1",
    "AMS_TCP_PORT",
    "AdsClient",
    "AdsConnectionError",
    "AdsDeviceError",
    "AdsError",
    "AdsProtocolError",
    "AdsState",
    "AdsTimeoutError",
    "AdsValueError",
    "AmsNetId",
    "BrowseEntry",
    "BrowseNode",
    "DeviceInfo",
    "IndexGroup",
    "PlcKind",
    "PlcType",
    "SymbolBrowser",
    "SymbolInfo",
    "TransMode",
    "build_tree",
    "encode_symbol_path",
    "is_valid_symbol_path",
    "resolve_by_ads_type",
    "resolve_plc_type",
    "split_path",
]
