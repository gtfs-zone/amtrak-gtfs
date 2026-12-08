"""Give trips without a shape one stitched from other shapes.

A trip with no shape_id (e.g. MARC and Shore Line East trains on the
Northeast Corridor, an Acela via Route 128, a Maple Leaf on VIA's line) gets
a shape built from shapes of trips with the same route_type. From its first
stop, the shape passing the most following stops in order, each within _NEAR
and no stop-to-stop stretch over _DETOUR times the straight distance plus
_SLACK, gives the piece up to the last of them; the next piece starts there.
Each piece runs from the point of its shape nearest its first stop to the one
nearest its last. A shape is named after its end stops and a hash of its
points, so a rebuild gives the same id and trips stitched to the same line
share one. A trip with a stop no shape reaches keeps no shape.
"""

from __future__ import annotations

import hashlib
import itertools
import logging
import math
from typing import TYPE_CHECKING

from amtrak_gtfs import shapes as geo
from amtrak_gtfs.shapes import Lines, project, xy

if TYPE_CHECKING:
    from amtrak_gtfs.feed import Feed
    from amtrak_gtfs.shapes import Point

log = logging.getLogger(__name__)

# Coarse shapes can pass a station by a chord far off the track (Martin State
# Airport, 808 m)
_NEAR = 1000.0
_DETOUR = 2.0
_SLACK = 2000.0


def _dist(a: Point, b: Point) -> float:
    return math.hypot(*xy(a, b))


class _Along:
    """Distances along shapes, built when first needed."""

    def __init__(self, lines: Lines) -> None:
        self.lines = lines
        self._cum: dict[str, list[float]] = {}

    def at(self, shape_id: str, seg: int, p: Point) -> tuple[float, Point]:
        """Distance along shape_id to the point of segment seg nearest p, and
        that point."""
        line = self.lines.lines[shape_id]
        if shape_id not in self._cum:
            cum = [0.0]
            for a, b in itertools.pairwise(line):
                cum.append(cum[-1] + _dist(a, b))
            self._cum[shape_id] = cum
        b = line[min(seg + 1, len(line) - 1)]
        q = project(p, line[seg], b)
        return self._cum[shape_id][seg] + _dist(line[seg], q), q


def _walk(
    lines: Lines, along: _Along, shape_id: str, seg: int, stops: list[Point], step: int
) -> list[tuple[int, float, Point]]:
    """Segment, distance along and nearest point of shape_id for stops[0] (at
    segment seg) and each following stop it passes in order, running forward
    (step 1) or backward (step -1)."""
    grid = lines.grid(shape_id)
    last = len(lines.lines[shape_id]) - 2
    dist, q = along.at(shape_id, seg, stops[0])
    found = [(seg, dist, q)]
    for prev, stop in itertools.pairwise(stops):
        seg = found[-1][0]
        near = (
            grid.nearest(stop, _NEAR, seg)
            if step == 1
            else grid.nearest(stop, _NEAR, 0, seg)
        )
        if near is None:
            break
        at = last if near[1] == -1 else near[1]
        dist, q = along.at(shape_id, at, stop)
        run = (dist - found[-1][1]) * step
        if run <= 0 or run > _DETOUR * _dist(prev, stop) + _SLACK:
            break
        found.append((at, dist, q))
    return found


def _piece(
    line: list[Point], a: tuple[int, float, Point], b: tuple[int, float, Point]
) -> list[Point]:
    """line from a's point to b's, either way along it."""
    if a[1] <= b[1]:
        return [a[2], *line[a[0] + 1 : b[0] + 1], b[2]]
    return [a[2], *line[b[0] + 1 : a[0] + 1][::-1], b[2]]


def _stitch(
    lines: Lines, along: _Along, stops: list[Point]
) -> tuple[list[Point], list[str]] | None:
    """A line through stops in order from pieces of lines, and the shapes
    used, None if some stop is not reached."""
    out: list[Point] = []
    used: list[str] = []
    i = 0
    while i < len(stops) - 1:
        best = None
        for shape_id, seg in lines.near(stops[i], _NEAR):
            for step in (1, -1):
                found = _walk(lines, along, shape_id, seg, stops[i:], step)
                if len(found) < 2:
                    continue
                off = sum(
                    _dist(q, s) for (_, _, q), s in zip(found, stops[i:], strict=False)
                )
                key = (-len(found), off, shape_id)
                if best is None or key < best[0]:
                    best = (key, shape_id, found)
        if best is None:
            return None
        _, shape_id, found = best
        piece = _piece(lines.lines[shape_id], found[0], found[-1])
        for p in piece:
            if not out or p != out[-1]:
                out.append(p)
        used.append(shape_id)
        i += len(found) - 1
    return out, used


def _shape(
    shapes: geo.Shapes, pool: tuple[Lines, _Along], stop_ids: tuple[str, ...]
) -> str | None:
    """The id of a shape stitched through stop_ids, added to shapes, named
    after its end stops and points so identical lines share one."""
    stitched = (
        _stitch(*pool, [shapes.positions[s] for s in stop_ids])
        if len(stop_ids) > 1
        else None
    )
    if stitched is None:
        log.debug("no shapes reach every stop of %s", "-".join(stop_ids))
        return None
    line, used = stitched
    digest = hashlib.sha256(repr(line).encode()).hexdigest()[:8]
    shape_id = f"{stop_ids[0]}-{stop_ids[-1]}-{digest}"
    if shape_id not in shapes.lines:
        shapes.lines[shape_id] = line
        log.info("shape %s stitched from shapes %s", shape_id, ", ".join(used))
    return shape_id


def apply(feed: Feed, _previous: list[Feed]) -> None:
    shapes = geo.read(feed)
    if shapes is None:
        return
    trips = feed.tables["trips.txt"]
    routes = feed.tables.get("routes.txt")
    if "shape_id" not in trips.columns:
        trips.columns.append("shape_id")
    route_type = (
        {r["route_id"]: r.get("route_type", "") for r in routes.rows} if routes else {}
    )
    by_type: dict[str, set[str]] = {}
    for trip in trips.rows:
        if trip.get("shape_id") in shapes.lines:
            by_type.setdefault(route_type.get(trip["route_id"], ""), set()).add(
                trip["shape_id"]
            )
    missing = [t for t in trips.rows if not t.get("shape_id")]
    if not missing:
        return
    by_trip: dict[str, list[dict[str, str]]] = {}
    for row in feed.tables["stop_times.txt"].rows:
        by_trip.setdefault(row["trip_id"], []).append(row)
    pools: dict[str, tuple[Lines, _Along]] = {}
    made: dict[tuple[str, tuple[str, ...]], str | None] = {}
    for trip in missing:
        kind = route_type.get(trip.get("route_id", ""), "")
        rows = sorted(
            by_trip.get(trip["trip_id"], []), key=lambda r: int(r["stop_sequence"])
        )
        stop_ids = tuple(r["stop_id"] for r in rows if r["stop_id"] in shapes.positions)
        key = (kind, stop_ids)
        if key not in made:
            if kind not in pools:
                lines = Lines(
                    {s: shapes.lines[s] for s in sorted(by_type.get(kind, ()))}
                )
                pools[kind] = (lines, _Along(lines))
            made[key] = _shape(shapes, pools[kind], stop_ids)
        if made[key]:
            trip["shape_id"] = made[key]
    log.info(
        "%d of %d trips without a shape given one",
        sum(1 for t in missing if t.get("shape_id")),
        len(missing),
    )
    geo.write(feed, shapes, {s for s in made.values() if s})
