"""Fix steps applied to the upstream feed, in order."""

from __future__ import annotations

from typing import TYPE_CHECKING

from . import backfill_calendar

if TYPE_CHECKING:
    from collections.abc import Callable

    from amtrak_gtfs.feed import Feed

STEPS: list[tuple[str, Callable[[Feed], None]]] = [
    ("backfill_calendar", backfill_calendar.apply),
]
