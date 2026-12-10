from amtrak_gtfs.feed import Feed, Table
from amtrak_gtfs.fixes import name_routes

_ROUTE_COLS = ["route_id", "agency_id", "route_short_name", "route_long_name"]


def _feed(routes):
    agencies = [("sle", "Shore Line East"), ("marc", "MARC"), ("amtrak", "Amtrak")]
    return Feed(
        {
            "agency.txt": Table(
                ["agency_id", "agency_name"],
                [{"agency_id": a, "agency_name": n} for a, n in agencies],
            ),
            "routes.txt": Table(
                list(_ROUTE_COLS),
                [dict(zip(_ROUTE_COLS, r, strict=True)) for r in routes],
            ),
        }
    )


def _names(feed):
    return [
        (r["route_long_name"], r.get("route_desc", ""))
        for r in feed.tables["routes.txt"].rows
    ]


def test_renames_name_shared_across_agencies():
    feed = _feed(
        [
            ("1", "sle", "", "Commuter Rail"),
            ("2", "marc", "", "Commuter Rail"),
            ("3", "amtrak", "", "Acela"),
        ]
    )
    name_routes.apply(feed, [])
    assert _names(feed) == [
        ("Shore Line East", "Commuter Rail"),
        ("MARC", "Commuter Rail"),
        ("Acela", ""),
    ]


def test_leaves_name_shared_within_an_agency():
    feed = _feed(
        [
            ("1", "amtrak", "", "Commuter Rail"),
            ("2", "amtrak", "", "Commuter Rail"),
            ("3", "marc", "", "Commuter Rail"),
        ]
    )
    name_routes.apply(feed, [])
    assert _names(feed) == [
        ("Commuter Rail", ""),
        ("Commuter Rail", ""),
        ("MARC", "Commuter Rail"),
    ]


def test_leaves_routes_with_short_name():
    feed = _feed([("1", "sle", "SLE", "Commuter Rail"), ("2", "marc", "", "Penn")])
    name_routes.apply(feed, [])
    assert _names(feed) == [("Commuter Rail", ""), ("Penn", "")]
