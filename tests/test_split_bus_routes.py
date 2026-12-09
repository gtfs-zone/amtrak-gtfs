from amtrak_gtfs.feed import Feed, Table
from amtrak_gtfs.fixes import split_bus_routes

_ROUTE_COLS = ["route_id", "agency_id", "route_long_name", "route_type"]
_TRIP_COLS = ["route_id", "trip_id", "trip_headsign"]
_ST_COLS = ["trip_id", "stop_sequence", "stop_id"]
_THRUWAY = "Thruway"


def _table(cols, rows):
    return Table(list(cols), [dict(zip(cols, r, strict=True)) for r in rows])


def _feed(routes, trips):
    """trips: (route_id, trip_id, headsign, stop_ids)"""
    return Feed(
        {
            "routes.txt": _table(_ROUTE_COLS, routes),
            "trips.txt": _table(_TRIP_COLS, [[r, t, h] for r, t, h, _ in trips]),
            "stop_times.txt": _table(
                _ST_COLS,
                [
                    [t, str(i), s]
                    for _, t, _, stops in trips
                    for i, s in enumerate(stops)
                ],
            ),
            "stops.txt": _table(
                ["stop_id", "stop_name"],
                [
                    ["LVT", "Las Vegas Bus Stop"],
                    ["FNO", "Fresno"],
                    ["EMY", "Emeryville"],
                    ["OKJ", "Oakland"],
                ],
            ),
        }
    )


def _lines(feed):
    """route_long_name -> sorted trip_ids"""
    names = {
        r["route_id"]: r["route_long_name"] for r in feed.tables["routes.txt"].rows
    }
    lines: dict[str, list[str]] = {}
    for trip in feed.tables["trips.txt"].rows:
        lines.setdefault(names[trip["route_id"]], []).append(trip["trip_id"])
    return {n: sorted(t) for n, t in lines.items()}


def test_splits_a_shared_name_route_into_lines():
    feed = _feed(
        [["a", "1", _THRUWAY, "3"], ["b", "2", _THRUWAY, "3"]],
        [
            ("a", "full", "San Diego", ["BFD", "GDL", "LAX", "FUL", "SAN"]),
            ("a", "la", "Los Angeles", ["BFD", "GDL", "LAX"]),
            ("a", "la2", "Bakersfield", ["LAX", "GDL", "BFD"]),
            ("a", "nonstop", "Los Angeles", ["BFD", "LAX"]),
            ("a", "fresno", "Los Angeles", ["FNO", "BFD", "LAX"]),
            ("a", "sf", "San Francisco", ["EMY", "SFC"]),
            ("a", "coast", "Santa Barbara", ["OKJ", "EMY", "SFC", "SBA"]),
            ("b", "lv", "Kingman", ["LVT", "KNG"]),
        ],
    )
    split_bus_routes.apply(feed, [])
    assert _lines(feed) == {
        "Bakersfield - Los Angeles": ["full", "la", "la2", "nonstop"],
        "Fresno - Los Angeles": ["fresno"],
        "Emeryville - San Francisco": ["sf"],
        "Oakland - Santa Barbara": ["coast"],
        "Las Vegas Bus Stop - Kingman": ["lv"],
    }
    routes = feed.tables["routes.txt"].rows
    assert {r["route_desc"] for r in routes} == {_THRUWAY}
    assert {
        r["agency_id"] for r in routes if r["route_long_name"] == "Fresno - Los Angeles"
    } == {"1"}


def test_keeps_rail_and_uniquely_named_routes():
    feed = _feed(
        [
            ["a", "1", "Commuter Rail", "2"],
            ["b", "2", "Commuter Rail", "2"],
            ["c", "1", "Shuttle", "3"],
        ],
        [
            ("a", "a1", "Y", ["X", "Y"]),
            ("b", "b1", "Q", ["P", "Q"]),
            ("c", "c1", "Q", ["P", "Q"]),
            ("c", "c2", "Z", ["X", "Z"]),
        ],
    )
    split_bus_routes.apply(feed, [])
    assert [r["route_id"] for r in feed.tables["routes.txt"].rows] == ["a", "b", "c"]
