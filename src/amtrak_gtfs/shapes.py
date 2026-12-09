"""Shapes as point lists, with the stop patterns of the trips using them."""

from __future__ import annotations

import logging
import math
from dataclasses import dataclass
from typing import TYPE_CHECKING

from amtrak_gtfs.feed import Table

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator

    from amtrak_gtfs.feed import Feed

log = logging.getLogger(__name__)

_EARTH = 6_371_000.0
_PRECISION = 1e6
_ATTRIBUTION = {
    "organization_name": "OpenStreetMap contributors",
    "is_producer": "1",
    "attribution_url": "https://www.openstreetmap.org/copyright",
}

Point = tuple[float, float]


def xy(p: Point, origin: Point) -> tuple[float, float]:
    """Metres east and north of origin."""
    scale = math.radians(1) * _EARTH
    return (
        (p[1] - origin[1]) * scale * math.cos(math.radians(origin[0])),
        (p[0] - origin[0]) * scale,
    )


def project(p: Point, a: Point, b: Point) -> Point:
    """The point of segment a-b nearest p."""
    ax, ay = xy(a, p)
    bx, by = xy(b, p)
    dx, dy = bx - ax, by - ay
    length = dx * dx + dy * dy
    t = 0.0 if length == 0 else max(0.0, min(1.0, -(ax * dx + ay * dy) / length))
    return (a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1]))


def nearest(
    p: Point, line: list[Point], segments: Iterable[int] | None = None
) -> tuple[float, int]:
    """Distance from p to line (only the given segments, if any) and the index
    of the segment (or lone point) closest to it, -1 if that is the line's end
    point."""
    best, at = math.inf, 0
    for i in range(max(len(line) - 1, 1)) if segments is None else segments:
        ax, ay = xy(line[i], p)
        bx, by = xy(line[min(i + 1, len(line) - 1)], p)
        dx, dy = bx - ax, by - ay
        length = dx * dx + dy * dy
        t = 0.0 if length == 0 else max(0.0, min(1.0, -(ax * dx + ay * dy) / length))
        dist = math.hypot(ax + t * dx, ay + t * dy)
        if dist < best:
            best, at = dist, -1 if i == len(line) - 2 and t == 1.0 else i
    return best, at


class Grid:
    """The segments of a line by _CELL-degree cell, to find those near a point
    without measuring them all."""

    def __init__(self, line: list[Point]) -> None:
        self.line = line
        self.cells: dict[tuple[int, int], list[int]] = {}
        for i in range(max(len(line) - 1, 1)):
            a, b = line[i], line[min(i + 1, len(line) - 1)]
            for cell in _cells(
                min(a[0], b[0]), max(a[0], b[0]), min(a[1], b[1]), max(a[1], b[1])
            ):
                self.cells.setdefault(cell, []).append(i)

    def nearest(
        self, p: Point, radius: float, lo: int = 0, hi: int | None = None
    ) -> tuple[float, int] | None:
        """nearest() over the segments lo..hi within radius metres of p, None if
        there are none."""
        dlat = radius / (math.radians(1) * _EARTH)
        dlon = dlat / max(math.cos(math.radians(p[0])), 0.01)
        hi = len(self.line) if hi is None else hi
        found = {
            i
            for cell in _cells(p[0] - dlat, p[0] + dlat, p[1] - dlon, p[1] + dlon)
            for i in self.cells.get(cell, ())
            if lo <= i <= hi
        }
        if not found:
            return None
        dist, at = nearest(p, self.line, sorted(found))
        return (dist, at) if dist <= radius else None


_CELL = 0.01


def _cells(
    lat0: float, lat1: float, lon0: float, lon1: float
) -> Iterator[tuple[int, int]]:
    for y in range(math.floor(lat0 / _CELL), math.floor(lat1 / _CELL) + 1):
        for x in range(math.floor(lon0 / _CELL), math.floor(lon1 / _CELL) + 1):
            yield y, x


class Lines:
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


@dataclass
class Shapes:
    # shape_id -> points in sequence order
    lines: dict[str, list[Point]]
    # shape_id -> stop_id sequences of the trips using it
    patterns: dict[str, set[tuple[str, ...]]]
    positions: dict[str, Point]
    # point -> its upstream (lat, lon) text; new points are written to 6
    # decimals
    text: dict[Point, tuple[str, str]]


def read(feed: Feed) -> Shapes | None:
    """The feed's shapes, or None if it has none to work on."""
    shapes = feed.tables.get("shapes.txt")
    trips = feed.tables.get("trips.txt")
    stop_times = feed.tables.get("stop_times.txt")
    stops = feed.tables.get("stops.txt")
    if not shapes or not trips or not stop_times or not stops:
        return None
    if any(r.get("shape_dist_traveled") for r in shapes.rows):
        log.warning("shapes have shape_dist_traveled; not changed")
        return None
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
    return Shapes(lines, patterns, positions, text)


def write(feed: Feed, shapes: Shapes, changed: set[str]) -> None:
    """Rewrite the changed shapes where their first row was, and append new
    ones in shape_id order."""
    if not changed:
        return
    table = feed.tables["shapes.txt"]
    out: list[dict[str, str]] = []
    written: set[str] = set()
    for row in table.rows:
        shape_id = row["shape_id"]
        if shape_id not in changed:
            out.append(row)
        elif shape_id not in written:
            written.add(shape_id)
            out += _rows(shapes, shape_id)
    for shape_id in sorted(changed - written):
        out += _rows(shapes, shape_id)
    table.rows = out


def _rows(shapes: Shapes, shape_id: str) -> list[dict[str, str]]:
    return [
        {
            "shape_id": shape_id,
            "shape_pt_lat": lat,
            "shape_pt_lon": lon,
            "shape_pt_sequence": str(i),
        }
        for i, p in enumerate(shapes.lines[shape_id], 1)
        for lat, lon in [shapes.text.get(p) or (f"{p[0]:.6f}", f"{p[1]:.6f}")]
    ]


def encode(line: list[Point]) -> str:
    """line as a Google encoded polyline with 6 decimals."""
    out: list[str] = []
    prev = (0, 0)
    for p in line:
        cur = (round(p[0] * _PRECISION), round(p[1] * _PRECISION))
        for d in (cur[0] - prev[0], cur[1] - prev[1]):
            v = ~(d << 1) if d < 0 else d << 1
            while v >= 0x20:
                out.append(chr((0x20 | (v & 0x1F)) + 63))
                v >>= 5
            out.append(chr(v + 63))
        prev = cur
    return "".join(out)


def decode(text: str) -> list[Point]:
    """The points of a Google encoded polyline with 6 decimals."""
    line: list[Point] = []
    values: list[int] = []
    i = 0
    lat = lon = 0
    while i < len(text):
        shift = v = 0
        while True:
            b = ord(text[i]) - 63
            i += 1
            v |= (b & 0x1F) << shift
            shift += 5
            if b < 0x20:
                break
        values.append(~(v >> 1) if v & 1 else v >> 1)
        if len(values) == 2:
            lat += values[0]
            lon += values[1]
            line.append((lat / _PRECISION, lon / _PRECISION))
            values = []
    return line


def simplify(line: list[Point], tolerance: float) -> list[Point]:
    """line without the points within tolerance metres of the line through
    the ones kept (Douglas-Peucker)."""
    if len(line) < 3:
        return list(line)
    keep = [False] * len(line)
    keep[0] = keep[-1] = True
    stack = [(0, len(line) - 1)]
    while stack:
        a, b = stack.pop()
        far, at = 0.0, -1
        for i in range(a + 1, b):
            d = math.hypot(*xy(project(line[i], line[a], line[b]), line[i]))
            if d > far:
                far, at = d, i
        if far > tolerance:
            keep[at] = True
            stack += [(a, at), (at, b)]
    return [p for p, k in zip(line, keep, strict=True) if k]


def attribute_osm(feed: Feed) -> None:
    """Add an OpenStreetMap row to feed's attributions.txt, once."""
    table = feed.tables.setdefault("attributions.txt", Table(list(_ATTRIBUTION), []))
    if any(
        r.get("organization_name") == _ATTRIBUTION["organization_name"]
        for r in table.rows
    ):
        return
    for column in _ATTRIBUTION:
        if column not in table.columns:
            table.columns.append(column)
    table.rows.append(dict(_ATTRIBUTION))
