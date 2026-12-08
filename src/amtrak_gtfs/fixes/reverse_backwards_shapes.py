"""Reverse shapes drawn against the direction of every trip using them.

A trip runs against its shape when, from stop to stop, the segment nearest
each stop goes back along the shape more often than forward (e.g. Valley
Flyer shapes 315 and 320 drawn northbound for southbound trips, Wolverine
shape 53 drawn Chicago to Pontiac for trains to Chicago). Counting steps
rather than comparing the ends keeps a trip that runs out and back along a
spur (Floridian to Tampa) forward. A shape is reversed only when every
trip using it runs against it, so a rerun changes nothing.
"""

from __future__ import annotations

import logging
from itertools import pairwise
from typing import TYPE_CHECKING

from amtrak_gtfs import shapes as geo
from amtrak_gtfs.shapes import nearest

if TYPE_CHECKING:
    from amtrak_gtfs.feed import Feed
    from amtrak_gtfs.shapes import Point


log = logging.getLogger(__name__)


def _backwards(stops: list[Point], line: list[Point]) -> bool:
    """Whether the stops step back along line more often than forward."""
    last = len(line) - 1
    at = [last if (i := nearest(s, line)[1]) == -1 else i for s in stops]
    back = sum(b < a for a, b in pairwise(at))
    forward = sum(b > a for a, b in pairwise(at))
    return back > forward


def apply(feed: Feed, _previous: list[Feed]) -> None:
    shapes = geo.read(feed)
    if shapes is None:
        return
    reversed_: set[str] = set()
    for shape_id, stop_patterns in sorted(shapes.patterns.items()):
        line = shapes.lines[shape_id]
        if len(line) < 2:
            continue
        if all(
            _backwards([shapes.positions[s] for s in p if s in shapes.positions], line)
            for p in stop_patterns
        ):
            shapes.lines[shape_id] = line[::-1]
            reversed_.add(shape_id)
            log.info("shape %s reversed to its trips' direction", shape_id)
    geo.write(feed, shapes, reversed_)
