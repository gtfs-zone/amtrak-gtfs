"""Correct summer stop times at stops in a zone without daylight saving time.

Amtrak writes stop times in the agency timezone. In its summer schedules it
converts the times of Arizona stops (America/Phoenix, no DST) as if Arizona
observed DST, so they come out an hour early: train 4 reaches Kingman 5 min
after leaving Needles, 63 km away, while every other stop matches the winter
schedule.

A trip is corrected when the agency zone is on DST at its no-DST stops on its
first service date, and a sibling (same trip_short_name, in this feed or an
earlier version) running on agency standard time has the same no-DST stops
exactly the DST offset later. Those stops move later by the offset. Where the
early time crossed back over midnight, upstream added a day but kept the
service date: any day jump between stops is taken back out, and a trip whose
first stop the shift carries over midnight is moved back a day.
Once upstream is fixed no sibling is an offset apart, so the correction is
not applied twice.

Standard-time variants leave the feed and the recent history once summer
starts, so they are also kept in REFERENCE: update_reference replaces the
stored variants of every trip_short_name the feed has on standard time.
"""

from __future__ import annotations

import csv
import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from functools import cache
from pathlib import Path
from typing import TYPE_CHECKING
from zoneinfo import ZoneInfo

from amtrak_gtfs.gtfs_time import (
    DAY_SECONDS,
    TIME_COLUMNS,
    format_time,
    remove_day_jumps,
    seconds,
    shift_times,
)

if TYPE_CHECKING:
    from amtrak_gtfs.feed import Feed

log = logging.getLogger(__name__)

# Standard-time no-DST stop times by trip_short_name, relative to the repo root
REFERENCE = Path("reference/no_dst_stops.csv")
_REFERENCE_COLUMNS = ["trip_short_name", "trip_id", "stop_id", *TIME_COLUMNS]


@dataclass
class _Trip:
    trip_id: str
    # Agency DST offset in seconds at the first no-DST stop on the first date
    dst: int
    # stop_id -> (arrival, departure) seconds, no-DST stops only
    times: dict[str, tuple[int, ...]]


@cache
def _observes_dst(zone: str) -> bool:
    tz = ZoneInfo(zone)
    year = datetime.now(UTC).year
    return any(datetime(year, month, 1, tzinfo=tz).dst() for month in range(1, 13))


def _first_dates(feed: Feed) -> dict[str, str]:
    """service_id -> first YYYYMMDD in calendar or added in calendar_dates."""
    first: dict[str, str] = {}
    calendar = feed.tables.get("calendar.txt")
    for row in calendar.rows if calendar else []:
        first[row["service_id"]] = row["start_date"]
    calendar_dates = feed.tables.get("calendar_dates.txt")
    for row in calendar_dates.rows if calendar_dates else []:
        if row["exception_type"] == "1":
            sid = row["service_id"]
            first[sid] = min(first.get(sid, row["date"]), row["date"])
    return first


def _dst_at(zone: ZoneInfo, yyyymmdd: str, gtfs_time: str) -> int:
    """Seconds of DST in zone at gtfs_time on service date yyyymmdd."""
    noon = datetime.strptime(yyyymmdd, "%Y%m%d").replace(hour=12, tzinfo=zone)
    at = noon.astimezone(UTC) + timedelta(seconds=seconds(gtfs_time) - 43_200)
    dst = at.astimezone(zone).dst()
    return int(dst.total_seconds()) if dst else 0


def _trips(feed: Feed) -> dict[str, list[_Trip]]:
    """trip_short_name -> trips with a stop in a zone without DST."""
    agency = feed.tables.get("agency.txt")
    stops = feed.tables.get("stops.txt")
    if not agency or not agency.rows or stops is None:
        return {}
    zone = ZoneInfo(agency.rows[0]["agency_timezone"])
    no_dst = {
        r["stop_id"]
        for r in stops.rows
        if r.get("stop_timezone") and not _observes_dst(r["stop_timezone"])
    }
    rows: dict[str, list[dict[str, str]]] = {}
    for row in feed.tables["stop_times.txt"].rows:
        if row["stop_id"] in no_dst:
            rows.setdefault(row["trip_id"], []).append(row)
    first_dates = _first_dates(feed)
    by_name: dict[str, list[_Trip]] = {}
    seen: set[str] = set()
    for trip in feed.tables["trips.txt"].rows:
        trip_id = trip["trip_id"]
        first = first_dates.get(trip["service_id"])
        if trip_id in seen or trip_id not in rows or first is None:
            continue
        seen.add(trip_id)
        stop_rows = sorted(rows[trip_id], key=lambda r: int(r["stop_sequence"]))
        times = {
            r["stop_id"]: tuple(seconds(r[c]) for c in TIME_COLUMNS) for r in stop_rows
        }
        dst = _dst_at(zone, first, stop_rows[0]["departure_time"])
        by_name.setdefault(trip.get("trip_short_name", ""), []).append(
            _Trip(trip_id, dst, times)
        )
    return by_name


def _read_reference(path: Path) -> dict[str, list[_Trip]]:
    if not path.exists():
        return {}
    trips: dict[tuple[str, str], _Trip] = {}
    with path.open(newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            key = (row["trip_short_name"], row["trip_id"])
            trip = trips.setdefault(key, _Trip(row["trip_id"], 0, {}))
            trip.times[row["stop_id"]] = tuple(seconds(row[c]) for c in TIME_COLUMNS)
    by_name: dict[str, list[_Trip]] = {}
    for (name, _), trip in trips.items():
        by_name.setdefault(name, []).append(trip)
    return by_name


def update_reference(feed: Feed, path: Path = REFERENCE) -> None:
    """Store the feed's standard-time variants in path, replacing the stored
    ones of each trip_short_name the feed has; others are kept."""
    stored = _read_reference(path)
    for name, trips in _trips(feed).items():
        standard: dict[tuple, _Trip] = {}
        for trip in trips:
            if not trip.dst:
                standard.setdefault(tuple(sorted(trip.times.items())), trip)
        if standard:
            stored[name] = list(standard.values())
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(_REFERENCE_COLUMNS)
        for name in sorted(stored, key=lambda n: (len(n), n)):
            for trip in sorted(stored[name], key=lambda t: t.trip_id):
                for stop_id, times in sorted(trip.times.items()):
                    writer.writerow(
                        [name, trip.trip_id, stop_id, *map(format_time, times)]
                    )
    log.info("stored standard-time variants of %d trains in %s", len(stored), path)


def _early_by_dst(trip: _Trip, siblings: list[_Trip]) -> bool:
    """Whether a sibling on standard time has every no-DST stop of trip
    exactly trip.dst later, modulo a day."""
    for sibling in siblings:
        if sibling.dst or not trip.times.keys() <= sibling.times.keys():
            continue
        if all(
            (later - early - trip.dst) % DAY_SECONDS == 0
            for stop_id, times in trip.times.items()
            for early, later in zip(times, sibling.times[stop_id], strict=True)
        ):
            return True
    return False


def _crosses_midnight(row: dict[str, str], by: int) -> bool:
    """Whether moving the row's first time later by seconds takes it into the
    next day."""
    t = next(seconds(row[c]) for c in TIME_COLUMNS if row.get(c))
    return (t + by) // DAY_SECONDS > t // DAY_SECONDS


def apply(feed: Feed, previous: list[Feed]) -> None:
    current = _trips(feed)
    siblings = {name: list(trips) for name, trips in current.items()}
    for earlier in [*(_trips(f) for f in previous), _read_reference(REFERENCE)]:
        for name, trips in earlier.items():
            siblings.setdefault(name, []).extend(trips)
    to_fix = {
        trip.trip_id: trip
        for name, trips in current.items()
        for trip in trips
        if trip.dst and _early_by_dst(trip, siblings[name])
    }
    if not to_fix:
        return
    by_trip: dict[str, list[dict[str, str]]] = {}
    for row in feed.tables["stop_times.txt"].rows:
        if row["trip_id"] in to_fix:
            by_trip.setdefault(row["trip_id"], []).append(row)
    for trip_id, stop_times in by_trip.items():
        trip = to_fix[trip_id]
        stop_times.sort(key=lambda r: int(r["stop_sequence"]))
        first = stop_times[0]
        wrapped = first["stop_id"] in trip.times and _crosses_midnight(first, trip.dst)
        for row in stop_times:
            if row["stop_id"] in trip.times:
                shift_times(row, trip.dst)
            if wrapped:
                shift_times(row, -DAY_SECONDS)
        remove_day_jumps(stop_times)
        log.info("trip %s: no-DST stops %+ds", trip_id, trip.dst)
