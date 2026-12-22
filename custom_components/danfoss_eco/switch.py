"""Device options that are on or off."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, override

from homeassistant.components.switch import SwitchEntity, SwitchEntityDescription
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import EcoConfigEntry
from .entity import EcoEntity
from .protocol import Changes, ConfigBit

PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class EcoSwitchDescription(SwitchEntityDescription):
    """Describes a switch."""

    entity_category: EntityCategory | None = EntityCategory.CONFIG
    bit: ConfigBit


# Options that depend on how the thermostat is mounted are off by default.
SWITCHES = (
    EcoSwitchDescription(
        key="child_lock", translation_key="child_lock", bit=ConfigBit.CHILD_LOCK
    ),
    EcoSwitchDescription(
        key="adaptive_learning",
        translation_key="adaptive_learning",
        bit=ConfigBit.ADAPTIVE_LEARNING,
    ),
    EcoSwitchDescription(
        key="display_flip", translation_key="display_flip", bit=ConfigBit.DISPLAY_FLIP
    ),
    EcoSwitchDescription(
        key="vertical_installation",
        translation_key="vertical_installation",
        entity_registry_enabled_default=False,
        bit=ConfigBit.VERTICAL_INSTALLATION,
    ),
    EcoSwitchDescription(
        key="slow_regulation",
        translation_key="slow_regulation",
        entity_registry_enabled_default=False,
        bit=ConfigBit.SLOW_REGULATION,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: EcoConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the switches."""
    async_add_entities(EcoSwitch(entry.runtime_data, item) for item in SWITCHES)


class EcoSwitch(EcoEntity, SwitchEntity):
    """A device option."""

    entity_description: EcoSwitchDescription

    @property
    @override
    def is_on(self) -> bool:
        return self.state_data.settings.flag(self.entity_description.bit)

    @override
    async def async_turn_on(self, **kwargs: Any) -> None:
        self.coordinator.async_change(
            Changes(flags={self.entity_description.bit: True})
        )

    @override
    async def async_turn_off(self, **kwargs: Any) -> None:
        self.coordinator.async_change(
            Changes(flags={self.entity_description.bit: False})
        )
