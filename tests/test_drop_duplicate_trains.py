from datetime import date

from amtrak_gtfs.feed import Feed, Table
from amtrak_gtfs.fixes import drop_duplicate_trains
from amtrak_gtfs.services import Services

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
_TUESDAY = date(2026, 12, 1)


def _feed(services, trips):
    """services: (service_id, weekdays, start, end); trips: (trip_id, service_id,
    trip_short_name, first departure)."""
    return Feed(
        {
            "calendar.txt": Table(
                _CAL_COLS,
                [
                    dict(zip(_CAL_COLS, [s, *days, lo, hi], strict=True))
                    for s, days, lo, hi in services
                ],
            ),
            "trips.txt": Table(
                ["trip_id", "service_id", "trip_short_name"],
                [
                    {"trip_id": t, "service_id": s, "trip_short_name": n}
                    for t, s, n, _ in trips
                ],
            ),
            "stop_times.txt": Table(
                ["trip_id", "stop_id", "arrival_time", "departure_time"],
                [
                    row
                    for t, _, _, dep in trips
                    for row in (
                        {
                            "trip_id": t,
                            "stop_id": "CLT",
                            "arrival_time": dep,
                            "departure_time": dep,
                        },
                        {
                            "trip_id": t,
                            "stop_id": "NYP",
                            "arrival_time": "20:00:00",
                            "departure_time": "20:00:00",
                        },
                    )
                ],
            ),
        }
    )


def _runs(feed, trip_id, d=_TUESDAY):
    trip = next(t for t in feed.tables["trips.txt"].rows if t["trip_id"] == trip_id)
    return Services(feed).active(trip["service_id"], d)


# Tuesday-Thursday, and a service whose only Tuesday is 2026-12-01
_SERVICES = [
    ("tue_thu", "0111000", "20261129", "20261208"),
    ("other", "1100111", "20261129", "20261207"),
]


def test_keeps_the_trip_the_previous_version_ran():
    previous = _feed(
        [("old", "1111111", "20261129", "20261201")],
        [("old80", "old", "80", "6:45:00")],
    )
    feed = _feed(
        _SERVICES, [("a", "tue_thu", "80", "6:15:00"), ("b", "other", "80", "6:45:00")]
    )
    drop_duplicate_trains.apply(feed, [previous])
    assert not _runs(feed, "a")
    assert _runs(feed, "b")
    assert _runs(feed, "a", date(2026, 12, 2))


def test_skips_versions_running_the_train_twice():
    newer = _feed(
        _SERVICES, [("x", "tue_thu", "80", "6:15:00"), ("y", "other", "80", "6:45:00")]
    )
    older = _feed(
        [("old", "1111111", "20261129", "20261201")],
        [("old80", "old", "80", "06:15:00")],
    )
    feed = _feed(
        _SERVICES, [("a", "tue_thu", "80", "6:15:00"), ("b", "other", "80", "6:45:00")]
    )
    drop_duplicate_trains.apply(feed, [newer, older])
    assert _runs(feed, "a")
    assert not _runs(feed, "b")


def test_without_history_keeps_the_latest_service():
    services = [
        ("early", "1111111", "20261101", "20261201"),
        ("late", "0100000", "20261124", "20261208"),
    ]
    feed = _feed(
        services, [("a", "early", "80", "6:45:00"), ("b", "late", "80", "6:15:00")]
    )
    drop_duplicate_trains.apply(feed, [])
    assert not _runs(feed, "a")
    assert _runs(feed, "b")
    assert _runs(feed, "a", date(2026, 11, 30))


def test_copies_a_service_shared_with_other_trains():
    services = [
        ("early", "1111111", "20261101", "20261201"),
        ("late", "0100000", "20261124", "20261208"),
    ]
    feed = _feed(
        services,
        [
            ("a", "early", "80", "6:45:00"),
            ("b", "late", "80", "6:15:00"),
            ("c", "early", "72", "7:00:00"),
        ],
    )
    drop_duplicate_trains.apply(feed, [])
    assert not _runs(feed, "a")
    assert _runs(feed, "a", date(2026, 11, 30))
    assert _runs(feed, "c")
    assert {t["trip_id"]: t["service_id"] for t in feed.tables["trips.txt"].rows} == {
        "a": "early-a",
        "b": "late",
        "c": "early",
    }


def test_leaves_trains_running_once_a_day():
    feed = _feed(
        [
            ("tue", "0100000", "20261129", "20261208"),
            ("wed", "0010000", "20261129", "20261208"),
        ],
        [("a", "tue", "80", "6:15:00"), ("b", "wed", "80", "6:45:00")],
    )
    drop_duplicate_trains.apply(feed, [])
    assert "calendar_dates.txt" not in feed.tables
    assert [r["service_id"] for r in feed.tables["calendar.txt"].rows] == ["tue", "wed"]
