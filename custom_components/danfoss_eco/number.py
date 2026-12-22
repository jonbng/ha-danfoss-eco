"""Configurable temperatures."""

from __future__ import annotations

from dataclasses import dataclass
from typing import override

from homeassistant.components.number import (
    NumberDeviceClass,
    NumberEntity,
    NumberEntityDescription,
)
from homeassistant.const import EntityCategory, UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import EcoConfigEntry
from .entity import EcoEntity
from .protocol import Changes, TemperatureSetting

PARALLEL_UPDATES = 0

# The range the thermostat itself is specified for.
LOWEST = 6.0
HIGHEST = 28.0


@dataclass(frozen=True, kw_only=True)
class EcoNumberDescription(NumberEntityDescription):
    """Describes a configurable temperature."""

    setting: TemperatureSetting


NUMBERS = tuple(
    EcoNumberDescription(
        key=key,
        translation_key=key,
        device_class=NumberDeviceClass.TEMPERATURE,
        entity_category=EntityCategory.CONFIG,
        native_step=0.5,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        setting=setting,
    )
    for key, setting in (
        ("minimum_temperature", TemperatureSetting.MINIMUM),
        ("maximum_temperature", TemperatureSetting.MAXIMUM),
        ("frost_protection_temperature", TemperatureSetting.FROST_PROTECTION),
        ("vacation_temperature", TemperatureSetting.VACATION),
    )
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: EcoConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the numbers."""
    async_add_entities(EcoNumber(entry.runtime_data, item) for item in NUMBERS)


class EcoNumber(EcoEntity, NumberEntity):
    """A temperature stored in the thermostat's settings."""

    entity_description: EcoNumberDescription

    @property
    @override
    def native_value(self) -> float:
        return self.state_data.settings.temperature(self.entity_description.setting)

    @property
    @override
    def native_min_value(self) -> float:
        if self.entity_description.setting is TemperatureSetting.MAXIMUM:
            # Keep the limits apart.
            minimum = self.state_data.settings.temperature(TemperatureSetting.MINIMUM)
            return max(LOWEST, minimum + 0.5)
        return LOWEST

    @property
    @override
    def native_max_value(self) -> float:
        if self.entity_description.setting is TemperatureSetting.MINIMUM:
            maximum = self.state_data.settings.temperature(TemperatureSetting.MAXIMUM)
            return min(HIGHEST, maximum - 0.5)
        return HIGHEST

    @override
    async def async_set_native_value(self, value: float) -> None:
        self.coordinator.async_change(
            Changes(temperatures={self.entity_description.setting: value})
        )
