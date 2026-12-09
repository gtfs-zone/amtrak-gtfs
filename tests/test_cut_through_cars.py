from amtrak_gtfs.feed import Feed, Table
from amtrak_gtfs.fixes import cut_through_cars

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
_ST_COLS = ["trip_id", "arrival_time", "departure_time", "stop_id", "stop_sequence"]
# Stops 1 km apart along a meridian, the shape through them
_STOPS = ["A", "B", "C", "D", "E", "F", "G"]


def _time(minutes):
    return f"{minutes // 60:02d}:{minutes % 60:02d}:00"


def _feed(trips, services=None, route_type="2"):
    """trips: (trip_id, train number, service_id, [(stop, minutes)])"""
    services = services or {"daily": "1111111"}
    stop_times = [
        dict(
            zip(
                _ST_COLS,
                [trip_id, _time(m), _time(m + 1), stop, str(i)],
                strict=True,
            )
        )
        for trip_id, _, _, calls in trips
        for i, (stop, m) in enumerate(calls, 1)
    ]
    return Feed(
        {
            "routes.txt": Table(
                ["route_id", "route_type"],
                [{"route_id": "r", "route_type": route_type}],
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
                ["route_id", "service_id", "trip_id", "trip_short_name", "shape_id"],
                [
                    {
                        "route_id": "r",
                        "service_id": s,
                        "trip_id": t,
                        "trip_short_name": n,
                        "shape_id": "line",
                    }
                    for t, n, s, _ in trips
                ],
            ),
            "stop_times.txt": Table(list(_ST_COLS), stop_times),
            "stops.txt": Table(
                ["stop_id", "stop_lat", "stop_lon"],
                [
                    {"stop_id": s, "stop_lat": f"{i * 0.009:.6f}", "stop_lon": "0"}
                    for i, s in enumerate(_STOPS)
                ],
            ),
            "shapes.txt": Table(
                ["shape_id", "shape_pt_lat", "shape_pt_lon", "shape_pt_sequence"],
                [
                    {
                        "shape_id": "line",
                        "shape_pt_lat": f"{i * 0.009:.6f}",
                        "shape_pt_lon": "0",
                        "shape_pt_sequence": str(i + 1),
                    }
                    for i in range(len(_STOPS))
                ],
            ),
        }
    )


def _stops(feed, trip_id):
    return [
        r["stop_id"]
        for r in feed.tables["stop_times.txt"].rows
        if r["trip_id"] == trip_id
    ]


def _transfers(feed):
    table = feed.tables.get("transfers.txt")
    return [
        (r["from_trip_id"], r["to_trip_id"], r["from_stop_id"], r["transfer_type"])
        for r in (table.rows if table else [])
    ]


def test_cuts_a_car_split_from_its_main_train():
    feed = _feed(
        [
            ("main", "7", "daily", [("A", 0), ("B", 10), ("C", 20), ("D", 30)]),
            ("car", "27", "daily", [("A", 0), ("B", 10), ("C", 25), ("E", 40)]),
        ]
    )
    cut_through_cars.apply(feed, [])
    assert _stops(feed, "car") == ["C", "E"]
    assert _stops(feed, "main") == ["A", "B", "C", "D"]
    assert _transfers(feed) == [("main", "car", "C", "4")]


def test_cuts_a_car_joining_its_main_train():
    feed = _feed(
        [
            ("main", "8", "daily", [("A", 0), ("B", 10), ("C", 20), ("D", 30)]),
            ("car", "28", "daily", [("E", 0), ("B", 5), ("C", 20), ("D", 30)]),
        ]
    )
    cut_through_cars.apply(feed, [])
    assert _stops(feed, "car") == ["E", "B"]
    assert _transfers(feed) == [("car", "main", "B", "4")]


def test_cuts_the_shape_to_the_new_end_stops():
    feed = _feed(
        [
            ("main", "7", "daily", [("A", 0), ("B", 10), ("C", 20), ("D", 30)]),
            ("car", "27", "daily", [("A", 0), ("B", 10), ("C", 25), ("E", 40)]),
        ]
    )
    cut_through_cars.apply(feed, [])
    car = next(t for t in feed.tables["trips.txt"].rows if t["trip_id"] == "car")
    points = [
        float(r["shape_pt_lat"])
        for r in feed.tables["shapes.txt"].rows
        if r["shape_id"] == car["shape_id"]
    ]
    assert car["shape_id"] != "line"
    assert points == [0.018, 0.027, 0.036]


def test_removes_a_car_passed_between_main_trains_a_day_apart():
    day = 24 * 60
    feed = _feed(
        [
            ("first", "21", "daily", [("A", 0), ("B", 10), ("C", 20)]),
            ("second", "1", "daily", [("X", 0), ("C", 30), ("D", 40), ("E", 50)]),
            (
                "car",
                "421",
                "daily",
                [
                    ("A", 0),
                    ("B", 10),
                    ("C", 20),
                    ("D", day + 40),
                    ("E", day + 50),
                ],
            ),
        ]
    )
    # the car's C row takes the second train's departure a day later
    for row in feed.tables["stop_times.txt"].rows:
        if row["trip_id"] == "car" and row["stop_id"] == "C":
            row["departure_time"] = _time(day + 31)
    cut_through_cars.apply(feed, [])
    assert {t["trip_id"] for t in feed.tables["trips.txt"].rows} == {"first", "second"}
    assert _stops(feed, "car") == []
    assert _transfers(feed) == [("first", "second", "C", "4")]


def test_keeps_a_trip_running_only_within_another():
    feed = _feed(
        [
            ("main", "7", "daily", [("A", 0), ("B", 10), ("C", 20), ("D", 30)]),
            ("dup", "9", "daily", [("A", 0), ("B", 10), ("C", 20), ("D", 30)]),
        ]
    )
    cut_through_cars.apply(feed, [])
    assert _stops(feed, "dup") == ["A", "B", "C", "D"]
    assert _transfers(feed) == []


def test_keeps_trains_with_other_times():
    feed = _feed(
        [
            ("main", "7", "daily", [("A", 0), ("B", 10), ("C", 20), ("D", 30)]),
            ("other", "27", "daily", [("A", 0), ("B", 15), ("C", 27), ("E", 40)]),
        ]
    )
    cut_through_cars.apply(feed, [])
    assert _stops(feed, "other") == ["A", "B", "C", "E"]


def test_keeps_a_car_running_on_days_without_its_main_train():
    feed = _feed(
        [
            ("main", "7", "weekdays", [("A", 0), ("B", 10), ("C", 20), ("D", 30)]),
            ("car", "27", "daily", [("A", 0), ("B", 10), ("C", 25), ("E", 40)]),
        ],
        {"weekdays": "1111100", "daily": "1111111"},
    )
    cut_through_cars.apply(feed, [])
    assert _stops(feed, "car") == ["A", "B", "C", "E"]


def test_keeps_buses():
    feed = _feed(
        [
            ("main", "7", "daily", [("A", 0), ("B", 10), ("C", 20), ("D", 30)]),
            ("car", "27", "daily", [("A", 0), ("B", 10), ("C", 25), ("E", 40)]),
        ],
        route_type="3",
    )
    cut_through_cars.apply(feed, [])
    assert _stops(feed, "car") == ["A", "B", "C", "E"]
