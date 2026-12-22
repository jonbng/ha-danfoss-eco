"""Shared entity base."""

from __future__ import annotations

from homeassistant.helpers.device_registry import CONNECTION_BLUETOOTH, DeviceInfo
from homeassistant.helpers.entity import EntityDescription
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN, MANUFACTURER, MODEL
from .coordinator import EcoCoordinator
from .protocol import EcoState


class EcoEntity(CoordinatorEntity[EcoCoordinator]):
    """An entity of a Danfoss Eco."""

    _attr_has_entity_name = True

    def __init__(
        self, coordinator: EcoCoordinator, description: EntityDescription | None = None
    ) -> None:
        """Initialize the entity."""
        super().__init__(coordinator)
        address = coordinator.address
        self._attr_unique_id = address
        if description:
            self.entity_description = description
            self._attr_unique_id = f"{address}_{description.key}"
        state = coordinator.data
        self._attr_device_info = DeviceInfo(
            connections={(CONNECTION_BLUETOOTH, address)},
            identifiers={(DOMAIN, address)},
            manufacturer=MANUFACTURER,
            model=MODEL,
            model_id=state.model,
            name=coordinator.config_entry.title,
            sw_version=state.firmware,
            hw_version=state.hardware,
        )

    @property
    def state_data(self) -> EcoState:
        """Return the current state, including changes on their way."""
        return self.coordinator.data
