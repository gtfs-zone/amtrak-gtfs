"""Move a trip filed under the wrong route to the route that serves its stops.

A trip sharing no stop with any other trip of its route, whose stops are all
served by exactly one other route of the same route_type, moves to that route.
Upstream lists Shore Line East 9638 (New Haven to Old Saybrook) under MARC.
"""

from __future__ import annotations

import logging
from collections import defaultdict
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from amtrak_gtfs.feed import Feed

log = logging.getLogger(__name__)


def apply(feed: Feed, _previous: list[Feed]) -> None:
    routes = feed.tables.get("routes.txt")
    trips = feed.tables.get("trips.txt")
    stop_times = feed.tables.get("stop_times.txt")
    if routes is None or trips is None or stop_times is None:
        return
    route_type = {r["route_id"]: r.get("route_type", "") for r in routes.rows}
    trip_stops: dict[str, set[str]] = defaultdict(set)
    for row in stop_times.rows:
        trip_stops[row["trip_id"]].add(row["stop_id"])
    # stop_id -> route_id -> number of the route's trips calling there
    calls: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    route_trips: dict[str, int] = defaultdict(int)
    for trip in trips.rows:
        route_trips[trip["route_id"]] += 1
        for stop in trip_stops[trip["trip_id"]]:
            calls[stop][trip["route_id"]] += 1

    moves: list[tuple[dict[str, str], str]] = []
    for trip in trips.rows:
        stops = trip_stops[trip["trip_id"]]
        route = trip["route_id"]
        if (
            not stops
            or route_trips[route] < 2
            or any(calls[s][route] > 1 for s in stops)
        ):
            continue
        candidates = {
            r
            for r in set.intersection(*(set(calls[s]) for s in stops))
            if r != route and route_type.get(r) == route_type.get(route)
        }
        if len(candidates) == 1:
            moves.append((trip, candidates.pop()))
    for trip, target in moves:
        log.info(
            "trip %s (%s): route %s -> %s",
            trip["trip_id"],
            trip.get("trip_short_name", ""),
            trip["route_id"],
            target,
        )
        trip["route_id"] = target
