"""Replace every ID except stop_id with `<label>-<8 hex of the content>`.

Amtrak's IDs change between versions for the same rows, and stay for changed
ones. Here the same content keeps its ID and any change gives a new one:

- agency: slug of agency_name, hashed over the row
- route: slug of route_long_name (else route_short_name), over the row with
  the new agency_id
- service: start_date-end_date (else first-last calendar_dates date), over
  the calendar row and its calendar_dates
- shape: the first and last stop of most trips using it, over its points as
  written (so stitched and routed shapes get a new hash too)
- trip: trip_short_name, over the row with the new route, service and shape
  IDs, its stop_times and frequencies

Values are hashed by column name, leaving empty ones out, so column order and
an added empty column change nothing. Services and shapes with the same
content become one; agencies, routes and trips with the same content get a
-2, -3 suffix in row order. stop_id and trip_short_name stay Amtrak's.
"""

from __future__ import annotations

import hashlib
import logging
import re
from collections import Counter, defaultdict
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Iterable

    from amtrak_gtfs.feed import Feed

log = logging.getLogger(__name__)

# Columns holding each kind of ID, in any table
_COLUMNS = {
    "agency_id": ("agency_id",),
    "route_id": ("route_id", "from_route_id", "to_route_id"),
    "service_id": ("service_id",),
    "shape_id": ("shape_id",),
    "trip_id": ("trip_id", "from_trip_id", "to_trip_id"),
}

type Row = dict[str, str]


def _digest(content: object) -> str:
    return hashlib.sha256(repr(content).encode()).hexdigest()[:8]


def _content(row: Row, *skip: str) -> tuple[tuple[str, str], ...]:
    return tuple(sorted((c, v) for c, v in row.items() if v and c not in skip))


def _slug(text: str, fallback: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-") or fallback


def _rows(feed: Feed, name: str) -> list[Row]:
    table = feed.tables.get(name)
    return table.rows if table else []


def _by(rows: Iterable[Row], key: str) -> dict[str, list[Row]]:
    result: dict[str, list[Row]] = defaultdict(list)
    for row in rows:
        result[row[key]].append(row)
    return result


def _suffixed(ids: dict[str, str]) -> dict[str, str]:
    """Number repeated new IDs -2, -3 in row order."""
    seen: Counter[str] = Counter()
    result: dict[str, str] = {}
    for old, new in ids.items():
        seen[new] += 1
        result[old] = new if seen[new] == 1 else f"{new}-{seen[new]}"
    return result


def _rename(feed: Feed, kind: str, ids: dict[str, str]) -> None:
    for table in feed.tables.values():
        for column in _COLUMNS[kind]:
            if column in table.columns:
                for row in table.rows:
                    row[column] = ids.get(row.get(column, ""), row.get(column, ""))


def _dedupe(feed: Feed, name: str, key: str, keep: dict[str, str]) -> None:
    """Drop rows of old IDs merged into another (keep maps old to kept)."""
    table = feed.tables.get(name)
    if table is not None:
        table.rows = [r for r in table.rows if keep.get(r[key], r[key]) == r[key]]


def _agencies(feed: Feed) -> dict[str, str]:
    return _suffixed(
        {
            r["agency_id"]: "-".join(
                (
                    _slug(r.get("agency_name", ""), "agency"),
                    _digest(_content(r, "agency_id")),
                )
            )
            for r in _rows(feed, "agency.txt")
            if r.get("agency_id")
        }
    )


def _routes(feed: Feed) -> dict[str, str]:
    ids = {}
    for r in _rows(feed, "routes.txt"):
        name = r.get("route_long_name") or r.get("route_short_name", "")
        ids[r["route_id"]] = (
            f"{_slug(name, 'route')}-{_digest(_content(r, 'route_id'))}"
        )
    return _suffixed(ids)


def _services(feed: Feed) -> dict[str, str]:
    calendar = {r["service_id"]: r for r in _rows(feed, "calendar.txt")}
    dates = _by(_rows(feed, "calendar_dates.txt"), "service_id")
    ids = {}
    for service_id in sorted(calendar.keys() | dates.keys()):
        row = calendar.get(service_id)
        exceptions = sorted(
            (r["date"], r["exception_type"]) for r in dates.get(service_id, [])
        )
        if row is not None:
            label = f"{row['start_date']}-{row['end_date']}"
        else:
            label = f"{exceptions[0][0]}-{exceptions[-1][0]}"
        content = (_content(row, "service_id") if row else (), tuple(exceptions))
        ids[service_id] = f"{label}-{_digest(content)}"
    return ids


def _shapes(feed: Feed) -> dict[str, str]:
    stop_times = _by(_rows(feed, "stop_times.txt"), "trip_id")
    ends: dict[str, Counter[tuple[str, str]]] = defaultdict(Counter)
    for trip in _rows(feed, "trips.txt"):
        times = sorted(
            stop_times.get(trip["trip_id"], []), key=lambda r: int(r["stop_sequence"])
        )
        if trip.get("shape_id") and times:
            ends[trip["shape_id"]][times[0]["stop_id"], times[-1]["stop_id"]] += 1
    ids = {}
    for shape_id, rows in _by(_rows(feed, "shapes.txt"), "shape_id").items():
        rows.sort(key=lambda r: int(r["shape_pt_sequence"]))
        line = [(r["shape_pt_lat"], r["shape_pt_lon"]) for r in rows]
        # Most trips' end stops, then the first in order
        counts = ends.get(shape_id)
        label = (
            "-".join(min(counts, key=lambda e: (-counts[e], e))) if counts else "shape"
        )
        ids[shape_id] = f"{label}-{_digest(line)}"
    return ids


def _trips(feed: Feed) -> dict[str, str]:
    stop_times = _by(_rows(feed, "stop_times.txt"), "trip_id")
    frequencies = _by(_rows(feed, "frequencies.txt"), "trip_id")
    ids = {}
    for trip in _rows(feed, "trips.txt"):
        trip_id = trip["trip_id"]
        times = sorted(
            stop_times.get(trip_id, []), key=lambda r: int(r["stop_sequence"])
        )
        content = (
            _content(trip, "trip_id"),
            tuple(_content(r, "trip_id") for r in times),
            tuple(sorted(_content(r, "trip_id") for r in frequencies.get(trip_id, []))),
        )
        label = _slug(trip.get("trip_short_name", ""), "trip")
        ids[trip_id] = f"{label}-{_digest(content)}"
    return _suffixed(ids)


def _merge(feed: Feed, kind: str, ids: dict[str, str], tables: list[str]) -> None:
    """Rename, keeping one old ID's rows where several share a new ID."""
    first: dict[str, str] = {}
    for old in sorted(ids):
        first.setdefault(ids[old], old)
    keep = {old: first[new] for old, new in ids.items()}
    for name in tables:
        _dedupe(feed, name, kind, keep)
    _rename(feed, kind, ids)
    merged = len(ids) - len(first)
    if merged:
        log.info("%s: %d merged into identical ones", kind, merged)


def apply(feed: Feed, _previous: list[Feed]) -> None:
    _rename(feed, "agency_id", _agencies(feed))
    _rename(feed, "route_id", _routes(feed))
    _merge(feed, "service_id", _services(feed), ["calendar.txt", "calendar_dates.txt"])
    _merge(feed, "shape_id", _shapes(feed), ["shapes.txt"])
    _rename(feed, "trip_id", _trips(feed))
    log.info(
        "IDs rewritten: %d agencies, %d routes, %d services, %d shapes, %d trips",
        len(_rows(feed, "agency.txt")),
        len(_rows(feed, "routes.txt")),
        len({r["service_id"] for r in _rows(feed, "trips.txt")}),
        len({r["shape_id"] for r in _rows(feed, "shapes.txt")}),
        len(_rows(feed, "trips.txt")),
    )
