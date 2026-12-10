"""Fill wheelchair_accessible, bikes_allowed and bus timepoints.

Upstream leaves trip accessibility and bike columns out and marks every stop
time as exact. Amtrak says accessible space is on all trains and every
connecting coach is lift-equipped, so every trip gets wheelchair_accessible 1.
Amtrak trains on routes Amtrak lists as taking full-size bicycles (carry-on
racks or trainside checked, amtrak.com/bring-your-bicycle-onboard) get
bikes_allowed 1; other trips keep the column empty (no information). Bus stop
times after the first stop get timepoint 0: Thruway buses connect to trains
on road times, only their departure is scheduled. Existing accessibility and
bike values are kept.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from amtrak_gtfs.feed import Feed, Table

log = logging.getLogger(__name__)

AGENCY = "Amtrak"

# Route names on Amtrak's bike pages (carry-on, trainside checked, Auto Train
# and the Downstate Illinois services from the bike FAQ), as named upstream.
BIKE_ROUTES = frozenset(
    {
        "Adirondack",
        "Amtrak Cascades",
        "Amtrak Hartford Line",
        "Auto Train",
        "Blue Water",
        "California Zephyr",
        "Capitol Corridor",
        "Cardinal",
        "Carl Sandburg",
        "Carolinian",
        "City of New Orleans",
        "Coast Starlight",
        "Crescent",
        "Downeaster",
        "Empire Builder",
        "Empire Service",
        "Ethan Allen Express",
        "Floridian",
        "Gold Runner",
        "Illini",
        "Illinois Zephyr",
        "Keystone Service",
        "Lake Shore Limited",
        "Lincoln Service",
        "Lincoln Service Missouri River Runner",
        "Maple Leaf",
        "Missouri River Runner",
        "Northeast Regional",
        "Pacific Surfliner",
        "Palmetto",
        "Pennsylvanian",
        "Pere Marquette",
        "Piedmont",
        "Saluki",
        "Silver Meteor",
        "Southwest Chief",
        "Sunset Limited",
        "Texas Eagle",
        "Valley Flyer",
        "Vermonter",
        "Wolverine",
    }
)


def _is_rail(route_type: str) -> bool:
    return route_type == "2" or (route_type.isdigit() and 100 <= int(route_type) < 200)


def _is_bus(route_type: str) -> bool:
    return route_type in ("3", "11") or (
        route_type.isdigit() and 200 <= int(route_type) < 300
    )


def _column(table: Table, name: str) -> None:
    if name not in table.columns:
        table.columns.append(name)


def apply(feed: Feed, _previous: list[Feed]) -> None:
    trips = feed.tables.get("trips.txt")
    routes = feed.tables.get("routes.txt")
    if trips is None or routes is None:
        return
    agencies = feed.tables.get("agency.txt")
    amtrak = {
        a.get("agency_id", "")
        for a in (agencies.rows if agencies else [])
        if a.get("agency_name") == AGENCY
    }
    bike_routes = {
        r["route_id"]
        for r in routes.rows
        if r.get("agency_id", "") in amtrak
        and _is_rail(r.get("route_type", ""))
        and r.get("route_long_name") in BIKE_ROUTES
    }
    bus_routes = {
        r["route_id"] for r in routes.rows if _is_bus(r.get("route_type", ""))
    }

    _column(trips, "wheelchair_accessible")
    _column(trips, "bikes_allowed")
    bikes = 0
    bus_trips: set[str] = set()
    for trip in trips.rows:
        if not trip.get("wheelchair_accessible"):
            trip["wheelchair_accessible"] = "1"
        if trip["route_id"] in bike_routes and not trip.get("bikes_allowed"):
            trip["bikes_allowed"] = "1"
            bikes += 1
        if trip["route_id"] in bus_routes:
            bus_trips.add(trip["trip_id"])

    stop_times = feed.tables.get("stop_times.txt")
    approximate = 0
    if stop_times is not None:
        _column(stop_times, "timepoint")
        first: dict[str, int] = {}
        for row in stop_times.rows:
            if row["trip_id"] in bus_trips:
                sequence = int(row["stop_sequence"])
                first[row["trip_id"]] = min(
                    first.get(row["trip_id"], sequence), sequence
                )
        for row in stop_times.rows:
            trip_id = row["trip_id"]
            if trip_id in first and int(row["stop_sequence"]) != first[trip_id]:
                row["timepoint"] = "0"
                approximate += 1
    log.info(
        "%d trips accessible, %d with bikes, %d bus stop times approximate",
        len(trips.rows),
        bikes,
        approximate,
    )
