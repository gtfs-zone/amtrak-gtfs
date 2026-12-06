from amtrak_gtfs.feed import Feed, Table
from amtrak_gtfs.fixes import backfill_calendar

_CAL_COLS = [
    "service_id",
    "monday",
    "tuesday",
    "wednesday",
    "thursday",
    "friday",
    "saturday",
    "sunday",
    "start_date",
    "end_date",
]


def _service(service_id, start, end="20271129"):
    return dict(zip(_CAL_COLS, [service_id, *"1111111", start, end], strict=True))


def _feed(last_time):
    return Feed(
        {
            "calendar.txt": Table(
                _CAL_COLS,
                [
                    _service("daily", "20261129"),
                    _service("later", "20261219"),
                ],
            ),
            "stop_times.txt": Table(
                ["trip_id", "arrival_time", "departure_time"],
                [
                    {"trip_id": "t", "arrival_time": "", "departure_time": "16:40:00"},
                    {"trip_id": "t", "arrival_time": last_time, "departure_time": ""},
                ],
            ),
        }
    )


def test_moves_truncated_services_back_by_trip_span():
    feed = _feed("63:45:00")  # day 3 of the trip
    backfill_calendar.apply(feed, [])
    rows = {r["service_id"]: r for r in feed.tables["calendar.txt"].rows}
    assert rows["daily"]["start_date"] == "20261126"
    assert rows["later"]["start_date"] == "20261219"


def test_same_day_trips_move_back_one_day():
    feed = _feed("23:10:00")
    backfill_calendar.apply(feed, [])
    assert feed.tables["calendar.txt"].rows[0]["start_date"] == "20261128"


def test_no_calendar_is_a_no_op():
    feed = Feed({"stop_times.txt": Table(["trip_id"])})
    backfill_calendar.apply(feed, [])
    assert "calendar.txt" not in feed.tables
