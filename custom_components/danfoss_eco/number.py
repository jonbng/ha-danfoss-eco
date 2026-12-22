"""Configurable temperatures."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, override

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
from .protocol import (
    HIGHEST_TEMPERATURE,
    LOWEST_TEMPERATURE,
    Changes,
    EcoState,
    TemperatureSetting,
)

PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class EcoNumberDescription(NumberEntityDescription):
    """Describes a configurable temperature."""

    value: Callable[[EcoState], float]
    change: Callable[[float], Changes]
    lowest: Callable[[EcoState], float] = lambda _: LOWEST_TEMPERATURE
    highest: Callable[[EcoState], float] = lambda _: HIGHEST_TEMPERATURE


def _setting(which: TemperatureSetting) -> dict[str, Any]:
    return {
        "value": lambda state: state.settings.temperature(which),
        "change": lambda value: Changes(temperatures={which: value}),
    }


def _describe(key: str, **kwargs: Any) -> EcoNumberDescription:
    return EcoNumberDescription(
        key=key,
        translation_key=key,
        device_class=NumberDeviceClass.TEMPERATURE,
        entity_category=EntityCategory.CONFIG,
        native_step=0.5,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        **kwargs,
    )


# Ranges are the ones in Danfoss' specification.
NUMBERS = (
    _describe(
        "home_temperature",
        value=lambda state: state.home_temperature,
        change=lambda value: Changes(home_temperature=value),
    ),
    _describe(
        "away_temperature",
        value=lambda state: state.away_temperature,
        change=lambda value: Changes(away_temperature=value),
    ),
    _describe("vacation_temperature", **_setting(TemperatureSetting.VACATION)),
    _describe(
        "minimum_temperature",
        highest=lambda s: s.settings.temperature(TemperatureSetting.MAXIMUM),
        **_setting(TemperatureSetting.MINIMUM),
    ),
    _describe(
        "maximum_temperature",
        lowest=lambda s: s.settings.temperature(TemperatureSetting.MINIMUM),
        **_setting(TemperatureSetting.MAXIMUM),
    ),
    _describe(
        "frost_protection_temperature",
        lowest=lambda _: 4.0,
        highest=lambda _: 10.0,
        **_setting(TemperatureSetting.FROST_PROTECTION),
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: EcoConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the numbers."""
    async_add_entities(EcoNumber(entry.runtime_data, item) for item in NUMBERS)


class EcoNumber(EcoEntity, NumberEntity):
    """A temperature stored in the thermostat."""

    entity_description: EcoNumberDescription

    @property
    @override
    def native_value(self) -> float:
        return self.entity_description.value(self.state_data)

    @property
    @override
    def native_min_value(self) -> float:
        return self.entity_description.lowest(self.state_data)

    @property
    @override
    def native_max_value(self) -> float:
        return self.entity_description.highest(self.state_data)

    @override
    async def async_set_native_value(self, value: float) -> None:
        self.coordinator.async_change(self.entity_description.change(value))
