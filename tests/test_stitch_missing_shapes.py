from amtrak_gtfs.feed import Feed, Table
from amtrak_gtfs.fixes import stitch_missing_shapes

_SHAPE_COLS = ["shape_id", "shape_pt_lat", "shape_pt_lon", "shape_pt_sequence"]
_TRIP_COLS = ["route_id", "trip_id", "shape_id"]
_TIME_COLS = ["trip_id", "stop_id", "stop_sequence"]
_STOP_COLS = ["stop_id", "stop_lat", "stop_lon"]

# Stops along a meridian, about 11 km apart, and X 20 km off it
_STOPS = {s: (f"{38 + i / 10:.1f}", "-122.0") for i, s in enumerate("ABCDE")}
_STOPS["X"] = ("38.1", "-121.77")
_ROUTES = {"rail": "2", "bus": "3"}


def _line(lats):
    return [(f"{lat:.2f}", "-122.0") for lat in lats]


def _feed(shapes, trips):
    """shapes: shape_id -> [(lat, lon)]; trips: trip_id -> (route_id, shape_id,
    stops)"""
    return Feed(
        {
            "routes.txt": Table(
                ["route_id", "route_type"],
                [{"route_id": r, "route_type": t} for r, t in _ROUTES.items()],
            ),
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
                [
                    {"route_id": r, "trip_id": t, "shape_id": s}
                    for t, (r, s, _) in trips.items()
                ],
            ),
            "stop_times.txt": Table(
                list(_TIME_COLS),
                [
                    {"trip_id": t, "stop_id": stop, "stop_sequence": str(i)}
                    for t, (_, _, stops) in trips.items()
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


def _shape_of(feed, trip_id):
    return next(
        r["shape_id"] for r in feed.tables["trips.txt"].rows if r["trip_id"] == trip_id
    )


def _points(feed, shape_id):
    return [
        (r["shape_pt_lat"], r["shape_pt_lon"])
        for r in feed.tables["shapes.txt"].rows
        if r["shape_id"] == shape_id
    ]


# South of C one way, north of C drawn the other way
_SHAPES = {
    "south": _line([37.9, 38.0, 38.05, 38.1, 38.15, 38.2]),
    "north": _line([38.5, 38.4, 38.3, 38.25, 38.2, 38.15]),
}
_KNOWN = {
    "s": ("rail", "south", "ABC"),
    "n": ("rail", "north", "EDC"),
}


def test_stitches_a_trip_from_shapes_passing_its_stops():
    feed = _feed(_SHAPES, {**_KNOWN, "t": ("rail", "", "ABCDE")})
    stitch_missing_shapes.apply(feed, [])
    shape_id = _shape_of(feed, "t")
    assert shape_id.startswith("A-E-")
    # From A along south to C, then north backwards from C to E
    assert _points(feed, shape_id) == _line(
        [38.0, 38.05, 38.1, 38.15, 38.2, 38.25, 38.3, 38.4]
    )
    assert _points(feed, "south") == _SHAPES["south"]


def test_shares_one_shape_and_reruns_unchanged():
    feed = _feed(
        _SHAPES,
        {**_KNOWN, "t": ("rail", "", "ABCDE"), "u": ("rail", "", "ABCDE")},
    )
    stitch_missing_shapes.apply(feed, [])
    rows = list(feed.tables["shapes.txt"].rows)
    assert _shape_of(feed, "t") == _shape_of(feed, "u")
    stitch_missing_shapes.apply(feed, [])
    assert feed.tables["shapes.txt"].rows == rows


def test_leaves_trips_with_a_stop_no_shape_reaches():
    feed = _feed(_SHAPES, {**_KNOWN, "t": ("rail", "", "AXE")})
    stitch_missing_shapes.apply(feed, [])
    assert _shape_of(feed, "t") == ""
    assert {r["shape_id"] for r in feed.tables["shapes.txt"].rows} == set(_SHAPES)


def test_uses_only_shapes_of_the_same_route_type():
    feed = _feed(_SHAPES, {**_KNOWN, "t": ("bus", "", "ABC")})
    stitch_missing_shapes.apply(feed, [])
    assert _shape_of(feed, "t") == ""
