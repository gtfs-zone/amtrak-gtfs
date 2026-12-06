"""GTFS stop times as seconds past the service day's start."""

from __future__ import annotations

DAY_SECONDS = 86_400
TIME_COLUMNS = ("arrival_time", "departure_time")


def seconds(gtfs_time: str) -> int:
    h, m, s = gtfs_time.split(":")
    return int(h) * 3600 + int(m) * 60 + int(s)


def format_time(total: int) -> str:
    return f"{total // 3600:02d}:{total // 60 % 60:02d}:{total % 60:02d}"


def shift_times(row: dict[str, str], by: int) -> None:
    """Add by seconds to a stop_times row's arrival and departure."""
    for col in TIME_COLUMNS:
        if row.get(col):
            row[col] = format_time(seconds(row[col]) + by)


def remove_day_jumps(stop_times: list[dict[str, str]]) -> None:
    """Take a day back out of a trip, given in stop_sequence order, wherever
    consecutive stops are a day or more apart."""
    previous: int | None = None
    for i, row in enumerate(stop_times):
        times = [seconds(row[c]) for c in TIME_COLUMNS if row.get(c)]
        if not times:
            continue
        if previous is not None:
            days = (min(times) - previous) // DAY_SECONDS
            if days > 0:
                for later in stop_times[i:]:
                    shift_times(later, -days * DAY_SECONDS)
                times = [t - days * DAY_SECONDS for t in times]
        previous = max(times)
