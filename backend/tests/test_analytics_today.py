"""analytics.events.today(): the game day used to attribute analytics events.
It must agree with the game date the API serves (GAME_TZ, and the end-to-end
test clock), not the host's local time."""
from datetime import date, datetime
from zoneinfo import ZoneInfo
from unittest.mock import patch

from app import testclock
from app.analytics import events


class _FrozenDatetime(datetime):
    """datetime whose now() is a fixed instant, converted to the asked zone."""

    instant = datetime(2026, 12, 20, 1, 30, tzinfo=ZoneInfo("UTC"))

    @classmethod
    def now(cls, tz=None):
        return cls.instant.astimezone(tz)


def test_today_is_the_game_day_in_game_tz():
    # 01:30 UTC on the 20th is still the 19th in New York (GAME_TZ in conftest).
    with patch.object(events, "datetime", _FrozenDatetime):
        assert events.today() == date(2026, 12, 19)


def test_today_follows_the_test_clock_override():
    with patch.object(testclock, "current_override", return_value="2026-03-10"):
        assert events.today() == date(2026, 3, 10)

