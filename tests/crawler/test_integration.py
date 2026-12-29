"""
End-to-end pipeline tests: main() runs against fixture bookmark files, with only the two
yt-dlp fetches faked, and the resulting SQLite database is inspected.
"""
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

import pytest

from crawler import cli
from crawler.models import ChannelMetadata, VideoMetadata

FIXTURES = Path(__file__).parent / "fixtures"
JSON = FIXTURES / "sample_bookmarks.json"
VIDEO_IDS = {"dQw4w9WgXcQ", "9bZkp7q19f0", "Ks-_Mh1QhMc"}


@pytest.fixture
def crawl(tmp_path, monkeypatch):
    """Run the crawler on a bookmarks file; returns its exit code."""
    def run(bookmarks, *extra, views=42000):
        monkeypatch.setattr("crawler.cli.fetch_metadata", lambda video_id, delay=1.5: VideoMetadata(
            video_id=video_id, url=f"https://www.youtube.com/watch?v={video_id}", title=f"Title for {video_id}",
            channel_name="TestChannel", channel_id="UC_test", yt_view_count=views, fetch_status="ok"))
        monkeypatch.setattr("crawler.cli.fetch_channel_metadata", lambda url, delay=1.5: ChannelMetadata(
            channel_id="UC_bookmarked", channel_name="Bookmarked", channel_url=url, fetch_status="ok"))
        monkeypatch.setattr(sys, "argv", ["crawler", "-i", str(bookmarks), "-o", str(tmp_path / "v.db"), *extra])
        try:
            cli.main()
        except SystemExit as exc:
            return exc.code
        return 0
    return run


@pytest.fixture
def query(tmp_path):
    def run(sql, *params):
        with closing(sqlite3.connect(tmp_path / "v.db")) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(sql, params).fetchall()
            conn.commit()
        return rows
    return run


@pytest.mark.parametrize("name", ["sample_bookmarks.json", "sample_bookmarks.html"])
def test_stores_the_youtube_videos_and_nothing_else(crawl, query, name):
    assert crawl(FIXTURES / name) == 0
    assert {r["video_id"] for r in query("SELECT video_id FROM videos")} == VIDEO_IDS


def test_stores_what_was_fetched_and_the_bookmarks_date(crawl, query):
    crawl(JSON)
    [row] = query("SELECT * FROM videos WHERE video_id = 'dQw4w9WgXcQ'")
    assert (row["title"], row["channel_name"], row["yt_view_count"], row["fetch_status"]) == \
        ("Title for dQw4w9WgXcQ", "TestChannel", 42000, "ok")
    assert (row["personal_view_count"], row["date_last_viewed"]) == (0, None)
    assert row["date_added"]


def test_stores_a_bookmarked_channel_but_not_the_channels_of_videos(crawl, query):
    crawl(JSON)
    [row] = query("SELECT * FROM channels")
    assert (row["channel_id"], row["source_url"]) == ("UC_bookmarked", "https://www.youtube.com/@rickastley")


def test_running_again_adds_nothing_and_keeps_what_the_user_did(crawl, query):
    crawl(JSON, views=1000)
    query("UPDATE videos SET personal_view_count = 7, date_last_viewed = '2024-09-01T12:00:00'")
    crawl(JSON, "--force-refresh", views=2000)
    rows = query("SELECT personal_view_count, date_last_viewed, yt_view_count FROM videos")
    assert [tuple(r) for r in rows] == [(7, "2024-09-01T12:00:00", 2000)] * 3
