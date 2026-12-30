# How it works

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

Therefore: one connection per task, long attempts, no overlap on the same adapter or proxy, and callers cannot cancel an attempt.
After a change the connection is kept for 10 seconds so that further changes go through right away.

## Protocol notes

- Values are XXTEA encrypted with every 32-bit word byte-swapped. Battery and device information are plain.
- Danfoss' specification (AM537459627139en) is the reference. Error bits are not in it.
- The mode byte is a set of bits: 1 is schedule, 2 is vacation. 4 is pause,
  which the specification calls reserved. Vacation and pause keep the schedule bit to return to.
- The secret key characteristic only exists in pairing mode. The remembered list of characteristics can
  therefore be outdated: when one is missing the cache is cleared.
- The clock is UTC. The thermostat adds the offset itself, and summer time if that option is on, so the
  offset must be the one for winter.
- The unset clock error stays after the clock is set, and blocks schedule mode. It is cleared by writing the
  error word back without that bit.
- Settings are changed by reading them, editing the known bytes and writing them back in the same session.

## Tests

`python -m pytest`
