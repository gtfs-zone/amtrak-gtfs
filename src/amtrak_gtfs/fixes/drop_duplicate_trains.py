"""Keep one trip per train and service date.

When two services overlap, a train (trip_short_name) can run twice on one
date: upstream 20261205 runs 79 and 80 twice on 2026-12-01, once from a
Tuesday-Thursday service and once from a service whose only Tuesday is that
date. For each such date the trip kept is the one whose stop times best match
the train's single trip on that date in the newest previous version that ran
it once. Without one, the trip whose service starts latest is kept, then the
lowest trip_id. The others are removed from that date with an exception_type 2
row; a trip sharing its service with trips that keep the date gets a copy of
the service.
"""

from __future__ import annotations

import logging
from collections import defaultdict
from typing import TYPE_CHECKING

from amtrak_gtfs.feed import Table
from amtrak_gtfs.gtfs_time import TIME_COLUMNS, seconds
from amtrak_gtfs.services import Services, format_date

if TYPE_CHECKING:
    from datetime import date

    from amtrak_gtfs.feed import Feed

log = logging.getLogger(__name__)

_CALENDAR_DATES_COLS = ["service_id", "date", "exception_type"]

# (stop_id, arrival seconds, departure seconds) per stop
type Signature = set[tuple[str, int | None, int | None]]


def _signatures(feed: Feed, trip_ids: set[str]) -> dict[str, Signature]:
    result: dict[str, Signature] = defaultdict(set)
    for row in feed.tables["stop_times.txt"].rows:
        if row["trip_id"] in trip_ids:
            times = tuple(seconds(row[c]) if row.get(c) else None for c in TIME_COLUMNS)
            result[row["trip_id"]].add((row["stop_id"], *times))
    return result


def _previous_trip(name: str, d: date, previous: list[Feed]) -> Signature | None:
    """Stop times of the train's one trip on d in the newest version running it
    there once."""
    for prev in previous:
        services = Services(prev)
        running = [
            t["trip_id"]
            for t in prev.tables["trips.txt"].rows
            if t.get("trip_short_name") == name and services.active(t["service_id"], d)
        ]
        if len(running) == 1:
            return _signatures(prev, set(running))[running[0]]
    return None


def _keep(
    trips: list[dict[str, str]],
    starts: dict[str, date],
    signatures: dict[str, Signature],
    reference: Signature | None,
) -> dict[str, str]:
    if reference is not None:
        scores = {
            t["trip_id"]: len(signatures[t["trip_id"]] & reference) for t in trips
        }
        best = max(scores.values())
        if best and list(scores.values()).count(best) == 1:
            return next(t for t in trips if scores[t["trip_id"]] == best)
    return min(
        trips, key=lambda t: (-starts[t["service_id"]].toordinal(), t["trip_id"])
    )


def _remove_dates(feed: Feed, removals: dict[str, set[date]]) -> None:
    """Take each trip off its dates, copying a service shared with trips
    taken off other dates or none."""
    trips = feed.tables["trips.txt"].rows
    calendar = feed.tables.get("calendar.txt")
    calendar_dates = feed.tables.setdefault(
        "calendar_dates.txt", Table(list(_CALENDAR_DATES_COLS))
    )
    # service_id -> frozen removed dates -> trips
    groups: dict[str, dict[frozenset[date], list[dict[str, str]]]] = defaultdict(
        lambda: defaultdict(list)
    )
    for trip in trips:
        groups[trip["service_id"]][frozenset(removals.get(trip["trip_id"], ()))].append(
            trip
        )
    for service_id, by_dates in groups.items():
        for dates, members in by_dates.items():
            if not dates:
                continue
            target = service_id
            if len(by_dates) > 1:
                target = f"{service_id}-{min(t['trip_id'] for t in members)}"
                if calendar is not None:
                    calendar.rows += [
                        {**r, "service_id": target}
                        for r in calendar.rows
                        if r["service_id"] == service_id
                    ]
                calendar_dates.rows += [
                    {**r, "service_id": target}
                    for r in calendar_dates.rows
                    if r["service_id"] == service_id
                ]
                for trip in members:
                    trip["service_id"] = target
            removed = {format_date(d) for d in dates}
            calendar_dates.rows = [
                r
                for r in calendar_dates.rows
                if r["service_id"] != target or r["date"] not in removed
            ]
            calendar_dates.rows += [
                {"service_id": target, "date": d, "exception_type": "2"}
                for d in sorted(removed)
            ]


def apply(feed: Feed, previous: list[Feed]) -> None:
    if "trips.txt" not in feed.tables or "stop_times.txt" not in feed.tables:
        return
    services = Services(feed)
    service_dates = {
        s: services.dates(s)
        for s in {t["service_id"] for t in feed.tables["trips.txt"].rows}
    }
    starts = {s: min(ds) for s, ds in service_dates.items() if ds}
    running: dict[tuple[str, date], list[dict[str, str]]] = defaultdict(list)
    for trip in feed.tables["trips.txt"].rows:
        name = trip.get("trip_short_name", "")
        if name:
            for d in service_dates[trip["service_id"]]:
                running[name, d].append(trip)
    duplicates = {k: v for k, v in running.items() if len(v) > 1}
    if not duplicates:
        return

    signatures = _signatures(
        feed, {t["trip_id"] for ts in duplicates.values() for t in ts}
    )
    removals: dict[str, set[date]] = defaultdict(set)
    for (name, d), trips in sorted(duplicates.items()):
        kept = _keep(trips, starts, signatures, _previous_trip(name, d, previous))
        dropped = [t["trip_id"] for t in trips if t is not kept]
        for trip_id in dropped:
            removals[trip_id].add(d)
        log.info(
            "train %s on %s: kept trip %s, removed %s",
            name,
            format_date(d),
            kept["trip_id"],
            ", ".join(dropped),
        )
    _remove_dates(feed, removals)
