from amtrak_gtfs.feed import Feed, Table
from amtrak_gtfs.fixes import move_stray_trips

_ROUTE_COLS = ["route_id", "route_type"]
_TRIP_COLS = ["route_id", "trip_id", "trip_short_name"]
_ST_COLS = ["trip_id", "stop_id"]


def _table(cols, rows):
    return Table(list(cols), [dict(zip(cols, r, strict=True)) for r in rows])


def _feed(routes, trips):
    """trips: (route_id, trip_id, stop_ids)"""
    return Feed(
        {
            "routes.txt": _table(_ROUTE_COLS, routes),
            "trips.txt": _table(_TRIP_COLS, [[r, t, t] for r, t, _ in trips]),
            "stop_times.txt": _table(
                _ST_COLS, [[t, s] for _, t, stops in trips for s in stops]
            ),
        }
    )


def _routes(feed):
    return {r["trip_id"]: r["route_id"] for r in feed.tables["trips.txt"].rows}


def test_moves_trip_to_the_route_serving_its_stops():
    feed = _feed(
        [["marc", "2"], ["sle", "2"]],
        [
            ("marc", "m1", ["WAS", "BAL"]),
            ("marc", "m2", ["WAS", "BAL", "PVL"]),
            ("marc", "stray", ["NHV", "OSB"]),
            ("sle", "s1", ["NHV", "GUI", "OSB"]),
        ],
    )
    move_stray_trips.apply(feed, [])
    assert _routes(feed) == {"m1": "marc", "m2": "marc", "stray": "sle", "s1": "sle"}


def test_keeps_trip_sharing_a_stop_with_its_route():
    feed = _feed(
        [["a", "2"], ["b", "2"]],
        [
            ("a", "a1", ["X", "Y"]),
            ("a", "a2", ["Y", "Z"]),
            ("b", "b1", ["Y", "Z"]),
        ],
    )
    move_stray_trips.apply(feed, [])
    assert _routes(feed)["a2"] == "a"


def test_keeps_trip_without_a_single_matching_route():
    feed = _feed(
        [["a", "2"], ["b", "2"], ["c", "2"], ["bus", "3"]],
        [
            ("a", "a1", ["X"]),
            ("a", "a2", ["P", "Q"]),
            ("b", "b1", ["P", "Q"]),
            ("c", "c1", ["P", "Q"]),
            ("a", "a3", ["R"]),
            ("bus", "bus1", ["R"]),
        ],
    )
    move_stray_trips.apply(feed, [])
    assert _routes(feed)["a2"] == "a"
    assert _routes(feed)["a3"] == "a"


def test_keeps_a_single_trip_route():
    feed = _feed(
        [["a", "2"], ["b", "2"]],
        [("a", "a1", ["X", "Y"]), ("b", "b1", ["X", "Y"]), ("b", "b2", ["Y"])],
    )
    move_stray_trips.apply(feed, [])
    assert _routes(feed)["a1"] == "a"
