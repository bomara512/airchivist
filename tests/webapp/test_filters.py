from datetime import UTC, date, datetime, timedelta

import pytest

from webapp.filters import (
    ago,
    card_stats,
    format_duration,
    format_view_count,
    shelf_expires_label,
)


class TestFormatViewCount:
    def test_none_returns_dash(self):
        assert format_view_count(None) == "—"

    def test_zero(self):
        assert format_view_count(0) == "0"

    def test_below_thousand(self):
        assert format_view_count(999) == "999"

    def test_one_thousand(self):
        assert format_view_count(1_000) == "1K"

    def test_fifteen_hundred(self):
        assert format_view_count(1_500) == "1.5K"

    def test_thousands_compact(self):
        assert format_view_count(12_345) == "12.35K"

    def test_hundred_thousands(self):
        assert format_view_count(150_000) == "150K"

    def test_one_million(self):
        assert format_view_count(1_000_000) == "1M"

    def test_one_point_five_million(self):
        assert format_view_count(1_500_000) == "1.5M"

    def test_millions_two_decimals(self):
        assert format_view_count(7_650_000) == "7.65M"

    def test_large_millions(self):
        assert format_view_count(100_000_000) == "100M"

    def test_boundary_999999_stays_k(self):
        # 999,999 / 1000 = 999.999 → rounds to "1000" → promoted to "1M"
        assert format_view_count(999_999) == "1M"


class TestFormatDuration:
    def test_none_returns_dash(self):
        assert format_duration(None) == "—"

    def test_seconds_only(self):
        assert format_duration(45) == "0:45"

    def test_minutes_and_seconds(self):
        assert format_duration(185) == "3:05"

    def test_hours_minutes_seconds(self):
        assert format_duration(3661) == "1:01:01"

    def test_zero(self):
        assert format_duration(0) == "0:00"


class TestShelfExpiresLabel:
    def test_none_is_an_em_dash(self):
        assert shelf_expires_label(None) == "—"

    def test_unparseable_is_an_em_dash(self):
        assert shelf_expires_label("not-a-date") == "—"

    def test_a_naive_timestamp_is_read_as_utc_not_a_crash(self):
        naive = (datetime.now(UTC) + timedelta(days=3, seconds=1)).replace(tzinfo=None).isoformat()
        assert shelf_expires_label(naive) == "3 days"

    def test_past_is_expired(self):
        past = (datetime.now(UTC) - timedelta(days=1)).isoformat()
        assert shelf_expires_label(past) == "expired"

    def test_days_are_pluralized(self):
        # The `+ 1s` is load-bearing: the label truncates (see the next test), so
        # an expiry exactly 3 days out already reads "2 days" by the time the
        # subtraction runs a few microseconds later.
        soon = datetime.now(UTC)
        assert shelf_expires_label((soon + timedelta(days=3, seconds=1)).isoformat()) == "3 days"
        assert shelf_expires_label((soon + timedelta(days=1, hours=1)).isoformat()) == "1 day"

    def test_truncates_rather_than_rounding(self):
        """Pre-existing behavior, preserved: a freshly generated 7-day shelf reads
        "6 days" for its whole first day. Cosmetic; filed in TODO.md."""
        exactly_three = (datetime.now(UTC) + timedelta(days=3)).isoformat()
        assert shelf_expires_label(exactly_three) == "2 days"

    def test_under_a_day_falls_back_to_hours(self):
        soon = (datetime.now(UTC) + timedelta(hours=5, seconds=1)).isoformat()
        assert shelf_expires_label(soon) == "5 hours"


NOW = datetime(2026, 9, 24, 12, 0, tzinfo=UTC)


class TestAgo:
    @pytest.mark.parametrize("days, words", [
        (-3, "today"), (0, "today"), (1, "yesterday"), (2, "2 days ago"), (29, "29 days ago"), (30, "1 month ago"),
        (75, "2 months ago"), (364, "11 months ago"), (365, "1 year ago"), (800, "2 years ago"),
    ])
    def test_in_words(self, days, words):
        assert ago((NOW - timedelta(days=days)).isoformat(), now=NOW) == words

    @pytest.mark.parametrize("value", [None, "", "not-a-date"])
    def test_no_date(self, value):
        assert ago(value) == ""


class TestCardStats:
    VIDEO = {
        "date_added": NOW - timedelta(days=220), "date_last_viewed": NOW - timedelta(days=190),
        "date_published": (NOW - timedelta(days=800)).date(), "queue_added_at": NOW - timedelta(days=3),
        "date_hidden": NOW - timedelta(days=2), "personal_view_count": 1, "yt_view_count": 1_200_000,
    }

    def line(self, place="list", sort="newest", **changed):
        video = {k: str(v) if isinstance(v, date) else v for k, v in (self.VIDEO | changed).items()}
        return card_stats(video, place, sort, now=NOW)

    @pytest.mark.parametrize("opened, words", [
        (0, "Not opened yet"), (None, "Not opened yet"), (1, "Opened once"), (2, "Opened twice"), (3, "Opened 3 times"),
    ])
    def test_usually(self, opened, words):
        assert self.line(personal_view_count=opened) == f"Saved 7 months ago · {words}"

    @pytest.mark.parametrize("place, words", [
        ("rediscover", "Last opened 6 months ago"),
        ("watch_later", "Queued 3 days ago · Opened once"),
        ("archived", "Archived 2 days ago · Opened once"),
    ])
    def test_by_place(self, place, words):
        assert self.line(place) == words

    def test_rediscover_never_opened(self):
        assert self.line("rediscover", personal_view_count=0) == "Saved 7 months ago · Not opened yet"

    @pytest.mark.parametrize("sort, words", [
        ("views", "1.2M views · Opened once"),
        ("published", "Published 2 years ago · Opened once"),
        ("published-oldest", "Published 2 years ago · Opened once"),
        ("last-opened", "Last opened 6 months ago"),
        ("longest-unopened", "Last opened 6 months ago"),
        ("title", "Saved 7 months ago · Opened once"),
    ])
    def test_shows_what_the_list_is_sorted_by(self, sort, words):
        assert self.line(sort=sort) == words

    def test_one_view(self):
        assert self.line(sort="views", yt_view_count=1) == "1 view · Opened once"

    def test_sorting_the_list_leaves_rediscover_alone(self):
        assert self.line("rediscover", "views") == "Last opened 6 months ago"

    @pytest.mark.parametrize("place, sort, missing", [
        ("list", "newest", "date_added"), ("list", "published", "date_published"),
        ("list", "views", "yt_view_count"), ("list", "last-opened", "date_last_viewed"),
        ("rediscover", "", "date_last_viewed"), ("watch_later", "", "queue_added_at"), ("archived", "", "date_hidden"),
    ])
    def test_a_missing_part_is_left_out(self, place, sort, missing):
        assert self.line(place, sort, **{missing: None}) == "Opened once"
