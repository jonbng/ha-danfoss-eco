"""Buttons."""

from __future__ import annotations

from typing import override

from homeassistant.components.button import ButtonEntity, ButtonEntityDescription
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from .coordinator import EcoConfigEntry
from .entity import EcoEntity
from .protocol import Changes

PARALLEL_UPDATES = 0

REFRESH = ButtonEntityDescription(
    key="refresh", translation_key="refresh", entity_category=EntityCategory.DIAGNOSTIC
)
SYNC_CLOCK = ButtonEntityDescription(
    key="sync_clock",
    translation_key="sync_clock",
    entity_category=EntityCategory.CONFIG,
    entity_registry_enabled_default=False,
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: EcoConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the buttons."""
    coordinator = entry.runtime_data
    async_add_entities(
        [
            EcoRefreshButton(coordinator, REFRESH),
            EcoSyncClockButton(coordinator, SYNC_CLOCK),
        ]
    )


class EcoRefreshButton(EcoEntity, ButtonEntity):
    """Reads the thermostat now. Stays usable when the last read failed."""

    @property
    @override
    def available(self) -> bool:
        return True

    @override
    async def async_press(self) -> None:
        await self.coordinator.async_request_refresh()


class EcoSyncClockButton(EcoEntity, ButtonEntity):
    """Sets the thermostat's clock."""

    @override
    async def async_press(self) -> None:
        now = dt_util.now()
        offset = now.utcoffset()
        assert offset is not None
        self.coordinator.async_change(Changes(clock=(now, offset)))
