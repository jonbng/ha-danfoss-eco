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

from .coordinator import EcoConfigEntry, EcoCoordinator
from .entity import EcoEntity
from .protocol import ConfigBit, ErrorBit

PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class EcoBinarySensorDescription(BinarySensorEntityDescription):
    """Describes a binary sensor."""

    entity_category: EntityCategory | None = EntityCategory.DIAGNOSTIC
    value: Callable[[EcoCoordinator], bool]


BINARY_SENSORS = (
    EcoBinarySensorDescription(
        key="low_battery",
        device_class=BinarySensorDeviceClass.BATTERY,
        value=lambda c: c.battery_low,
    ),
    EcoBinarySensorDescription(
        key="valve_problem",
        translation_key="valve_problem",
        device_class=BinarySensorDeviceClass.PROBLEM,
        value=lambda c: c.data.has_error(ErrorBit.VALVE_DOES_NOT_CLOSE),
    ),
    EcoBinarySensorDescription(
        key="clock_problem",
        translation_key="clock_problem",
        device_class=BinarySensorDeviceClass.PROBLEM,
        value=lambda c: c.data.has_error(ErrorBit.INVALID_TIME),
    ),
    # Read-only on purpose: leaving mounting mode makes the motor run.
    EcoBinarySensorDescription(
        key="mounted",
        translation_key="mounted",
        value=lambda c: c.data.settings.flag(ConfigBit.MOUNTED),
    ),
    EcoBinarySensorDescription(
        key="calibrated",
        translation_key="calibrated",
        entity_registry_enabled_default=False,
        value=lambda c: c.data.settings.flag(ConfigBit.CALIBRATED),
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
        return self.entity_description.value(self.coordinator)
