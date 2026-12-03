"""
ADS protocol constants.

Values follow Beckhoff's open-source ADS library (`AdsLib/standalone/AdsDef.h`, `AdsLib/AmsHeader.h`,
https://github.com/Beckhoff/ADS).
"""

from enum import IntEnum

AMS_TCP_PORT = 48898
AMS_PORT_TC3_PLC1 = 851
AMS_PORT_TC2_PLC1 = 801

AMS_TCP_HEADER_SIZE = 6
AMS_HEADER_SIZE = 32

STATE_FLAG_RESPONSE = 0x0001
STATE_FLAG_ADS_COMMAND = 0x0004
STATE_FLAGS_REQUEST = STATE_FLAG_ADS_COMMAND
STATE_FLAGS_RESPONSE = STATE_FLAG_ADS_COMMAND | STATE_FLAG_RESPONSE

MAX_FRAME_SIZE = 16 * 1024 * 1024
MAX_SYMBOL_NAME_LENGTH = 255

# FILETIME (100 ns since 1601-01-01) to Unix epoch.
FILETIME_EPOCH_OFFSET = 116_444_736_000_000_000


class Command(IntEnum):
    """ADS service IDs."""

    READ_DEVICE_INFO = 0x01
    READ = 0x02
    WRITE = 0x03
    READ_STATE = 0x04
    WRITE_CONTROL = 0x05
    ADD_DEVICE_NOTIFICATION = 0x06
    DEL_DEVICE_NOTIFICATION = 0x07
    DEVICE_NOTIFICATION = 0x08
    READ_WRITE = 0x09


class IndexGroup(IntEnum):
    """ADS index groups this client uses."""

    SYM_HNDBYNAME = 0xF003
    SYM_VALBYHND = 0xF005
    SYM_RELEASEHND = 0xF006
    SYM_VERSION = 0xF008
    SYM_INFOBYNAMEEX = 0xF009
    SYM_UPLOAD = 0xF00B
    SYM_DT_UPLOAD = 0xF00E
    SYM_UPLOADINFO2 = 0xF00F


class TransMode(IntEnum):
    """Notification transmission modes."""

    SERVER_CYCLE = 3
    SERVER_ON_CHANGE = 4


class AdsState(IntEnum):
    """ADS device states."""

    INVALID = 0
    IDLE = 1
    RESET = 2
    INIT = 3
    START = 4
    RUN = 5
    STOP = 6
    SAVECFG = 7
    LOADCFG = 8
    POWERFAILURE = 9
    POWERGOOD = 10
    ERROR = 11
    SHUTDOWN = 12
    SUSPEND = 13
    RESUME = 14
    CONFIG = 15
    RECONFIG = 16
    STOPPING = 17
    INCOMPATIBLE = 18
    EXCEPTION = 19


ADS_ERROR_TARGET_PORT_NOT_FOUND = 0x0006
ADS_ERROR_MISSING_ROUTE = 0x0007
ADS_ERROR_SYMBOL_NOT_FOUND = 0x0710
ADS_ERROR_SYMBOL_VERSION_INVALID = 0x0711
ADS_ERROR_NOTIFY_HANDLE_INVALID = 0x0714

ADS_ERROR_TEXT: dict[int, str] = {
    0x0006: "target port not found, the ADS server may not be running",
    0x0007: "target machine not found, the ADS route may be missing",
    0x0700: "device error",
    0x0701: "service not supported",
    0x0702: "invalid index group",
    0x0703: "invalid index offset",
    0x0704: "reading or writing not permitted",
    0x0705: "parameter size not correct",
    0x0706: "invalid data values",
    0x0707: "device not ready",
    0x0708: "device busy",
    0x070A: "out of memory",
    0x070B: "invalid parameter values",
    0x070C: "not found",
    0x070D: "syntax error",
    0x070E: "objects do not match",
    0x070F: "object already exists",
    0x0710: "symbol not found",
    0x0711: "symbol version invalid",
    0x0712: "server is in an invalid state",
    0x0713: "transmission mode not supported",
    0x0714: "notification handle invalid",
    0x0715: "notification client not registered",
    0x0716: "no more notification handles",
    0x0719: "device timeout",
    0x071E: "request pending",
    0x071F: "request aborted",
    0x0721: "invalid array index",
    0x0722: "symbol not active",
    0x0723: "access denied",
    0x0745: "client timeout",
}
