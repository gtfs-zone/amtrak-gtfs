"""Correct stops whose upstream name, location or timezone is wrong, and the
stop times a wrong timezone skewed.

Stops sharing a stop_name get the station or state that tells them apart
(three stations named "Boston"), from the stop_url station pages.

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

from amtrak_gtfs.gtfs_time import remove_day_jumps, shift_times

if TYPE_CHECKING:
    from amtrak_gtfs.feed import Feed, Table

log = logging.getLogger(__name__)

# Date the zone difference is taken on: standard time, after British Columbia
# moved to permanent UTC-7
_REFERENCE = datetime(2027, 1, 1)

# stop_id -> column -> (upstream value, corrected value)
CORRECTIONS: dict[str, dict[str, tuple[str, str]]] = {
    # Los Banos, CA, a curbside Thruway stop at 520 West I Street
    "LBO": {
        "stop_name": ("Lbo", "Los Banos"),
        "stop_lat": ("54.77395978", "37.064129"),
        "stop_lon": ("-101.84806319", "-120.859168"),
        "stop_timezone": ("America/New_York", "America/Los_Angeles"),
    },
    # Newark Airport: the rail station on the Northeast Corridor, not the
    # terminals 1 km away
    "EWR": {
        "stop_lat": ("40.696618", "40.704415"),
        "stop_lon": ("-74.18229", "-74.190717"),
    },
    # Martin State Airport: the MARC platforms on the Northeast Corridor, not
    # the airport 1 km south-west
    "MSA": {
        "stop_lat": ("39.33012395", "39.338416"),
        "stop_lon": ("-76.42143326", "-76.419485"),
    },
    # Vancouver, WA: America/Vancouver is British Columbia, on UTC-7 all year
    "VAN": {
        "stop_name": ("Vancouver", "Vancouver, WA"),
        "stop_timezone": ("America/Vancouver", "America/Los_Angeles"),
    },
    # Stops sharing a stop_name upstream
    "ADM": {"stop_name": ("Ardmore Amtrak Station", "Ardmore, OK")},
    "ARD": {"stop_name": ("Ardmore Amtrak Station", "Ardmore, PA")},
    "ARC": {"stop_name": ("Arcata", "Arcata Transit Center")},
    "HSU": {"stop_name": ("Arcata", "Arcata Cal Poly Humboldt")},
    "BBY": {"stop_name": ("Boston", "Boston Back Bay")},
    "BON": {"stop_name": ("Boston", "Boston North Station")},
    "BOS": {"stop_name": ("Boston", "Boston South Station")},
    "BNC": {"stop_name": ("Burlington Amtrak Station", "Burlington, NC")},
    "BRL": {"stop_name": ("Burlington Amtrak Station", "Burlington, IA")},
    "CEN": {"stop_name": ("Centralia Amtrak Station", "Centralia, IL")},
    "CTL": {"stop_name": ("Centralia Amtrak Station", "Centralia, WA")},
    "GLE": {"stop_name": ("Gainesville Amtrak Station", "Gainesville, TX")},
    "GNS": {"stop_name": ("Gainesville Amtrak Station", "Gainesville, GA")},
    "JAN": {"stop_name": ("Jackson", "Jackson, MS")},
    "JXN": {"stop_name": ("Jackson", "Jackson, MI")},
    "LAF": {"stop_name": ("Lafayette Amtrak Station", "Lafayette, IN")},
    "LFT": {"stop_name": ("Lafayette Amtrak Station", "Lafayette, LA")},
    "LCN": {"stop_name": ("Lincoln Amtrak Station", "Lincoln, IL")},
    "LNK": {"stop_name": ("Lincoln Amtrak Station", "Lincoln, NE")},
    "LOH": {"stop_name": ("Los Alamos Amtrak Bus Stop", "Los Alamos White Rock")},
    "LOS": {"stop_name": ("Los Alamos Amtrak Bus Stop", "Los Alamos Central")},
    "MRY": {"stop_name": ("Monterey Amtrak Bus Stop", "Monterey Transit Plaza")},
    "MYA": {"stop_name": ("Monterey Amtrak Bus Stop", "Monterey Bay Aquarium")},
    "MYH": {"stop_name": ("Monterey Amtrak Bus Stop", "Monterey Hyatt Regency")},
    "MYM": {"stop_name": ("Monterey Amtrak Bus Stop", "Monterey Calle Principal")},
    "MYT": {"stop_name": ("Monterey Amtrak Bus Stop", "Monterey Fremont Street")},
    "NHV": {"stop_name": ("New Haven", "New Haven Union Station")},
    "STS": {"stop_name": ("New Haven", "New Haven State Street")},
    "PDX": {"stop_name": ("Portland", "Portland, OR")},
    "POR": {"stop_name": ("Portland", "Portland, ME")},
    "PNT": {"stop_name": ("Pontiac Amtrak Station", "Pontiac, MI")},
    "PON": {"stop_name": ("Pontiac Amtrak Station", "Pontiac, IL")},
    "SKN": {"stop_name": ("Stockton", "Stockton San Joaquin Street")},
    "SKT": {"stop_name": ("Stockton", "Stockton Cabral")},
    "SPG": {"stop_name": ("Springfield", "Springfield, MA")},
    "SPI": {"stop_name": ("Springfield", "Springfield, IL")},
    "VAC": {"stop_name": ("Vancouver", "Vancouver, BC")},
}


def _zone_shift(wrong: str, right: str, on: datetime) -> int:
    """Seconds to add to a time converted from zone wrong to make it converted
    from zone right."""
    wrong_offset = on.replace(tzinfo=ZoneInfo(wrong)).utcoffset()
    right_offset = on.replace(tzinfo=ZoneInfo(right)).utcoffset()
    assert wrong_offset is not None and right_offset is not None
    return int((wrong_offset - right_offset).total_seconds())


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
            if shifts.get(row["stop_id"]):
                shift_times(row, shifts[row["stop_id"]])
        remove_day_jumps(stop_times)
        log.info("retimed trip %s", trip_id)
