from datetime import date

from amtrak_gtfs.feed import Feed, Table
from amtrak_gtfs.fixes import drop_expired_services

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
_TODAY = date(2026, 12, 8)  # a Tuesday


def _service(service_id, end, days="1111111"):
    return dict(zip(_CAL_COLS, [service_id, *days, "20261129", end], strict=True))


def _feed(services, trips):
    """trips: (trip_id, service_id, shape_id, last stop time)."""
    stop_times = []
    for trip_id, _, _, last in trips:
        stop_times += [
            {"trip_id": trip_id, "arrival_time": "", "departure_time": "08:00:00"},
            {"trip_id": trip_id, "arrival_time": last, "departure_time": ""},
        ]
    return Feed(
        {
            "calendar.txt": Table(_CAL_COLS, services),
            "calendar_dates.txt": Table(["service_id", "date", "exception_type"]),
            "trips.txt": Table(
                ["trip_id", "service_id", "shape_id"],
                [
                    {"trip_id": t, "service_id": s, "shape_id": sh}
                    for t, s, sh, _ in trips
                ],
            ),
            "stop_times.txt": Table(
                ["trip_id", "arrival_time", "departure_time"], stop_times
            ),
            "shapes.txt": Table(
                ["shape_id"], [{"shape_id": s} for s in ("a", "b", "c")]
            ),
        }
    )


def _ids(feed, name, key):
    return sorted(r[key] for r in feed.tables[name].rows)


def test_drops_services_whose_trips_have_finished():
    feed = _feed(
        [_service("ended", "20261206"), _service("current", "20271129")],
        [("t1", "ended", "a", "20:00:00"), ("t2", "current", "b", "20:00:00")],
    )
    drop_expired_services.apply(feed, [], _TODAY)
    assert _ids(feed, "calendar.txt", "service_id") == ["current"]
    assert _ids(feed, "trips.txt", "trip_id") == ["t2"]
    assert {r["trip_id"] for r in feed.tables["stop_times.txt"].rows} == {"t2"}
    assert _ids(feed, "shapes.txt", "shape_id") == ["b", "c"]


def test_keeps_services_with_trips_still_running():
    feed = _feed(
        [_service("overnight", "20261207"), _service("long", "20261206")],
        [("t1", "overnight", "a", "25:30:00"), ("t2", "long", "b", "50:00:00")],
    )
    drop_expired_services.apply(feed, [], _TODAY)
    assert _ids(feed, "calendar.txt", "service_id") == ["long", "overnight"]


def test_last_date_follows_weekdays_and_exceptions():
    feed = _feed(
        # end_date is a Tuesday but the service last runs on Sunday 12-06
        [_service("weekend", "20261208", days="0000011")],
        [("t1", "weekend", "a", "30:00:00")],
    )
    drop_expired_services.apply(feed, [], _TODAY)
    assert _ids(feed, "calendar.txt", "service_id") == []

    feed = _feed(
        [_service("weekend", "20261208", days="0000011")],
        [("t1", "weekend", "a", "30:00:00")],
    )
    feed.tables["calendar_dates.txt"].rows.append(
        {"service_id": "weekend", "date": "20261207", "exception_type": "1"}
    )
    drop_expired_services.apply(feed, [], _TODAY)
    assert _ids(feed, "calendar_dates.txt", "service_id") == ["weekend"]


def test_keeps_shapes_still_used():
    feed = _feed(
        [_service("ended", "20261206"), _service("current", "20271129")],
        [("t1", "ended", "a", "20:00:00"), ("t2", "current", "a", "20:00:00")],
    )
    drop_expired_services.apply(feed, [], _TODAY)
    assert _ids(feed, "shapes.txt", "shape_id") == ["a", "b", "c"]
