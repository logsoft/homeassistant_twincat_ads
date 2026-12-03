---
id: 20261203-own-ads-client
status: accepted
rule: .agents/instructions/twincat_ads.api.instructions.md
---

# Write an own asyncio ADS client instead of using pyads

## Context

The integration talks ADS (AMS over TCP 48898) to TwinCAT PLCs. Beckhoff's open-source library `Beckhoff/ADS` is C++;
`pyads` wraps it through ctypes. On Home Assistant OS (Alpine, musl) only `pyads==3.4.0` has a wheel on the Home
Assistant wheel index — the version Home Assistant Core's `ads` integration pins. pyads is synchronous, delivers
notifications on a C thread, keeps router state process-wide (shared with Core's `ads` integration), and cannot
upload data types, so a browser built on it cannot expand structs.

## Decision

A small asyncio client in `api/` implementing the open protocol: framing, ReadDeviceInfo, ReadState, Read, Write,
ReadWrite, device notifications, symbol and data type upload. It follows `Beckhoff/ADS` (`AdsDef.h`, `AmsHeader.h`)
for constants and layouts, and Apache PLC4X's ADS spec for the data type entry, which Beckhoff's library lacks.

## Consequences

- No native code, no thread, no requirement pin to collide with Core; every parse is bounds-checked and fuzzed.
- The protocol is ours to maintain; the fake PLC in `tests/api/fake_plc.py` is the test oracle, and real-PLC testing
  is the developer's step before a release.
- Adding a route on the PLC (UDP 48899, sends the PLC password in clear) is deliberately not implemented; users add
  the route in TwinCAT.

## Considered options

**pyads 3.4.0** — less code, widely used. Rejected for the threading model, the global router state, the pin tied to
Core, and the missing data type upload.
