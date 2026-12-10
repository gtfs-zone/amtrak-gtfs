from amtrak_gtfs.feed import Feed, Table
from amtrak_gtfs.fixes import drop_unused


def _feed():
    return Feed(
        {
            "agency.txt": Table(
                ["agency_id"], [{"agency_id": "a"}, {"agency_id": "via"}]
            ),
            "routes.txt": Table(
                ["route_id", "agency_id"],
                [
                    {"route_id": "r", "agency_id": "a"},
                    {"route_id": "empty", "agency_id": "via"},
                ],
            ),
            "trips.txt": Table(
                ["route_id", "service_id", "trip_id", "shape_id"],
                [{"route_id": "r", "service_id": "s", "trip_id": "t", "shape_id": "p"}],
            ),
            "calendar.txt": Table(
                ["service_id"], [{"service_id": "s"}, {"service_id": "old"}]
            ),
            "calendar_dates.txt": Table(
                ["service_id", "date"],
                [{"service_id": "s", "date": "1"}, {"service_id": "old", "date": "1"}],
            ),
            "shapes.txt": Table(["shape_id"], [{"shape_id": "p"}, {"shape_id": "q"}]),
        }
    )


def _ids(feed, name, column):
    return [r[column] for r in feed.tables[name].rows]


def test_drops_rows_no_trip_uses():
    feed = _feed()
    drop_unused.apply(feed, [])
    assert _ids(feed, "routes.txt", "route_id") == ["r"]
    assert _ids(feed, "agency.txt", "agency_id") == ["a"]
    assert _ids(feed, "calendar.txt", "service_id") == ["s"]
    assert _ids(feed, "calendar_dates.txt", "service_id") == ["s"]
    assert _ids(feed, "shapes.txt", "shape_id") == ["p"]


def test_keeps_agency_when_routes_have_no_agency_id():
    feed = _feed()
    feed.tables["routes.txt"] = Table(["route_id"], [{"route_id": "r"}])
    drop_unused.apply(feed, [])
    assert _ids(feed, "agency.txt", "agency_id") == ["a", "via"]
