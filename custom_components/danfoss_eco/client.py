"""Bluetooth connection to a Danfoss Eco.

The thermostat sleeps and only advertises every now and then, sometimes more than
a minute apart, so a connection attempt has to wait for the next advertisement.
Giving up too early is worse than slow: an attempt cancelled at the wrong moment
can leave the Bluetooth controller holding a link that Linux no longer knows
about. The thermostat then stays connected to nothing and goes silent.

So: attempts are long, never overlap, are never cancelled by callers, and each
connection does everything there is to do. After a change the connection is kept
for a moment, so that further changes do not have to wait for the thermostat again.
"""

from __future__ import annotations

import asyncio
from collections import defaultdict
from collections.abc import Awaitable, Callable
import logging
from typing import TYPE_CHECKING, Any

from bleak.exc import BleakCharacteristicNotFoundError, BleakError
import bleak_retry_connector
from bleak_retry_connector import establish_connection
from homeassistant.components import bluetooth
from homeassistant.core import HomeAssistant
from homeassistant.util.hass_dict import HassKey

from .protocol import (
    KEY_LENGTH,
    PLAIN_UUIDS,
    SCHEDULE_UUIDS,
    STATE_UUIDS,
    UUID_BATTERY,
    UUID_ERRORS,
    UUID_PIN,
    UUID_SECRET_KEY,
    UUID_SETTINGS,
    UUID_TEMPERATURE,
    Changes,
    EcoState,
    decrypt_checked,
    encode_pin,
    encrypt,
    is_pin_required,
    parse_state,
)

if TYPE_CHECKING:
    from bleak import BleakClient

_LOGGER = logging.getLogger(__name__)

# Measured: connections that worked took up to 39 seconds, slower ones never did.
# Must stay below the 60 seconds after which bleak-retry-connector cancels.
ATTEMPT_TIMEOUT = 45.0
ATTEMPTS = 3
RETRY_DELAY = 3.0
GATT_TIMEOUT = 30.0
# Right after a restart nothing was heard yet, and announcements can be far apart.
SEEN_TIMEOUT = 300
_CONNECT_LOCKS: HassKey[defaultdict[str, asyncio.Lock]] = HassKey(
    "danfoss_eco_connect_locks"
)
# Being connected costs battery, so only bridge the time between two taps.
LINGER_SECONDS = 10.0


class EcoConnectionError(Exception):
    """The thermostat could not be reached."""


class EcoNotSeenError(EcoConnectionError):
    """No adapter or proxy heard the thermostat."""


class EcoPinError(Exception):
    """The thermostat did not accept the PIN."""


class EcoNotPairingError(Exception):
    """The secret key is not available because pairing mode is off."""


def _patient_client_class() -> type[BleakClient]:
    """Return a client that waits longer than the connector's fixed 20 seconds.

    Built on use because Home Assistant swaps in its own client class at startup.
    """

    class PatientClient(bleak_retry_connector.BleakClientWithServiceCache):
        async def connect(self, **kwargs: Any) -> None:
            kwargs["timeout"] = ATTEMPT_TIMEOUT
            await super().connect(**kwargs)

    return PatientClient


class EcoClient:
    """Runs one short session at a time against a thermostat."""

    def __init__(self, hass: HomeAssistant, address: str, pin: int) -> None:
        """Initialize the client."""
        self._hass = hass
        self._address = address
        self._pin = pin
        self._lock = asyncio.Lock()
        self._plain: dict[str, bytes] = {}
        self._held: BleakClient | None = None
        self._held_until = 0.0

    async def async_read(self, key: bytes) -> tuple[EcoState, dict[str, bytes]]:
        """Read the full state. Also returns the raw values."""
        return await self._run(lambda client: self._read_state(client, key))

    async def async_write(
        self, key: bytes, changes: Changes
    ) -> tuple[EcoState, dict[str, bytes]]:
        """Write changes and read the resulting state in the same connection."""

        async def session(client: BleakClient) -> tuple[EcoState, dict[str, bytes]]:
            # Edit what is on the device now, not what we read half an hour ago.
            current = {
                uuid: decrypt_checked(uuid, await _read(client, uuid), key)
                for uuid in (
                    UUID_SETTINGS,
                    UUID_TEMPERATURE,
                    *(SCHEDULE_UUIDS if changes.touches_schedule else ()),
                    *((UUID_ERRORS,) if changes.clear_clock_error else ()),
                )
            }
            for uuid, payload in changes.payloads(current).items():
                await _write(client, uuid, encrypt(payload, key))
            return await self._read_state(client, key)

        return await self._run(session, linger=True)

    async def async_pair(self) -> tuple[bytes, EcoState, dict[str, bytes]]:
        """Fetch the secret key, and the state, while in pairing mode."""

        async def session(
            client: BleakClient,
        ) -> tuple[bytes, EcoState, dict[str, bytes]]:
            if client.services.get_characteristic(UUID_SECRET_KEY) is None:
                # Possibly a remembered table from outside pairing mode.
                await client.clear_cache()
                raise EcoNotPairingError
            key = (await _read(client, UUID_SECRET_KEY))[:KEY_LENGTH]
            if len(key) != KEY_LENGTH or not any(key):
                raise EcoNotPairingError
            return key, *await self._read_state(client, key)

        return await self._run(session)

    async def async_close(self) -> None:
        """Drop a connection that is being kept."""
        self._held_until = 0.0
        await self._release()

    async def _run[T](
        self, session: Callable[[BleakClient], Awaitable[T]], *, linger: bool = False
    ) -> T:
        """Run a session to completion, even if the caller stops waiting."""
        task = self._hass.async_create_background_task(
            self._locked(session, linger), f"danfoss_eco {self._address}"
        )
        task.add_done_callback(_consume_exception)
        return await asyncio.shield(task)

    async def _locked[T](
        self, session: Callable[[BleakClient], Awaitable[T]], linger: bool
    ) -> T:
        async with self._lock:
            error: Exception | None = None
            if self._held is None:
                await self._wait_until_seen()
            for attempt in range(1, ATTEMPTS + 1):
                if attempt > 1:
                    await asyncio.sleep(RETRY_DELAY)
                try:
                    return await self._attempt(session, linger)
                except (BleakError, TimeoutError, EcoConnectionError) as err:
                    error = err
                    _LOGGER.debug(
                        "%s: attempt %d of %d failed: %s: %s",
                        self._address,
                        attempt,
                        ATTEMPTS,
                        type(err).__name__,
                        err,
                    )
            raise EcoConnectionError(
                f"No connection after {ATTEMPTS} attempts: {error or 'timed out'}"
            ) from error

    async def _attempt[T](
        self, session: Callable[[BleakClient], Awaitable[T]], linger: bool
    ) -> T:
        client, self._held = self._held, None
        if client is not None and not client.is_connected:
            client = None
        reused = client is not None
        if client is None:
            client = await self._connect()
        keep = False
        try:
            async with asyncio.timeout(GATT_TIMEOUT):
                if not reused:
                    await self._unlock(client)
                result = await session(client)
            keep = linger or reused
            return result
        except BleakCharacteristicNotFoundError:
            # The list of characteristics is remembered between connections, and it
            # is different in pairing mode. Forget it, or every retry fails too.
            await client.clear_cache()
            raise
        finally:
            if keep:
                self._hold(client, extend=linger)
            else:
                await self._disconnect(client)

    async def _unlock(self, client: BleakClient) -> None:
        try:
            await _write(client, UUID_PIN, encode_pin(self._pin))
        except BleakError as err:
            seen = bluetooth.async_last_service_info(self._hass, self._address, True)
            if client.is_connected and seen and is_pin_required(seen.name):
                raise EcoPinError from err
            raise

    async def _read_state(
        self, client: BleakClient, key: bytes
    ) -> tuple[EcoState, dict[str, bytes]]:
        # Model and versions do not change, so read them once to save battery.
        known = {k: v for k, v in self._plain.items() if k != UUID_BATTERY}
        raw = known | {
            uuid: await _read(client, uuid) for uuid in STATE_UUIDS if uuid not in known
        }
        self._plain = {uuid: raw[uuid] for uuid in PLAIN_UUIDS}
        return parse_state(raw, key), raw

    async def _wait_until_seen(self) -> None:
        if bluetooth.async_ble_device_from_address(
            self._hass, self._address, connectable=True
        ):
            return
        try:
            await bluetooth.async_process_advertisements(
                self._hass,
                lambda _: True,
                {"address": self._address, "connectable": True},
                bluetooth.BluetoothScanningMode.PASSIVE,
                SEEN_TIMEOUT,
            )
        except TimeoutError as err:
            raise EcoNotSeenError(
                "Not heard by any Bluetooth adapter or proxy"
            ) from err

    async def _connect(self) -> BleakClient:
        # Look the device up every time, the best adapter or proxy may change.
        device = bluetooth.async_ble_device_from_address(
            self._hass, self._address, connectable=True
        )
        if device is None:
            raise EcoNotSeenError("Not heard by any Bluetooth adapter or proxy")
        # An adapter or proxy connects to one device at a time. Thermostats that
        # were polled together would otherwise use up each other's time.
        locks = self._hass.data.setdefault(_CONNECT_LOCKS, defaultdict(asyncio.Lock))
        seen = bluetooth.async_last_service_info(self._hass, self._address, True)
        async with locks[seen.source if seen else ""]:
            return await establish_connection(
                _patient_client_class(), device, self._address, max_attempts=1
            )

    def _hold(self, client: BleakClient, *, extend: bool) -> None:
        self._held = client
        if extend:
            self._held_until = self._hass.loop.time() + LINGER_SECONDS
            self._hass.async_create_background_task(
                self._release_later(), f"danfoss_eco linger {self._address}"
            )

    async def _release_later(self) -> None:
        await asyncio.sleep(LINGER_SECONDS)
        await self._release()

    async def _release(self) -> None:
        """Disconnect unless a newer change extended the connection."""
        async with self._lock:
            if self._held is None or self._hass.loop.time() < self._held_until:
                return
            client, self._held = self._held, None
            await self._disconnect(client)

    async def _disconnect(self, client: BleakClient) -> None:
        try:
            await client.disconnect()
        except (BleakError, TimeoutError) as err:
            _LOGGER.debug("%s: disconnecting failed: %s", self._address, err)


def _consume_exception(task: asyncio.Task[Any]) -> None:
    """Keep asyncio quiet when nobody is left waiting for the result."""
    if not task.cancelled():
        task.exception()


async def _read(client: BleakClient, uuid: str) -> bytes:
    return bytes(await client.read_gatt_char(uuid))


async def _write(client: BleakClient, uuid: str, value: bytes) -> None:
    await client.write_gatt_char(uuid, value, response=True)
