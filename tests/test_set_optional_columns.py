from amtrak_gtfs.feed import Feed, Table
from amtrak_gtfs.fixes import set_optional_columns


def _table(cols, rows):
    return Table(list(cols), [dict(zip(cols, r, strict=True)) for r in rows])


def _feed(trips, stop_times):
    return Feed(
        {
            "agency.txt": _table(
                ["agency_id", "agency_name"], [["51", "Amtrak"], ["9", "MARC"]]
            ),
            "routes.txt": _table(
                ["route_id", "agency_id", "route_long_name", "route_type"],
                [
                    ["nec", "51", "Northeast Regional", "2"],
                    ["acela", "51", "Acela", "2"],
                    ["marc", "9", "Northeast Regional", "2"],
                    ["bus", "51", "Amtrak Thruway Connecting Service", "3"],
                ],
            ),
            "trips.txt": _table(["route_id", "trip_id"], trips),
            "stop_times.txt": _table(
                ["trip_id", "stop_sequence", "timepoint"], stop_times
            ),
        }
    )


def test_fills_trip_columns():
    feed = _feed(
        [["nec", "171"], ["acela", "2150"], ["marc", "400"], ["bus", "3817"]], []
    )
    set_optional_columns.apply(feed, [])
    rows = feed.tables["trips.txt"].rows
    assert [r["wheelchair_accessible"] for r in rows] == ["1"] * 4
    assert [r.get("bikes_allowed", "") for r in rows] == ["1", "", "", ""]
    assert feed.tables["trips.txt"].columns[-2:] == [
        "wheelchair_accessible",
        "bikes_allowed",
    ]


def test_keeps_existing_trip_values():
    feed = _feed([["nec", "171"]], [])
    row = feed.tables["trips.txt"].rows[0]
    row["wheelchair_accessible"] = "2"
    row["bikes_allowed"] = "2"
    set_optional_columns.apply(feed, [])
    assert (row["wheelchair_accessible"], row["bikes_allowed"]) == ("2", "2")


def test_bus_times_after_first_stop_approximate():
    feed = _feed(
        [["nec", "171"], ["bus", "3817"]],
        [
            ["171", "1", "1"],
            ["171", "2", "1"],
            ["3817", "2", "1"],
            ["3817", "1", "1"],
            ["3817", "3", "1"],
        ],
    )
    set_optional_columns.apply(feed, [])
    assert [r["timepoint"] for r in feed.tables["stop_times.txt"].rows] == [
        "1",
        "1",
        "0",
        "1",
        "0",
    ]
