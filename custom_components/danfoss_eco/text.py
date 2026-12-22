"""The name stored in the thermostat."""

from __future__ import annotations

from typing import override

from homeassistant.components.text import TextEntity, TextEntityDescription
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import DOMAIN
from .coordinator import EcoConfigEntry
from .entity import EcoEntity
from .protocol import MAX_NAME_BYTES, Changes, encode_name

PARALLEL_UPDATES = 0

NAME = TextEntityDescription(
    key="name",
    translation_key="device_name",
    entity_category=EntityCategory.CONFIG,
    entity_registry_enabled_default=False,
    native_min=1,
    native_max=MAX_NAME_BYTES,
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: EcoConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the name."""
    async_add_entities([EcoName(entry.runtime_data, NAME)])


class EcoName(EcoEntity, TextEntity):
    """The name the Danfoss app shows."""

    @property
    @override
    def native_value(self) -> str:
        return self.state_data.name

    @override
    async def async_set_value(self, value: str) -> None:
        try:
            encode_name(value)
        except ValueError as err:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="invalid_name",
                translation_placeholders={"max": str(MAX_NAME_BYTES)},
            ) from err
        self.coordinator.async_change(Changes(name=value))
