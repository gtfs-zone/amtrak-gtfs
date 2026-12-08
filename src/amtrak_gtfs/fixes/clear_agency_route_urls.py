"""Clear route_url where it repeats an agency_url.

Upstream gives every Thruway route and most train routes amtrak.com or the
Thruway services page, which are also agency URLs. route_url is meant for a
page about the route itself; a consumer falls back to agency_url without it.
Matches any agency, not just the route's own, as the validator does.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from amtrak_gtfs.feed import Feed

log = logging.getLogger(__name__)


def apply(feed: Feed, _previous: list[Feed]) -> None:
    agencies = feed.tables.get("agency.txt")
    routes = feed.tables.get("routes.txt")
    if agencies is None or routes is None:
        return
    urls = {r.get("agency_url", "") for r in agencies.rows} - {""}
    cleared = 0
    for row in routes.rows:
        if row.get("route_url") in urls:
            row["route_url"] = ""
            cleared += 1
    log.info("cleared route_url on %d routes", cleared)
