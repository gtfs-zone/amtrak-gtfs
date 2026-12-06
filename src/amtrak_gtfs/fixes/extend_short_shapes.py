"""Extend shapes that end before their trips' first or last stops.

A trip's leading or trailing stops are beyond its shape when the nearest point
of the shape to them is the shape's end and they are over _BEYOND away (e.g.
Capitol Corridor shape 59 stops at Martinez, 25-84 km short of Suisun to
Sacramento). The shape is extended with the part of another shape that runs on
from within _JOIN of that end, in the same direction, and brings every such
stop within _NEAR. An extended shape reaches its stops, so a rerun changes
nothing.
"""

from __future__ import annotations

import logging
import math
from typing import TYPE_CHECKING

from amtrak_gtfs import shapes as geo
from amtrak_gtfs.shapes import nearest, xy

if TYPE_CHECKING:
    from amtrak_gtfs.feed import Feed
    from amtrak_gtfs.shapes import Point

log = logging.getLogger(__name__)

_BEYOND = 1000.0
_JOIN = 50.0
_NEAR = 500.0


def _beyond_end(stops: list[Point], line: list[Point]) -> list[Point]:
    """Trailing stops whose nearest point on line is its end, over _BEYOND."""
    found: list[Point] = []
    for stop in reversed(stops):
        dist, at = nearest(stop, line)
        if at != -1 or dist <= _BEYOND:
            break
        found.append(stop)
    return found


def _tail(
    line: list[Point], missing: list[Point], others: dict[str, list[Point]]
) -> tuple[str, list[Point]] | None:
    """A shape and its points after line's end that reach every missing stop,
    up to the segment nearest the last of them (missing[0])."""
    end = line[-1]
    for shape_id, other in others.items():
        for i, p in enumerate(other[:-1]):
            if math.hypot(*xy(p, end)) > _JOIN:
                continue
            rest = [end, *other[i + 1 :]]
            if all(nearest(stop, rest)[0] <= _NEAR for stop in missing):
                at = nearest(missing[0], rest)[1]
                return shape_id, rest[1 : None if at == -1 else at + 2]
    return None


def apply(feed: Feed, _previous: list[Feed]) -> None:
    shapes = geo.read(feed)
    if shapes is None:
        return
    lines = shapes.lines
    extended: set[str] = set()
    for shape_id, stop_patterns in shapes.patterns.items():
        for stop_ids in sorted(stop_patterns):
            line = lines[shape_id]
            points = [shapes.positions[s] for s in stop_ids if s in shapes.positions]
            others = {k: v for k, v in lines.items() if k != shape_id}
            for reverse in (False, True):
                ordered = line[::-1] if reverse else line
                missing = _beyond_end(points[::-1] if reverse else points, ordered)
                if not missing:
                    continue
                candidates = (
                    {k: v[::-1] for k, v in others.items()} if reverse else others
                )
                found = _tail(ordered, missing, candidates)
                if found is None:
                    log.warning(
                        "shape %s ends %d stops short of %s; no shape continues it",
                        shape_id,
                        len(missing),
                        "-".join(stop_ids),
                    )
                    continue
                source, rest = found
                line = [*rest[::-1], *line] if reverse else [*line, *rest]
                extended.add(shape_id)
                log.info(
                    "shape %s %s with %d points of shape %s",
                    shape_id,
                    "started" if reverse else "extended",
                    len(rest),
                    source,
                )
            lines[shape_id] = line
    geo.write(feed, shapes, extended)
