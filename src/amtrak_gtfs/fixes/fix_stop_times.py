"""Correct individual stop times that upstream has wrong.

Trips are matched by trip_short_name and stop_id, since trip_ids can change
between upstream versions. A correction is applied only to fields still
holding the upstream value it replaces, so a fix made upstream is not applied
twice.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from amtrak_gtfs.feed import Feed

log = logging.getLogger(__name__)

# (trip_short_name, stop_id) -> column -> (upstream value, corrected value)
CORRECTIONS: dict[tuple[str, str], dict[str, tuple[str, str]]] = {
    # Thruway Newton to Oklahoma City: Wellington arrival 12 min after leaving
    # Wichita (46 km) then a 25 min dwell; 8904 takes 40 min the other way.
    # Arrive at the published departure time.
    ("8903", "WEL"): {"arrival_time": ("6:12:00", "6:37:00")},
}


def apply(feed: Feed, _previous: list[Feed]) -> None:
    trips = feed.tables.get("trips.txt")
    stop_times = feed.tables.get("stop_times.txt")
    if trips is None or stop_times is None:
        return
    short_names = {r["trip_id"]: r.get("trip_short_name", "") for r in trips.rows}
    for row in stop_times.rows:
        key = (short_names.get(row["trip_id"], ""), row["stop_id"])
        for col, (upstream, corrected) in CORRECTIONS.get(key, {}).items():
            if row.get(col) != upstream:
                continue
            row[col] = corrected
            log.info(
                "trip %s (%s) at %s: %s %s -> %s",
                row["trip_id"],
                key[0],
                key[1],
                col,
                upstream,
                corrected,
            )
