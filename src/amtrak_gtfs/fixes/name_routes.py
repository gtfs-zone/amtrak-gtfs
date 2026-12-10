"""Name routes that share a route_long_name across agencies by their agency.

Amtrak gives generic names to routes of other operators: Shore Line East and
MARC both run "Commuter Rail". A route whose route_long_name is shared with a
route of another agency, and is its agency's only route of that name, is
renamed to its agency_name; the old name moves to route_desc. Routes with a
route_short_name are left, as are names shared within one agency.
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
    agencies = feed.tables.get("agency.txt")
    if routes is None or agencies is None:
        return
    agency_names = {
        a.get("agency_id", ""): a.get("agency_name", "") for a in agencies.rows
    }
    by_name: dict[str, list[dict[str, str]]] = defaultdict(list)
    for route in routes.rows:
        if route.get("route_long_name") and not route.get("route_short_name"):
            by_name[route["route_long_name"]].append(route)
    renamed = 0
    for name, group in by_name.items():
        per_agency: dict[str, int] = defaultdict(int)
        for route in group:
            per_agency[route.get("agency_id", "")] += 1
        if len(per_agency) < 2:
            continue
        for route in group:
            agency_id = route.get("agency_id", "")
            new = agency_names.get(agency_id, "")
            if per_agency[agency_id] > 1 or not new or new == name:
                log.warning(
                    "route %s (%s): name shared with other agencies; not renamed",
                    route["route_id"],
                    name,
                )
                continue
            if "route_desc" not in routes.columns:
                routes.columns.append("route_desc")
            route["route_desc"] = route.get("route_desc") or name
            route["route_long_name"] = new
            renamed += 1
            log.info("route %s: %s -> %s", route["route_id"], name, new)
    if renamed:
        log.info("renamed %d routes sharing a name across agencies", renamed)
