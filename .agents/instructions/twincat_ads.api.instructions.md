---
name: "ADS client"
description: "Rules for the in-repo asyncio ADS client in api/"
applyTo: "custom_components/**/api/**/*.py"
paths:
  - "custom_components/**/api/**/*.py"
---

# ADS client

- `api/` is the own asyncio ADS client; never add pyads or another ADS library as a requirement.
- No Home Assistant imports in `api/`. Raise the exceptions from `api/exceptions.py`; the coordinator translates them.
- Read PLC data only through `protocol.Reader` (or a sub-reader) — never `struct.unpack` on unchecked slices. A
  malformed frame raises `AdsProtocolError`; the fuzz test in `tests/api/test_protocol.py` must keep passing.
- Constants and layouts come from `Beckhoff/ADS` (`AdsDef.h`, `AmsHeader.h`); cite the source when adding one.
- Never log payload bytes above debug level, and never log or store PLC credentials.

Source: docs/development/decisions/20261203-own-ads-client.md
