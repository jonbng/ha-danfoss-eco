"""Actions for things Home Assistant has no entity for."""

from __future__ import annotations

from homeassistant.components.climate import DOMAIN as CLIMATE_DOMAIN
from homeassistant.const import ATTR_TEMPERATURE
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import service
import voluptuous as vol

from .climate import WEEKDAYS
from .const import DOMAIN
from .protocol import HIGHEST_TEMPERATURE, LOWEST_TEMPERATURE, MAX_PERIODS

_PERIOD = vol.Schema({vol.Required("start"): cv.time, vol.Required("end"): cv.time})


@callback
def async_setup_services(hass: HomeAssistant) -> None:
    """Register the actions."""
    for name, schema in (
        (
            "set_schedule",
            {
                vol.Required("days"): vol.All(
                    cv.ensure_list, vol.Length(min=1), [vol.In(WEEKDAYS)]
                ),
                vol.Required("periods"): vol.All(
                    cv.ensure_list, vol.Length(max=MAX_PERIODS), [_PERIOD]
                ),
            },
        ),
        (
            "set_vacation",
            {
                vol.Required("start"): cv.datetime,
                vol.Required("end"): cv.datetime,
                vol.Optional(ATTR_TEMPERATURE): vol.All(
                    vol.Coerce(float),
                    vol.Range(min=LOWEST_TEMPERATURE, max=HIGHEST_TEMPERATURE),
                ),
            },
        ),
        ("cancel_vacation", None),
    ):
        service.async_register_platform_entity_service(
            hass,
            DOMAIN,
            name,
            entity_domain=CLIMATE_DOMAIN,
            func=f"async_{name}",
            schema=schema,
        )
