"""Device options with two named choices."""

from __future__ import annotations

from dataclasses import dataclass
from typing import override

from homeassistant.components.select import SelectEntity, SelectEntityDescription
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import EcoConfigEntry
from .entity import EcoEntity
from .protocol import Changes, ConfigBit

PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class EcoSelectDescription(SelectEntityDescription):
    """Describes a select. The options are for a bit that is off and on."""

    bit: ConfigBit


SELECTS = (
    EcoSelectDescription(
        key="heat_control",
        translation_key="heat_control",
        entity_category=EntityCategory.CONFIG,
        options=["quick", "moderate"],
        bit=ConfigBit.MODERATE_HEATING,
    ),
    EcoSelectDescription(
        key="display_rotation",
        translation_key="display_rotation",
        entity_category=EntityCategory.CONFIG,
        options=["horizontal", "vertical"],
        bit=ConfigBit.VERTICAL_DISPLAY,
    ),
    EcoSelectDescription(
        key="thermostat_orientation",
        translation_key="thermostat_orientation",
        entity_category=EntityCategory.CONFIG,
        entity_registry_enabled_default=False,
        options=["horizontal", "vertical"],
        bit=ConfigBit.VERTICAL_THERMOSTAT,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: EcoConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the selects."""
    async_add_entities(EcoSelect(entry.runtime_data, item) for item in SELECTS)


class EcoSelect(EcoEntity, SelectEntity):
    """A device option with two choices."""

    entity_description: EcoSelectDescription

    @property
    @override
    def current_option(self) -> str:
        description = self.entity_description
        assert description.options is not None
        return description.options[self.state_data.settings.flag(description.bit)]

    @override
    async def async_select_option(self, option: str) -> None:
        description = self.entity_description
        assert description.options is not None
        on = bool(description.options.index(option))
        self.coordinator.async_change(Changes(flags={description.bit: on}))
