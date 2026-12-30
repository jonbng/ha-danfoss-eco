"""Climate entity."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime, time, timedelta
from typing import Any, override

from homeassistant.components.climate import (
    ATTR_HVAC_MODE,
    PRESET_AWAY,
    PRESET_NONE,
    ClimateEntity,
    ClimateEntityFeature,
    HVACMode,
)
from homeassistant.const import ATTR_TEMPERATURE, PRECISION_HALVES, UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from .const import DOMAIN
from .coordinator import EcoConfigEntry
from .entity import EcoEntity
from .protocol import Changes, Period, TemperatureSetting, encode_day

PARALLEL_UPDATES = 0

PRESET_PAUSE = "pause"

WEEKDAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")


async def async_setup_entry(
    hass: HomeAssistant,
    entry: EcoConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the thermostat."""
    async_add_entities([EcoClimate(entry.runtime_data)])


def _offset(value: time) -> timedelta:
    return timedelta(hours=value.hour, minutes=value.minute, seconds=value.second)


class EcoClimate(EcoEntity, ClimateEntity):
    """The thermostat.

    It has no off mode, and it does not tell whether the valve is open or an open
    window was detected, so neither is shown.
    """

    _attr_name = None
    _attr_translation_key = "thermostat"
    _attr_hvac_modes = [HVACMode.HEAT, HVACMode.AUTO]
    _attr_native_temperature_unit = UnitOfTemperature.CELSIUS
    _attr_precision = PRECISION_HALVES
    _attr_preset_modes = [PRESET_NONE, PRESET_AWAY, PRESET_PAUSE]
    _attr_supported_features = (
        ClimateEntityFeature.TARGET_TEMPERATURE | ClimateEntityFeature.PRESET_MODE
    )
    _attr_target_temperature_step = 0.5

    @property
    @override
    def native_current_temperature(self) -> float:
        return self.state_data.room_temperature

    @property
    @override
    def native_target_temperature(self) -> float:
        return self.state_data.set_point

    @property
    @override
    def min_temp(self) -> float:
        return self.state_data.settings.temperature(TemperatureSetting.MINIMUM)

    @property
    @override
    def max_temp(self) -> float:
        return self.state_data.settings.temperature(TemperatureSetting.MAXIMUM)

    @property
    @override
    def hvac_mode(self) -> HVACMode:
        return HVACMode.AUTO if self.state_data.settings.scheduled else HVACMode.HEAT

    @property
    @override
    def preset_mode(self) -> str:
        settings = self.state_data.settings
        if settings.on_vacation:
            return PRESET_AWAY
        return PRESET_PAUSE if settings.paused else PRESET_NONE

    @override
    async def async_set_temperature(self, **kwargs: Any) -> None:
        changes = Changes(set_point=kwargs.get(ATTR_TEMPERATURE))
        if (hvac_mode := kwargs.get(ATTR_HVAC_MODE)) is not None:
            changes.scheduled = hvac_mode == HVACMode.AUTO
        self.coordinator.async_change(changes)

    @override
    async def async_set_hvac_mode(self, hvac_mode: HVACMode) -> None:
        self.coordinator.async_change(Changes(scheduled=hvac_mode == HVACMode.AUTO))

    @override
    async def async_set_preset_mode(self, preset_mode: str) -> None:
        if preset_mode == PRESET_AWAY:
            changes = Changes(vacation=True)
        elif preset_mode == PRESET_PAUSE:
            changes = Changes(pause=True)
        else:
            changes = Changes(vacation=False, pause=False)
        self.coordinator.async_change(changes)

    # --- Actions ---

    async def async_set_schedule(
        self, days: Sequence[str], periods: Sequence[dict[str, time]]
    ) -> None:
        """Set the home periods of one or more weekdays."""
        parsed: list[Period] = []
        for period in periods:
            start, end = _offset(period["start"]), _offset(period["end"])
            # Midnight as an end means the end of the day.
            parsed.append((start, end or timedelta(days=1)))
        parsed.sort()
        try:
            encode_day(parsed)
        except ValueError as err:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="invalid_schedule",
                translation_placeholders={"error": str(err)},
            ) from err
        self.coordinator.async_change(
            Changes(days={WEEKDAYS.index(day): tuple(parsed) for day in days})
        )

    async def async_set_vacation(
        self, start: datetime, end: datetime, temperature: float | None = None
    ) -> None:
        """Plan a vacation."""
        start, end = dt_util.as_utc(start), dt_util.as_utc(end)
        if end <= start or end <= dt_util.utcnow():
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="invalid_vacation"
            )
        changes = Changes(vacation_dates=(start, end))
        if temperature is not None:
            changes.temperatures = {TemperatureSetting.VACATION: temperature}
        self.coordinator.async_change(changes)

    async def async_cancel_vacation(self) -> None:
        """End the current vacation or cancel the planned one."""
        self.coordinator.async_change(Changes(vacation=False, vacation_dates=()))
