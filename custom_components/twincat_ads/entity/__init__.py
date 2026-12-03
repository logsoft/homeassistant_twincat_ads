"""
Entity package for twincat_ads.

Every platform entity inherits from (PlatformEntity, TwincatAdsValueEntity) and shows exactly one configured PLC
value. Values arrive through the coordinator's per-value listeners; writes go through the coordinator.
"""

from .base import TwincatAdsValueEntity

__all__ = ["TwincatAdsValueEntity"]
