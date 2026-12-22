"""Schedule calendar tests."""

from datetime import datetime
from types import SimpleNamespace
from zoneinfo import ZoneInfo

from homeassistant.util import dt as dt_util

from custom_components.danfoss_eco.calendar import EcoCalendar
from custom_components.danfoss_eco.protocol import parse_state

from .conftest import KEY, make_raw


def test_events() -> None:
    zone = ZoneInfo("Europe/Copenhagen")
    dt_util.set_default_time_zone(zone)
    calendar = EcoCalendar.__new__(EcoCalendar)
    calendar.coordinator = SimpleNamespace(data=parse_state(make_raw(), KEY))
    # Monday morning in the middle of a home period, until Tuesday 07:00.
    events = calendar._events(
        datetime(2026, 12, 21, 7, tzinfo=zone), datetime(2026, 12, 22, 7, tzinfo=zone)
    )
    assert [(e.start.day, e.start.hour, e.end.hour, e.end.minute) for e in events] == [
        (21, 6, 8, 0),
        (21, 16, 22, 30),
        (22, 6, 8, 0),
    ]
    assert events[0].summary == "21 °C"
