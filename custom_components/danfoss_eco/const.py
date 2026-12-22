"""Constants for the Danfoss Eco integration."""

from __future__ import annotations

DOMAIN = "danfoss_eco"
MANUFACTURER = "Danfoss"
MODEL = "Eco"

CONF_PIN = "pin"
CONF_POLL_INTERVAL = "poll_interval"
CONF_SECRET_KEY = "secret_key"

DEFAULT_PIN = 0
DEFAULT_POLL_MINUTES = 30
MIN_POLL_MINUTES = 5
MAX_POLL_MINUTES = 24 * 60

# How long to collect changes made in quick succession before connecting.
WRITE_DEBOUNCE_SECONDS = 2.0
