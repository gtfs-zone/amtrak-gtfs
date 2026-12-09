"""Route rail shapes through stops they miss along OpenStreetMap tracks.

A shape can pass a station on another line: the Sunset Limited's is drawn
along the Union Pacific line 575 m north of Houston station, and no other
shape serves the station to route by (route_shapes_through_stops). For an
intermediate stop over _FAR from a rail shape, update_reference (run after
fetch) takes the shape points _WINDOWS metres along it either side of the
stop, fetches the OSM tracks around them from Overpass and finds the
shortest path between them that passes within _VIA of the stop (or half the
shape's distance, if less), leaves and rejoins the shape in its direction and
turns at most _TURN at any node, so it takes no diamond crossing, but for one
reversal within _REVERSE_NEAR of the stop at a cost of _REVERSE (the Sunset
Limited backs through a wye at Houston). The first window with a path at most
_DETOUR times the shape between the points, plus _SLACK, is stored in
REFERENCE with the stop position and the two points; a stop with none is
stored with an empty path under the widest window, so it is not tried again
until the shape or the stop changes. apply splices each
stored path between its points into the shapes holding both around the stop,
in either direction. A stop moved or a shape
changed since routing is left as it is. The paths are OSM data (ODbL), so a
feed given any gets an OSM row in attributions.txt.
"""

from __future__ import annotations

import csv
import heapq
import itertools
import json
import logging
import math
import time
import urllib.parse
import urllib.request
from pathlib import Path
from typing import TYPE_CHECKING

from amtrak_gtfs import shapes as geo
from amtrak_gtfs.shapes import nearest, project, xy

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

    from amtrak_gtfs.feed import Feed
    from amtrak_gtfs.shapes import Point, Shapes

log = logging.getLogger(__name__)

REFERENCE = Path("reference/rail_detours.csv")
_COLUMNS = [
    "stop_id",
    "stop_lat",
    "stop_lon",
    "from_lat",
    "from_lon",
    "to_lat",
    "to_lon",
    "polyline",
]
_RAIL = "2"
_FAR = 200.0
_VIA = 100.0
_WINDOWS = (2_000.0, 4_000.0, 8_000.0, 16_000.0)
# Furthest a window point may be from the nearest track
_SNAP = 50.0
# Added around the tracks fetched for a window, so that other shapes past the
# same stop can mostly reuse them
_FETCH_MARGIN = 2_000.0
_TURN = 60.0
# Cost of reversing, in metres of track, and how near the stop it may be
_REVERSE = 2_000.0
_REVERSE_NEAR = 3_000.0
_DETOUR = 2.0
_SLACK = 2_000.0
_TOLERANCE = 2.0
# Cost per metre on tracks a train would only take into a station
_SIDE_TRACK = 3.0
_SIDE_SERVICES = {"spur", "yard"}
_OVERPASS = (
    "https://overpass-api.de/api/interpreter",
    "https://maps.mail.ru/osm/tools/overpass/api/interpreter",
    "https://overpass.private.coffee/api/interpreter",
)
# Between Overpass requests, to stay well within the public servers' limits
_INTERVAL = 1.0

# (stop_id, stop_lat, stop_lon, from_lat, from_lon, to_lat, to_lon), to 6
# decimals
type Key = tuple[str, str, str, str, str, str, str]
# way -> (node ids, node positions, tags)
type Ways = list[tuple[list[int], list[Point], dict[str, str]]]
# A heading, from one point to another
type Leg = tuple[Point, Point]
# (previous node, node, passed a via node, reversed)
type State = tuple[int, int, bool, bool]
# (south, west, north, east)
type Box = tuple[float, float, float, float]
type Fetcher = Callable[[Box], Ways | None]


def _turn(u: Leg, v: Leg) -> float:
    """Degrees between the headings of u and v."""
    ux, uy = xy(u[1], u[0])
    vx, vy = xy(v[1], v[0])
    return math.degrees(abs(math.atan2(ux * vy - uy * vx, ux * vx + uy * vy)))


class _Graph:
    """Track nodes with their neighbours and the cost of the edge to each."""

    def __init__(self, ways: Ways) -> None:
        self.pos: dict[int, Point] = {}
        self.adj: dict[int, list[tuple[int, float]]] = {}
        for nodes, points, tags in ways:
            weight = _SIDE_TRACK if tags.get("service") in _SIDE_SERVICES else 1.0
            for i in range(len(nodes) - 1):
                a, b = nodes[i], nodes[i + 1]
                self.pos[a], self.pos[b] = points[i], points[i + 1]
                cost = math.hypot(*xy(points[i], points[i + 1])) * weight
                self.adj.setdefault(a, []).append((b, cost))
                self.adj.setdefault(b, []).append((a, cost))

    def nearest(self, p: Point, radius: float) -> list[int]:
        """Nodes within radius of p, nearest first."""
        found = sorted(
            (d, n)
            for n, q in self.pos.items()
            if (d := math.hypot(*xy(q, p))) <= radius
        )
        return [n for _, n in found]

    def snap(self, p: Point, radius: float) -> int | None:
        """The node at the point of the track nearest p, added by splitting the
        edge there if need be; None if no track is within radius."""
        best: tuple[float, int, int, Point] | None = None
        for a, edges in self.adj.items():
            for b, _ in edges:
                if a < b:
                    q = project(p, self.pos[a], self.pos[b])
                    d = math.hypot(*xy(q, p))
                    if d <= radius and (best is None or d < best[0]):
                        best = (d, a, b, q)
        if best is None:
            return None
        _, a, b, q = best
        for n in (a, b):
            if self.pos[n] == q:
                return n
        node = -len(self.pos) - 1
        self.pos[node] = q
        cost = next(c for n, c in self.adj[a] if n == b)
        share = math.hypot(*xy(q, self.pos[a])) / math.hypot(
            *xy(self.pos[b], self.pos[a])
        )
        self.adj[a] = [(n, c) for n, c in self.adj[a] if n != b]
        self.adj[b] = [(n, c) for n, c in self.adj[b] if n != a]
        self.adj[node] = [(a, cost * share), (b, cost * (1 - share))]
        self.adj[a].append((node, cost * share))
        self.adj[b].append((node, cost * (1 - share)))
        return node

    def path(
        self,
        start: int,
        end: int,
        via: set[int],
        turnable: set[int],
        heading: tuple[Leg, Leg],
    ) -> list[Point] | None:
        """Cheapest path from start to end through a node of via, leaving start
        and reaching end at most _TURN off the two headings, and turning at
        most _TURN at each node but for one reversal at a node of turnable;
        None if there is none."""
        pos = self.pos
        best: dict[State, float] = {}
        back: dict[State, State | None] = {}
        heap: list[tuple[float, State]] = []

        def push(state: State, cost: float, came: State | None) -> None:
            if cost < best.get(state, math.inf):
                best[state], back[state] = cost, came
                heapq.heappush(heap, (cost, state))

        for n, cost in self.adj.get(start, []):
            if _turn(heading[0], (pos[start], pos[n])) <= _TURN:
                push((start, n, start in via or n in via, False), cost, None)
        while heap:
            cost, state = heapq.heappop(heap)
            if cost > best[state]:
                continue
            prev, node, passed, reversed_ = state
            arriving = (pos[prev], pos[node])
            if node == end and passed and _turn(arriving, heading[1]) <= _TURN:
                nodes = [node]
                at: State | None = state
                while at is not None:
                    nodes.append(at[0])
                    at = back[at]
                return [pos[n] for n in reversed(nodes)]
            for n, step in self.adj[node]:
                turn = _turn(arriving, (pos[node], pos[n]))
                if n != prev and turn <= _TURN:
                    push((node, n, passed or n in via, reversed_), cost + step, state)
                elif not reversed_ and node in turnable and turn >= 180 - _TURN:
                    # One reversal, as at a wye or a stub station track
                    total = cost + step + _REVERSE
                    push((node, n, passed or n in via, True), total, state)
        return None


def _overpass(box: Box) -> Ways | None:
    """The railway=rail ways in box (south, west, north, east), None if no
    server answered."""
    bbox = ",".join(f"{v:.6f}" for v in box)
    query = f'[out:json][timeout:120];way["railway"="rail"]({bbox});out geom;'
    data = urllib.parse.urlencode({"data": query}).encode()
    for url in _OVERPASS:
        req = urllib.request.Request(url, data, headers={"User-Agent": "gtfs.zone"})
        try:
            with urllib.request.urlopen(req, timeout=180) as r:
                body = json.load(r)
        except (OSError, ValueError) as e:
            log.warning("Overpass request to %s failed: %s", url, e)
            time.sleep(_INTERVAL)
            continue
        return [
            (
                e["nodes"],
                [(g["lat"], g["lon"]) for g in e["geometry"]],
                e.get("tags", {}),
            )
            for e in body.get("elements", [])
            if e.get("type") == "way" and len(e.get("nodes", [])) > 1
        ]
    return None


def _misses(feed: Feed, shapes: Shapes) -> Iterator[tuple[str, str, int, int]]:
    """(shape_id, stop_id, lo, hi) for each intermediate stop of a rail shape's
    trips over _FAR from it, between the segments lo and hi nearest the stops
    before and after it."""
    routes = feed.tables.get("routes.txt")
    if not routes:
        return
    rail = {r["route_id"] for r in routes.rows if r.get("route_type") == _RAIL}
    rail_shapes = {
        t["shape_id"]
        for t in feed.tables["trips.txt"].rows
        if t["route_id"] in rail and t.get("shape_id") in shapes.lines
    }
    seen: set[tuple[str, str, str, str]] = set()
    for shape_id in sorted(rail_shapes):
        for pattern in sorted(shapes.patterns.get(shape_id, ())):
            known = [s for s in pattern if s in shapes.positions]
            triples = zip(known, known[1:], known[2:], strict=False)
            for before, stop_id, after in triples:
                if (shape_id, before, stop_id, after) in seen:
                    continue
                seen.add((shape_id, before, stop_id, after))
                # Read again for each stop, as apply changes it on the way
                line = shapes.lines[shape_id]
                if len(line) < 2:
                    continue
                dist, _ = nearest(shapes.positions[stop_id], line)
                if dist <= _FAR:
                    continue
                last = len(line) - 2
                lo, hi = (
                    last if (i := nearest(shapes.positions[s], line)[1]) == -1 else i
                    for s in (before, after)
                )
                yield shape_id, stop_id, min(lo, hi), max(lo, hi)


def _walk(
    line: list[Point], at: int, step: int, length: float, stop: int, gone: float
) -> int:
    """Index of the point about length metres along line from a point gone
    metres before point at, in direction step, going no further than point
    stop."""
    while (at > stop if step < 0 else at < stop) and gone < length:
        gone += math.hypot(*xy(line[at], line[at + step]))
        at += step
    return at


def _length(line: list[Point]) -> float:
    return sum(math.hypot(*xy(a, b)) for a, b in itertools.pairwise(line))


def _windows(line: list[Point], stop: Point, lo: int, hi: int) -> list[tuple[int, int]]:
    """Point index pairs _WINDOWS metres before and after stop's nearest
    point on line, kept between segments lo and hi. Measured from that point,
    so a shape drawn the other way gets the same points."""
    _, at = nearest(stop, line, range(lo, hi + 1))
    at = len(line) - 2 if at == -1 else at
    q = project(stop, line[at], line[at + 1])
    back = math.hypot(*xy(line[at], q))
    ahead = math.hypot(*xy(line[at + 1], q))
    out: list[tuple[int, int]] = []
    for size in _WINDOWS:
        # Points after the stop before and before the stop after
        pair = (
            _walk(line, at, -1, size, lo + 1, back),
            _walk(line, at + 1, 1, size, hi, ahead),
        )
        if pair[0] < pair[1] and pair not in out:
            out.append(pair)
    return out


def _key(shapes: Shapes, stop_id: str, a: Point, b: Point) -> Key:
    stop = shapes.positions[stop_id]
    return (
        stop_id,
        f"{stop[0]:.6f}",
        f"{stop[1]:.6f}",
        f"{a[0]:.6f}",
        f"{a[1]:.6f}",
        f"{b[0]:.6f}",
        f"{b[1]:.6f}",
    )


def _read(path: Path) -> dict[Key, str]:
    if not path.exists():
        return {}
    with path.open(newline="", encoding="utf-8") as f:
        return {
            tuple(row[c] for c in _COLUMNS[:-1]): row["polyline"]
            for row in csv.DictReader(f)
        }


def _stored(
    stored: dict[Key, str],
    shapes: Shapes,
    shape_id: str,
    stop_id: str,
    lo: int,
    hi: int,
) -> tuple[int, int, list[Point]] | None:
    """A stored path for stop between two points of the shape around it, as
    (first point index, last point index, path in shape order)."""
    line = shapes.lines[shape_id]
    for a, b in _windows(line, shapes.positions[stop_id], lo, hi):
        for key, flip in (
            (_key(shapes, stop_id, line[a], line[b]), False),
            (_key(shapes, stop_id, line[b], line[a]), True),
        ):
            if key in stored:
                path = geo.decode(stored[key])
                return a, b, path[::-1] if flip else path
    return None


def _inside(box: Box, outer: Box) -> bool:
    return (
        outer[0] <= box[0]
        and outer[1] <= box[1]
        and box[2] <= outer[2]
        and box[3] <= outer[3]
    )


def update_reference(
    feed: Feed, path: Path = REFERENCE, fetch: Fetcher = _overpass
) -> None:
    """Route each rail shape through the stops it misses that path has no
    detour for, and add the detours to it."""
    shapes = geo.read(feed)
    if shapes is None:
        return
    stored = _read(path)
    before = len(stored)
    tried = routed = 0
    fetched: list[tuple[Box, Ways]] = []
    for shape_id, stop_id, lo, hi in _misses(feed, shapes):
        if _stored(stored, shapes, shape_id, stop_id, lo, hi) is not None:
            continue
        line = shapes.lines[shape_id]
        stop = shapes.positions[stop_id]
        windows = _windows(line, stop, lo, hi)
        if not windows:
            continue
        tried += 1
        a, b = windows[-1]
        points = line[a : b + 1]
        box = (
            min(p[0] for p in points),
            min(p[1] for p in points),
            max(p[0] for p in points),
            max(p[1] for p in points),
        )
        ways = next((w for got, w in fetched if _inside(box, got)), None)
        if ways is None:
            if fetched:
                time.sleep(_INTERVAL)
            margin = _FETCH_MARGIN / 55_000
            box = (box[0] - margin, box[1] - margin, box[2] + margin, box[3] + margin)
            ways = fetch(box)
            if ways is None:
                continue
            fetched.append((box, ways))
        found = _route(_Graph(ways), line, stop, windows)
        if found is None:
            log.warning(
                "shape %s passes %.0f m from %s; no track path through it",
                shape_id,
                nearest(stop, line)[0],
                stop_id,
            )
            # Stored empty under the widest window, so not tried again
            found = (a, b, [])
        else:
            routed += 1
        a, b, detour = found
        stored[_key(shapes, stop_id, line[a], line[b])] = geo.encode(detour)
    log.info("routed %d of %d rail shapes past stops they miss", routed, tried)
    if len(stored) == before:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(_COLUMNS)
        for key in sorted(stored):
            writer.writerow([*key, stored[key]])


def _route(
    graph: _Graph, line: list[Point], stop: Point, windows: list[tuple[int, int]]
) -> tuple[int, int, list[Point]] | None:
    """The first window (a, b) with a track path from line[a] to line[b]
    through stop short enough to take, with the path, simplified."""
    dist = nearest(stop, line)[0]
    near = min(_VIA, dist / 2)
    snapped = graph.snap(stop, near)
    if snapped is None:
        return None
    via = {snapped, *graph.nearest(stop, near)}
    turnable = set(graph.nearest(stop, _REVERSE_NEAR))
    for a, b in windows:
        start = graph.snap(line[a], _SNAP)
        end = graph.snap(line[b], _SNAP)
        if start is None or end is None:
            continue
        into = (line[max(a - 1, 0)], line[max(a - 1, 0) + 1])
        out = (line[min(b, len(line) - 2)], line[min(b, len(line) - 2) + 1])
        found = graph.path(start, end, via, turnable, (into, out))
        if found is None:
            continue
        if _length(found) > _DETOUR * _length(line[a : b + 1]) + _SLACK:
            continue
        return a, b, geo.simplify(found, _TOLERANCE)
    return None


def apply(feed: Feed, _previous: list[Feed]) -> None:
    shapes = geo.read(feed)
    if shapes is None:
        return
    stored = _read(REFERENCE)
    if not stored:
        return
    changed: set[str] = set()
    for shape_id, stop_id, lo, hi in _misses(feed, shapes):
        line = shapes.lines[shape_id]
        found = _stored(stored, shapes, shape_id, stop_id, lo, hi)
        if found is None or not found[2]:
            continue
        a, b, detour = found
        shapes.lines[shape_id] = [*line[: a + 1], *detour, *line[b:]]
        changed.add(shape_id)
        log.info("shape %s routed through %s on OSM tracks", shape_id, stop_id)
    if changed:
        geo.write(feed, shapes, changed)
        geo.attribute_osm(feed)
