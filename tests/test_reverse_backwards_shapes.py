from amtrak_gtfs.feed import Feed, Table
from amtrak_gtfs.fixes import reverse_backwards_shapes

_SHAPE_COLS = ["shape_id", "shape_pt_lat", "shape_pt_lon", "shape_pt_sequence"]
_TRIP_COLS = ["trip_id", "shape_id"]
_TIME_COLS = ["trip_id", "stop_id", "stop_sequence"]
_STOP_COLS = ["stop_id", "stop_lat", "stop_lon"]

# Stops along a meridian, about 11 km apart
_STOPS = {s: (f"{38 + i / 10:.1f}", "-122.0") for i, s in enumerate("ABCDE")}


def _line(lats):
    return [(f"{lat:.2f}", "-122.0") for lat in lats]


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
        (r["shape_pt_lat"], r["shape_pt_lon"], r["shape_pt_sequence"])
        for r in feed.tables["shapes.txt"].rows
        if r["shape_id"] == shape_id
    ]


def _expected(lats):
    return [(lat, lon, str(i)) for i, (lat, lon) in enumerate(_line(lats), 1)]


def test_reverses_a_shape_every_trip_runs_against():
    feed = _feed(
        {"s": _line([38.4, 38.3, 38.2, 38.1, 38.0])},
        {"t": ("s", "ABCDE"), "u": ("s", "ACE")},
    )
    reverse_backwards_shapes.apply(feed, [])
    assert _points(feed, "s") == _expected([38.0, 38.1, 38.2, 38.3, 38.4])
    reverse_backwards_shapes.apply(feed, [])
    assert _points(feed, "s") == _expected([38.0, 38.1, 38.2, 38.3, 38.4])


def test_keeps_a_shape_used_in_both_directions():
    feed = _feed(
        {"s": _line([38.4, 38.3, 38.2, 38.1, 38.0])},
        {"t": ("s", "ABCDE"), "u": ("s", "EDCBA")},
    )
    reverse_backwards_shapes.apply(feed, [])
    assert _points(feed, "s") == _expected([38.4, 38.3, 38.2, 38.1, 38.0])


def test_keeps_a_trip_running_out_and_back_along_a_spur():
    # A to D and back to C, then on to E along a line beside the spur
    feed = _feed(
        {"s": [*_line([38.0, 38.1, 38.2, 38.3]), ("38.2", "-122.001"), *_line([38.4])]},
        {"t": ("s", "ABDCE")},
    )
    reverse_backwards_shapes.apply(feed, [])
    assert _points(feed, "s")[0] == ("38.00", "-122.0", "1")
