import sqlite3
from datetime import UTC, datetime

import pytest

from scripts.seed_demo_db import (
    CHANNELS,
    CHANNELS_TO_EXPLORE,
    VIDEOS,
    bootstrap_schema,
    run,
    seed_content,
    seed_engagement,
    seed_tags,
)
from webapp.db import count_channels, get_explore
from webapp.db.tag_page import get_tag_list, get_unsorted


@pytest.fixture
def conn(tmp_path):
    db_path = str(tmp_path / "demo.db")
    bootstrap_schema(db_path)
    connection = sqlite3.connect(db_path)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    yield connection
    connection.close()


class TestSeedContent:
    def test_inserts_all_videos(self, conn):
        seed_content(conn, VIDEOS)
        count = conn.execute("SELECT COUNT(*) FROM videos").fetchone()[0]
        assert count == 44

    def test_inserts_all_channels(self, conn):
        seed_content(conn, VIDEOS)
        count = conn.execute("SELECT COUNT(*) FROM channels").fetchone()[0]
        assert count == len(CHANNELS) + len(CHANNELS_TO_EXPLORE) == 14

    def test_every_part_of_the_channels_page_has_something(self, conn):
        seed_content(conn, VIDEOS)
        seed_engagement(conn)
        assert count_channels(conn) == 13
        assert count_channels(conn, favorites_only=True) == 2
        assert count_channels(conn, archived=True) == 1
        explore = get_explore(conn, new_visit=True)
        assert len(explore) == 11 and [c["video_count"] for c in explore].count(0) == 2
        assert len({c["date_added"] for c in explore}) == 11

    def test_video_ids_are_real_youtube_ids(self, conn):
        seed_content(conn, VIDEOS)
        row = conn.execute(
            "SELECT title, channel_name, yt_view_count FROM videos WHERE video_id = ?",
            ("dQw4w9WgXcQ",),
        ).fetchone()
        assert row["channel_name"] == "Rick Astley"
        assert row["yt_view_count"] == 1805594426

    def test_date_added_is_spread_not_all_today(self, conn):
        seed_content(conn, VIDEOS)
        dates = [r[0] for r in conn.execute("SELECT date_added FROM videos").fetchall()]
        assert len(set(dates)) > 1  # not all the same instant
        # Regression test: the newest video must land within the app's own "added in the
        # last 7 days" filter, so a freshly seeded demo isn't empty for that filter.
        parsed_dates = [datetime.fromisoformat(d) for d in dates]
        newest = max(parsed_dates)
        assert (datetime.now(UTC) - newest).days <= 7


class TestSeedTags:
    def test_creates_three_tag_groups(self, conn):
        seed_content(conn, VIDEOS)
        seed_tags(conn)
        count = conn.execute("SELECT COUNT(*) FROM tag_groups").fetchone()[0]
        assert count == 3

    def test_creates_twelve_canonical_tags(self, conn):
        seed_content(conn, VIDEOS)
        seed_tags(conn)
        count = conn.execute(
            "SELECT COUNT(*) FROM tags WHERE is_canonical = 1"
        ).fetchone()[0]
        assert count == 12

    def test_leaves_some_youtube_tags_to_sort(self, conn):
        seed_content(conn, VIDEOS)
        seed_tags(conn)
        assert len(get_unsorted(conn)) >= 5

    def test_tags_come_from_the_youtube_tags_they_include(self, conn):
        """As in a real library. The tag page has little to show for Tags added by hand."""
        seed_content(conn, VIDEOS)
        seed_tags(conn)
        for (tag_id,) in conn.execute("SELECT id FROM tags WHERE is_canonical = 1").fetchall():
            assert any(not row["own"] for row in get_tag_list(conn, tag_id, "included"))
        assert conn.execute("SELECT COUNT(*) FROM tag_exclusions").fetchone()[0] == 0

    def test_beginner_guitar_has_something_in_every_list(self, conn):
        """It is the Tag the README shows."""
        seed_content(conn, VIDEOS)
        seed_tags(conn)
        [tag_id] = conn.execute("SELECT id FROM tags WHERE name = 'beginner-guitar'").fetchone()
        assert len(get_tag_list(conn, tag_id, "included")) >= 3
        assert len(get_tag_list(conn, tag_id, "could")) >= 2

    def test_every_video_has_at_least_one_tag(self, conn):
        seed_content(conn, VIDEOS)
        seed_tags(conn)
        untagged = conn.execute("""
            SELECT COUNT(*) FROM videos v
            WHERE NOT EXISTS (
                SELECT 1 FROM video_tags vt WHERE vt.video_id_fk = v.id
                UNION ALL SELECT 1 FROM video_tag_computed c WHERE c.video_id_fk = v.id
            )
        """).fetchone()[0]
        assert untagged == 0

    def test_cards_show_tags_but_never_youtube_tags(self, conn):
        seed_content(conn, VIDEOS)
        seed_tags(conn)
        shown = {r[0] for r in conn.execute(
            "SELECT t.name FROM video_tag_computed c JOIN tags t ON t.id = c.tag_id_fk")}
        assert len(shown) == 12
        assert "woodworking" not in shown


class TestSeedEngagement:
    def test_six_favorites(self, conn):
        seed_content(conn, VIDEOS)
        seed_engagement(conn)
        count = conn.execute(
            "SELECT COUNT(*) FROM videos WHERE is_favorite = 1"
        ).fetchone()[0]
        assert count == 6

    def test_eight_videos_in_watch_later_in_order(self, conn):
        seed_content(conn, VIDEOS)
        seed_engagement(conn)
        rows = conn.execute("""
            SELECT v.video_id FROM watch_later w
            JOIN videos v ON v.id = w.video_id_fk
            ORDER BY w.position
        """).fetchall()
        assert [r[0] for r in rows] == [
            "pYDMhBVspIY", "KnLJ-vFsjwE", "_QCt3UBTS1Y", "sNhhvQGsMEc",
            "4czjS9h4Fpg", "zfBkJggF9aU", "mvDj7DF1jsk", "iG9CE55wbtY",
        ]

    def test_four_hidden_videos(self, conn):
        seed_content(conn, VIDEOS)
        seed_engagement(conn)
        count = conn.execute(
            "SELECT COUNT(*) FROM videos WHERE is_hidden = 1"
        ).fetchone()[0]
        assert count == 4

    def test_view_history_has_a_real_spread(self, conn):
        seed_content(conn, VIDEOS)
        seed_engagement(conn)
        rows = conn.execute(
            "SELECT date_last_viewed FROM videos WHERE personal_view_count > 0"
        ).fetchall()
        assert len(rows) == 16
        dates = sorted(r[0] for r in rows)
        oldest = datetime.fromisoformat(dates[0])
        newest = datetime.fromisoformat(dates[-1])
        assert (newest - oldest).days > 400  # a real pool, not 1-2 eligible videos


class TestRunCli:
    def test_refuses_to_overwrite_without_force(self, tmp_path):
        db_path = tmp_path / "demo.db"
        db_path.write_text("not a real db")  # simulate an existing file
        with pytest.raises(SystemExit):
            run(["--output", str(db_path)])

    def test_force_overwrites_existing_file(self, tmp_path):
        db_path = tmp_path / "demo.db"
        db_path.write_text("not a real db")
        run(["--output", str(db_path), "--force"])
        connection = sqlite3.connect(str(db_path))
        count = connection.execute("SELECT COUNT(*) FROM videos").fetchone()[0]
        connection.close()
        assert count == 44
