"""Split catch-all bus routes into lines named by their end stops.

A bus route whose route_long_name is shared with another route (every
Thruway operator's route is "Amtrak Thruway Connecting Service", one of them
with 300 trips from Seattle to Fort Myers) is split into one route per line:

- a stop pattern is the set of a trip's stops and its two end stops, either
  direction
- a pattern is a line's main pattern unless its stops lie within another
  pattern sharing one of its end stops; main patterns with the same end
  stops form one line
- other patterns, largest first, join the line with the most trips so far
  among the lines of the patterns containing them

Each line is named "<A> - <B>" from its most common first and last stop, each
end by the most common headsign of trips ending there, else its stop_name.
The old route_long_name moves to route_desc.
"""

from __future__ import annotations

import logging
from collections import Counter, defaultdict
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from amtrak_gtfs.feed import Feed

log = logging.getLogger(__name__)

_BUS = "3"

type Pattern = tuple[frozenset[str], frozenset[str]]


def _contains(outer: Pattern, inner: Pattern) -> bool:
    return inner[0] < outer[0] and bool(inner[1] & outer[1])


def _lines(patterns: Counter[Pattern]) -> dict[Pattern, frozenset[str]]:
    """Map each pattern to its line's end stops."""
    main = [p for p in patterns if not any(_contains(q, p) for q in patterns)]
    trips: Counter[frozenset[str]] = Counter()
    for p in main:
        trips[p[1]] += patterns[p]
    line = {p: p[1] for p in main}
    # Larger patterns first, so every container already has a line
    for p in sorted(patterns, key=lambda p: (-len(p[0]), sorted(p[0]))):
        if p not in line:
            ends = {line[q] for q in patterns if _contains(q, p)}
            line[p] = min(ends, key=lambda e: (-trips[e], sorted(e)))
            trips[line[p]] += patterns[p]
    return line


def apply(feed: Feed, _previous: list[Feed]) -> None:
    routes = feed.tables.get("routes.txt")
    trips = feed.tables.get("trips.txt")
    stop_times = feed.tables.get("stop_times.txt")
    if routes is None or trips is None or stop_times is None:
        return
    names = Counter(r.get("route_long_name", "") for r in routes.rows)
    shared = {
        r["route_id"]
        for r in routes.rows
        if r.get("route_type") == _BUS
        and not r.get("route_short_name")
        and names[r.get("route_long_name", "")] > 1
    }
    if not shared:
        return

    calls: dict[str, list[tuple[int, str]]] = defaultdict(list)
    for row in stop_times.rows:
        calls[row["trip_id"]].append((int(row["stop_sequence"]), row["stop_id"]))
    stops_of = {t: [s for _, s in sorted(c)] for t, c in calls.items()}
    headsigns: dict[str, Counter[str]] = defaultdict(Counter)
    for trip in trips.rows:
        stops = stops_of.get(trip["trip_id"])
        if stops and trip.get("trip_headsign"):
            headsigns[stops[-1]][trip["trip_headsign"]] += 1
    stop_table = feed.tables.get("stops.txt")
    stop_names = {
        r["stop_id"]: r.get("stop_name", "")
        for r in (stop_table.rows if stop_table else [])
    }

    def name(stop: str) -> str:
        counts = headsigns.get(stop)
        if counts:
            return min(counts, key=lambda h: (-counts[h], h))
        return stop_names.get(stop) or stop

    by_route: dict[str, list[dict[str, str]]] = defaultdict(list)
    for trip in trips.rows:
        if trip["route_id"] in shared and stops_of.get(trip["trip_id"]):
            by_route[trip["route_id"]].append(trip)

    if "route_desc" not in routes.columns:
        routes.columns.append("route_desc")
    new_rows = []
    for route in routes.rows:
        route_id = route["route_id"]
        if route_id not in shared or not by_route[route_id]:
            new_rows.append(route)
            continue

        def pattern(trip: dict[str, str]) -> Pattern:
            stops = stops_of[trip["trip_id"]]
            return frozenset(stops), frozenset((stops[0], stops[-1]))

        patterns = Counter(pattern(t) for t in by_route[route_id])
        line_of = _lines(patterns)
        ends: dict[frozenset[str], Counter[tuple[str, str]]] = defaultdict(Counter)
        for trip in by_route[route_id]:
            stops = stops_of[trip["trip_id"]]
            ends[line_of[pattern(trip)]][stops[0], stops[-1]] += 1
        line_ids = {}
        for line, counts in sorted(ends.items(), key=lambda e: sorted(e[0])):
            first, last = min(counts, key=lambda e: (-counts[e], e))
            line_id = f"{route_id}-{first}-{last}"
            line_ids[line] = line_id
            new_rows.append(
                route
                | {
                    "route_id": line_id,
                    "route_long_name": f"{name(first)} - {name(last)}",
                    "route_desc": route.get("route_long_name", ""),
                }
            )
        for trip in by_route[route_id]:
            trip["route_id"] = line_ids[line_of[pattern(trip)]]
        log.info(
            "route %s (%d trips): %d lines",
            route_id,
            len(by_route[route_id]),
            len(line_ids),
        )
    routes.rows = new_rows
