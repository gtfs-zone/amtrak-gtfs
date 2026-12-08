from amtrak_gtfs.feed import Feed, Table
from amtrak_gtfs.fixes import clear_agency_route_urls

_AGENCY_COLS = ["agency_id", "agency_url"]
_ROUTE_COLS = ["route_id", "agency_id", "route_url"]


def _feed(routes):
    agencies = [["1", "http://a.example"], ["2", "http://b.example"]]
    return Feed(
        {
            "agency.txt": Table(
                list(_AGENCY_COLS),
                [dict(zip(_AGENCY_COLS, r, strict=True)) for r in agencies],
            ),
            "routes.txt": Table(
                list(_ROUTE_COLS),
                [dict(zip(_ROUTE_COLS, r, strict=True)) for r in routes],
            ),
        }
    )


def test_clears_urls_matching_any_agency():
    feed = _feed(
        [
            ["r1", "1", "http://a.example"],
            ["r2", "1", "http://b.example"],
            ["r3", "2", "http://a.example/route"],
            ["r4", "2", ""],
        ]
    )
    clear_agency_route_urls.apply(feed, [])
    assert [r["route_url"] for r in feed.tables["routes.txt"].rows] == [
        "",
        "",
        "http://a.example/route",
        "",
    ]


def test_without_routes_does_nothing():
    feed = _feed([])
    del feed.tables["routes.txt"]
    clear_agency_route_urls.apply(feed, [])
    assert "routes.txt" not in feed.tables
