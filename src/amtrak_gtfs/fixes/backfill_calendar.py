"""Move calendar start dates back so trips still running on publish day exist.

Amtrak's feed starts every calendar on the day it was published. A train that
left its origin a day or two earlier is still running, but its service date
is before every start_date, so its (trip_id, start_date) instance is missing.

Services that start on the feed's earliest start_date are moved back by the
longest trip's span in days, keeping their weekday pattern. Services that
start later are left alone.
"""

from __future__ import annotations

from datetime import timedelta
from typing import TYPE_CHECKING

from amtrak_gtfs.services import format_date, parse_date, span_days

if TYPE_CHECKING:
    from amtrak_gtfs.feed import Feed


def apply(feed: Feed, _previous: list[Feed]) -> None:
    calendar = feed.tables.get("calendar.txt")
    if calendar is None or not calendar.rows:
        return
    first = min(row["start_date"] for row in calendar.rows)
    new_first = format_date(parse_date(first) - timedelta(days=span_days(feed)))
    for row in calendar.rows:
        if row["start_date"] == first:
            row["start_date"] = new_first
