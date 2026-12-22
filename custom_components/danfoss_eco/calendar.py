"""The weekly schedule as a read-only calendar."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import override

from homeassistant.components.calendar import (
    CalendarEntity,
    CalendarEntityDescription,
    CalendarEvent,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from .coordinator import EcoConfigEntry
from .entity import EcoEntity

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: EcoConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the calendar."""
    description = CalendarEntityDescription(key="schedule", translation_key="schedule")
    async_add_entities([EcoCalendar(entry.runtime_data, description)])


class EcoCalendar(EcoEntity, CalendarEntity):
    """Shows when the home temperature applies."""

    @property
    @override
    def event(self) -> CalendarEvent | None:
        now = dt_util.now()
        return next(iter(self._events(now, now + timedelta(days=8))), None)

    @override
    async def async_get_events(
        self, hass: HomeAssistant, start_date: datetime, end_date: datetime
    ) -> list[CalendarEvent]:
        return self._events(start_date, end_date)

    def _events(self, start: datetime, end: datetime) -> list[CalendarEvent]:
        state = self.state_data
        midnight = dt_util.start_of_local_day(start) - timedelta(days=1)
        events = []
        while midnight < end:
            day = dt_util.start_of_local_day(midnight.date())
            for period in state.schedule:
                if period.weekday != day.weekday():
                    continue
                event = CalendarEvent(
                    start=day + period.start,
                    end=day + period.end,
                    summary=f"{state.home_temperature:g} °C",
                )
                if event.end > start and event.start < end:
                    events.append(event)
            midnight += timedelta(days=1)
        return sorted(events, key=lambda item: item.start)
