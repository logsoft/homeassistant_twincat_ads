"""
Runtime data types for twincat_ads.

Access pattern: entry.runtime_data.coordinator
"""

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry

    from .coordinator import TwincatAdsDataUpdateCoordinator


type TwincatAdsConfigEntry = ConfigEntry[TwincatAdsData]


@dataclass
class TwincatAdsData:
    """Runtime data stored on the config entry after a successful setup."""

    coordinator: TwincatAdsDataUpdateCoordinator
    device_id: str
