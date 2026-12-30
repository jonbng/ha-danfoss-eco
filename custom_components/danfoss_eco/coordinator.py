"""Polling and writing for one thermostat."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace
from datetime import datetime, timedelta
import logging
from typing import override

from homeassistant.components import bluetooth
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_ADDRESS
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.event import async_call_later, async_track_point_in_time
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import (
    DataUpdateCoordinator,
    UpdateFailed,
    UpdateFailedUnreachable,
)
from homeassistant.util import dt as dt_util

from .client import EcoClient, EcoConnectionError, EcoPinError
from .const import (
    CONF_PIN,
    CONF_POLL_INTERVAL,
    CONF_SECRET_KEY,
    DEFAULT_PIN,
    DEFAULT_POLL_MINUTES,
    DOMAIN,
    MAX_CLOCK_DRIFT_SECONDS,
    RETRY_MINUTES,
    WRITE_DEBOUNCE_SECONDS,
)
from .protocol import (
    Changes,
    ConfigBit,
    EcoKeyError,
    EcoProtocolError,
    EcoState,
    ErrorBit,
    is_battery_low,
    parse_state,
)

_LOGGER = logging.getLogger(__name__)

# A healthy thermostat advertises at least every couple of minutes.
SILENT_SECONDS = 10 * 60
FAILURES_BEFORE_ISSUE = 2
FAILURES_BEFORE_UNAVAILABLE = 3
CLOCK_RETRY_INTERVAL = timedelta(days=1)

type EcoConfigEntry = ConfigEntry[EcoCoordinator]


def _store(hass: HomeAssistant, address: str) -> Store[dict[str, str]]:
    key = f"{DOMAIN}.{address.replace(':', '').lower()}"
    return Store(hass, 1, key, private=True)


async def async_save_state(
    hass: HomeAssistant, address: str, raw: Mapping[str, bytes]
) -> None:
    """Save raw values so entities have data right after a restart."""
    await _store(hass, address).async_save({k: v.hex() for k, v in raw.items()})


async def async_remove_saved_state(hass: HomeAssistant, address: str) -> None:
    """Forget the saved values."""
    await _store(hass, address).async_remove()


class EcoCoordinator(DataUpdateCoordinator[EcoState]):
    """Owns the state of one thermostat.

    Changes show up in Home Assistant at once and are written in the background,
    because reaching the thermostat can take a minute.
    """

    config_entry: EcoConfigEntry

    def __init__(self, hass: HomeAssistant, entry: EcoConfigEntry) -> None:
        """Initialize the coordinator."""
        minutes = entry.options.get(CONF_POLL_INTERVAL, DEFAULT_POLL_MINUTES)
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=entry.title,
            update_interval=timedelta(minutes=minutes),
        )
        self._poll_interval = timedelta(minutes=minutes)
        self.address: str = entry.data[CONF_ADDRESS]
        self.last_contact: datetime | None = None
        self._key = bytes.fromhex(entry.data[CONF_SECRET_KEY])
        self._client = EcoClient(
            hass, self.address, entry.data.get(CONF_PIN, DEFAULT_PIN)
        )
        self._confirmed: EcoState | None = None
        self._queued = Changes()
        self._writing = Changes()
        self._write_running = False
        self._cancel_timer: CALLBACK_TYPE | None = None
        self._cancel_schedule: CALLBACK_TYPE | None = None
        self._failures = 0
        self._clock_set: datetime | None = None
        self._issue_id = f"unreachable_{self.address}"

    async def async_start(self) -> None:
        """Load the saved state, or wait for the thermostat if there is none."""
        entry = self.config_entry
        entry.async_on_unload(self._cancel_write_timer)
        entry.async_on_unload(self._cancel_schedule_timer)
        entry.async_on_unload(
            lambda: ir.async_delete_issue(self.hass, DOMAIN, self._issue_id)
        )
        saved = await _store(self.hass, self.address).async_load()
        if saved:
            try:
                raw = {uuid: bytes.fromhex(value) for uuid, value in saved.items()}
                self._confirmed = parse_state(raw, self._key)
            except (EcoProtocolError, ValueError):
                _LOGGER.debug("%s: ignoring unusable saved state", self.address)
        if self._confirmed is None:
            await self.async_config_entry_first_refresh()
            return
        self._follow_schedule()
        self.async_set_updated_data(self._confirmed)
        entry.async_create_background_task(
            self.hass, self.async_refresh(), f"{DOMAIN} first refresh {self.address}"
        )

    async def async_close(self) -> None:
        """Disconnect if a connection is still being kept."""
        await self._client.async_close()

    @override
    async def _async_update_data(self) -> EcoState:
        try:
            state, raw = await self._client.async_read(self._key)
        except EcoKeyError as err:
            raise ConfigEntryAuthFailed("The secret key does not match") from err
        except EcoPinError as err:
            raise ConfigEntryAuthFailed("The PIN does not match") from err
        except EcoProtocolError as err:
            raise UpdateFailed(str(err)) from err
        except EcoConnectionError as err:
            self._on_failure()
            if self._confirmed and self._failures < FAILURES_BEFORE_UNAVAILABLE:
                # A sleepy device misses a read now and then. "Last contact"
                # shows how old the values are.
                return self._with_pending(self._confirmed)
            raise UpdateFailedUnreachable(str(err)) from err
        await self._on_success(state, raw)
        self._check_clock(state)
        return self._with_pending(state)

    @callback
    def _check_clock(self, state: EcoState) -> None:
        """Set the clock like the Danfoss app does, the schedule depends on it.

        The thermostat wants UTC and adds the offset itself, and summer time too if
        that option is on. The offset must then be the one for winter.
        """
        now = dt_util.now()
        offset = now.utcoffset() or timedelta()
        if state.settings.flag(ConfigBit.DAYLIGHT_SAVING):
            offset -= now.dst() or timedelta()
        lost = state.has_error(ErrorBit.INVALID_TIME)
        if (
            not lost
            and state.clock is not None
            and abs((now - state.clock).total_seconds()) <= MAX_CLOCK_DRIFT_SECONDS
            and state.utc_offset == offset
        ):
            return
        if self._clock_set and now - self._clock_set < CLOCK_RETRY_INTERVAL:
            return
        _LOGGER.debug("%s: setting the clock, it was %s", self.name, state.clock)
        self._clock_set = now
        self.async_change(Changes(clock=(now, offset), clear_clock_error=lost))

    @property
    def battery_low(self) -> bool:
        """Return whether the thermostat warns about its battery."""
        seen = bluetooth.async_last_service_info(self.hass, self.address, True)
        return (
            self.data.has_error(ErrorBit.LOW_BATTERY)
            or self.data.has_error(ErrorBit.VERY_LOW_BATTERY)
            or (seen is not None and is_battery_low(seen.name))
        )

    # --- Writing ---

    @callback
    def async_change(self, changes: Changes) -> None:
        """Show changes right away and write them shortly after."""
        self._queued = self._queued.merge(changes)
        if self._confirmed is not None:
            self.data = self._with_pending(self._confirmed)
            self.async_update_listeners()
        self._cancel_write_timer()
        if not self._write_running:
            self._cancel_timer = async_call_later(
                self.hass, WRITE_DEBOUNCE_SECONDS, self._start_write
            )

    @callback
    def _cancel_write_timer(self) -> None:
        if self._cancel_timer:
            self._cancel_timer()
            self._cancel_timer = None

    @callback
    def _start_write(self, _now: datetime) -> None:
        self._cancel_timer = None
        self._write_running = True
        self.config_entry.async_create_background_task(
            self.hass, self._async_write_queued(), f"{DOMAIN} write {self.address}"
        )

    async def _async_write_queued(self) -> None:
        try:
            while self._queued:
                self._writing, self._queued = self._queued, Changes()
                try:
                    state, raw = await self._client.async_write(
                        self._key, self._writing
                    )
                except (EcoConnectionError, EcoPinError, EcoProtocolError) as err:
                    _LOGGER.error("%s: change was not saved: %s", self.name, err)
                    if isinstance(err, EcoConnectionError):
                        self._on_failure()
                    self._writing = Changes()
                    # Drop back to what the thermostat last told us.
                    if self._confirmed is not None:
                        self.data = self._with_pending(self._confirmed)
                        self.async_update_listeners()
                    continue
                self._writing = Changes()
                await self._on_success(state, raw)
                self.async_set_updated_data(self._with_pending(state))
        finally:
            self._writing = Changes()
            self._write_running = False

    def _with_pending(self, state: EcoState) -> EcoState:
        return self._writing.merge(self._queued).apply(state)

    # --- Schedule ---

    @callback
    def _cancel_schedule_timer(self) -> None:
        if self._cancel_schedule:
            self._cancel_schedule()
            self._cancel_schedule = None

    @callback
    def _follow_schedule(self) -> None:
        """Wait for the thermostat to change the temperature by itself.

        That happens at known times, so there is no need to connect to see it.
        """
        self._cancel_schedule_timer()
        state = self._confirmed
        if state is None or not state.follows_schedule:
            return
        if change := state.next_schedule_change(dt_util.now()):
            self._cancel_schedule = async_track_point_in_time(
                self.hass, self._schedule_changed, change
            )

    @callback
    def _schedule_changed(self, now: datetime) -> None:
        self._cancel_schedule = None
        if self._confirmed is None:
            return
        temperature = self._confirmed.scheduled_temperature(dt_util.as_local(now))
        self._confirmed = replace(self._confirmed, set_point=temperature)
        self.data = self._with_pending(self._confirmed)
        self.async_update_listeners()
        self._follow_schedule()

    # --- Health ---

    async def _on_success(self, state: EcoState, raw: dict[str, bytes]) -> None:
        self._confirmed = state
        self._follow_schedule()
        self._failures = 0
        self.update_interval = self._poll_interval
        self.last_contact = dt_util.utcnow()
        ir.async_delete_issue(self.hass, DOMAIN, self._issue_id)
        await async_save_state(self.hass, self.address, raw)

    @callback
    def _on_failure(self) -> None:
        """Explain a thermostat that has gone completely silent."""
        self._failures += 1
        self.update_interval = min(
            self._poll_interval, timedelta(minutes=RETRY_MINUTES)
        )
        seen = bluetooth.async_last_service_info(self.hass, self.address, True)
        silent = seen is None or self.hass.loop.time() - seen.time > SILENT_SECONDS
        if self._failures >= FAILURES_BEFORE_ISSUE and silent:
            ir.async_create_issue(
                self.hass,
                DOMAIN,
                self._issue_id,
                is_fixable=False,
                severity=ir.IssueSeverity.WARNING,
                translation_key="unreachable",
                translation_placeholders={"name": self.name},
            )
