"""Fill a train's dates before its first run with trips from earlier versions.

When a new upstream version is published, some trains have no trip until a
later date (often feed_start_date), though the previous version ran them on
the days before. A train that leaves in that window then has no static trip.

Trains are matched by trip_short_name. For each train in this feed, the dates
from publish day minus the longest trip's span up to its first run here are
filled from the newest previous version that ran it on them. Copies keep their
trip_id and get a service of their own in calendar_dates.txt. Trains that are
not in this feed at all are not brought back.
"""

from __future__ import annotations

import logging
from datetime import date, timedelta
from typing import TYPE_CHECKING

from amtrak_gtfs.feed import Table
from amtrak_gtfs.services import Services, format_date, parse_date, span_days

if TYPE_CHECKING:
    from amtrak_gtfs.feed import Feed

log = logging.getLogger(__name__)

# How far past the window start to look for a train's first run.
_HORIZON_DAYS = 400


def _gaps(feed: Feed, lo: date) -> dict[str, set[date]]:
    """Dates from lo up to each train's first run on or after lo."""
    services = Services(feed)
    hi = lo + timedelta(days=_HORIZON_DAYS)
    first: dict[str, date] = {}
    for trip in feed.tables["trips.txt"].rows:
        name = trip.get("trip_short_name", "")
        if not name:
            continue
        d = services.first_active(trip["service_id"], lo, first.get(name, hi))
        if d is not None:
            first[name] = d
    return {
        name: {lo + timedelta(days=k) for k in range((d - lo).days)}
        for name, d in first.items()
        if d > lo
    }


def _ids(feed: Feed, table: str, column: str) -> set[str]:
    t = feed.tables.get(table)
    return {r[column] for r in t.rows} if t else set()


def _fill_from(
    feed: Feed, prev: Feed, gaps: dict[str, set[date]], refs: dict[str, set[str]]
) -> None:
    """Copy prev's trips that run on a gap date of their train into feed."""
    services = Services(prev)
    trip_ids = _ids(feed, "trips.txt", "trip_id")
    chosen: dict[str, tuple[dict[str, str], set[date]]] = {}
    for trip in prev.tables["trips.txt"].rows:
        gap = gaps.get(trip.get("trip_short_name", ""), set())
        dates = {d for d in gap if services.active(trip["service_id"], d)}
        if not dates:
            continue
        if trip["trip_id"] in trip_ids:
            log.warning(
                "trip_id %s is already in the feed, not filled", trip["trip_id"]
            )
            continue
        chosen[trip["trip_id"]] = (trip, dates)

    stop_times: dict[str, list[dict[str, str]]] = {}
    for row in prev.tables["stop_times.txt"].rows:
        if row["trip_id"] in chosen:
            stop_times.setdefault(row["trip_id"], []).append(row)

    version = prev.feed_info("feed_version")
    claimed: dict[str, set[date]] = {}
    for trip_id, (trip, dates) in chosen.items():
        rows = stop_times.get(trip_id, [])
        missing = {r["stop_id"] for r in rows} - refs["stop_id"]
        if trip.get("shape_id") and trip["shape_id"] not in refs["shape_id"]:
            missing.add(trip["shape_id"])
        if trip["route_id"] not in refs["route_id"]:
            missing.add(trip["route_id"])
        if missing or not rows:
            log.warning("trip %s refers to %s, not filled", trip_id, sorted(missing))
            continue
        service_id = f"fill_{trip_id}"
        feed.tables["trips.txt"].rows.append({**trip, "service_id": service_id})
        feed.tables["stop_times.txt"].rows.extend(dict(r) for r in rows)
        calendar_dates = feed.tables.setdefault(
            "calendar_dates.txt", Table(["service_id", "date", "exception_type"])
        )
        calendar_dates.rows.extend(
            {"service_id": service_id, "date": format_date(d), "exception_type": "1"}
            for d in sorted(dates)
        )
        claimed.setdefault(trip["trip_short_name"], set()).update(dates)
        log.info(
            "filled train %s (trip %s) on %s from feed_version %s",
            trip["trip_short_name"],
            trip_id,
            ", ".join(format_date(d) for d in sorted(dates)),
            version,
        )
    for name, dates in claimed.items():
        gaps[name] -= dates


def apply(feed: Feed, previous: list[Feed]) -> None:
    start = feed.feed_info("feed_start_date")
    if not start or not previous or "trips.txt" not in feed.tables:
        return
    lo = parse_date(start) - timedelta(days=span_days(feed) + 1)
    gaps = _gaps(feed, lo)
    refs = {
        "stop_id": _ids(feed, "stops.txt", "stop_id"),
        "route_id": _ids(feed, "routes.txt", "route_id"),
        "shape_id": _ids(feed, "shapes.txt", "shape_id"),
    }
    for prev in previous:
        if not any(gaps.values()):
            break
        _fill_from(feed, prev, gaps, refs)
