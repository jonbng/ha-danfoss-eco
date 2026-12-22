"""Constants for the Danfoss Eco integration."""

from __future__ import annotations

DOMAIN = "danfoss_eco"
MANUFACTURER = "Danfoss"
MODEL = "Eco"

CONF_PIN = "pin"
CONF_POLL_INTERVAL = "poll_interval"
CONF_SECRET_KEY = "secret_key"

DEFAULT_PIN = 0
# Danfoss advises at most 10 connections a day, or 20 if each takes under a second.
DEFAULT_POLL_MINUTES = 120
MIN_POLL_MINUTES = 30
MAX_POLL_MINUTES = 24 * 60
RETRY_MINUTES = 15

# The clock drifts up to 10 minutes a year and is lost when batteries are changed.
MAX_CLOCK_DRIFT_SECONDS = 120

# How long to collect changes made in quick succession before connecting.
WRITE_DEBOUNCE_SECONDS = 2.0
