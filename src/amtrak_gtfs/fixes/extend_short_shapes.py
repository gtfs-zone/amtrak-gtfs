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

if TYPE_CHECKING:
    from amtrak_gtfs.feed import Feed

log = logging.getLogger(__name__)

_BEYOND = 1000.0
_JOIN = 50.0
_NEAR = 500.0
_EARTH = 6_371_000.0

Point = tuple[float, float]


def _xy(p: Point, origin: Point) -> tuple[float, float]:
    """Metres east and north of origin."""
    scale = math.radians(1) * _EARTH
    return (
        (p[1] - origin[1]) * scale * math.cos(math.radians(origin[0])),
        (p[0] - origin[0]) * scale,
    )


def _nearest(p: Point, line: list[Point]) -> tuple[float, int]:
    """Distance from p to line and the index of the segment (or lone point)
    closest to it, -1 if that is the line's end point."""
    best, at = math.inf, 0
    for i in range(max(len(line) - 1, 1)):
        ax, ay = _xy(line[i], p)
        bx, by = _xy(line[min(i + 1, len(line) - 1)], p)
        dx, dy = bx - ax, by - ay
        length = dx * dx + dy * dy
        t = 0.0 if length == 0 else max(0.0, min(1.0, -(ax * dx + ay * dy) / length))
        dist = math.hypot(ax + t * dx, ay + t * dy)
        if dist < best:
            best, at = dist, -1 if i == len(line) - 2 and t == 1.0 else i
    return best, at


def _beyond_end(stops: list[Point], line: list[Point]) -> list[Point]:
    """Trailing stops whose nearest point on line is its end, over _BEYOND."""
    found: list[Point] = []
    for stop in reversed(stops):
        dist, at = _nearest(stop, line)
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
            if math.hypot(*_xy(p, end)) > _JOIN:
                continue
            rest = [end, *other[i + 1 :]]
            if all(_nearest(stop, rest)[0] <= _NEAR for stop in missing):
                at = _nearest(missing[0], rest)[1]
                return shape_id, rest[1 : None if at == -1 else at + 2]
    return None


def apply(feed: Feed, _previous: list[Feed]) -> None:
    shapes = feed.tables.get("shapes.txt")
    trips = feed.tables.get("trips.txt")
    stop_times = feed.tables.get("stop_times.txt")
    stops = feed.tables.get("stops.txt")
    if not shapes or not trips or not stop_times or not stops:
        return
    if any(r.get("shape_dist_traveled") for r in shapes.rows):
        log.warning("shapes have shape_dist_traveled; not extended")
        return
    rows: dict[str, list[dict[str, str]]] = {}
    for row in shapes.rows:
        rows.setdefault(row["shape_id"], []).append(row)
    lines: dict[str, list[Point]] = {}
    text: dict[Point, tuple[str, str]] = {}
    for shape_id, shape_rows in rows.items():
        shape_rows.sort(key=lambda r: int(r["shape_pt_sequence"]))
        lines[shape_id] = []
        for r in shape_rows:
            point = (float(r["shape_pt_lat"]), float(r["shape_pt_lon"]))
            text[point] = (r["shape_pt_lat"], r["shape_pt_lon"])
            lines[shape_id].append(point)
    positions = {
        r["stop_id"]: (float(r["stop_lat"]), float(r["stop_lon"]))
        for r in stops.rows
        if r.get("stop_lat") and r.get("stop_lon")
    }
    by_trip: dict[str, list[dict[str, str]]] = {}
    for row in stop_times.rows:
        by_trip.setdefault(row["trip_id"], []).append(row)
    patterns: dict[str, set[tuple[str, ...]]] = {}
    for trip in trips.rows:
        if trip.get("shape_id") in lines and trip["trip_id"] in by_trip:
            seq = sorted(
                by_trip[trip["trip_id"]], key=lambda r: int(r["stop_sequence"])
            )
            patterns.setdefault(trip["shape_id"], set()).add(
                tuple(r["stop_id"] for r in seq)
            )

    for shape_id, stop_patterns in patterns.items():
        for stop_ids in sorted(stop_patterns):
            line = lines[shape_id]
            points = [positions[s] for s in stop_ids if s in positions]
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
                log.info(
                    "shape %s %s with %d points of shape %s",
                    shape_id,
                    "started" if reverse else "extended",
                    len(rest),
                    source,
                )
            lines[shape_id] = line

    extended = {k for k in patterns if len(lines[k]) != len(rows[k])}
    if not extended:
        return
    # Extended shapes are rewritten where their first row was
    out: list[dict[str, str]] = []
    written: set[str] = set()
    for row in shapes.rows:
        shape_id = row["shape_id"]
        if shape_id not in extended:
            out.append(row)
        elif shape_id not in written:
            written.add(shape_id)
            out += [
                {
                    "shape_id": shape_id,
                    "shape_pt_lat": text[p][0],
                    "shape_pt_lon": text[p][1],
                    "shape_pt_sequence": str(i),
                }
                for i, p in enumerate(lines[shape_id], 1)
            ]
    shapes.rows = out
