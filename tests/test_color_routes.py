from amtrak_gtfs.feed import Feed, Table
from amtrak_gtfs.fixes import color_routes

_COLS = ["route_id", "route_type", "route_color", "route_text_color"]


def _feed(routes, cols=_COLS):
    return Feed(
        {
            "routes.txt": Table(
                list(cols), [dict(zip(cols, r, strict=True)) for r in routes]
            )
        }
    )


def test_colors_rail_and_bus():
    feed = _feed(
        [
            ["train", "2", "CAE4F1", "000000"],
            ["hsr", "101", "", ""],
            ["bus", "3", "CAE4F1", "000000"],
            ["coach", "202", "", ""],
            ["ferry", "4", "123456", "FFFFFF"],
        ]
    )
    color_routes.apply(feed, [])
    assert [
        (r["route_color"], r["route_text_color"])
        for r in feed.tables["routes.txt"].rows
    ] == [
        (color_routes.RAIL, "FFFFFF"),
        (color_routes.RAIL, "FFFFFF"),
        (color_routes.BUS, "FFFFFF"),
        (color_routes.BUS, "FFFFFF"),
        ("123456", "FFFFFF"),
    ]


def test_adds_missing_columns():
    feed = _feed([["bus", "3"]], cols=["route_id", "route_type"])
    color_routes.apply(feed, [])
    table = feed.tables["routes.txt"]
    assert table.columns[-2:] == ["route_color", "route_text_color"]
    assert table.rows[0]["route_color"] == color_routes.BUS
