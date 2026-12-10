"""Color routes by mode: red for rail, green for buses, white text.

Upstream gives every route CAE4F1 on black. Amtrak's network map draws train
routes in red and Thruway connecting buses in green; this sets the same scheme
by route_type (basic and extended types). Other modes keep their colors.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from amtrak_gtfs.feed import Feed

log = logging.getLogger(__name__)

RAIL = "D2232A"
BUS = "00843D"
TEXT = "FFFFFF"


def _color(route_type: str) -> str | None:
    if not route_type.isdigit():
        return None
    value = int(route_type)
    if value in (0, 1, 2, 12) or 100 <= value < 200 or 400 <= value < 500:
        return RAIL
    if value in (3, 11) or 200 <= value < 300 or 700 <= value < 800:
        return BUS
    return None


def apply(feed: Feed, _previous: list[Feed]) -> None:
    routes = feed.tables.get("routes.txt")
    if routes is None:
        return
    for column in ("route_color", "route_text_color"):
        if column not in routes.columns:
            routes.columns.append(column)
    counts = {RAIL: 0, BUS: 0}
    for row in routes.rows:
        color = _color(row.get("route_type", ""))
        if color is None:
            continue
        row["route_color"] = color
        row["route_text_color"] = TEXT
        counts[color] += 1
    log.info("colored %d rail and %d bus routes", counts[RAIL], counts[BUS])
