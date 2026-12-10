"""Group stops at the same place into a station.

Amtrak gives one station several stop_ids when a train calls there twice:
the Silver Star stops at Lakeland as LKL on the way to Tampa and as LAK on
the way back, both at the same point. Stops (location_type 0, no
parent_station) within RADIUS metres of each other, chained, get a new
location_type 1 row as their parent_station: stop_id the child stop_ids
joined by "-", name of the child with the most stop_times, position their
mean, their shared stop_timezone. A group whose stops differ in timezone is
left.
"""

from __future__ import annotations

import logging
import math
from collections import Counter
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from amtrak_gtfs.feed import Feed

log = logging.getLogger(__name__)

RADIUS = 100.0
_EARTH = 6_371_000.0


def _distance(a: dict[str, str], b: dict[str, str]) -> float:
    lat1, lon1 = math.radians(float(a["stop_lat"])), math.radians(float(a["stop_lon"]))
    lat2, lon2 = math.radians(float(b["stop_lat"])), math.radians(float(b["stop_lon"]))
    x = (lon2 - lon1) * math.cos((lat1 + lat2) / 2)
    return _EARTH * math.hypot(x, lat2 - lat1)


def _groups(stops: list[dict[str, str]]) -> list[list[dict[str, str]]]:
    """Stops chained by distances under RADIUS, groups of two or more."""
    parent = list(range(len(stops)))

    def root(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i, a in enumerate(stops):
        for j in range(i + 1, len(stops)):
            if _distance(a, stops[j]) < RADIUS:
                parent[root(j)] = root(i)
    members: dict[int, list[dict[str, str]]] = {}
    for i, stop in enumerate(stops):
        members.setdefault(root(i), []).append(stop)
    return [g for g in members.values() if len(g) > 1]


def apply(feed: Feed, _previous: list[Feed]) -> None:
    table = feed.tables.get("stops.txt")
    if table is None:
        return
    stop_times = feed.tables.get("stop_times.txt")
    calls = Counter(st["stop_id"] for st in stop_times.rows) if stop_times else {}
    candidates = [
        s
        for s in table.rows
        if s.get("location_type", "") in ("", "0")
        and not s.get("parent_station")
        and s.get("stop_lat")
        and s.get("stop_lon")
    ]
    taken = {s["stop_id"] for s in table.rows}
    stations: list[dict[str, str]] = []
    for group in _groups(candidates):
        group.sort(key=lambda s: s["stop_id"])
        ids = [s["stop_id"] for s in group]
        zones = {s.get("stop_timezone", "") for s in group}
        station_id = "-".join(ids)
        if len(zones) > 1 or station_id in taken:
            log.warning("stops %s: not grouped (timezones %s)", ids, sorted(zones))
            continue
        named = max(group, key=lambda s: calls.get(s["stop_id"], 0))
        station = {
            "stop_id": station_id,
            "stop_name": named.get("stop_name", ""),
            "stop_lat": f"{sum(float(s['stop_lat']) for s in group) / len(group):.6f}",
            "stop_lon": f"{sum(float(s['stop_lon']) for s in group) / len(group):.6f}",
            "stop_timezone": zones.pop(),
            "location_type": "1",
        }
        for stop in group:
            stop["location_type"] = "0"
            stop["parent_station"] = station_id
        stations.append(station)
        log.info("stops %s: grouped as station %s", ids, station["stop_name"])
    if not stations:
        return
    for column in ("location_type", "parent_station"):
        if column not in table.columns:
            table.columns.append(column)
    table.rows.extend(stations)
