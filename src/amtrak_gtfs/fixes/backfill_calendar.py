"""Move calendar start dates back so trips still running on publish day exist.

Amtrak's feed starts every calendar on the day it was published. A train that
left its origin a day or two earlier is still running, but its service date
is before every start_date, so its (trip_id, start_date) instance is missing.

Services that start on the feed's earliest start_date are moved back by the
longest trip's span in days, keeping their weekday pattern. Services that
start later are left alone.
"""

from __future__ import annotations

import math
from datetime import date, timedelta
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from amtrak_gtfs.feed import Feed

_DAY_SECONDS = 86_400


def _seconds(gtfs_time: str) -> int:
    h, m, s = gtfs_time.split(":")
    return int(h) * 3600 + int(m) * 60 + int(s)


def _span_days(feed: Feed) -> int:
    """Calendar days a trip can run past its service date, from stop_times."""
    latest = 0
    for row in feed.tables["stop_times.txt"].rows:
        for col in ("arrival_time", "departure_time"):
            if row.get(col):
                latest = max(latest, _seconds(row[col]))
    return math.ceil(latest / _DAY_SECONDS)


def _parse(yyyymmdd: str) -> date:
    return date(int(yyyymmdd[:4]), int(yyyymmdd[4:6]), int(yyyymmdd[6:]))


def apply(feed: Feed) -> None:
    calendar = feed.tables.get("calendar.txt")
    if calendar is None or not calendar.rows:
        return
    first = min(row["start_date"] for row in calendar.rows)
    new_first = (_parse(first) - timedelta(days=_span_days(feed))).strftime("%Y%m%d")
    for row in calendar.rows:
        if row["start_date"] == first:
            row["start_date"] = new_first
