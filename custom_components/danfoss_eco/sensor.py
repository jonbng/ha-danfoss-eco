"""Sensors."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import override

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import PERCENTAGE, EntityCategory, UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import EcoConfigEntry, EcoCoordinator
from .entity import EcoEntity

PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class EcoSensorDescription(SensorEntityDescription):
    """Describes a sensor."""

    value: Callable[[EcoCoordinator], float | str | datetime | None]


SENSORS = (
    EcoSensorDescription(
        key="room_temperature",
        device_class=SensorDeviceClass.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        state_class=SensorStateClass.MEASUREMENT,
        value=lambda c: c.data.room_temperature,
    ),
    EcoSensorDescription(
        key="battery",
        device_class=SensorDeviceClass.BATTERY,
        entity_category=EntityCategory.DIAGNOSTIC,
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        value=lambda c: c.data.battery,
    ),
    EcoSensorDescription(
        key="home_temperature",
        translation_key="home_temperature",
        device_class=SensorDeviceClass.TEMPERATURE,
        entity_category=EntityCategory.DIAGNOSTIC,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        value=lambda c: c.data.home_temperature,
    ),
    EcoSensorDescription(
        key="away_temperature",
        translation_key="away_temperature",
        device_class=SensorDeviceClass.TEMPERATURE,
        entity_category=EntityCategory.DIAGNOSTIC,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        value=lambda c: c.data.away_temperature,
    ),
    EcoSensorDescription(
        key="vacation_start",
        translation_key="vacation_start",
        device_class=SensorDeviceClass.TIMESTAMP,
        entity_category=EntityCategory.DIAGNOSTIC,
        value=lambda c: c.data.settings.vacation_start,
    ),
    EcoSensorDescription(
        key="vacation_end",
        translation_key="vacation_end",
        device_class=SensorDeviceClass.TIMESTAMP,
        entity_category=EntityCategory.DIAGNOSTIC,
        value=lambda c: c.data.settings.vacation_end,
    ),
    EcoSensorDescription(
        key="last_contact",
        translation_key="last_contact",
        device_class=SensorDeviceClass.TIMESTAMP,
        entity_category=EntityCategory.DIAGNOSTIC,
        value=lambda c: c.last_contact,
    ),
    EcoSensorDescription(
        key="name",
        translation_key="device_name",
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        value=lambda c: c.data.name,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: EcoConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the sensors."""
    async_add_entities(EcoSensor(entry.runtime_data, item) for item in SENSORS)


class EcoSensor(EcoEntity, SensorEntity):
    """A value reported by the thermostat."""

    entity_description: EcoSensorDescription

    @property
    @override
    def native_value(self) -> float | str | datetime | None:
        return self.entity_description.value(self.coordinator)
