import pytest

from amtrak_gtfs import shapes
from amtrak_gtfs.feed import Feed, Table
from amtrak_gtfs.fixes import route_bus_shapes

_STOPS = {"A": ("38.000000", "-122.000000"), "B": ("38.100000", "-122.000000")}
_STOPS["C"] = ("38.100000", "-121.900000")


def _feed(trips):
    """trips: trip_id -> (route_id, shape_id, stops)"""
    return Feed(
        {
            "routes.txt": Table(
                ["route_id", "route_type"],
                [
                    {"route_id": "bus", "route_type": "3"},
                    {"route_id": "rail", "route_type": "2"},
                ],
            ),
            "shapes.txt": Table(
                ["shape_id", "shape_pt_lat", "shape_pt_lon", "shape_pt_sequence"],
                [
                    {
                        "shape_id": "r",
                        "shape_pt_lat": "37.0",
                        "shape_pt_lon": "-122.0",
                        "shape_pt_sequence": "1",
                    },
                    {
                        "shape_id": "r",
                        "shape_pt_lat": "37.1",
                        "shape_pt_lon": "-122.0",
                        "shape_pt_sequence": "2",
                    },
                ],
            ),
            "trips.txt": Table(
                ["route_id", "trip_id", "shape_id"],
                [
                    {"route_id": r, "trip_id": t, "shape_id": s}
                    for t, (r, s, _) in trips.items()
                ],
            ),
            "stop_times.txt": Table(
                ["trip_id", "stop_id", "stop_sequence"],
                [
                    {"trip_id": t, "stop_id": stop, "stop_sequence": str(i)}
                    for t, (_, _, stops) in trips.items()
                    for i, stop in enumerate(stops, 1)
                ],
            ),
            "stops.txt": Table(
                ["stop_id", "stop_lat", "stop_lon"],
                [
                    {"stop_id": s, "stop_lat": lat, "stop_lon": lon}
                    for s, (lat, lon) in _STOPS.items()
                ],
            ),
        }
    )


def _router(calls):
    """A router going east first, then north, recording its calls."""

    def route(a, b):
        calls.append((a, b))
        return [a, (a[0], (a[1] + b[1]) / 2), (a[0], b[1]), b]

    return route


@pytest.fixture
def reference(tmp_path, monkeypatch):
    path = tmp_path / "bus_legs.csv"
    monkeypatch.setattr(route_bus_shapes, "REFERENCE", path)
    monkeypatch.setattr(route_bus_shapes, "_INTERVAL", 0)
    return path


def _shape(feed, trip_id):
    shape_id = next(
        t["shape_id"] for t in feed.tables["trips.txt"].rows if t["trip_id"] == trip_id
    )
    rows = [r for r in feed.tables["shapes.txt"].rows if r["shape_id"] == shape_id]
    return shape_id, [(r["shape_pt_lat"], r["shape_pt_lon"]) for r in rows]


def test_polyline_round_trip():
    line = [(38.5, -120.2), (40.7, -120.95), (43.252, -126.453), (43.252, -126.453)]
    assert shapes.decode(shapes.encode(line)) == line


def test_simplify_drops_points_on_the_line():
    line = [(38.0, -122.0), (38.05, -122.00001), (38.1, -122.0), (38.1, -121.9)]
    assert shapes.simplify(line, 10) == [line[0], line[2], line[3]]


def test_routes_new_legs_once(reference):
    feed = _feed({"1": ("bus", "", "ABC"), "2": ("bus", "", "AB")})
    calls = []
    route_bus_shapes.update_reference(feed, reference, _router(calls))
    assert len(calls) == 2
    route_bus_shapes.update_reference(feed, reference, _router(calls))
    assert len(calls) == 2


def test_joins_legs_into_a_shape(reference):
    feed = _feed({"1": ("bus", "", "ABC"), "2": ("rail", "", "AB")})
    route_bus_shapes.update_reference(feed, reference, _router([]))
    route_bus_shapes.apply(feed, [])
    shape_id, points = _shape(feed, "1")
    assert shape_id.startswith("A-C-")
    # The midpoint of each leg is on a straight line, so simplified away
    assert points == [
        ("38.000000", "-122.000000"),
        ("38.100000", "-122.000000"),
        ("38.100000", "-121.900000"),
    ]
    assert _shape(feed, "2")[0] == ""
    assert feed.tables["attributions.txt"].rows[0]["organization_name"] == (
        "OpenStreetMap contributors"
    )


def test_stop_moved_since_routing_gets_no_shape(reference):
    feed = _feed({"1": ("bus", "", "AB")})
    route_bus_shapes.update_reference(feed, reference, _router([]))
    feed.tables["stops.txt"].rows[1]["stop_lat"] = "38.200000"
    route_bus_shapes.apply(feed, [])
    assert _shape(feed, "1")[0] == ""
    assert "attributions.txt" not in feed.tables


def test_trips_with_a_shape_are_kept(reference):
    feed = _feed({"1": ("bus", "r", "AB")})
    calls = []
    route_bus_shapes.update_reference(feed, reference, _router(calls))
    route_bus_shapes.apply(feed, [])
    assert calls == []
    assert _shape(feed, "1")[0] == "r"
