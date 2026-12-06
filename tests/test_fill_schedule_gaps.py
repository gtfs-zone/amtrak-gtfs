from amtrak_gtfs.feed import Feed, Table
from amtrak_gtfs.fixes import fill_schedule_gaps

_CAL_COLS = [
    "service_id",
    "monday",
    "tuesday",
    "wednesday",
    "thursday",
    "friday",
    "saturday",
    "sunday",
    "start_date",
    "end_date",
]
_TRIP_COLS = ["route_id", "service_id", "trip_id", "trip_short_name", "shape_id"]


def _feed(start, services, trips, stops=("A", "B")):
    """services: {service_id: start_date}; trips: [(trip_id, name, service_id)]."""
    return Feed(
        {
            "feed_info.txt": Table(
                ["feed_start_date", "feed_version"],
                [{"feed_start_date": start, "feed_version": start}],
            ),
            "calendar.txt": Table(
                _CAL_COLS,
                [
                    dict(zip(_CAL_COLS, [sid, *"1111111", s, "20271129"], strict=True))
                    for sid, s in services.items()
                ],
            ),
            "trips.txt": Table(
                _TRIP_COLS,
                [
                    {
                        "route_id": "r",
                        "service_id": sid,
                        "trip_id": tid,
                        "trip_short_name": name,
                        "shape_id": "",
                    }
                    for tid, name, sid in trips
                ],
            ),
            "stop_times.txt": Table(
                ["trip_id", "arrival_time", "departure_time", "stop_id"],
                [
                    {
                        "trip_id": tid,
                        "arrival_time": "10:00:00",
                        "departure_time": "10:00:00",
                        "stop_id": stop,
                    }
                    for tid, _, _ in trips
                    for stop in ("A", "B")
                ],
            ),
            "stops.txt": Table(["stop_id"], [{"stop_id": s} for s in stops]),
            "routes.txt": Table(["route_id"], [{"route_id": "r"}]),
        }
    )


def _filled(feed):
    return {
        (r["service_id"], r["date"]) for r in feed.tables["calendar_dates.txt"].rows
    }


def test_fills_dates_before_a_trains_first_run():
    old = _feed("20261130", {"old": "20261129"}, [("t1", "4", "old")])
    new = _feed(
        "20261202",
        {"base": "20261129", "new": "20261202"},
        [("t0", "3", "base"), ("t2", "4", "new")],
    )
    fill_schedule_gaps.apply(new, [old])
    assert _filled(new) == {("fill_t1", "20261130"), ("fill_t1", "20261201")}
    copy = next(t for t in new.tables["trips.txt"].rows if t["trip_id"] == "t1")
    assert copy["service_id"] == "fill_t1"
    assert sum(r["trip_id"] == "t1" for r in new.tables["stop_times.txt"].rows) == 2


def test_newest_previous_version_wins():
    older = _feed("20261129", {"s": "20261129"}, [("a", "4", "s")])
    newer = _feed("20261130", {"s": "20261129"}, [("b", "4", "s")])
    new = _feed("20261202", {"new": "20261202"}, [("c", "4", "new")])
    fill_schedule_gaps.apply(new, [newer, older])
    assert {s for s, _ in _filled(new)} == {"fill_b"}


def test_trains_missing_from_the_feed_are_not_brought_back():
    old = _feed("20261130", {"s": "20261129"}, [("t1", "9", "s")])
    new = _feed("20261202", {"new": "20261202"}, [("t2", "4", "new")])
    fill_schedule_gaps.apply(new, [old])
    assert "calendar_dates.txt" not in new.tables


def test_skips_trips_with_unknown_stops():
    old = _feed("20261130", {"s": "20261129"}, [("t1", "4", "s")])
    new = _feed("20261202", {"new": "20261202"}, [("t2", "4", "new")], stops=("A",))
    fill_schedule_gaps.apply(new, [old])
    assert "calendar_dates.txt" not in new.tables
    assert [t["trip_id"] for t in new.tables["trips.txt"].rows] == ["t2"]
