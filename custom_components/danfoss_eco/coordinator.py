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
from homeassistant.helpers.event import async_call_later
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import (
    DataUpdateCoordinator,
    UpdateFailed,
    UpdateFailedUnreachable,
)
from homeassistant.util import dt as dt_util

from .client import EcoClient, EcoConnectionError
from .const import (
    CONF_PIN,
    CONF_POLL_INTERVAL,
    CONF_SECRET_KEY,
    DEFAULT_PIN,
    DEFAULT_POLL_MINUTES,
    DOMAIN,
    WRITE_DEBOUNCE_SECONDS,
)
from .protocol import Changes, EcoKeyError, EcoProtocolError, EcoState, parse_state

_LOGGER = logging.getLogger(__name__)

# A healthy thermostat advertises at least every couple of minutes.
SILENT_SECONDS = 10 * 60
FAILURES_BEFORE_ISSUE = 2
FAILURES_BEFORE_UNAVAILABLE = 3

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
        self._failures = 0
        self._issue_id = f"unreachable_{self.address}"

    async def async_start(self) -> None:
        """Load the saved state, or wait for the thermostat if there is none."""
        entry = self.config_entry
        entry.async_on_unload(self._cancel_write_timer)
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
        return self._with_pending(state)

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
                except (EcoConnectionError, EcoProtocolError) as err:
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
        pending = self._writing.merge(self._queued)
        return replace(
            state,
            settings=pending.apply_to_settings(state.settings),
            set_point=state.set_point
            if pending.set_point is None
            else pending.set_point,
        )

    # --- Health ---

    async def _on_success(self, state: EcoState, raw: dict[str, bytes]) -> None:
        self._confirmed = state
        self._failures = 0
        self.last_contact = dt_util.utcnow()
        ir.async_delete_issue(self.hass, DOMAIN, self._issue_id)
        await async_save_state(self.hass, self.address, raw)

    @callback
    def _on_failure(self) -> None:
        """Explain a thermostat that has gone completely silent."""
        self._failures += 1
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
