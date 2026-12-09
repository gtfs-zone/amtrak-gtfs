"""Cut through cars to the section they run on their own.

A through car is a rail trip that starts (or ends) with the same stops at the
same times as a trip with a lower train number, on every date it runs: the car
travels coupled to that main train up to the split (from the join). Upstream
lists Empire Builder 27 (Portland cars) with every stop of 7 from Chicago to
Spokane, so riders and live tracking see two trains on one track.

The shared stops are removed from the through car, keeping the split (join)
stop, and a transfers.txt row with transfer_type 4 (in-seat) links the main
train to it there. A through car with no stop of its own (421, Chicago to Los
Angeles on 21 then 1) is removed, and its main trains are linked to each
other instead. Shapes of cut trips are cut at the new end stops.
"""

from __future__ import annotations

import logging
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import timedelta
from typing import TYPE_CHECKING

from amtrak_gtfs import shapes as shapes_mod
from amtrak_gtfs.feed import Table
from amtrak_gtfs.gtfs_time import seconds
from amtrak_gtfs.services import Services

if TYPE_CHECKING:
    from datetime import date

    from amtrak_gtfs.feed import Feed
    from amtrak_gtfs.shapes import Point

log = logging.getLogger(__name__)

_DAY = 86400
# Fewer shared stops is two trains meeting at a station, not one carrying the
# other
_MIN_SHARED = 3
_TRANSFER_COLS = ["from_stop_id", "to_stop_id", "from_trip_id", "to_trip_id"]

type Row = dict[str, str]


@dataclass
class _Context:
    trips: dict[str, Row]
    times: dict[str, list[Row]]
    dates: dict[str, set[date]]


@dataclass
class _Side:
    """The main trains a through car shares its first (last) stops with."""

    shared: int
    # trip_id -> days its service date is after the through car's
    mains: dict[str, int] = field(default_factory=dict)


def _is_rail(route_type: str) -> bool:
    return route_type == "2" or (route_type.isdigit() and 100 <= int(route_type) < 200)


def _shared(a: list[Row], b: list[Row]) -> int:
    n = 0
    while n < min(len(a), len(b)) and a[n]["stop_id"] == b[n]["stop_id"]:
        n += 1
    return n


def _same_times(a: list[Row], b: list[Row], n: int, days: int, column: str) -> bool:
    """Whether more than half of the first n stops of a and b (b running days
    earlier) have the same times. At the nth stop, where the trains part, only
    the time on the shared side counts: arrival at a split, departure at a
    join."""
    other = "arrival_time" if column == "departure_time" else "departure_time"
    same = 0
    for i in range(n):
        cols = (other,) if i == n - 1 else ("arrival_time", "departure_time")
        same += all(
            seconds(a[i][c]) == seconds(b[i][c]) + days * _DAY
            for c in cols
            if a[i].get(c) and b[i].get(c)
        )
    # Upstream does not always retime a through car with its main train: from
    # 2027-01-04 train 1 leaves San Antonio 20 minutes earlier than 421
    return same * 2 > n


def _runs_on(ctx: _Context, trip_id: str, d: date) -> bool:
    return d in ctx.dates[ctx.trips[trip_id]["service_id"]]


def _side(
    trip: Row,
    times: list[Row],
    index: dict[tuple[str, int], list[str]],
    column: str,
    ctx: _Context,
) -> _Side | None:
    """Main trains running with trip on its first stops (reverse times for
    the last), if they cover every date of trip and agree on how many stops."""
    first = times[0]
    t = seconds(first[column])
    number = int(trip["trip_short_name"])
    dates = ctx.dates[trip["service_id"]]
    found: dict[int, dict[str, int]] = defaultdict(dict)
    for main_id in index.get((first["stop_id"], t % _DAY), []):
        main = ctx.trips[main_id]
        name = main.get("trip_short_name", "")
        if not name.isdigit() or int(name) >= number:
            continue
        main_times = ctx.times[main_id]
        if column == "arrival_time":
            main_times = main_times[::-1]
        days = (t - seconds(main_times[0][column])) // _DAY
        n = _shared(times, main_times)
        if (
            n >= _MIN_SHARED
            and any(_runs_on(ctx, main_id, d + timedelta(days=days)) for d in dates)
            and _same_times(times, main_times, n, days, column)
        ):
            found[n][main_id] = days
    if not found:
        return None
    if len(found) > 1:
        log.warning(
            "trip %s (%s): main trains share %s stops; not cut",
            trip["trip_id"],
            trip["trip_short_name"],
            "/".join(str(n) for n in sorted(found)),
        )
        return None
    n, mains = found.popitem()
    # main trains after their last date are past the end of the feed
    last = max(d for m in mains for d in ctx.dates[ctx.trips[m]["service_id"]])
    missing = {
        d
        for d in dates
        if not any(
            _runs_on(ctx, m, d + timedelta(days=days)) for m, days in mains.items()
        )
        and all(d + timedelta(days=days) <= last for days in mains.values())
    }
    if missing:
        log.warning(
            "trip %s (%s): main trains miss %d of its %d dates; not cut",
            trip["trip_id"],
            trip["trip_short_name"],
            len(missing),
            len(dates),
        )
        return None
    return _Side(n, mains)


def _cut_shapes(feed: Feed, cut: dict[str, list[Row]]) -> None:
    """Give each cut trip its shape from its first to its last stop."""
    shapes = shapes_mod.read(feed)
    if shapes is None:
        return
    trips = feed.tables["trips.txt"].rows
    new: dict[tuple[str, str, str], str] = {}
    for trip in trips:
        times = cut.get(trip["trip_id"])
        shape_id = trip.get("shape_id", "")
        if times is None or shape_id not in shapes.lines:
            continue
        ends = (shape_id, times[0]["stop_id"], times[-1]["stop_id"])
        if ends not in new:
            line = _cut_line(
                shapes.lines[shape_id],
                shapes.positions.get(ends[1]),
                shapes.positions.get(ends[2]),
            )
            new[ends] = "-".join(ends)
            shapes.lines[new[ends]] = line
        trip["shape_id"] = new[ends]
    shapes_mod.write(feed, shapes, set(new.values()))
    used = {t.get("shape_id", "") for t in trips}
    table = feed.tables["shapes.txt"]
    table.rows = [r for r in table.rows if r["shape_id"] in used]


def _cut_line(
    line: list[Point], first: Point | None, last: Point | None
) -> list[Point]:
    """line from the point nearest first to the point nearest last."""
    if first is not None:
        _, i = shapes_mod.nearest(first, line)
        i = len(line) - 2 if i == -1 else i
        start = shapes_mod.project(first, line[i], line[i + 1])
        line = [start, *line[i + 1 :]] if start != line[i + 1] else line[i + 1 :]
    if last is not None and len(line) > 1:
        _, i = shapes_mod.nearest(last, line)
        i = len(line) - 2 if i == -1 else i
        end = shapes_mod.project(last, line[i], line[i + 1])
        line = [*line[: i + 1], end] if end != line[i] else line[: i + 1]
    return line


def apply(feed: Feed, _previous: list[Feed]) -> None:
    routes = feed.tables.get("routes.txt")
    trips_table = feed.tables.get("trips.txt")
    stop_times = feed.tables.get("stop_times.txt")
    if routes is None or trips_table is None or stop_times is None:
        return
    rail_routes = {r["route_id"] for r in routes.rows if _is_rail(r["route_type"])}
    trips = {
        t["trip_id"]: t
        for t in trips_table.rows
        if t["route_id"] in rail_routes and t.get("trip_short_name", "").isdigit()
    }
    times: dict[str, list[Row]] = defaultdict(list)
    for row in stop_times.rows:
        if row["trip_id"] in trips:
            times[row["trip_id"]].append(row)
    for rows in times.values():
        rows.sort(key=lambda r: int(r["stop_sequence"]))
    if not times:
        return
    services = Services(feed)
    ctx = _Context(
        trips,
        times,
        {s: services.dates(s) for s in {t["service_id"] for t in trips.values()}},
    )
    starts: dict[tuple[str, int], list[str]] = defaultdict(list)
    ends: dict[tuple[str, int], list[str]] = defaultdict(list)
    for trip_id, rows in times.items():
        starts[rows[0]["stop_id"], seconds(rows[0]["departure_time"]) % _DAY].append(
            trip_id
        )
        ends[rows[-1]["stop_id"], seconds(rows[-1]["arrival_time"]) % _DAY].append(
            trip_id
        )

    cut: dict[str, list[Row]] = {}
    dropped: set[str] = set()
    transfers: list[Row] = []
    for trip_id, rows in times.items():
        trip = trips[trip_id]
        head = _side(trip, rows, starts, "departure_time", ctx)
        tail = _side(trip, rows[::-1], ends, "arrival_time", ctx)
        if head is None and tail is None:
            continue
        lo = head.shared - 1 if head else 0
        hi = len(rows) - tail.shared if tail else len(rows) - 1
        split, join = rows[lo]["stop_id"], rows[hi]["stop_id"]
        if hi - lo < 1:
            if head is None or tail is None or len(rows) in (head.shared, tail.shared):
                log.info(
                    "trip %s (%s): runs only within %s; not a through car",
                    trip_id,
                    trip["trip_short_name"],
                    ", ".join(sorted((head or tail).mains)),
                )
                continue
            dropped.add(trip_id)
            pairs = {
                (a, b)
                for d in ctx.dates[trip["service_id"]]
                for a, da in head.mains.items()
                for b, db in tail.mains.items()
                if _runs_on(ctx, a, d + timedelta(days=da))
                and _runs_on(ctx, b, d + timedelta(days=db))
            }
            transfers += [_transfer(split, join, a, b) for a, b in sorted(pairs)]
        else:
            cut[trip_id] = rows[lo : hi + 1]
            transfers += [
                _transfer(split, split, main, trip_id)
                for main in sorted(head.mains if head else ())
            ]
            transfers += [
                _transfer(join, join, trip_id, main)
                for main in sorted(tail.mains if tail else ())
            ]
        log.info(
            "through car %s (%s): %s, shares %s with %s",
            trip_id,
            trip["trip_short_name"],
            "removed" if trip_id in dropped else f"cut to {split}-{join}",
            " and ".join(
                f"{side.shared} stops" for side in (head, tail) if side is not None
            ),
            ", ".join(
                sorted(
                    {
                        trips[m]["trip_short_name"]
                        for side in (head, tail)
                        if side is not None
                        for m in side.mains
                    }
                )
            ),
        )
    if not cut and not dropped:
        return

    kept_rows = {id(r) for rows in cut.values() for r in rows}
    stop_times.rows = [
        r
        for r in stop_times.rows
        if r["trip_id"] not in dropped
        and (r["trip_id"] not in cut or id(r) in kept_rows)
    ]
    trips_table.rows = [t for t in trips_table.rows if t["trip_id"] not in dropped]
    _add_transfers(feed, transfers)
    _cut_shapes(feed, cut)


def _transfer(from_stop: str, to_stop: str, from_trip: str, to_trip: str) -> Row:
    return {
        "from_stop_id": from_stop,
        "to_stop_id": to_stop,
        "from_trip_id": from_trip,
        "to_trip_id": to_trip,
        "transfer_type": "4",
    }


def _add_transfers(feed: Feed, rows: list[Row]) -> None:
    table = feed.tables.setdefault(
        "transfers.txt", Table([*_TRANSFER_COLS, "transfer_type"])
    )
    for column in (*_TRANSFER_COLS, "transfer_type"):
        if column not in table.columns:
            table.columns.append(column)
    seen = {tuple(r.get(c, "") for c in _TRANSFER_COLS) for r in table.rows}
    for row in rows:
        key = tuple(row[c] for c in _TRANSFER_COLS)
        if key not in seen:
            seen.add(key)
            table.rows.append(row)
