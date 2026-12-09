"""Service dates from calendar.txt and calendar_dates.txt."""

from __future__ import annotations

import math
from datetime import date, timedelta
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from amtrak_gtfs.feed import Feed

_DAY_SECONDS = 86_400
_WEEKDAYS = (
    "monday",
    "tuesday",
    "wednesday",
    "thursday",
    "friday",
    "saturday",
    "sunday",
)


def parse_date(yyyymmdd: str) -> date:
    return date(int(yyyymmdd[:4]), int(yyyymmdd[4:6]), int(yyyymmdd[6:]))


def format_date(d: date) -> str:
    return d.strftime("%Y%m%d")


def _seconds(gtfs_time: str) -> int:
    h, m, s = gtfs_time.split(":")
    return int(h) * 3600 + int(m) * 60 + int(s)


def span_days(feed: Feed) -> int:
    """Calendar days a trip can run past its service date, from stop_times."""
    latest = 0
    for row in feed.tables["stop_times.txt"].rows:
        for col in ("arrival_time", "departure_time"):
            if row.get(col):
                latest = max(latest, _seconds(row[col]))
    return math.ceil(latest / _DAY_SECONDS)


class Services:
    """Answers whether a service runs on a date."""

    def __init__(self, feed: Feed) -> None:
        calendar = feed.tables.get("calendar.txt")
        self._calendar = {r["service_id"]: r for r in calendar.rows} if calendar else {}
        # service_id -> {YYYYMMDD: exception_type}
        self._exceptions: dict[str, dict[str, str]] = {}
        calendar_dates = feed.tables.get("calendar_dates.txt")
        for row in calendar_dates.rows if calendar_dates else []:
            self._exceptions.setdefault(row["service_id"], {})[row["date"]] = row[
                "exception_type"
            ]

    def active(self, service_id: str, d: date) -> bool:
        exception = self._exceptions.get(service_id, {}).get(format_date(d))
        if exception:
            return exception == "1"
        row = self._calendar.get(service_id)
        return (
            row is not None
            and parse_date(row["start_date"]) <= d <= parse_date(row["end_date"])
            and row[_WEEKDAYS[d.weekday()]] == "1"
        )

    def dates(self, service_id: str) -> set[date]:
        """Every date the service runs on."""
        result: set[date] = set()
        row = self._calendar.get(service_id)
        if row is not None:
            d, end = parse_date(row["start_date"]), parse_date(row["end_date"])
            while d <= end:
                if row[_WEEKDAYS[d.weekday()]] == "1":
                    result.add(d)
                d += timedelta(days=1)
        for yyyymmdd, exception in self._exceptions.get(service_id, {}).items():
            if exception == "1":
                result.add(parse_date(yyyymmdd))
            else:
                result.discard(parse_date(yyyymmdd))
        return result

    def first_active(self, service_id: str, lo: date, hi: date) -> date | None:
        """The first date in [lo, hi] the service runs on, if any."""
        d = lo
        while d <= hi:
            if self.active(service_id, d):
                return d
            d += timedelta(days=1)
        return None
