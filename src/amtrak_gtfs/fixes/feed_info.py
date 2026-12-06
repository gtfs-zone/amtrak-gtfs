"""Make feed_info.txt describe the built feed rather than upstream's.

feed_start_date and feed_end_date are widened to cover every service date in
calendar.txt and the added dates in calendar_dates.txt, so earlier fixes that
extend service backwards stay inside the feed period.

feed_version becomes "<upstream feed_version>-<8 hex digits>", the digits
taken from a hash of every table. The same upstream and the same fixes give
the same version; a change to either gives a new one.

Runs last, so the hash covers every other fix.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from amtrak_gtfs.feed import Feed

_DIGEST_LEN = 8


def _service_window(feed: Feed) -> tuple[str, str] | None:
    """Earliest and latest service date as YYYYMMDD, if there are any."""
    dates: list[str] = []
    calendar = feed.tables.get("calendar.txt")
    for row in calendar.rows if calendar else []:
        dates += [row["start_date"], row["end_date"]]
    calendar_dates = feed.tables.get("calendar_dates.txt")
    for row in calendar_dates.rows if calendar_dates else []:
        if row["exception_type"] == "1":
            dates.append(row["date"])
    return (min(dates), max(dates)) if dates else None


def _ensure_column(columns: list[str], name: str) -> None:
    if name not in columns:
        columns.append(name)


def apply(feed: Feed, _previous: list[Feed]) -> None:
    table = feed.tables.get("feed_info.txt")
    if table is None or not table.rows:
        return
    row = table.rows[0]
    window = _service_window(feed)
    if window:
        start, end = window
        if row.get("feed_start_date"):
            start = min(start, row["feed_start_date"])
        if row.get("feed_end_date"):
            end = max(end, row["feed_end_date"])
        row["feed_start_date"], row["feed_end_date"] = start, end
        _ensure_column(table.columns, "feed_start_date")
        _ensure_column(table.columns, "feed_end_date")
    upstream = row.get("feed_version", "")
    digest = feed.digest()[:_DIGEST_LEN]
    row["feed_version"] = f"{upstream}-{digest}" if upstream else digest
    _ensure_column(table.columns, "feed_version")
