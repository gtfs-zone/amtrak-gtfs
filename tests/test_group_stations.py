from amtrak_gtfs.feed import Feed, Table
from amtrak_gtfs.fixes import group_stations

_COLS = ["stop_id", "stop_name", "stop_timezone", "stop_lat", "stop_lon"]


def _feed(stops, calls=()):
    return Feed(
        {
            "stops.txt": Table(
                list(_COLS), [dict(zip(_COLS, s, strict=True)) for s in stops]
            ),
            "stop_times.txt": Table(
                ["trip_id", "stop_id"], [{"trip_id": "t", "stop_id": s} for s in calls]
            ),
        }
    )


_NY = "America/New_York"


def test_groups_stops_at_one_place():
    feed = _feed(
        [
            ["LKL", "Lakeland", _NY, "28.045603", "-81.951874"],
            ["LAK", "Lakeland Amtrak Station", _NY, "28.045603", "-81.951874"],
            ["NFL", "Niagara Falls", _NY, "43.109908", "-79.055276"],
            ["CBN", "Canadian Border", _NY, "43.109235", "-79.058357"],
        ],
        calls=["LAK", "LAK", "LKL"],
    )
    group_stations.apply(feed, [])
    table = feed.tables["stops.txt"]
    assert table.columns[-2:] == ["location_type", "parent_station"]
    by_id = {s["stop_id"]: s for s in table.rows}
    assert by_id["LAK-LKL"] == {
        "stop_id": "LAK-LKL",
        "stop_name": "Lakeland Amtrak Station",
        "stop_lat": "28.045603",
        "stop_lon": "-81.951874",
        "stop_timezone": _NY,
        "location_type": "1",
    }
    assert by_id["LAK"]["parent_station"] == "LAK-LKL"
    assert by_id["LKL"]["parent_station"] == "LAK-LKL"
    assert "parent_station" not in by_id["NFL"]
    assert "parent_station" not in by_id["CBN"]


def test_chains_and_averages():
    feed = _feed(
        [
            ["A", "A", _NY, "40.0000", "-75.0"],
            ["B", "B", _NY, "40.0008", "-75.0"],
            ["C", "C", _NY, "40.0016", "-75.0"],
        ]
    )
    group_stations.apply(feed, [])
    station = feed.tables["stops.txt"].rows[-1]
    assert station["stop_id"] == "A-B-C"
    assert station["stop_lat"] == "40.000800"


def test_leaves_mixed_timezones_and_grouped_stops():
    feed = _feed(
        [
            ["A", "A", _NY, "40.0", "-75.0"],
            ["B", "B", "America/Chicago", "40.0", "-75.0"],
        ]
    )
    group_stations.apply(feed, [])
    assert len(feed.tables["stops.txt"].rows) == 2
    feed = _feed([["A", "A", _NY, "40.0", "-75.0"], ["B", "B", _NY, "40.0", "-75.0"]])
    group_stations.apply(feed, [])
    group_stations.apply(feed, [])
    assert len(feed.tables["stops.txt"].rows) == 3
