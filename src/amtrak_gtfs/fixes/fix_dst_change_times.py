"""Correct stop times of trips running over a DST change.

GTFS times count from noon minus 12h on the service date in the agency zone,
which on the night clocks change is not wall-clock midnight. Amtrak writes a
stop's time as its local wall-clock time plus the standard-time difference
between the agency zone and the stop's zone, with zones without DST (Arizona)
treated as observing it. On ordinary dates that is right outside Arizona
(fix_no_dst_stops corrects Arizona in summer), but in the one-day variants of
trains running over a change (e.g. 1003/1004 on 2027-03-13, the night clocks
go forward) every stop after the change is an hour late.

Each time is read back as the stop's local wall-clock time and written as
time since noon minus 12h. A trip is corrected when its times cross a DST
change on a date it runs, every date it runs gives the same correction, and
another trip with the same stops has the corrected time at every stop that
changed. A trip running both on and off a change night cannot be given one set
of times and is left. Corrected times match their sibling, so a trip fixed
here or upstream is not corrected again.
"""

from __future__ import annotations

import logging
from datetime import UTC, date, datetime, time, timedelta
from functools import cache
from typing import TYPE_CHECKING
from zoneinfo import ZoneInfo

from amtrak_gtfs.gtfs_time import TIME_COLUMNS, format_time, seconds
from amtrak_gtfs.services import Services, parse_date

if TYPE_CHECKING:
    from amtrak_gtfs.feed import Feed

log = logging.getLogger(__name__)

_HOUR = timedelta(hours=1)

# (row index in stop_sequence order, column) -> seconds
Cells = dict[tuple[int, str], int]


@cache
def _zone(name: str) -> ZoneInfo:
    return ZoneInfo(name)


def _reference(zone: ZoneInfo, d: date) -> datetime:
    """Noon minus 12h on d in zone, in UTC."""
    return datetime.combine(d, time(12), tzinfo=zone).astimezone(UTC) - 12 * _HOUR


def _standard_offset(zone: ZoneInfo, d: date) -> timedelta:
    at = datetime.combine(d, time(12), tzinfo=zone)
    return (at.utcoffset() or timedelta()) - (at.dst() or timedelta())


def _transitions(zones: set[ZoneInfo], first: date, last: date) -> list[datetime]:
    """UTC instants, to the hour, at which any of zones changes offset."""
    found = []
    for zone in zones:
        d = first
        while d <= last:
            at = datetime.combine(d, time(), tzinfo=UTC)
            offset = at.astimezone(zone).utcoffset()
            for _ in range(24):
                at += _HOUR
                if at.astimezone(zone).utcoffset() != offset:
                    found.append(at)
                    break
            d += timedelta(days=1)
    return found


def _corrected(agency: ZoneInfo, stop: ZoneInfo, d: date, t: int) -> int:
    """Seconds since noon minus 12h on d of upstream time t at a stop in zone
    stop. A local time skipped by a change is read with the earlier offset."""
    shift = _standard_offset(agency, d) - _standard_offset(stop, d)
    local = datetime.combine(d, time()) + timedelta(seconds=t) - shift
    at = local.replace(tzinfo=stop).astimezone(UTC)
    return int((at - _reference(agency, d)).total_seconds())


class _Dates:
    """Dates each service runs within the feed's calendar span."""

    def __init__(self, feed: Feed) -> None:
        self._services = Services(feed)
        bounds: list[date] = []
        calendar = feed.tables.get("calendar.txt")
        for row in calendar.rows if calendar else []:
            bounds += [parse_date(row["start_date"]), parse_date(row["end_date"])]
        calendar_dates = feed.tables.get("calendar_dates.txt")
        for row in calendar_dates.rows if calendar_dates else []:
            bounds.append(parse_date(row["date"]))
        self.first = min(bounds, default=date.min)
        self.last = max(bounds, default=date.min)
        self._all: dict[str, list[date]] = {}

    def active(self, service_id: str, d: date) -> bool:
        return self._services.active(service_id, d)

    def all(self, service_id: str) -> list[date]:
        if service_id not in self._all:
            days = (self.last - self.first).days + 1
            self._all[service_id] = [
                d
                for d in (self.first + timedelta(days=i) for i in range(days))
                if self._services.active(service_id, d)
            ]
        return self._all[service_id]


def _crossing_dates(
    agency: ZoneInfo, transitions: list[datetime], lo: int, hi: int
) -> set[date]:
    """Service dates on which a time between lo and hi reaches a change."""
    found = set()
    for at in transitions:
        d = (at - timedelta(seconds=hi)).date() - timedelta(days=1)
        while d <= (at - timedelta(seconds=lo)).date() + timedelta(days=1):
            start = _reference(agency, d)
            if start + timedelta(seconds=lo) <= at <= start + timedelta(seconds=hi):
                found.add(d)
            d += timedelta(days=1)
    return found


def _cells(stop_times: list[dict[str, str]]) -> Cells:
    return {
        (i, col): seconds(row[col])
        for i, row in enumerate(stop_times)
        for col in TIME_COLUMNS
        if row.get(col)
    }


def apply(feed: Feed, _previous: list[Feed]) -> None:
    agency_table = feed.tables.get("agency.txt")
    trips = feed.tables.get("trips.txt")
    stop_times = feed.tables.get("stop_times.txt")
    if not agency_table or not agency_table.rows or not trips or not stop_times:
        return
    agency = _zone(agency_table.rows[0]["agency_timezone"])
    stops = feed.tables.get("stops.txt")
    stop_zones = {
        r["stop_id"]: _zone(r["stop_timezone"])
        for r in (stops.rows if stops else [])
        if r.get("stop_timezone")
    }
    dates = _Dates(feed)
    transitions = _transitions(
        {agency, *stop_zones.values()}, dates.first, dates.last + timedelta(days=7)
    )
    if not transitions:
        return

    by_trip: dict[str, list[dict[str, str]]] = {}
    for row in stop_times.rows:
        by_trip.setdefault(row["trip_id"], []).append(row)
    for rows in by_trip.values():
        rows.sort(key=lambda r: int(r["stop_sequence"]))
    by_stops: dict[tuple[str, ...], list[str]] = {}
    for trip_id, rows in by_trip.items():
        by_stops.setdefault(tuple(r["stop_id"] for r in rows), []).append(trip_id)

    mixed = 0
    for trip in trips.rows:
        trip_id, service_id = trip["trip_id"], trip["service_id"]
        rows = by_trip.get(trip_id)
        if not rows:
            continue
        cells = _cells(rows)
        lo, hi = min(cells.values()), max(cells.values())
        if not any(
            dates.active(service_id, d)
            for d in _crossing_dates(agency, transitions, lo, hi)
        ):
            continue
        name = trip.get("trip_short_name", "")
        corrected: Cells | None = None
        for d in dates.all(service_id):
            on_date = {
                key: _corrected(
                    agency, stop_zones.get(rows[key[0]]["stop_id"], agency), d, t
                )
                for key, t in cells.items()
            }
            if corrected is not None and on_date != corrected:
                log.debug("trip %s (%s) runs on and off a DST change", trip_id, name)
                mixed += 1
                corrected = None
                break
            corrected = on_date
        if not corrected or corrected == cells:
            continue
        changed = {key: t for key, t in corrected.items() if t != cells[key]}
        stop_ids = tuple(r["stop_id"] for r in rows)
        if not any(
            sibling != trip_id
            and all(_cells(by_trip[sibling]).get(k) == t for k, t in changed.items())
            for sibling in by_stops[stop_ids]
        ):
            log.warning(
                "trip %s (%s): no trip with the same stops confirms the "
                "corrected times; left",
                trip_id,
                name,
            )
            continue
        for (i, col), t in changed.items():
            rows[i][col] = format_time(t)
        log.info("trip %s (%s): %d times corrected", trip_id, name, len(changed))
    if mixed:
        log.info("%d trips run both on and off a DST change night; left", mixed)
