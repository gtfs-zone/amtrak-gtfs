"""Give bus trips without a shape one along OpenStreetMap roads.

Thruway buses have no shapes and none to stitch from. Each stop-to-stop leg
is routed by OSRM's driving profile (update_reference, run after fetch) and
stored in REFERENCE with the stop positions it was routed between, simplified
to _TOLERANCE. apply joins a trip's legs into a shape named after its end
stops and a hash of its points; a trip with a leg missing from REFERENCE, or
routed from a stop since moved, keeps no shape. The routes are OSM data
(ODbL), so a feed given any gets an OSM row in attributions.txt.
"""

from __future__ import annotations

import csv
import hashlib
import itertools
import json
import logging
import time
import urllib.parse
import urllib.request
from pathlib import Path
from typing import TYPE_CHECKING

from amtrak_gtfs import shapes as geo

if TYPE_CHECKING:
    from collections.abc import Callable

    from amtrak_gtfs.feed import Feed
    from amtrak_gtfs.shapes import Point

log = logging.getLogger(__name__)

REFERENCE = Path("reference/bus_legs.csv")
_COLUMNS = [
    "from_stop_id",
    "to_stop_id",
    "from_lat",
    "from_lon",
    "to_lat",
    "to_lon",
    "polyline",
]
_BUS = "3"
_OSRM = "https://router.project-osrm.org/route/v1/driving/"
# The demo server's usage policy allows at most one request a second
_INTERVAL = 1.0
_TOLERANCE = 10.0

# (from_stop_id, to_stop_id, from_lat, from_lon, to_lat, to_lon), lat/lon as
# in stops.txt
type Leg = tuple[str, str, str, str, str, str]
type Router = Callable[[Point, Point], list[Point] | None]


def _osrm(a: Point, b: Point) -> list[Point] | None:
    """OSRM's driving route from a to b, None if it has none."""
    coords = f"{a[1]:.6f},{a[0]:.6f};{b[1]:.6f},{b[0]:.6f}"
    query = urllib.parse.urlencode({"overview": "full", "geometries": "polyline6"})
    req = urllib.request.Request(
        f"{_OSRM}{coords}?{query}", headers={"User-Agent": "gtfs.zone"}
    )
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            body = json.load(r)
    except OSError as e:
        log.warning("OSRM request for %s failed: %s", coords, e)
        return None
    if body.get("code") != "Ok" or not body.get("routes"):
        log.warning("OSRM has no route for %s: %s", coords, body.get("code"))
        return None
    return geo.decode(body["routes"][0]["geometry"])


def _bus_trips(feed: Feed) -> dict[str, list[Leg]]:
    """trip_id -> legs of each bus trip without a shape."""
    routes = feed.tables.get("routes.txt")
    stops = feed.tables.get("stops.txt")
    if not routes or not stops:
        return {}
    bus = {r["route_id"] for r in routes.rows if r.get("route_type") == _BUS}
    trips = [
        t["trip_id"]
        for t in feed.tables["trips.txt"].rows
        if t["route_id"] in bus and not t.get("shape_id")
    ]
    position = {
        s["stop_id"]: (s["stop_lat"], s["stop_lon"])
        for s in stops.rows
        if s.get("stop_lat") and s.get("stop_lon")
    }
    by_trip: dict[str, list[dict[str, str]]] = {t: [] for t in trips}
    for row in feed.tables["stop_times.txt"].rows:
        if row["trip_id"] in by_trip:
            by_trip[row["trip_id"]].append(row)
    out: dict[str, list[Leg]] = {}
    for trip_id, rows in by_trip.items():
        rows.sort(key=lambda r: int(r["stop_sequence"]))
        ids = [r["stop_id"] for r in rows if r["stop_id"] in position]
        if len(ids) < len(rows) or len(ids) < 2:
            continue
        out[trip_id] = [
            (a, b, *position[a], *position[b])
            for a, b in itertools.pairwise(ids)
            if a != b
        ]
    return out


def _read(path: Path) -> dict[Leg, str]:
    if not path.exists():
        return {}
    with path.open(newline="", encoding="utf-8") as f:
        return {
            tuple(row[c] for c in _COLUMNS[:-1]): row["polyline"]
            for row in csv.DictReader(f)
        }


def update_reference(
    feed: Feed, path: Path = REFERENCE, router: Router = _osrm
) -> None:
    """Route the legs of feed's bus trips without a shape that path does not
    have, and add them to it."""
    stored = _read(path)
    missing = sorted(
        {leg for legs in _bus_trips(feed).values() for leg in legs} - stored.keys()
    )
    log.info("%d bus legs to route", len(missing))
    added = 0
    for i, leg in enumerate(missing):
        if i:
            time.sleep(_INTERVAL)
        a = (float(leg[2]), float(leg[3]))
        b = (float(leg[4]), float(leg[5]))
        line = router(a, b)
        if line and len(line) > 1:
            stored[leg] = geo.encode(geo.simplify(line, _TOLERANCE))
            added += 1
    log.info("routed %d of %d bus legs", added, len(missing))
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(_COLUMNS)
        for leg in sorted(stored):
            writer.writerow([*leg, stored[leg]])


def apply(feed: Feed, _previous: list[Feed]) -> None:
    bus_trips = _bus_trips(feed)
    if not bus_trips:
        return
    shapes = geo.read(feed)
    if shapes is None:
        return
    stored = _read(REFERENCE)
    table = feed.tables["trips.txt"]
    if "shape_id" not in table.columns:
        table.columns.append("shape_id")
    trips = {t["trip_id"]: t for t in table.rows}
    made: set[str] = set()
    unrouted: set[Leg] = set()
    for trip_id, legs in bus_trips.items():
        if not legs or any(leg not in stored for leg in legs):
            unrouted.update(leg for leg in legs if leg not in stored)
            continue
        line: list[Point] = []
        for leg in legs:
            for p in geo.decode(stored[leg]):
                if not line or p != line[-1]:
                    line.append(p)
        digest = hashlib.sha256(repr(line).encode()).hexdigest()[:8]
        shape_id = f"{legs[0][0]}-{legs[-1][1]}-{digest}"
        shapes.lines[shape_id] = line
        made.add(shape_id)
        trips[trip_id]["shape_id"] = shape_id
    log.info(
        "%d of %d bus trips without a shape given one, %d legs not routed",
        sum(1 for t in bus_trips if trips[t].get("shape_id")),
        len(bus_trips),
        len(unrouted),
    )
    if made:
        geo.write(feed, shapes, made)
        geo.attribute_osm(feed)
