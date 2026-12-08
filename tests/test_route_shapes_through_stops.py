from amtrak_gtfs.feed import Feed, Table
from amtrak_gtfs.fixes import route_shapes_through_stops

_SHAPE_COLS = ["shape_id", "shape_pt_lat", "shape_pt_lon", "shape_pt_sequence"]
_TRIP_COLS = ["trip_id", "shape_id"]
_TIME_COLS = ["trip_id", "stop_id", "stop_sequence"]
_STOP_COLS = ["stop_id", "stop_lat", "stop_lon"]

# A and B on a meridian, S a terminal 1.7 km east of the line between them
_STOPS = {"A": ("38.0", "-122.0"), "S": ("38.2", "-121.98"), "B": ("38.4", "-122.0")}
_ON = "-122.0"
_STATION = ("38.2", "-121.98")
_THROUGH = [(lat, _ON) for lat in ("38.0", "38.1", "38.2", "38.3", "38.4")]
# Leaves the line north of 38.19 for S, and from S joins it at 38.21
_IN = [("38.0", _ON), ("38.1", _ON), ("38.19", _ON), _STATION]
_OUT = [_STATION, ("38.21", _ON), ("38.3", _ON), ("38.4", _ON)]
_ROUTED = [
    ("38.0", _ON),
    ("38.1", _ON),
    ("38.19", _ON),
    _STATION,
    ("38.21", _ON),
    ("38.3", _ON),
    ("38.4", _ON),
]


def _feed(shapes, trips):
    """shapes: shape_id -> [(lat, lon)]; trips: trip_id -> (shape_id, stops)"""
    return Feed(
        {
            "shapes.txt": Table(
                list(_SHAPE_COLS),
                [
                    dict(zip(_SHAPE_COLS, [s, lat, lon, str(i)], strict=True))
                    for s, pts in shapes.items()
                    for i, (lat, lon) in enumerate(pts, 1)
                ],
            ),
            "trips.txt": Table(
                list(_TRIP_COLS),
                [{"trip_id": t, "shape_id": s} for t, (s, _) in trips.items()],
            ),
            "stop_times.txt": Table(
                list(_TIME_COLS),
                [
                    {"trip_id": t, "stop_id": stop, "stop_sequence": str(i)}
                    for t, (_, stops) in trips.items()
                    for i, stop in enumerate(stops, 1)
                ],
            ),
            "stops.txt": Table(
                list(_STOP_COLS),
                [
                    {"stop_id": s, "stop_lat": lat, "stop_lon": lon}
                    for s, (lat, lon) in _STOPS.items()
                ],
            ),
        }
    )


def _points(feed, shape_id):
    return [
        (r["shape_pt_lat"], r["shape_pt_lon"])
        for r in feed.tables["shapes.txt"].rows
        if r["shape_id"] == shape_id
    ]


def test_routes_a_shape_through_a_terminal_it_bypasses():
    feed = _feed(
        {"through": _THROUGH, "in": _IN, "out": _OUT},
        {"t": ("through", "ASB"), "u": ("in", "AS"), "v": ("out", "SB")},
    )
    route_shapes_through_stops.apply(feed, [])
    assert _points(feed, "through") == _ROUTED
    assert _points(feed, "in") == _IN
    assert [r["shape_pt_sequence"] for r in feed.tables["shapes.txt"].rows][:7] == [
        str(i) for i in range(1, 8)
    ]
    route_shapes_through_stops.apply(feed, [])
    assert _points(feed, "through") == _ROUTED


def test_routes_a_shape_drawn_against_its_trips():
    feed = _feed(
        {"through": _THROUGH[::-1], "in": _IN, "out": _OUT},
        {"t": ("through", "ASB")},
    )
    route_shapes_through_stops.apply(feed, [])
    assert _points(feed, "through") == _ROUTED[::-1]


def test_leaves_a_shape_with_no_shape_to_route_by():
    feed = _feed({"through": _THROUGH, "in": _IN}, {"t": ("through", "ASB")})
    route_shapes_through_stops.apply(feed, [])
    assert _points(feed, "through") == _THROUGH


def test_needs_a_leg_from_each_side():
    # S is reached only from B's side, so no leg brings a trip in from A
    spur = [_STATION, ("38.25", _ON), ("38.3", _ON), ("38.4", _ON)]
    feed = _feed(
        {"through": _THROUGH, "spur": spur, "out": _OUT},
        {"t": ("through", "ASB")},
    )
    route_shapes_through_stops.apply(feed, [])
    assert _points(feed, "through") == _THROUGH


def test_reads_the_direction_past_a_join_at_an_angle():
    # in meets the line at 38.1505 heading north, steps to 38.1515, then runs
    # south: the first step alone reads as leaving towards B
    through = [(lat, _ON) for lat in ("38.0", "38.1", "38.15", "38.151", "38.152")]
    through += [("38.3", _ON), ("38.4", _ON)]
    angled = [("38.0", _ON), ("38.1", _ON), ("38.1515", _ON), ("38.1505", _ON)]
    feed = _feed(
        {"through": through, "in": [*angled, _STATION], "out": _OUT},
        {"t": ("through", "ASB")},
    )
    route_shapes_through_stops.apply(feed, [])
    assert _points(feed, "through") == [
        ("38.0", _ON),
        ("38.1", _ON),
        ("38.15", _ON),
        ("38.1505", _ON),
        _STATION,
        ("38.21", _ON),
        ("38.3", _ON),
        ("38.4", _ON),
    ]


def test_routes_a_shape_turning_back_short_of_the_station():
    # through turns back 440 m west of S
    tip = ("38.2", "-121.985")
    spike = [("38.0", _ON), ("38.1", _ON), ("38.19", _ON), tip]
    spike += [("38.21", _ON), ("38.3", _ON), ("38.4", _ON)]
    feed = _feed({"through": spike, "in": _IN, "out": _OUT}, {"t": ("through", "ASB")})
    route_shapes_through_stops.apply(feed, [])
    assert _points(feed, "through") == _ROUTED


def test_leaves_a_shape_when_others_pass_nearly_as_far():
    # through turns back 400 m west of S, in and out 250 m
    spike = [("38.0", _ON), ("38.1", _ON), ("38.19", _ON), ("38.2", "-121.9846")]
    spike += [("38.21", _ON), ("38.3", _ON), ("38.4", _ON)]
    near = ("38.2", "-121.9829")
    feed = _feed(
        {"through": spike, "in": [*_IN[:-1], near], "out": [near, *_OUT[1:]]},
        {"t": ("through", "ASB")},
    )
    route_shapes_through_stops.apply(feed, [])
    assert _points(feed, "through") == spike


def test_starts_a_shape_at_its_first_stop():
    # through starts south of A and passes S on the line; out leaves S for it
    start = [("37.9", _ON), *_THROUGH[2:]]
    feed = _feed({"through": start, "out": _OUT}, {"t": ("through", "SB")})
    route_shapes_through_stops.apply(feed, [])
    assert _points(feed, "through") == [
        _STATION,
        ("38.21", _ON),
        ("38.3", _ON),
        ("38.4", _ON),
    ]
    route_shapes_through_stops.apply(feed, [])
    assert _points(feed, "through")[0] == _STATION


def test_ends_a_shape_at_its_last_stop_not_past_it():
    # in runs east through S, between two points; through is cut at S
    past = [*_IN[:-1], ("38.2", "-121.99"), ("38.2", "-121.97")]
    feed = _feed({"through": _THROUGH, "in": past}, {"t": ("through", "AS")})
    route_shapes_through_stops.apply(feed, [])
    assert _points(feed, "through") == [
        *_IN[:-1],
        ("38.2", "-121.99"),
        ("38.200000", "-121.980000"),
    ]
