from amtrak_gtfs.feed import Feed, Table
from amtrak_gtfs.fixes import feed_info

_INFO_COLS = ["feed_publisher_name", "feed_start_date", "feed_end_date", "feed_version"]


def _feed(start="20261206", end="20271130", version="20261205"):
    return Feed(
        {
            "feed_info.txt": Table(
                list(_INFO_COLS),
                [dict(zip(_INFO_COLS, ["Amtrak", start, end, version], strict=True))],
            ),
            "calendar.txt": Table(
                ["service_id", "start_date", "end_date"],
                [{"service_id": "a", "start_date": "20261126", "end_date": "20271129"}],
            ),
            "calendar_dates.txt": Table(
                ["service_id", "date", "exception_type"],
                [
                    {"service_id": "f", "date": "20261124", "exception_type": "1"},
                    {"service_id": "a", "date": "20261120", "exception_type": "2"},
                ],
            ),
        }
    )


def _info(feed):
    return feed.tables["feed_info.txt"].rows[0]


def test_widens_feed_period_to_service_window():
    feed = _feed()
    feed_info.apply(feed, [])
    assert _info(feed)["feed_start_date"] == "20261124"
    assert _info(feed)["feed_end_date"] == "20271130"


def test_version_is_upstream_plus_content_digest():
    a, b = _feed(), _feed()
    feed_info.apply(a, [])
    feed_info.apply(b, [])
    version = _info(a)["feed_version"]
    assert version.startswith("20261205-")
    assert len(version) == len("20261205-") + 8
    assert version == _info(b)["feed_version"]


def test_version_changes_with_content():
    a, b = _feed(), _feed()
    b.tables["calendar.txt"].rows[0]["end_date"] = "20271128"
    feed_info.apply(a, [])
    feed_info.apply(b, [])
    assert _info(a)["feed_version"] != _info(b)["feed_version"]


def test_adds_missing_columns():
    feed = _feed()
    table = feed.tables["feed_info.txt"]
    table.columns = ["feed_publisher_name"]
    table.rows = [{"feed_publisher_name": "Amtrak"}]
    feed_info.apply(feed, [])
    assert table.columns[1:] == ["feed_start_date", "feed_end_date", "feed_version"]
    assert _info(feed)["feed_start_date"] == "20261124"
    assert len(_info(feed)["feed_version"]) == 8


def test_no_feed_info_is_a_no_op():
    feed = Feed({})
    feed_info.apply(feed, [])
    assert feed.tables == {}
