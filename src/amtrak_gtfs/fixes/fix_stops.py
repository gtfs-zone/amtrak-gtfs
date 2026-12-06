"""Correct stops whose upstream location or timezone is wrong, and the stop
times a wrong timezone skewed.

Amtrak writes stop times in the agency timezone, converted from each stop's
local time using stop_timezone. A stop with the wrong stop_timezone gets times
off by the difference between the two zones; when that makes the trip appear to
go back in time, every later stop of the trip is pushed a day forward.

When a correction changes stop_timezone, each time at that stop is shifted by
the zone difference, then any gap of a day or more between consecutive stops
of a trip is taken back out of that stop and the rest of the trip.
A correction is applied only to fields still holding the upstream value it
replaces, so a fix made upstream is not applied twice.
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import TYPE_CHECKING
from zoneinfo import ZoneInfo

if TYPE_CHECKING:
    from amtrak_gtfs.feed import Feed, Table

log = logging.getLogger(__name__)

_DAY_SECONDS = 86_400
_TIME_COLUMNS = ("arrival_time", "departure_time")
# Date the zone difference is taken on
_REFERENCE = datetime(2026, 1, 1)

# stop_id -> column -> (upstream value, corrected value)
CORRECTIONS: dict[str, dict[str, tuple[str, str]]] = {
    # Los Banos, CA, a curbside Thruway stop at 520 West I Street
    "LBO": {
        "stop_name": ("Lbo", "Los Banos"),
        "stop_lat": ("54.77395978", "37.064129"),
        "stop_lon": ("-101.84806319", "-120.859168"),
        "stop_timezone": ("America/New_York", "America/Los_Angeles"),
    },
}


def _seconds(gtfs_time: str) -> int:
    h, m, s = gtfs_time.split(":")
    return int(h) * 3600 + int(m) * 60 + int(s)


def _format(seconds: int) -> str:
    return f"{seconds // 3600:02d}:{seconds // 60 % 60:02d}:{seconds % 60:02d}"


def _zone_shift(wrong: str, right: str, on: datetime) -> int:
    """Seconds to add to a time converted from zone wrong to make it converted
    from zone right."""
    wrong_offset = on.replace(tzinfo=ZoneInfo(wrong)).utcoffset()
    right_offset = on.replace(tzinfo=ZoneInfo(right)).utcoffset()
    assert wrong_offset is not None and right_offset is not None
    return int((wrong_offset - right_offset).total_seconds())


def _shift_time(row: dict[str, str], seconds: int) -> None:
    for col in _TIME_COLUMNS:
        if row.get(col):
            row[col] = _format(_seconds(row[col]) + seconds)


def _remove_day_jumps(stop_times: list[dict[str, str]]) -> None:
    """Take a day back out of a trip wherever consecutive stops are a day or
    more apart."""
    previous: int | None = None
    for i, row in enumerate(stop_times):
        times = [_seconds(row[c]) for c in _TIME_COLUMNS if row.get(c)]
        if not times:
            continue
        if previous is not None:
            days = (min(times) - previous) // _DAY_SECONDS
            if days > 0:
                for later in stop_times[i:]:
                    _shift_time(later, -days * _DAY_SECONDS)
                times = [t - days * _DAY_SECONDS for t in times]
        previous = max(times)


def _correct_stops(stops: Table) -> dict[str, int]:
    """Apply CORRECTIONS to stops.txt; stop_id -> seconds its times must
    shift, for stops whose timezone changed."""
    shifts: dict[str, int] = {}
    for row in stops.rows:
        fixes = CORRECTIONS.get(row["stop_id"], {})
        for col, (upstream, corrected) in fixes.items():
            if row.get(col) != upstream:
                continue
            row[col] = corrected
            log.info("stop %s: %s %s -> %s", row["stop_id"], col, upstream, corrected)
            if col == "stop_timezone":
                shifts[row["stop_id"]] = _zone_shift(upstream, corrected, _REFERENCE)
    return shifts


def apply(feed: Feed, _previous: list[Feed]) -> None:
    stops = feed.tables.get("stops.txt")
    if stops is None:
        return
    shifts = _correct_stops(stops)
    if not shifts:
        return
    trips: dict[str, list[dict[str, str]]] = {}
    for row in feed.tables["stop_times.txt"].rows:
        trips.setdefault(row["trip_id"], []).append(row)
    for trip_id, stop_times in trips.items():
        if not any(r["stop_id"] in shifts for r in stop_times):
            continue
        stop_times.sort(key=lambda r: int(r["stop_sequence"]))
        for row in stop_times:
            _shift_time(row, shifts.get(row["stop_id"], 0))
        _remove_day_jumps(stop_times)
        log.info("retimed trip %s", trip_id)
