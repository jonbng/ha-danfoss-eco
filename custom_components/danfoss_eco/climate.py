"""Climate entity."""

from __future__ import annotations

from typing import Any, override

from homeassistant.components.climate import (
    PRESET_AWAY,
    PRESET_NONE,
    ClimateEntity,
    ClimateEntityFeature,
    HVACMode,
)
from homeassistant.const import ATTR_TEMPERATURE, PRECISION_HALVES, UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import EcoConfigEntry, EcoCoordinator
from .entity import EcoEntity
from .protocol import Changes, ScheduleMode, TemperatureSetting

PARALLEL_UPDATES = 0

_HVAC_TO_MODE = {
    HVACMode.HEAT: ScheduleMode.MANUAL,
    HVACMode.AUTO: ScheduleMode.SCHEDULED,
}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: EcoConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the thermostat."""
    async_add_entities([EcoClimate(entry.runtime_data)])


class EcoClimate(EcoEntity, ClimateEntity):
    """The thermostat. There is no off mode and no heating status to report."""

    _attr_name = None
    _attr_hvac_modes = list(_HVAC_TO_MODE)
    _attr_native_temperature_unit = UnitOfTemperature.CELSIUS
    _attr_precision = PRECISION_HALVES
    _attr_preset_modes = [PRESET_NONE, PRESET_AWAY]
    _attr_supported_features = (
        ClimateEntityFeature.TARGET_TEMPERATURE | ClimateEntityFeature.PRESET_MODE
    )
    _attr_target_temperature_step = 0.5

    def __init__(self, coordinator: EcoCoordinator) -> None:
        """Initialize the entity."""
        super().__init__(coordinator)
        self._mode_before_away = ScheduleMode.MANUAL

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
        if self.state_data.settings.mode in (
            ScheduleMode.SCHEDULED,
            ScheduleMode.VACATION,
        ):
            return HVACMode.AUTO
        return HVACMode.HEAT

    @property
    @override
    def preset_mode(self) -> str:
        if self.state_data.settings.mode is ScheduleMode.VACATION:
            return PRESET_AWAY
        return PRESET_NONE

    @override
    async def async_set_temperature(self, **kwargs: Any) -> None:
        changes = Changes(set_point=kwargs.get(ATTR_TEMPERATURE))
        if (hvac_mode := kwargs.get("hvac_mode")) is not None:
            changes.mode = _HVAC_TO_MODE[hvac_mode]
        self.coordinator.async_change(changes)

    @override
    async def async_set_hvac_mode(self, hvac_mode: HVACMode) -> None:
        self.coordinator.async_change(Changes(mode=_HVAC_TO_MODE[hvac_mode]))

    @override
    async def async_set_preset_mode(self, preset_mode: str) -> None:
        current = self.state_data.settings.mode
        if preset_mode == PRESET_AWAY:
            if current in (ScheduleMode.MANUAL, ScheduleMode.SCHEDULED):
                self._mode_before_away = current
            self.coordinator.async_change(Changes(mode=ScheduleMode.VACATION))
        elif current is ScheduleMode.VACATION:
            self.coordinator.async_change(Changes(mode=self._mode_before_away))
