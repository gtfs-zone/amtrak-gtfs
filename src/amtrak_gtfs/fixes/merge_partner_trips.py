"""Merge a partner agency's section of a train into the train's own trip.

A jointly run train can be listed twice, once per agency, on routes of the
same name and type: Amtrak's Maple Leaf (63/64, New York - Toronto) stops in
Canada only at Niagara Falls and Toronto, and VIA Rail's 7097/7098 run the
same train between Toronto and the border with the local stops (Oakville,
Aldershot, Grimsby, St. Catharines). Riders and live tracking see two trains
on one track.

A partner trip matches a trip with more stops on the other agency's route when
that trip serves both its end stops, leaving the first at the same time (or
reaching the last at the same time), and runs on every date the partner runs.
Buses of two operators leaving one stop together and then parting do not
match. Its stops the
trip lacks are inserted where their times fall between the trip's own, with
their pickup and drop-off types, and the partner trip is removed. A partner
with a stop that fits nowhere is left as it is.
"""

from __future__ import annotations

import logging
from collections import defaultdict
from typing import TYPE_CHECKING

from amtrak_gtfs.gtfs_time import seconds
from amtrak_gtfs.services import Services

if TYPE_CHECKING:
    from amtrak_gtfs.feed import Feed

log = logging.getLogger(__name__)

type Row = dict[str, str]


def _arrival(row: Row) -> int:
    return seconds(row.get("arrival_time") or row["departure_time"])


def _departure(row: Row) -> int:
    return seconds(row.get("departure_time") or row["arrival_time"])


def _ends_match(partner: list[Row], main: list[Row]) -> bool:
    """Whether main serves both end stops of partner, at the same departure
    from the first or the same arrival at the last."""
    first, last = partner[0], partner[-1]
    at = {r["stop_id"]: r for r in main}
    if first["stop_id"] not in at or last["stop_id"] not in at:
        return False
    return _departure(at[first["stop_id"]]) == _departure(first) or _arrival(
        at[last["stop_id"]]
    ) == _arrival(last)


def _merged(partner: list[Row], main: list[Row]) -> list[Row] | None:
    """main with partner's other stops inserted by time, or None if one does
    not fit between two of main's stops."""
    served = {r["stop_id"] for r in main}
    merged = list(main)
    for row in partner:
        if row["stop_id"] in served:
            continue
        slot = next(
            (
                i
                for i in range(1, len(merged))
                if _departure(merged[i - 1]) <= _arrival(row)
                and _departure(row) <= _arrival(merged[i])
            ),
            None,
        )
        if slot is None:
            return None
        merged.insert(slot, {**row, "trip_id": main[0]["trip_id"]})
    return merged


def apply(feed: Feed, _previous: list[Feed]) -> None:
    routes = feed.tables.get("routes.txt")
    trips_table = feed.tables.get("trips.txt")
    stop_times = feed.tables.get("stop_times.txt")
    if routes is None or trips_table is None or stop_times is None:
        return
    groups: dict[tuple[str, str], list[Row]] = defaultdict(list)
    for route in routes.rows:
        name = route.get("route_long_name", "")
        if name:
            groups[name, route["route_type"]].append(route)
    # route_id -> routes of the same name and type run by another agency
    partners = {
        route["route_id"]: [
            other["route_id"]
            for other in group
            if other.get("agency_id", "") != route.get("agency_id", "")
        ]
        for group in groups.values()
        for route in group
    }
    partners = {r: others for r, others in partners.items() if others}
    if not partners:
        return

    trips = {t["trip_id"]: t for t in trips_table.rows if t["route_id"] in partners}
    times: dict[str, list[Row]] = defaultdict(list)
    for row in stop_times.rows:
        if row["trip_id"] in trips:
            times[row["trip_id"]].append(row)
    for rows in times.values():
        rows.sort(key=lambda r: int(r["stop_sequence"]))
    by_route: dict[str, list[str]] = defaultdict(list)
    for trip_id in times:
        by_route[trips[trip_id]["route_id"]].append(trip_id)
    services = Services(feed)
    dates = {s: services.dates(s) for s in {t["service_id"] for t in trips.values()}}

    merged: dict[str, list[Row]] = {}
    dropped: set[str] = set()
    for trip_id, rows in times.items():
        trip = trips[trip_id]
        mains = [
            main_id
            for other in partners[trip["route_id"]]
            for main_id in by_route[other]
            if main_id not in dropped
            and len(times[main_id]) > len(rows)
            and dates[trip["service_id"]] <= dates[trips[main_id]["service_id"]]
            and _ends_match(rows, times[main_id])
        ]
        if len(mains) != 1:
            if mains:
                log.warning(
                    "trip %s (%s) matches %d trips of another agency; not merged",
                    trip_id,
                    trip.get("trip_short_name", ""),
                    len(mains),
                )
            continue
        main_id = mains[0]
        result = _merged(rows, merged.get(main_id, times[main_id]))
        if result is None:
            log.warning(
                "trip %s (%s): stops do not fit between those of %s; not merged",
                trip_id,
                trip.get("trip_short_name", ""),
                main_id,
            )
            continue
        merged[main_id] = result
        dropped.add(trip_id)
        log.info(
            "merged %s (%s) into %s (%s): +%d stops",
            trip_id,
            trip.get("trip_short_name", ""),
            main_id,
            trips[main_id].get("trip_short_name", ""),
            len(result) - len(times[main_id]),
        )
    if not dropped:
        return

    for rows in merged.values():
        for i, row in enumerate(rows, 1):
            row["stop_sequence"] = str(i)
    stop_times.rows = [
        r
        for r in stop_times.rows
        if r["trip_id"] not in dropped and r["trip_id"] not in merged
    ] + [r for rows in merged.values() for r in rows]
    trips_table.rows = [t for t in trips_table.rows if t["trip_id"] not in dropped]
    transfers = feed.tables.get("transfers.txt")
    if transfers is not None:
        transfers.rows = [
            r
            for r in transfers.rows
            if r.get("from_trip_id") not in dropped
            and r.get("to_trip_id") not in dropped
        ]
