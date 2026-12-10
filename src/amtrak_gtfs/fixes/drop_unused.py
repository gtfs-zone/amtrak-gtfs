"""Drop routes, agencies, services and shapes no trip uses.

Earlier steps remove trips (expired services, merged partner trips, through
cars), which can leave a route with no trips, such as VIA's "Temporary
Substitute Service for Train" once its last service ends. A route without
trips is dropped, then an agency without routes, and services (calendar and
calendar_dates) and shapes no trip references.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from amtrak_gtfs.feed import Feed

log = logging.getLogger(__name__)


def _keep(feed: Feed, name: str, column: str, used: set[str]) -> int:
    """Keep rows of name whose column is in used; return how many went."""
    table = feed.tables.get(name)
    if table is None or column not in table.columns:
        return 0
    before = len(table.rows)
    table.rows = [r for r in table.rows if r[column] in used]
    return before - len(table.rows)


def apply(feed: Feed, _previous: list[Feed]) -> None:
    trips = feed.tables.get("trips.txt")
    if trips is None:
        return
    routes = _keep(feed, "routes.txt", "route_id", {t["route_id"] for t in trips.rows})
    agencies = 0
    route_table = feed.tables.get("routes.txt")
    if route_table is not None and "agency_id" in route_table.columns:
        used = {r["agency_id"] for r in route_table.rows}
        agencies = _keep(feed, "agency.txt", "agency_id", used)
    services = {t["service_id"] for t in trips.rows}
    calendar = _keep(feed, "calendar.txt", "service_id", services)
    calendar += _keep(feed, "calendar_dates.txt", "service_id", services)
    shapes = {t.get("shape_id", "") for t in trips.rows}
    shape_points = _keep(feed, "shapes.txt", "shape_id", shapes)
    if routes or agencies or calendar or shape_points:
        log.info(
            "dropped unused rows: %d routes, %d agencies, %d calendar rows, "
            "%d shape points",
            routes,
            agencies,
            calendar,
            shape_points,
        )
