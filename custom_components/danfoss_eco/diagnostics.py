"""Diagnostics."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from homeassistant.components import bluetooth
from homeassistant.components.diagnostics import async_redact_data
from homeassistant.const import CONF_ADDRESS
from homeassistant.core import HomeAssistant

from .const import CONF_PIN, CONF_SECRET_KEY
from .coordinator import EcoConfigEntry


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: EcoConfigEntry
) -> dict[str, Any]:
    """Return diagnostics without anything that unlocks the thermostat."""
    coordinator = entry.runtime_data
    state = asdict(coordinator.data)
    state["settings"] = coordinator.data.settings.raw.hex()
    seen = bluetooth.async_last_service_info(hass, coordinator.address, True)
    return {
        "entry": async_redact_data(
            dict(entry.data), {CONF_ADDRESS, CONF_PIN, CONF_SECRET_KEY}
        ),
        "options": dict(entry.options),
        "state": async_redact_data(state, {"name"}),
        "last_contact": coordinator.last_contact,
        "last_update_success": coordinator.last_update_success,
        "last_exception": repr(coordinator.last_exception),
        "advertisement": seen
        and {
            "seconds_ago": round(hass.loop.time() - seen.time, 1),
            "rssi": seen.rssi,
            "source": seen.source,
        },
    }
