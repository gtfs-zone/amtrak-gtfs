import math

import pytest

from amtrak_gtfs import shapes
from amtrak_gtfs.feed import Feed, Table
from amtrak_gtfs.fixes import route_shapes_on_rail

_ORIGIN = (38.0, -122.0)
_M = 1 / 111_195


def _at(x, y):
    """The point x metres east and y north of _ORIGIN."""
    return (
        _ORIGIN[0] + y * _M,
        _ORIGIN[1] + x * _M / math.cos(math.radians(_ORIGIN[0])),
    )


# A, the station S 500 m south of the main line, and B
_STOPS = {"A": _at(-6000, 0), "S": _at(0, -500), "B": _at(6000, 0)}


def _feed(stops="ASB", reverse=False):
    line = [_at(x, 0) for x in range(-8000, 8001, 250)]
    lines = {"e": line, "w": line[::-1]} if reverse else {"e": line}
    trips = {"1": ("e", stops)}
    if reverse:
        trips["2"] = ("w", stops[::-1])
    return Feed(
        {
            "routes.txt": Table(
                ["route_id", "route_type"], [{"route_id": "r", "route_type": "2"}]
            ),
            "shapes.txt": Table(
                ["shape_id", "shape_pt_lat", "shape_pt_lon", "shape_pt_sequence"],
                [
                    {
                        "shape_id": shape_id,
                        "shape_pt_lat": f"{p[0]:.6f}",
                        "shape_pt_lon": f"{p[1]:.6f}",
                        "shape_pt_sequence": str(i),
                    }
                    for shape_id, points in lines.items()
                    for i, p in enumerate(points, 1)
                ],
            ),
            "trips.txt": Table(
                ["route_id", "trip_id", "shape_id"],
                [
                    {"route_id": "r", "trip_id": t, "shape_id": s}
                    for t, (s, _) in trips.items()
                ],
            ),
            "stop_times.txt": Table(
                ["trip_id", "stop_id", "stop_sequence"],
                [
                    {"trip_id": t, "stop_id": stop, "stop_sequence": str(i)}
                    for t, (_, ids) in trips.items()
                    for i, stop in enumerate(ids, 1)
                ],
            ),
            "stops.txt": Table(
                ["stop_id", "stop_lat", "stop_lon"],
                [
                    {"stop_id": s, "stop_lat": f"{p[0]:.6f}", "stop_lon": f"{p[1]:.6f}"}
                    for s, p in _STOPS.items()
                ],
            ),
        }
    )


def _way(first, points, **tags):
    return (list(range(first, first + len(points))), points, tags)


# The main line, every 500 m, with node ids 0..32
_MAIN = _way(0, [_at(x, 0) for x in range(-8000, 8001, 500)])
_NODE = {x: (x + 8000) // 500 for x in range(-8000, 8001, 500)}


def _loop(first=100):
    """A loop off the main line from x=-1500 to x=1500 through S."""
    inner = [_at(-1000, -250), _at(-500, -450), _at(0, -500), _at(500, -450)]
    inner.append(_at(1000, -250))
    way = _way(first, inner)
    return (
        [_NODE[-1500], *way[0], _NODE[1500]],
        [_at(-1500, 0), *inner, _at(1500, 0)],
        {},
    )


def _fetcher(ways, calls):
    def fetch(box):
        calls.append(box)
        return ways

    return fetch


@pytest.fixture
def reference(tmp_path, monkeypatch):
    path = tmp_path / "rail_detours.csv"
    monkeypatch.setattr(route_shapes_on_rail, "REFERENCE", path)
    monkeypatch.setattr(route_shapes_on_rail, "_INTERVAL", 0)
    return path


def _line(feed, shape_id):
    return shapes.read(feed).lines[shape_id]


def _dist(feed, shape_id, stop):
    return shapes.nearest(_STOPS[stop], _line(feed, shape_id))[0]


def test_routes_shape_through_the_station_on_the_loop(reference):
    feed = _feed()
    route_shapes_on_rail.update_reference(
        feed, reference, _fetcher([_MAIN, _loop()], [])
    )
    route_shapes_on_rail.apply(feed, [])
    assert _dist(feed, "e", "S") < 1
    line = _line(feed, "e")
    # Kept as it was away from the loop
    assert line[0] == pytest.approx(_at(-8000, 0))
    assert line[-1] == pytest.approx(_at(8000, 0))
    assert all(-8000 <= shapes.xy(p, _ORIGIN)[0] <= 8000 for p in line)
    assert feed.tables["attributions.txt"].rows[0]["organization_name"] == (
        "OpenStreetMap contributors"
    )


def test_rerun_changes_nothing(reference):
    feed = _feed()
    route_shapes_on_rail.update_reference(
        feed, reference, _fetcher([_MAIN, _loop()], [])
    )
    route_shapes_on_rail.apply(feed, [])
    rows = [dict(r) for r in feed.tables["shapes.txt"].rows]
    route_shapes_on_rail.apply(feed, [])
    assert feed.tables["shapes.txt"].rows == rows


def test_shape_drawn_the_other_way_uses_the_same_path(reference):
    feed = _feed(reverse=True)
    calls = []
    route_shapes_on_rail.update_reference(
        feed, reference, _fetcher([_MAIN, _loop()], calls)
    )
    assert len(calls) == 1
    route_shapes_on_rail.apply(feed, [])
    assert _line(feed, "w") == _line(feed, "e")[::-1]


def _curve(x, y, steps):
    """Points reached from (x, y) by steps of (metres, heading in degrees
    anticlockwise from east), in metres."""
    out = []
    for length, heading in steps:
        x += length * math.cos(math.radians(heading))
        y += length * math.sin(math.radians(heading))
        out.append((x, y))
    return out


def test_reverses_through_a_wye_near_the_station(reference):
    # A leg curves off the main line at x=-1000 onto an east-west branch at J,
    # heading west; the branch runs east through S back to the main line
    leg = _curve(-1000, 0, [(300, -18), (200, -60), (150, -100), (150, -140)])
    leg.append((leg[-1][0] - 200, -550))
    junction = leg[-1]
    feed = _feed()
    ways = [
        _MAIN,
        (
            [_NODE[-1000], *range(400, 400 + len(leg))],
            [_at(-1000, 0), *(_at(*p) for p in leg)],
            {},
        ),
        (
            [410, 400 + len(leg) - 1, 411, 412, 413, _NODE[1500]],
            [
                _at(-2500, -550),
                _at(*junction),
                _at(-500, -530),
                _at(0, -500),
                _at(1000, -250),
                _at(1500, 0),
            ],
            {},
        ),
    ]
    route_shapes_on_rail.update_reference(feed, reference, _fetcher(ways, []))
    route_shapes_on_rail.apply(feed, [])
    assert _dist(feed, "e", "S") < 1


def test_no_diamond_turns(reference):
    # A north-south line crossing the main line and the station's east-west
    # track at a shared node gives a path only by turning 90 degrees twice
    feed = _feed()
    ways = [
        _MAIN,
        _way(300, [_at(0, 500), _at(0, 0), _at(0, -500), _at(0, -1000)]),
        _way(310, [_at(-1000, -500), _at(0, -500), _at(1000, -500)]),
    ]
    ways[1][0][1] = _NODE[0]
    ways[2][0][1] = 302
    calls = []
    route_shapes_on_rail.update_reference(feed, reference, _fetcher(ways, calls))
    route_shapes_on_rail.apply(feed, [])
    assert _dist(feed, "e", "S") == pytest.approx(500, abs=1)
    # Stored as tried, so not fetched again
    route_shapes_on_rail.update_reference(feed, reference, _fetcher(ways, calls))
    assert len(calls) == 1


def test_stop_moved_since_routing_is_left(reference):
    feed = _feed()
    route_shapes_on_rail.update_reference(
        feed, reference, _fetcher([_MAIN, _loop()], [])
    )
    feed.tables["stops.txt"].rows[1]["stop_lat"] = f"{_at(0, -520)[0]:.6f}"
    route_shapes_on_rail.apply(feed, [])
    assert _dist(feed, "e", "S") == pytest.approx(500, abs=1)


def test_failed_fetch_stores_nothing(reference):
    feed = _feed()
    route_shapes_on_rail.update_reference(feed, reference, lambda _box: None)
    assert not reference.exists()


def test_first_and_last_stops_are_left(reference):
    feed = _feed(stops="SB")
    calls = []
    route_shapes_on_rail.update_reference(
        feed, reference, _fetcher([_MAIN, _loop()], calls)
    )
    assert calls == []
