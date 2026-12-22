# Architecture

| File | Role |
|---|---|
| `protocol.py` | Encryption, parsing and editing payloads. No I/O. |
| `client.py` | One Bluetooth session at a time: connect, PIN, work, disconnect. |
| `coordinator.py` | Polling, optimistic changes, saved state, repair issue. |
| `config_flow.py` | Discovery, pairing, manual key, reauthentication, options. |
| others | One file per entity platform. |

## Why the connection code looks the way it does

Measured on an Eco2 (firmware 2.08) in December 2026:

- Announcements come 2 to 80 seconds apart, and connecting needs one. Successful connections took
  5 to 39 seconds, and a full session under 2 seconds.
- `bleak-retry-connector` gives up after 20 seconds per attempt. When an attempt is cancelled just as the
  link comes up, the controller can keep a link the kernel does not know about (`Opcode 0x200e failed: -16`).
  The thermostat then shows a red light and is silent until the adapter is reset.
- Attempts that ran past a minute never recovered, so attempts last 45 seconds and are retried.

Therefore: one connection per task, long attempts, no overlap, and callers cannot cancel an attempt.
After a change the connection is kept for 30 seconds so that further changes go through right away.

## Protocol notes

- Values are XXTEA encrypted with every 32-bit word byte-swapped. Battery and device information are plain.
- The secret key characteristic only exists while the thermostat is in pairing mode, which it announces by
  setting bit 2 in the digit its Bluetooth name starts with.
- Settings are changed by reading them, editing the known bytes and writing them back in the same session.

## Tests

`python -m pytest`
