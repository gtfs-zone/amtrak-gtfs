from amtrak_gtfs.feed import Feed, Table
from amtrak_gtfs.fixes import merge_partner_trips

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
_ST_COLS = [
    "trip_id",
    "arrival_time",
    "departure_time",
    "stop_id",
    "stop_sequence",
    "pickup_type",
]


def _time(minutes):
    return f"{minutes // 60:02d}:{minutes % 60:02d}:00"


def _feed(trips, routes=None, services=None):
    """trips: (trip_id, route_id, service_id, [(stop, minutes)])"""
    routes = routes or [("amtrak", "a", "Maple Leaf"), ("via", "v", "Maple Leaf")]
    services = services or {"daily": "1111111"}
    return Feed(
        {
            "routes.txt": Table(
                ["route_id", "agency_id", "route_long_name", "route_type"],
                [
                    {
                        "route_id": r,
                        "agency_id": a,
                        "route_long_name": n,
                        "route_type": "2",
                    }
                    for r, a, n in routes
                ],
            ),
            "calendar.txt": Table(
                _CAL_COLS,
                [
                    dict(
                        zip(
                            _CAL_COLS,
                            [s, *days, "20261130", "20261213"],
                            strict=True,
                        )
                    )
                    for s, days in services.items()
                ],
            ),
            "trips.txt": Table(
                ["route_id", "service_id", "trip_id"],
                [
                    {"route_id": r, "service_id": s, "trip_id": t}
                    for t, r, s, _ in trips
                ],
            ),
            "stop_times.txt": Table(
                list(_ST_COLS),
                [
                    dict(
                        zip(
                            _ST_COLS,
                            [t, _time(m), _time(m), stop, str(i), "0"],
                            strict=True,
                        )
                    )
                    for t, _, _, calls in trips
                    for i, (stop, m) in enumerate(calls, 1)
                ],
            ),
            "transfers.txt": Table(
                ["from_trip_id", "to_trip_id", "transfer_type"],
                [{"from_trip_id": "97", "to_trip_id": "x", "transfer_type": "4"}],
            ),
        }
    )


def _stops(feed, trip_id):
    rows = [r for r in feed.tables["stop_times.txt"].rows if r["trip_id"] == trip_id]
    rows.sort(key=lambda r: int(r["stop_sequence"]))
    return [(r["stop_id"], r["arrival_time"], r["stop_sequence"]) for r in rows]


_MAIN = (
    "63",
    "amtrak",
    "daily",
    [("NYP", 0), ("ALB", 30), ("BUF", 60), ("CBN", 90), ("TWO", 200)],
)


def test_merges_partner_stops_by_time():
    partner = (
        "97",
        "via",
        "daily",
        [("CBN", 100), ("SCA", 120), ("OKL", 180), ("TWO", 200)],
    )
    feed = _feed([_MAIN, partner])
    merge_partner_trips.apply(feed, [])
    assert [t["trip_id"] for t in feed.tables["trips.txt"].rows] == ["63"]
    assert _stops(feed, "63") == [
        ("NYP", "00:00:00", "1"),
        ("ALB", "00:30:00", "2"),
        ("BUF", "01:00:00", "3"),
        ("CBN", "01:30:00", "4"),
        ("SCA", "02:00:00", "5"),
        ("OKL", "03:00:00", "6"),
        ("TWO", "03:20:00", "7"),
    ]
    assert feed.tables["transfers.txt"].rows == []


def test_leaves_trips_parting_after_a_shared_stop():
    partner = ("97", "via", "daily", [("CBN", 90), ("SCA", 120), ("DAV", 180)])
    feed = _feed([_MAIN, partner])
    merge_partner_trips.apply(feed, [])
    assert len(feed.tables["trips.txt"].rows) == 2


def test_leaves_partner_running_on_other_dates():
    partner = ("97", "via", "weekend", [("CBN", 100), ("SCA", 120), ("TWO", 200)])
    main = (*_MAIN[:2], "weekdays", _MAIN[3])
    services = {"weekdays": "1111100", "weekend": "0000011"}
    feed = _feed([main, partner], services=services)
    merge_partner_trips.apply(feed, [])
    assert len(feed.tables["trips.txt"].rows) == 2


def test_leaves_partner_with_stop_out_of_time_order():
    partner = ("97", "via", "daily", [("CBN", 100), ("SCA", 250), ("TWO", 200)])
    feed = _feed([_MAIN, partner])
    merge_partner_trips.apply(feed, [])
    assert len(feed.tables["trips.txt"].rows) == 2


def test_leaves_routes_of_one_agency():
    partner = ("97", "via", "daily", [("CBN", 100), ("SCA", 120), ("TWO", 200)])
    routes = [("amtrak", "a", "Maple Leaf"), ("via", "a", "Maple Leaf")]
    feed = _feed([_MAIN, partner], routes=routes)
    merge_partner_trips.apply(feed, [])
    assert len(feed.tables["trips.txt"].rows) == 2
