"""Route shapes through intermediate stops they pass by.

A trip that reverses at a station (e.g. Keystone and Pennsylvanian trains at
Philadelphia 30th Street, Surfliners at Los Angeles Union Station) can have a
shape that cuts across the junction, or turns back short of the station
(Vermonter and Valley Flyer at Springfield), missing it by over _FAR. Such a
stop gets a detour taken from shapes that do serve it, passing it within _NEAR
and at most half as far as this shape: one that leaves this shape (within
_JOIN, in the same direction) between the previous stop and the station and
reaches the station, and one that runs from the station back onto this shape
before the next stop. A trip's first stop gets only the leg out of the
station, replacing the shape before it joins (Texas Eagle through cars at Los
Angeles, whose shape starts 3.3 km south and passes the station on the river),
and its last stop only the leg in, replacing the shape after it leaves. A
routed shape passes its stops, so a rerun changes nothing.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from amtrak_gtfs import shapes as geo
from amtrak_gtfs.shapes import Grid, nearest, project

if TYPE_CHECKING:
    from collections.abc import Iterator

    from amtrak_gtfs.feed import Feed
    from amtrak_gtfs.shapes import Point

log = logging.getLogger(__name__)

_FAR = 200.0
_NEAR = 300.0
_JOIN = 50.0
# Most points walked along a shape from the station looking for a join
_REACH = 200
# Most points followed along line past a join to tell its direction
_FOLLOW = 10


class _Lines:
    """Shapes with their grids and bounding boxes, built when first needed."""

    def __init__(self, lines: dict[str, list[Point]]) -> None:
        self.lines = lines
        self._grids: dict[str, Grid] = {}
        self.changed: set[str] = set()
        self.boxes = {
            k: (
                min(p[0] for p in v),
                max(p[0] for p in v),
                min(p[1] for p in v),
                max(p[1] for p in v),
            )
            for k, v in lines.items()
            if v
        }

    def grid(self, shape_id: str) -> Grid:
        if shape_id not in self._grids:
            self._grids[shape_id] = Grid(self.lines[shape_id])
        return self._grids[shape_id]

    def set(self, shape_id: str, line: list[Point]) -> None:
        self.lines[shape_id] = line
        self._grids.pop(shape_id, None)
        self.changed.add(shape_id)

    def near(self, p: Point, radius: float) -> Iterator[tuple[str, int]]:
        """Unchanged shapes passing within radius of p, with the segment
        nearest it."""
        # Degrees covering radius up to about 60 degrees latitude
        margin = radius / 55_000
        for shape_id, (lat0, lat1, lon0, lon1) in self.boxes.items():
            if shape_id in self.changed:
                continue
            if not (
                lat0 - margin <= p[0] <= lat1 + margin
                and lon0 - margin <= p[1] <= lon1 + margin
            ):
                continue
            found = self.grid(shape_id).nearest(p, radius)
            if found:
                line = self.lines[shape_id]
                yield shape_id, len(line) - 2 if found[1] == -1 else found[1]


def _legs(
    line: Grid, lo: int, hi: int, other: list[Point], at: int, step: int
) -> Iterator[tuple[bool, int, list[Point]]]:
    """Walk other from its segment at (nearest the station) in direction step
    to where it joins line[lo..hi], and yield the piece between join and station
    as an inbound leg (join to station) and/or an outbound one: inbound if
    other runs along line towards the join, outbound if away from it."""
    k = at if step == -1 else at + 1
    for _ in range(_REACH):
        beyond = k + step
        if not 0 <= beyond < len(other):
            return
        joined = line.nearest(other[k], _JOIN, lo, hi)
        if joined is None:
            k = beyond
            continue
        # Direction from the last of up to _FOLLOW points still on line, as
        # the first few can step back where other meets line at an angle
        then = None
        for n in range(beyond, beyond + step * _FOLLOW, step):
            found = (
                line.nearest(other[n], _JOIN, lo, hi) if 0 <= n < len(other) else None
            )
            if found is None:
                break
            then = found
        if then is None:
            return
        seg = hi if joined[1] == -1 else joined[1]
        seg2 = hi if then[1] == -1 else then[1]
        # Both ends of the segment nearest the station are kept
        piece = other[k : at + 2] if step == -1 else other[at : k + 1]
        # piece in other's order runs towards the station when step is -1
        to_station = piece if step == -1 else piece[::-1]
        if seg2 <= seg:
            yield True, seg, to_station
        if seg2 >= seg:
            yield False, seg, to_station[::-1]
        return


def _detour(
    lines: _Lines,
    shape_id: str,
    line: list[Point],
    lo: int,
    hi: int,
    stop: Point,
    dist: float,
    ends: tuple[bool, bool],
) -> tuple[list[Point], str, str] | None:
    """line, passing stop at dist, with a detour through stop between
    segments lo and hi, and the shapes the detour came from. ends says
    whether stop is the first or the last: line before (after) the detour is
    then dropped."""
    grid = Grid(line)
    # An empty leg before the first point (after the last) keeps none of line
    ins: list[tuple[int, list[Point], str]] = [(-1, [], "")] if ends[0] else []
    outs: list[tuple[int, list[Point], str]] = (
        [(len(line) - 1, [], "")] if ends[1] else []
    )
    for other_id, at in lines.near(stop, min(_NEAR, dist / 2)):
        if other_id == shape_id:
            continue
        for step in (-1, 1):
            for inbound, seg, piece in _legs(
                grid, lo, hi, lines.lines[other_id], at, step
            ):
                # A trip has no leg in to its first stop or out of its last
                if ends[0] if inbound else ends[1]:
                    continue
                # and starts or ends at the station, not past it
                if inbound and ends[1]:
                    piece = [*piece[:-1], project(stop, piece[-2], piece[-1])]
                if not inbound and ends[0]:
                    piece = [project(stop, piece[0], piece[1]), *piece[1:]]
                (ins if inbound else outs).append((seg, piece, other_id))
    best = None
    for i, piece_in, from_in in ins:
        for j, piece_out, from_out in outs:
            if i >= j:
                continue
            size = j - i + len(piece_in) + len(piece_out)
            if best is None or size < best[0]:
                joined = [*line[: i + 1], *piece_in, *piece_out, *line[j + 1 :]]
                routed = [
                    p for n, p in enumerate(joined) if n == 0 or p != joined[n - 1]
                ]
                best = (size, routed, from_in, from_out)
    return None if best is None else best[1:]


def _route(
    lines: _Lines,
    shape_id: str,
    stops: list[Point | None],
    ids: tuple[str, str, str],
) -> None:
    """Route shape_id through the middle of three consecutive stops (the
    first or last missing at the ends of a trip) if it passes over _FAR from
    it."""
    line = lines.lines[shape_id]
    grid = lines.grid(shape_id)
    stop = stops[1]
    if (
        stop is None
        or stops[0] is stops[2] is None
        or grid.nearest(stop, _FAR) is not None
    ):
        return
    dist, at = nearest(stop, line)
    last = len(line) - 2
    if at == -1:
        return
    lo, hi = (
        at if s is None else last if (found := nearest(s, line)[1]) == -1 else found
        for s in (stops[0], stops[2])
    )
    # A shape drawn against its trips' direction is routed reversed
    backwards = lo > hi
    if backwards:
        line = line[::-1]
        lo, at, hi = last - lo, last - at, last - hi
    ends = (stops[0] is None, stops[2] is None)
    lo = 0 if ends[0] else lo
    hi = last if ends[1] else hi
    if not lo <= at <= hi:
        return
    found = _detour(lines, shape_id, line, lo, hi, stop, dist, ends)
    if found is None:
        # A terminal track a few hundred metres off is not worth a warning
        (log.debug if any(ends) else log.warning)(
            "shape %s passes %.0f m from %s; no shape to route by",
            shape_id,
            dist,
            ids[1],
        )
        return
    routed, from_in, from_out = found
    lines.set(shape_id, routed[::-1] if backwards else routed)
    log.info(
        "shape %s routed through %s by shapes %s",
        shape_id,
        ids[1],
        " and ".join(s for s in (from_in, from_out) if s),
    )


def apply(feed: Feed, _previous: list[Feed]) -> None:
    shapes = geo.read(feed)
    if shapes is None:
        return
    lines = _Lines(shapes.lines)
    for shape_id, stop_patterns in shapes.patterns.items():
        triples = set()
        for stop_ids in stop_patterns:
            # "" stands for no stop before the first or after the last
            known = ["", *(s for s in stop_ids if s in shapes.positions), ""]
            triples.update(zip(known, known[1:], known[2:], strict=False))
        for ids in sorted(triples):
            stops = [shapes.positions.get(s) for s in ids]
            _route(lines, shape_id, stops, ids)
    geo.write(feed, shapes, lines.changed)
