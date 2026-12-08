"""Drop services whose trips have all finished before the build date.

Upstream is not republished every day, so between versions services end in
the past while the feed is still served. A service is dropped, with its trips
and their stop_times, when its last service date plus the longest of its
trips' span in days is before today in the agency's timezone, so a train
still running past midnight keeps its service. Shapes only those trips used
are dropped too.
"""

from __future__ import annotations

import logging
from datetime import date, datetime, timedelta
from typing import TYPE_CHECKING
from zoneinfo import ZoneInfo

from amtrak_gtfs.gtfs_time import DAY_SECONDS, seconds
from amtrak_gtfs.services import Services, parse_date

if TYPE_CHECKING:
    from amtrak_gtfs.feed import Feed

log = logging.getLogger(__name__)


def _today(feed: Feed) -> date:
    agency = feed.tables.get("agency.txt")
    tz = agency.rows[0].get("agency_timezone") if agency and agency.rows else ""
    return datetime.now(ZoneInfo(tz or "UTC")).date()


def _last_dates(feed: Feed) -> dict[str, date]:
    """Each service's last service date, from calendar and calendar_dates."""
    services = Services(feed)
    bounds: dict[str, tuple[date, date]] = {}
    calendar = feed.tables.get("calendar.txt")
    for row in calendar.rows if calendar else []:
        bounds[row["service_id"]] = (
            parse_date(row["start_date"]),
            parse_date(row["end_date"]),
        )
    calendar_dates = feed.tables.get("calendar_dates.txt")
    for row in calendar_dates.rows if calendar_dates else []:
        d = parse_date(row["date"])
        lo, hi = bounds.get(row["service_id"], (d, d))
        bounds[row["service_id"]] = (min(lo, d), max(hi, d))
    last: dict[str, date] = {}
    for service_id, (lo, hi) in bounds.items():
        d = hi
        while d >= lo and not services.active(service_id, d):
            d -= timedelta(days=1)
        last[service_id] = d
    return last


def _span_days(feed: Feed) -> dict[str, int]:
    """Days each service's longest trip runs past its service date."""
    trips = feed.tables["trips.txt"].rows
    trip_service = {r["trip_id"]: r["service_id"] for r in trips}
    latest: dict[str, int] = {}
    for row in feed.tables["stop_times.txt"].rows:
        service_id = trip_service.get(row["trip_id"])
        if service_id is None:
            continue
        for col in ("arrival_time", "departure_time"):
            if row.get(col):
                latest[service_id] = max(latest.get(service_id, 0), seconds(row[col]))
    return {s: t // DAY_SECONDS for s, t in latest.items()}


def apply(feed: Feed, _previous: list[Feed], today: date | None = None) -> None:
    if "trips.txt" not in feed.tables or "stop_times.txt" not in feed.tables:
        return
    today = today or _today(feed)
    spans = _span_days(feed)
    expired = {
        service_id
        for service_id, last in _last_dates(feed).items()
        if last + timedelta(days=spans.get(service_id, 0)) < today
    }
    if not expired:
        return

    trips = feed.tables["trips.txt"]
    dropped_trips = {r["trip_id"] for r in trips.rows if r["service_id"] in expired}
    shapes_before = {r.get("shape_id", "") for r in trips.rows}
    trips.rows = [r for r in trips.rows if r["trip_id"] not in dropped_trips]
    unused_shapes = shapes_before - {r.get("shape_id", "") for r in trips.rows}

    for name, key, drop in (
        ("calendar.txt", "service_id", expired),
        ("calendar_dates.txt", "service_id", expired),
        ("stop_times.txt", "trip_id", dropped_trips),
        ("frequencies.txt", "trip_id", dropped_trips),
        ("shapes.txt", "shape_id", unused_shapes),
    ):
        table = feed.tables.get(name)
        if table is not None:
            table.rows = [r for r in table.rows if r[key] not in drop]
    log.info(
        "dropped %d services ending before %s (%d trips, %d shapes)",
        len(expired),
        today,
        len(dropped_trips),
        len(unused_shapes - {""}),
    )
