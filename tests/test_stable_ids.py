import copy

from amtrak_gtfs.feed import Feed, Table
from amtrak_gtfs.fixes import stable_ids


def _table(cols, rows):
    return Table(list(cols), [dict(zip(cols, r, strict=True)) for r in rows])


def _feed():
    return Feed(
        {
            "agency.txt": _table(
                ["agency_id", "agency_name"],
                [["51", "Amtrak"], ["1228", "Amtrak Chartered Vehicle"]],
            ),
            "routes.txt": _table(
                ["route_id", "agency_id", "route_long_name"],
                [["88", "51", "Northeast Regional"], ["7", "1228", ""]],
            ),
            "calendar.txt": _table(
                ["service_id", "monday", "start_date", "end_date"],
                [
                    ["s1", "1", "20261129", "20271129"],
                    ["s2", "1", "20261129", "20271129"],
                ],
            ),
            "calendar_dates.txt": _table(
                ["service_id", "date", "exception_type"],
                [["s3", "20261201", "1"], ["s3", "20261203", "1"]],
            ),
            "shapes.txt": _table(
                ["shape_id", "shape_pt_lat", "shape_pt_lon", "shape_pt_sequence"],
                [["103", "38.9", "-77.0", "1"], ["103", "39.3", "-76.6", "2"]],
            ),
            "trips.txt": _table(
                ["route_id", "service_id", "trip_id", "trip_short_name", "shape_id"],
                [
                    ["88", "s1", "100", "171", "103"],
                    ["88", "s2", "101", "171", "103"],
                    ["7", "s3", "102", "", ""],
                ],
            ),
            "stop_times.txt": _table(
                ["trip_id", "stop_id", "stop_sequence", "departure_time"],
                [
                    ["100", "WAS", "1", "08:00:00"],
                    ["100", "BAL", "2", "08:40:00"],
                    ["101", "WAS", "1", "08:00:00"],
                    ["101", "BAL", "2", "08:40:00"],
                    ["102", "BAL", "1", "09:00:00"],
                ],
            ),
            "transfers.txt": _table(
                ["from_trip_id", "to_trip_id", "transfer_type"], [["100", "102", "1"]]
            ),
        }
    )


def _column(feed, name, column):
    return [r[column] for r in feed.tables[name].rows]


def test_ids_are_labelled_and_references_follow():
    feed = _feed()
    stable_ids.apply(feed, [])
    agency = _column(feed, "agency.txt", "agency_id")
    assert agency[0].startswith("amtrak-")
    assert agency[1].startswith("amtrak-chartered-vehicle-")
    routes = _column(feed, "routes.txt", "route_id")
    assert routes[0].startswith("northeast-regional-")
    assert routes[1].startswith("route-")
    assert _column(feed, "routes.txt", "agency_id") == agency
    trips = feed.tables["trips.txt"].rows
    assert trips[0]["shape_id"].startswith("WAS-BAL-")
    assert trips[2]["service_id"].startswith("20261201-20261203-")
    assert trips[0]["trip_id"].startswith("171-")
    assert trips[2]["trip_id"].startswith("trip-")
    assert set(_column(feed, "stop_times.txt", "trip_id")) == {
        t["trip_id"] for t in trips
    }
    transfer = feed.tables["transfers.txt"].rows[0]
    assert (transfer["from_trip_id"], transfer["to_trip_id"]) == (
        trips[0]["trip_id"],
        trips[2]["trip_id"],
    )
    assert _column(feed, "stop_times.txt", "stop_id")[0] == "WAS"
    assert trips[0]["trip_short_name"] == "171"


def test_identical_services_merge_and_identical_trips_are_numbered():
    feed = _feed()
    stable_ids.apply(feed, [])
    services = _column(feed, "calendar.txt", "service_id")
    assert len(services) == 1
    assert services[0].startswith("20261129-20271129-")
    first, second = _column(feed, "trips.txt", "trip_id")[:2]
    assert second == f"{first}-2"


def test_same_content_keeps_its_ids_across_versions():
    a, b = _feed(), _feed()
    # Amtrak renumbers everything; columns reordered
    b.tables["trips.txt"].rows[0]["trip_id"] = "900"
    b.tables["stop_times.txt"].rows[0]["trip_id"] = "900"
    b.tables["stop_times.txt"].rows[1]["trip_id"] = "900"
    b.tables["transfers.txt"].rows[0]["from_trip_id"] = "900"
    for t in b.tables["trips.txt"].rows:
        t["route_id"] = {"88": "x88", "7": "x7"}[t["route_id"]]
    for r in b.tables["routes.txt"].rows:
        r["route_id"] = "x" + r["route_id"]
    b.tables["agency.txt"].columns.reverse()
    stable_ids.apply(a, [])
    stable_ids.apply(b, [])
    for name in ("agency.txt", "routes.txt", "trips.txt", "stop_times.txt"):
        assert a.tables[name].rows == b.tables[name].rows


def test_changed_content_gets_a_new_id():
    a = _feed()
    b = copy.deepcopy(a)
    b.tables["stop_times.txt"].rows[1]["departure_time"] = "08:45:00"
    stable_ids.apply(a, [])
    stable_ids.apply(b, [])
    assert (
        _column(a, "trips.txt", "trip_id")[0] != _column(b, "trips.txt", "trip_id")[0]
    )
    assert (
        _column(a, "trips.txt", "trip_id")[2] == _column(b, "trips.txt", "trip_id")[2]
    )
