"""Constants for twincat_ads."""

from datetime import timedelta
from logging import Logger, getLogger

LOGGER: Logger = getLogger(__package__)

DOMAIN = "twincat_ads"
MANUFACTURER = "Beckhoff"

CONF_AMS_NET_ID = "ams_net_id"
CONF_AMS_PORT = "ams_port"
CONF_LOCAL_NET_ID = "local_net_id"

OPT_VALUES = "values"
CONF_PATH = "path"
CONF_PLC_TYPE = "plc_type"
CONF_READ_ONLY = "read_only"
CONF_PLATFORM = "platform"
CONF_CYCLE_MS = "cycle_ms"
CONF_SCALE = "scale"
CONF_OFFSET = "offset"
CONF_STATE_CLASS = "state_class"
CONF_MIN = "min"
CONF_MAX = "max"
CONF_STEP = "step"

DEFAULT_TCP_PORT = 48898
DEFAULT_AMS_PORT = 851
HEALTH_CHECK_INTERVAL = timedelta(seconds=30)
DEFAULT_CYCLE_MS = 500
MIN_CYCLE_MS = 50
MAX_CYCLE_MS = 3_600_000
RECONNECT_DELAY = 5
MAX_VALUES = 500
SEARCH_LIMIT = 200
