"""Problems reported by the thermostat."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import override

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
    BinarySensorEntityDescription,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import EcoConfigEntry
from .entity import EcoEntity
from .protocol import ConfigBit, EcoState, ErrorBit

PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class EcoBinarySensorDescription(BinarySensorEntityDescription):
    """Describes a binary sensor."""

    entity_category: EntityCategory | None = EntityCategory.DIAGNOSTIC
    value: Callable[[EcoState], bool]


BINARY_SENSORS = (
    EcoBinarySensorDescription(
        key="low_battery",
        device_class=BinarySensorDeviceClass.BATTERY,
        value=lambda s: (
            s.has_error(ErrorBit.LOW_BATTERY) or s.has_error(ErrorBit.VERY_LOW_BATTERY)
        ),
    ),
    EcoBinarySensorDescription(
        key="valve_problem",
        translation_key="valve_problem",
        device_class=BinarySensorDeviceClass.PROBLEM,
        value=lambda s: s.has_error(ErrorBit.VALVE_DOES_NOT_CLOSE),
    ),
    EcoBinarySensorDescription(
        key="clock_problem",
        translation_key="clock_problem",
        device_class=BinarySensorDeviceClass.PROBLEM,
        value=lambda s: s.has_error(ErrorBit.INVALID_TIME),
    ),
    EcoBinarySensorDescription(
        key="valve_installed",
        translation_key="valve_installed",
        entity_registry_enabled_default=False,
        value=lambda s: s.settings.flag(ConfigBit.VALVE_INSTALLED),
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: EcoConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the binary sensors."""
    async_add_entities(
        EcoBinarySensor(entry.runtime_data, item) for item in BINARY_SENSORS
    )


class EcoBinarySensor(EcoEntity, BinarySensorEntity):
    """A status bit of the thermostat."""

    entity_description: EcoBinarySensorDescription

    @property
    @override
    def is_on(self) -> bool:
        return self.entity_description.value(self.state_data)
