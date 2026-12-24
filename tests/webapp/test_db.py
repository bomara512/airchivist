import sqlite3
from contextlib import closing

import pytest

from crawler.models import ChannelMetadata
from webapp.db import (
    accept_noise_and_dismiss_suggestion,
    add_alias,
    add_canonical_to_group,
    add_video_tag,
    collapse_case_variants,
    confirm_and_dismiss_suggestion,
    confirm_suggestion,
    count_channels,
    count_videos,
    create_canonical_tag,
    create_tag,
    create_tag_group,
    delete_alias,
    delete_tag,
    dismiss_llm_suggestion,
    edit_alias,
    get_all_channels,
    get_all_tags,
    get_all_videos,
    get_bookmarked_channel,
    get_canonical_tags,
    get_canonical_tags_for_filter,
    get_canonical_tags_for_filter_grouped,
    get_canonical_tags_for_video,
    get_channel,
    get_channels_page,
    get_llm_suggestions,
    get_stats,
    get_tag_groups,
    get_tag_id_by_name,
    get_tags_for_video,
    get_unclassified_tags,
    get_ungrouped_canonicals,
    get_video_by_id,
    get_video_channel_names,
    get_videos_status_batch,
    init_webapp_tables,
    is_llm_suggestion_cache_stale,
    link_youtube_tag,
    merge_tags,
    record_visit,
    remove_video_tag,
    save_llm_suggestions,
    set_watched,
    upsert_channel,
)


class TestGetAllVideos:
    def test_returns_all_rows(self, db_conn):
        rows = get_all_videos(db_conn)
        assert len(rows) == 4  # aaaaaaaaaa5 excluded (fetch_status='error')

    def test_sorts_by_date_added_desc_by_default(self, db_conn):
        rows = get_all_videos(db_conn)
        dates = [r["date_added"] for r in rows]
        assert dates == sorted(dates, reverse=True)

    def test_sort_by_personal_view_count_asc(self, db_conn):
        rows = get_all_videos(db_conn, sort_by="personal_view_count", sort_dir="asc")
        counts = [r["personal_view_count"] for r in rows]
        assert counts == sorted(counts)

    def test_sort_by_yt_view_count_desc(self, db_conn):
        rows = get_all_videos(db_conn, sort_by="yt_view_count", sort_dir="desc")
        counts = [r["yt_view_count"] for r in rows]
        assert counts == sorted(counts, reverse=True)

    def test_sort_by_title_asc(self, db_conn):
        rows = get_all_videos(db_conn, sort_by="title", sort_dir="asc")
        titles = [r["title"] for r in rows]
        assert titles == sorted(titles)

    def test_filters_by_channel(self, db_conn):
        rows = get_all_videos(db_conn, channel="GuitarChannel")
        assert all(r["channel_name"] == "GuitarChannel" for r in rows)
        assert len(rows) == 2

    def test_filters_by_tag(self, db_conn):
        create_canonical_tag(db_conn, "guitar")
        rows = get_all_videos(db_conn, tag="guitar")
        assert len(rows) == 2
        titles = {r["title"] for r in rows}
        assert "Guitar Lesson 1" in titles
        assert "Advanced Chords" in titles

    def test_filters_by_search_term_in_title(self, db_conn):
        # "Tutorial" appears only in "Pad Thai Tutorial"'s title
        rows = get_all_videos(db_conn, search="Tutorial")
        assert len(rows) == 1
        assert rows[0]["title"] == "Pad Thai Tutorial"

    def test_filters_by_search_term_in_description(self, db_conn):
        rows = get_all_videos(db_conn, search="shrimp")
        assert len(rows) == 1
        assert rows[0]["title"] == "Thai Food Recipe"

    def test_filters_by_tag_name(self, db_conn):
        rows = get_all_videos(db_conn, search="thai food")
        titles = {r["title"] for r in rows}
        assert "Thai Food Recipe" in titles
        assert "Pad Thai Tutorial" in titles

    def test_search_does_not_reach_beyond_title_description_and_tag_name(self, db_conn):
        # "lesson" appears in "Guitar Lesson 1"'s title and in the guitar tag's former
        # keywords. Now that tag_keywords is gone, only the title match remains —
        # "Advanced Chords" is tagged guitar but says nothing about lessons.
        titles = {r["title"] for r in get_all_videos(db_conn, search="lesson")}
        assert "Guitar Lesson 1" in titles
        assert "Advanced Chords" not in titles

    def test_search_matches_word_prefix(self, db_conn):
        # "Advanc" is a prefix of "Advanced" — should match
        rows = get_all_videos(db_conn, search="Advanc")
        assert len(rows) > 0

    def test_search_does_not_match_mid_word(self, db_conn):
        # "uitar" appears inside "guitar" but not at a word start — should not match
        rows = get_all_videos(db_conn, search="uitar")
        assert len(rows) == 0

    def test_unwatched_first_groups_unwatched_before_watched(self, db_conn):
        rows = get_all_videos(db_conn, unwatched_first=True)
        watched_flags = [r["is_watched"] for r in rows]
        assert watched_flags == sorted(watched_flags)

    def test_unwatched_first_keeps_chosen_sort_as_secondary_key(self, db_conn):
        rows = get_all_videos(db_conn, unwatched_first=True)
        ids = [r["video_id"] for r in rows]
        # aaaaaaaaaa1 and aaaaaaaaaa4 are unwatched; aaaaaaaaaa2 and aaaaaaaaaa3
        # are watched. Default sort is date_added desc, applied within each group.
        assert ids == ["aaaaaaaaaa4", "aaaaaaaaaa1", "aaaaaaaaaa3", "aaaaaaaaaa2"]

    def test_invalid_sort_by_raises(self, db_conn):
        with pytest.raises(ValueError):
            get_all_videos(db_conn, sort_by="DROP TABLE videos")

    def test_invalid_sort_dir_raises(self, db_conn):
        with pytest.raises(ValueError):
            get_all_videos(db_conn, sort_dir="sideways")

    def test_each_row_includes_canonical_tags_only(self, db_conn):
        # promote "guitar" to canonical; non-canonical tags should not appear
        db_conn.execute("UPDATE tags SET is_canonical = 1 WHERE name = 'guitar'")
        db_conn.commit()
        rows = get_all_videos(db_conn)
        guitar_row = next(r for r in rows if r["video_id"] == "aaaaaaaaaa1")
        assert "guitar" in guitar_row["tags"]
        thai_row = next(r for r in rows if r["video_id"] == "aaaaaaaaaa2")
        assert "thai food" not in thai_row["tags"]  # thai food is not canonical

    def test_row_with_no_tags_has_empty_tags(self, db_conn):
        # aaaaaaaaaa4 (Pad Thai Tutorial) is tagged "thai food", not untagged
        # use a video we know has no tags among the ok-status ones — none in seed,
        # so insert a fresh one
        db_conn.execute(
            "INSERT INTO videos (video_id, url, fetch_status) VALUES ('notagvid', 'http://x', 'ok')"
        )
        rows = get_all_videos(db_conn)
        row = next(r for r in rows if r["video_id"] == "notagvid")
        assert row["tags"] == ""

    def test_pagination_limits_results(self, db_conn):
        rows = get_all_videos(db_conn, page=1, page_size=2)
        assert len(rows) == 2

    def test_pagination_second_page(self, db_conn):
        page1 = get_all_videos(db_conn, page=1, page_size=2)
        page2 = get_all_videos(db_conn, page=2, page_size=2)
        ids1 = {r["video_id"] for r in page1}
        ids2 = {r["video_id"] for r in page2}
        assert ids1.isdisjoint(ids2)

    def test_pagination_last_page_may_have_fewer(self, db_conn):
        # 4 ok-status videos, page_size=3 → page 2 has 1
        rows = get_all_videos(db_conn, page=2, page_size=3)
        assert len(rows) == 1

    def test_video_with_no_tags_gets_empty_string_not_none(self, db_conn):
        # aaaaaaaaaa4 has no canonical tags, so GROUP_CONCAT yields SQL NULL.
        # Templates call .split(",") on this, so it must be "" and never None.
        rows = {r["video_id"]: r for r in get_all_videos(db_conn)}
        assert rows["aaaaaaaaaa4"]["tags"] == ""

    def test_hidden_videos_keep_the_same_tags_contract(self, db_conn):
        from webapp.db import get_hidden_videos

        db_conn.execute("UPDATE videos SET is_hidden = 1 WHERE video_id = 'aaaaaaaaaa4'")
        db_conn.commit()
        rows = {r["video_id"]: r for r in get_hidden_videos(db_conn)}
        assert rows["aaaaaaaaaa4"]["tags"] == ""


class TestCountVideos:
    def test_returns_total_count(self, db_conn):
        assert count_videos(db_conn) == 4  # aaaaaaaaaa5 excluded (fetch_status='error')

    def test_filters_by_channel(self, db_conn):
        assert count_videos(db_conn, channel="GuitarChannel") == 2

    def test_filters_by_search(self, db_conn):
        assert count_videos(db_conn, search="shrimp") == 1


class TestFetchStatusFilter:
    def _seed_dead(self, db_conn):
        db_conn.executescript("""
            INSERT INTO videos (video_id, url, title, channel_name, date_added, fetch_status)
            VALUES
              ('dead0000001', 'u', 'Deleted Video', 'C', '2024-01-01', 'deleted'),
              ('priv0000001', 'u', 'Private Video', 'C', '2024-01-02', 'private'),
              ('err00000001', 'u', 'Error Video',   'C', '2024-01-03', 'error');
        """)
        db_conn.commit()

    def test_default_still_shows_only_ok_videos(self, db_conn):
        self._seed_dead(db_conn)
        titles = {r["title"] for r in get_all_videos(db_conn)}
        assert "Deleted Video" not in titles
        assert "Guitar Lesson 1" in titles

    def test_filtering_to_deleted_overrides_the_base_ok_clause(self, db_conn):
        # The clause the base WHERE hardcodes is exactly the one this must replace.
        self._seed_dead(db_conn)
        titles = {r["title"] for r in get_all_videos(db_conn, fetch_status="deleted")}
        assert titles == {"Deleted Video"}

    def test_filtering_to_private(self, db_conn):
        self._seed_dead(db_conn)
        titles = {r["title"] for r in get_all_videos(db_conn, fetch_status="private")}
        assert titles == {"Private Video"}

    def test_filtering_to_ok_matches_the_default(self, db_conn):
        """Review Focus #4: an explicit ?fetch_status=ok must not double-add the
        clause or return nothing."""
        self._seed_dead(db_conn)
        explicit = {r["video_id"] for r in get_all_videos(db_conn, fetch_status="ok")}
        default = {r["video_id"] for r in get_all_videos(db_conn)}
        assert explicit == default
        assert explicit

    def test_dead_filter_matches_every_non_ok_status(self, db_conn):
        self._seed_dead(db_conn)
        titles = {r["title"] for r in get_all_videos(db_conn, fetch_status="dead")}
        # The db_conn fixture already seeds a fifth video (aaaaaaaaaa5, "Random
        # Video") with fetch_status='error' — "dead" correctly matches it too.
        assert titles == {"Deleted Video", "Private Video", "Error Video", "Random Video"}

    def test_an_unrecognized_status_raises_value_error(self, db_conn):
        with pytest.raises(ValueError, match="fetch_status"):
            get_all_videos(db_conn, fetch_status="bogus")

    def test_count_videos_honors_the_filter(self, db_conn):
        self._seed_dead(db_conn)
        assert count_videos(db_conn, fetch_status="deleted") == 1
        # 3 seeded here + the fixture's own pre-existing error-status video.
        assert count_videos(db_conn, fetch_status="dead") == 4

    def test_the_filter_still_excludes_hidden_videos(self, db_conn):
        """Archived is a separate axis: the Archived page owns hidden videos."""
        self._seed_dead(db_conn)
        db_conn.execute("UPDATE videos SET is_hidden = 1 WHERE video_id = 'dead0000001'")
        db_conn.commit()
        assert count_videos(db_conn, fetch_status="deleted") == 0


class TestVideoFilterQuickWins:
    def _seed_extra(self, db_conn):
        # Rows with explicit duration + recent/old date_added for bucket/window tests.
        db_conn.executescript(
            """
            INSERT INTO videos (video_id, url, title, channel_name, personal_view_count,
                                duration_seconds, date_added, fetch_status) VALUES
              ('durshort001', 'u', 'Short One', 'C', 0, 120,  date('now','-2 days'),  'ok'),
              ('durmed00001', 'u', 'Med One',   'C', 0, 600,  date('now','-20 days'), 'ok'),
              ('durlong0001', 'u', 'Long One',  'C', 0, 3600, date('now','-200 days'),'ok'),
              ('durnull0001', 'u', 'Null Dur',  'C', 0, NULL, date('now','-1 days'),  'ok');
            """
        )
        db_conn.commit()

    def test_unwatched_only_returns_only_zero_view_count(self, db_conn):
        rows = get_all_videos(db_conn, unwatched_only=True)
        assert rows, "expected some unwatched rows in the base seed"
        assert all(r["personal_view_count"] == 0 for r in rows)

    def test_duration_short_bucket(self, db_conn):
        self._seed_extra(db_conn)
        ids = [r["video_id"] for r in get_all_videos(db_conn, duration="short")]
        assert "durshort001" in ids
        assert "durmed00001" not in ids and "durlong0001" not in ids
        assert "durnull0001" not in ids  # NULL duration excluded from every bucket

    def test_duration_medium_bucket(self, db_conn):
        self._seed_extra(db_conn)
        ids = [r["video_id"] for r in get_all_videos(db_conn, duration="medium")]
        assert ids and "durmed00001" in ids
        assert "durshort001" not in ids and "durlong0001" not in ids

    def test_duration_long_bucket(self, db_conn):
        self._seed_extra(db_conn)
        ids = [r["video_id"] for r in get_all_videos(db_conn, duration="long")]
        assert "durlong0001" in ids
        assert "durshort001" not in ids and "durmed00001" not in ids

    def test_added_within_window(self, db_conn):
        self._seed_extra(db_conn)
        ids = [r["video_id"] for r in get_all_videos(db_conn, added_within=7)]
        assert "durshort001" in ids   # -2 days
        assert "durmed00001" not in ids  # -20 days
        assert "durlong0001" not in ids  # -200 days

    def test_invalid_duration_raises(self, db_conn):
        with pytest.raises(ValueError):
            get_all_videos(db_conn, duration="epic")

    def test_invalid_added_within_raises(self, db_conn):
        with pytest.raises(ValueError):
            get_all_videos(db_conn, added_within=5)

    def test_count_videos_matches_filtered_rows(self, db_conn):
        self._seed_extra(db_conn)
        rows = get_all_videos(db_conn, duration="short")
        assert count_videos(db_conn, duration="short") == len(rows)

    def test_count_videos_invalid_duration_raises(self, db_conn):
        with pytest.raises(ValueError):
            count_videos(db_conn, duration="epic")


class TestGetVideoById:
    def test_returns_row_for_existing(self, db_conn):
        row = get_video_by_id(db_conn, "aaaaaaaaaa1")
        assert row is not None
        assert row["title"] == "Guitar Lesson 1"

    def test_returns_none_for_missing(self, db_conn):
        assert get_video_by_id(db_conn, "nonexistent") is None


class TestGetVideoChannelNames:
    def test_returns_distinct_names(self, db_conn):
        channels = get_video_channel_names(db_conn)
        assert set(channels) == {"GuitarChannel", "ThaiCooking", "OtherChannel"}

    def test_excludes_null_channels(self, db_conn):
        db_conn.execute("INSERT INTO videos (video_id, url) VALUES ('nullchan1', 'http://x.com')")
        channels = get_video_channel_names(db_conn)
        assert None not in channels


class TestGetAllTags:
    def test_returns_tags_with_video_count(self, db_conn):
        tags = get_all_tags(db_conn)
        guitar = next(t for t in tags if t["name"] == "guitar")
        assert guitar["video_count"] == 2

    def test_returns_all_tags(self, db_conn):
        tags = get_all_tags(db_conn)
        names = {t["name"] for t in tags}
        assert names == {"guitar", "thai food"}


class TestGetTagsForVideo:
    def test_returns_tag_names(self, db_conn):
        tags = get_tags_for_video(db_conn, "aaaaaaaaaa1")
        assert "guitar" in tags

    def test_returns_empty_for_untagged_video(self, db_conn):
        assert get_tags_for_video(db_conn, "aaaaaaaaaa5") == []


class TestGetStats:
    def test_returns_total_videos(self, db_conn):
        # counts only fetch_status='ok' AND is_hidden=0 (seed: 4 ok, 1 error)
        stats = get_stats(db_conn)
        assert stats["total_videos"] == 4

    def test_returns_total_channels(self, db_conn):
        # counts channels with at least one visible video (GuitarChannel + ThaiCooking)
        stats = get_stats(db_conn)
        assert stats["total_channels"] == 2

    def test_returns_fetch_errors(self, db_conn):
        stats = get_stats(db_conn)
        assert stats["fetch_errors"] == 1

    def test_hidden_video_excluded_from_totals(self, db_conn):
        from webapp.db import hide_video
        hide_video(db_conn, "aaaaaaaaaa1")
        stats = get_stats(db_conn)
        assert stats["total_videos"] == 3
        assert stats["hidden_count"] == 1

    def test_hidden_count_zero_by_default(self, db_conn):
        stats = get_stats(db_conn)
        assert stats["hidden_count"] == 0


class TestRecordVisit:
    def test_increments_personal_view_count(self, db_conn):
        record_visit(db_conn, "aaaaaaaaaa1")
        row = db_conn.execute(
            "SELECT personal_view_count FROM videos WHERE video_id=?", ("aaaaaaaaaa1",)
        ).fetchone()
        assert row[0] == 1

    def test_updates_date_last_viewed(self, db_conn):
        record_visit(db_conn, "aaaaaaaaaa1")
        row = db_conn.execute(
            "SELECT date_last_viewed FROM videos WHERE video_id=?", ("aaaaaaaaaa1",)
        ).fetchone()
        assert row[0] is not None

    def test_called_twice_increments_to_two(self, db_conn):
        record_visit(db_conn, "aaaaaaaaaa1")
        record_visit(db_conn, "aaaaaaaaaa1")
        row = db_conn.execute(
            "SELECT personal_view_count FROM videos WHERE video_id=?", ("aaaaaaaaaa1",)
        ).fetchone()
        assert row[0] == 2

    def test_unknown_video_id_does_nothing(self, db_conn):
        record_visit(db_conn, "doesnotexist")  # must not raise


class TestRemoveFromRediscoverShelf:
    def _seed_shelf(self, db_conn, video_ids):
        import json
        db_conn.execute(
            "INSERT INTO rediscover_shelf (generated_at, expires_at, pool, video_ids) "
            "VALUES ('2026-01-01T00:00:00+00:00', '2099-01-01T00:00:00+00:00', '[]', ?)",
            (json.dumps(video_ids),),
        )
        db_conn.commit()

    def test_removes_video_from_active_shelf(self, db_conn):
        import json

        from webapp.db import remove_from_rediscover_shelf
        self._seed_shelf(db_conn, ["aaaaaaaaaa1", "aaaaaaaaaa2"])
        remove_from_rediscover_shelf(db_conn, "aaaaaaaaaa1")
        row = db_conn.execute(
            "SELECT video_ids FROM rediscover_shelf ORDER BY generated_at DESC LIMIT 1"
        ).fetchone()
        assert json.loads(row["video_ids"]) == ["aaaaaaaaaa2"]

    def test_does_not_change_personal_view_count_or_last_viewed(self, db_conn):
        from webapp.db import remove_from_rediscover_shelf
        self._seed_shelf(db_conn, ["aaaaaaaaaa1"])
        remove_from_rediscover_shelf(db_conn, "aaaaaaaaaa1")
        row = db_conn.execute(
            "SELECT personal_view_count, date_last_viewed FROM videos WHERE video_id=?",
            ("aaaaaaaaaa1",),
        ).fetchone()
        assert row["personal_view_count"] == 0
        assert row["date_last_viewed"] is None

    def test_no_active_shelf_does_nothing(self, db_conn):
        from webapp.db import remove_from_rediscover_shelf
        remove_from_rediscover_shelf(db_conn, "aaaaaaaaaa1")  # must not raise

    def test_video_not_in_shelf_does_nothing(self, db_conn):
        import json

        from webapp.db import remove_from_rediscover_shelf
        self._seed_shelf(db_conn, ["aaaaaaaaaa2"])
        remove_from_rediscover_shelf(db_conn, "aaaaaaaaaa1")
        row = db_conn.execute(
            "SELECT video_ids FROM rediscover_shelf ORDER BY generated_at DESC LIMIT 1"
        ).fetchone()
        assert json.loads(row["video_ids"]) == ["aaaaaaaaaa2"]


class TestShelfExpiryIsTimezoneSafe:
    """Review finding: `_as_utc` hardened the two *labels* against a timestamp with
    no UTC offset, but `get_current_rediscover_shelf` compared `expires_at` against
    an aware `now` directly — so a row written with SQLite's `datetime('now')`
    raised TypeError and took down the whole index page, exactly the failure the
    label hardening was supposed to close."""

    def test_naive_expires_at_does_not_raise(self, db_conn):
        from webapp.db import get_current_rediscover_shelf

        get_current_rediscover_shelf(db_conn)  # generate one
        db_conn.execute("UPDATE rediscover_shelf SET expires_at = datetime('now','+3 days')")
        db_conn.commit()
        shelf = get_current_rediscover_shelf(db_conn)
        assert "videos" in shelf

    def test_a_naive_past_expiry_still_regenerates(self, db_conn):
        from webapp.db import get_current_rediscover_shelf

        get_current_rediscover_shelf(db_conn)
        db_conn.execute("UPDATE rediscover_shelf SET expires_at = datetime('now','-1 days')")
        db_conn.commit()
        before = db_conn.execute("SELECT COUNT(*) FROM rediscover_shelf").fetchone()[0]
        get_current_rediscover_shelf(db_conn)
        # regeneration replaces the row rather than adding one
        assert db_conn.execute("SELECT COUNT(*) FROM rediscover_shelf").fetchone()[0] == before
        expires = db_conn.execute("SELECT expires_at FROM rediscover_shelf").fetchone()[0]
        assert "+00:00" in expires  # the fresh row is written tz-aware


class TestShelfVideosIncludeIsWatched:
    def test_shelf_video_dicts_carry_is_watched(self, db_conn):
        import json

        from webapp.db import get_current_rediscover_shelf
        # aaaaaaaaaa2 is watched in the seed (personal_view_count>0 → is_watched=1);
        # aaaaaaaaaa1 is unwatched. Seed a shelf with both.
        db_conn.execute(
            "INSERT INTO rediscover_shelf (generated_at, expires_at, pool, video_ids) "
            "VALUES ('2026-01-01T00:00:00+00:00', '2099-01-01T00:00:00+00:00', '[]', ?)",
            (json.dumps(["aaaaaaaaaa1", "aaaaaaaaaa2"]),),
        )
        db_conn.commit()
        shelf = get_current_rediscover_shelf(db_conn)
        by_id = {v["video_id"]: v for v in shelf["videos"]}
        # Every shelf video dict must expose is_watched so the card renders correct state.
        assert "is_watched" in by_id["aaaaaaaaaa1"]
        assert by_id["aaaaaaaaaa1"]["is_watched"] == 0
        assert by_id["aaaaaaaaaa2"]["is_watched"] == 1


class TestCreateTag:
    def test_creates_tag_row(self, db_conn):
        tag_id = create_tag(db_conn, "coding")
        row = db_conn.execute("SELECT name FROM tags WHERE id=?", (tag_id,)).fetchone()
        assert row[0] == "coding"

    def test_returns_existing_id_for_duplicate(self, db_conn):
        id1 = create_tag(db_conn, "guitar")
        id2 = create_tag(db_conn, "guitar")
        assert id1 == id2


class TestDeleteTag:
    """A Tag shares its row with the YouTube tag of the same name, so deleting the Tag
    must not delete that."""

    def test_it_stops_being_a_tag_but_the_youtube_tag_stays(self, db_conn):
        guitar = create_canonical_tag(db_conn, "guitar")
        add_alias(db_conn, guitar, "thai food")
        remove_video_tag(db_conn, "aaaaaaaaaa1", guitar)
        add_canonical_to_group(db_conn, create_tag_group(db_conn, "Music"), guitar)
        delete_tag(db_conn, guitar)
        assert get_canonical_tags(db_conn) == []
        assert get_canonical_tags_for_video(db_conn, "aaaaaaaaaa3") == []
        assert get_tags_for_video(db_conn, "aaaaaaaaaa1") == ["guitar"]
        for table in ("tag_aliases", "video_tag_edits", "tag_group_members"):
            assert db_conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0



class TestGetCanonicalTagsForVideo:
    def test_excludes_raw_tags(self, db_conn):
        from webapp.db import get_canonical_tags_for_video
        # aaaaaaaaaa1 has seed tag 'guitar' (id=1), which is raw (is_canonical=0)
        tags = get_canonical_tags_for_video(db_conn, "aaaaaaaaaa1")
        assert tags == []

    def test_returns_canonical_tags_only(self, db_conn):
        from webapp.db import add_video_tag, create_canonical_tag, get_canonical_tags_for_video
        canonical_id = create_canonical_tag(db_conn, "music")
        add_video_tag(db_conn, "aaaaaaaaaa1", canonical_id)
        tags = get_canonical_tags_for_video(db_conn, "aaaaaaaaaa1")
        assert tags == ["music"]


class TestGetUnclassifiedTags:
    def _seed_raw_tag(self, db_conn, name, video_fk=1):
        db_conn.execute("INSERT OR IGNORE INTO tags (name) VALUES (?)", (name,))
        db_conn.commit()
        tag_row = db_conn.execute("SELECT id FROM tags WHERE name=?", (name,)).fetchone()
        db_conn.execute(
            "INSERT OR IGNORE INTO video_tags (video_id_fk, tag_id_fk) VALUES (?, ?)",
            (video_fk, tag_row[0]),
        )
        db_conn.commit()

    def test_returns_non_canonical_non_aliased_tags(self, db_conn):
        self._seed_raw_tag(db_conn, "meal prep", video_fk=1)
        self._seed_raw_tag(db_conn, "meal prep", video_fk=2)
        tags, _ = get_unclassified_tags(db_conn)
        names = [t["name"] for t in tags]
        assert "meal prep" in names

    def test_excludes_canonical_tags(self, db_conn):
        self._seed_raw_tag(db_conn, "meal prep")
        create_canonical_tag(db_conn, "meal prep")
        tags, _ = get_unclassified_tags(db_conn)
        names = [t["name"] for t in tags]
        assert "meal prep" not in names

    def test_excludes_aliased_tags(self, db_conn):
        self._seed_raw_tag(db_conn, "meal prep")
        tag_id = create_canonical_tag(db_conn, "food prep")
        add_alias(db_conn, tag_id, "meal prep", "exact")
        tags, _ = get_unclassified_tags(db_conn)
        names = [t["name"] for t in tags]
        assert "meal prep" not in names

    def test_returns_total_count(self, db_conn):
        self._seed_raw_tag(db_conn, "meal prep")
        self._seed_raw_tag(db_conn, "meal-prep")
        _, total = get_unclassified_tags(db_conn)
        # seed data also has "guitar" and "thai food" (non-canonical)
        assert total >= 2

    def test_includes_video_count(self, db_conn):
        self._seed_raw_tag(db_conn, "meal prep", video_fk=1)
        self._seed_raw_tag(db_conn, "meal prep", video_fk=2)
        tags, _ = get_unclassified_tags(db_conn)
        meal = next(t for t in tags if t["name"] == "meal prep")
        assert meal["video_count"] == 2

    def test_respects_max_tags(self, db_conn):
        for i in range(10):
            self._seed_raw_tag(db_conn, f"tag-{i:03d}", video_fk=1)
            self._seed_raw_tag(db_conn, f"tag-{i:03d}", video_fk=2)
        tags, total = get_unclassified_tags(db_conn, max_tags=3)
        assert len(tags) == 3
        assert total > 3


class TestConfirmSuggestion:
    def test_creates_canonical_tag_and_aliases(self, db_conn):
        db_conn.execute("INSERT OR IGNORE INTO tags (name) VALUES ('meal prep')")
        db_conn.execute(
            "INSERT OR IGNORE INTO video_tags (video_id_fk, tag_id_fk) VALUES (1, last_insert_rowid())"
        )
        db_conn.commit()
        confirm_suggestion(db_conn, "meal-prep", ["meal prep"])
        row = db_conn.execute("SELECT is_canonical FROM tags WHERE name='meal-prep'").fetchone()
        assert row and row[0] == 1
        alias = db_conn.execute(
            "SELECT id FROM tag_aliases WHERE pattern='meal prep'"
        ).fetchone()
        assert alias is not None

    def test_gives_the_tag_to_existing_videos(self, db_conn):
        db_conn.execute("INSERT OR IGNORE INTO tags (name) VALUES ('meal prep')")
        db_conn.commit()
        tag_row = db_conn.execute("SELECT id FROM tags WHERE name='meal prep'").fetchone()
        db_conn.execute(
            "INSERT OR IGNORE INTO video_tags (video_id_fk, tag_id_fk) VALUES (1, ?)",
            (tag_row[0],),
        )
        db_conn.commit()
        confirm_suggestion(db_conn, "meal-prep", ["meal prep"])
        assert "meal-prep" in get_canonical_tags_for_video(db_conn, "aaaaaaaaaa1")



class TestInitWebappTables:
    def _tables(self, db_path):
        with closing(sqlite3.connect(db_path)) as conn:
            return {r[0] for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()}

    def _bare_db(self, tmp_path, name="fresh.db"):
        db_path = str(tmp_path / name)
        with closing(sqlite3.connect(db_path)) as conn:
            conn.executescript(
                "CREATE TABLE tags (id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE);"
            )
        return db_path

    def test_creates_the_webapp_tables(self, tmp_path):
        db_path = self._bare_db(tmp_path)
        init_webapp_tables(db_path)
        assert "tag_aliases" in self._tables(db_path)

    def test_does_not_create_tag_keywords(self, tmp_path):
        """Removed 2026-09-25: nothing in the app could write a row (its only UI was
        deleted, leaving `set_tag_keywords` callerless), so the table was permanently
        empty and the search join against it could never match."""
        db_path = self._bare_db(tmp_path)
        init_webapp_tables(db_path)
        assert "tag_keywords" not in self._tables(db_path)

    def test_drops_an_existing_empty_tag_keywords_table(self, tmp_path):
        db_path = self._bare_db(tmp_path)
        with closing(sqlite3.connect(db_path)) as conn:
            conn.executescript("""
                CREATE TABLE tag_keywords (
                    id      INTEGER PRIMARY KEY AUTOINCREMENT,
                    tag_id  INTEGER NOT NULL REFERENCES tags(id) ON DELETE CASCADE,
                    keyword TEXT NOT NULL,
                    UNIQUE(tag_id, keyword)
                );
            """)
        assert "tag_keywords" in self._tables(db_path)
        init_webapp_tables(db_path)
        assert "tag_keywords" not in self._tables(db_path)

    def test_keeps_a_non_empty_tag_keywords_table(self, tmp_path):
        """Nothing in the app can produce such a row, so if one exists it predates
        the removal and is not ours to destroy on a startup the user didn't ask for.
        The table is left alone, unread, for them to inspect and drop themselves."""
        db_path = self._bare_db(tmp_path)
        with closing(sqlite3.connect(db_path)) as conn:
            conn.executescript("""
                CREATE TABLE tag_keywords (
                    id      INTEGER PRIMARY KEY AUTOINCREMENT,
                    tag_id  INTEGER NOT NULL,
                    keyword TEXT NOT NULL
                );
                INSERT INTO tags (id, name) VALUES (1, 'guitar');
                INSERT INTO tag_keywords (tag_id, keyword) VALUES (1, 'chord');
            """)
        init_webapp_tables(db_path)
        assert "tag_keywords" in self._tables(db_path)
        with closing(sqlite3.connect(db_path)) as conn:
            assert conn.execute("SELECT COUNT(*) FROM tag_keywords").fetchone()[0] == 1

    def test_is_idempotent_when_the_table_was_never_there(self, tmp_path):
        db_path = self._bare_db(tmp_path)
        init_webapp_tables(db_path)
        init_webapp_tables(db_path)  # must not raise on the second pass
        assert "tag_keywords" not in self._tables(db_path)

    def test_adds_is_canonical_column(self, tmp_path):
        db_path = str(tmp_path / "fresh.db")
        conn = sqlite3.connect(db_path)
        conn.executescript("CREATE TABLE tags (id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE);")
        conn.close()
        init_webapp_tables(db_path)
        conn = sqlite3.connect(db_path)
        cols = {r[1] for r in conn.execute("PRAGMA table_info(tags)").fetchall()}
        conn.close()
        assert "is_canonical" in cols

    def test_is_idempotent(self, tmp_path):
        db_path = str(tmp_path / "fresh.db")
        conn = sqlite3.connect(db_path)
        conn.executescript("CREATE TABLE tags (id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE);")
        conn.close()
        init_webapp_tables(db_path)
        init_webapp_tables(db_path)  # must not raise

    def test_switches_the_database_to_wal(self, tmp_path):
        db_path = self._bare_db(tmp_path)
        init_webapp_tables(db_path)
        with closing(sqlite3.connect(db_path)) as conn:
            assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"

    def test_wal_survives_a_second_init(self, tmp_path):
        db_path = self._bare_db(tmp_path)
        init_webapp_tables(db_path)
        init_webapp_tables(db_path)
        with closing(sqlite3.connect(db_path)) as conn:
            assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"


class TestIsWatchedMigration:
    def _fresh_db(self, tmp_path):
        from crawler.datastore import _SCHEMA as _CRAWLER_SCHEMA
        db_path = str(tmp_path / "mig.db")
        conn = sqlite3.connect(db_path)
        conn.executescript(_CRAWLER_SCHEMA)
        conn.execute(
            "INSERT INTO videos (video_id, url, title, personal_view_count, fetch_status) "
            "VALUES ('vidopened01', 'u', 'Opened', 5, 'ok'), "
            "       ('vidfresh001', 'u', 'Fresh', 0, 'ok')"
        )
        conn.commit()
        conn.close()
        return db_path

    def test_adds_column_and_backfills_opened_videos(self, tmp_path):
        db_path = self._fresh_db(tmp_path)
        init_webapp_tables(db_path)
        conn = sqlite3.connect(db_path)
        conn.row_factory = sqlite3.Row
        rows = {r["video_id"]: r["is_watched"]
                for r in conn.execute("SELECT video_id, is_watched FROM videos")}
        conn.close()
        assert rows["vidopened01"] == 1   # personal_view_count > 0 → backfilled watched
        assert rows["vidfresh001"] == 0   # never opened → unwatched

    def test_backfill_is_one_time_and_restart_safe(self, tmp_path):
        db_path = self._fresh_db(tmp_path)
        init_webapp_tables(db_path)            # first run: adds column + backfills
        conn = sqlite3.connect(db_path)
        conn.execute("UPDATE videos SET is_watched = 0 WHERE video_id = 'vidopened01'")
        conn.commit()
        conn.close()
        init_webapp_tables(db_path)            # second run must NOT re-mark it
        conn = sqlite3.connect(db_path)
        val = conn.execute(
            "SELECT is_watched FROM videos WHERE video_id = 'vidopened01'"
        ).fetchone()[0]
        conn.close()
        assert val == 0


class TestFavoriteRenameMigration:
    def _legacy_db_with_favourite(self, tmp_path):
        from crawler.datastore import _SCHEMA as _CRAWLER_SCHEMA
        db_path = str(tmp_path / "favmig.db")
        conn = sqlite3.connect(db_path)
        conn.executescript(_CRAWLER_SCHEMA)
        conn.execute("ALTER TABLE videos ADD COLUMN is_favourite BOOLEAN NOT NULL DEFAULT 0")
        conn.execute(
            "INSERT INTO videos (video_id, url, title, fetch_status, is_favourite) "
            "VALUES ('vidfav00001', 'u', 'Fav', 'ok', 1), "
            "       ('vidnotfav01', 'u', 'NotFav', 'ok', 0)"
        )
        conn.commit()
        conn.close()
        return db_path

    def test_renames_column_and_preserves_data(self, tmp_path):
        db_path = self._legacy_db_with_favourite(tmp_path)
        init_webapp_tables(db_path)
        conn = sqlite3.connect(db_path)
        conn.row_factory = sqlite3.Row

        cols = {row["name"] for row in conn.execute("PRAGMA table_info(videos)")}
        assert "is_favourite" not in cols
        assert "is_favorite" in cols

        rows = {r["video_id"]: r["is_favorite"]
                for r in conn.execute("SELECT video_id, is_favorite FROM videos")}
        conn.close()
        assert rows["vidfav00001"] == 1
        assert rows["vidnotfav01"] == 0

    def test_rename_is_idempotent_on_second_run(self, tmp_path):
        db_path = self._legacy_db_with_favourite(tmp_path)
        init_webapp_tables(db_path)            # first run: renames the column
        init_webapp_tables(db_path)             # second run must not error or reset data
        conn = sqlite3.connect(db_path)
        val = conn.execute(
            "SELECT is_favorite FROM videos WHERE video_id = 'vidfav00001'"
        ).fetchone()[0]
        conn.close()
        assert val == 1

    def test_fresh_database_gets_is_favorite_directly(self, tmp_path):
        from crawler.datastore import _SCHEMA as _CRAWLER_SCHEMA
        db_path = str(tmp_path / "freshfav.db")
        conn = sqlite3.connect(db_path)
        conn.executescript(_CRAWLER_SCHEMA)
        conn.execute(
            "INSERT INTO videos (video_id, url, title, fetch_status) "
            "VALUES ('vidbrandnew', 'u', 'New', 'ok')"
        )
        conn.commit()
        conn.close()

        init_webapp_tables(db_path)
        conn = sqlite3.connect(db_path)
        conn.row_factory = sqlite3.Row
        cols = {row["name"] for row in conn.execute("PRAGMA table_info(videos)")}
        val = conn.execute(
            "SELECT is_favorite FROM videos WHERE video_id = 'vidbrandnew'"
        ).fetchone()[0]
        conn.close()
        assert "is_favourite" not in cols
        assert "is_favorite" in cols
        assert val == 0


class TestCanonicalTagManagement:
    def test_create_canonical_tag_new(self, db_conn):
        tag_id = create_canonical_tag(db_conn, "cooking")
        row = db_conn.execute("SELECT name, is_canonical FROM tags WHERE id=?", (tag_id,)).fetchone()
        assert row[0] == "cooking"
        assert row[1] == 1

    def test_create_canonical_tag_promotes_existing(self, db_conn):
        tag_id = create_canonical_tag(db_conn, "guitar")  # already exists in seed
        row = db_conn.execute("SELECT is_canonical FROM tags WHERE id=?", (tag_id,)).fetchone()
        assert row[0] == 1

    def test_create_canonical_tag_idempotent(self, db_conn):
        id1 = create_canonical_tag(db_conn, "guitar")
        id2 = create_canonical_tag(db_conn, "guitar")
        assert id1 == id2

    def test_get_canonical_tags_returns_only_canonical(self, db_conn):
        create_canonical_tag(db_conn, "guitar")
        result = get_canonical_tags(db_conn)
        names = {t["name"] for t in result}
        assert "guitar" in names
        assert "thai food" not in names  # not canonical

    def test_get_canonical_tags_includes_video_count(self, db_conn):
        create_canonical_tag(db_conn, "guitar")
        result = get_canonical_tags(db_conn)
        guitar = next(t for t in result if t["name"] == "guitar")
        assert guitar["video_count"] == 2

    def test_get_canonical_tags_includes_aliases(self, db_conn):
        tag_id = create_canonical_tag(db_conn, "guitar")
        add_alias(db_conn, tag_id, "guitar lesson", "prefix")
        result = get_canonical_tags(db_conn)
        guitar = next(t for t in result if t["name"] == "guitar")
        assert any(a["pattern"] == "guitar lesson" for a in guitar["aliases"])

    def test_add_alias_returns_id(self, db_conn):
        tag_id = create_canonical_tag(db_conn, "guitar")
        alias_id = add_alias(db_conn, tag_id, "guitar lesson", "prefix")
        assert isinstance(alias_id, int)

    def test_add_alias_idempotent(self, db_conn):
        tag_id = create_canonical_tag(db_conn, "guitar")
        id1 = add_alias(db_conn, tag_id, "guitar lesson", "prefix")
        id2 = add_alias(db_conn, tag_id, "guitar lesson", "prefix")
        assert id1 == id2

    def test_delete_alias_removes_it(self, db_conn):
        tag_id = create_canonical_tag(db_conn, "guitar")
        alias_id = add_alias(db_conn, tag_id, "guitar lesson", "prefix")
        delete_alias(db_conn, alias_id)
        row = db_conn.execute("SELECT id FROM tag_aliases WHERE id=?", (alias_id,)).fetchone()
        assert row is None


class TestLLMSuggestions:
    _SUGGESTION = {"canonical": "guitar", "members": ["beginner guitar", "guitar lesson"],
                   "confidence": "high", "is_noise": False}

    def test_get_returns_empty_when_none(self, db_conn):
        assert get_llm_suggestions(db_conn) == []

    def test_is_stale_when_no_suggestions(self, db_conn):
        assert is_llm_suggestion_cache_stale(db_conn, "abc123") is True

    def test_save_and_get_roundtrip(self, db_conn):
        save_llm_suggestions(db_conn, [self._SUGGESTION], "abc123")
        result = get_llm_suggestions(db_conn)
        assert len(result) == 1
        assert result[0]["canonical"] == "guitar"
        assert result[0]["members"] == ["beginner guitar", "guitar lesson"]
        assert result[0]["confidence"] == "high"
        assert result[0]["is_noise"] is False
        assert "id" in result[0]

    def test_save_clears_previous_suggestions(self, db_conn):
        save_llm_suggestions(db_conn, [self._SUGGESTION], "hash1")
        save_llm_suggestions(db_conn, [{"canonical": "cooking", "members": ["recipe"],
                                         "confidence": "medium", "is_noise": False}], "hash2")
        result = get_llm_suggestions(db_conn)
        assert len(result) == 1
        assert result[0]["canonical"] == "cooking"

    def test_noise_suggestions_sorted_last(self, db_conn):
        noise = {"canonical": "_noise", "members": ["#ad"], "confidence": "high", "is_noise": True}
        save_llm_suggestions(db_conn, [noise, self._SUGGESTION], "h")
        result = get_llm_suggestions(db_conn)
        assert result[0]["is_noise"] is False
        assert result[-1]["is_noise"] is True

    def test_is_not_stale_when_hash_matches(self, db_conn):
        save_llm_suggestions(db_conn, [self._SUGGESTION], "abc123")
        assert is_llm_suggestion_cache_stale(db_conn, "abc123") is False

    def test_is_stale_when_hash_differs(self, db_conn):
        save_llm_suggestions(db_conn, [self._SUGGESTION], "abc123")
        assert is_llm_suggestion_cache_stale(db_conn, "different") is True

    def test_dismiss_removes_suggestion(self, db_conn):
        save_llm_suggestions(db_conn, [self._SUGGESTION], "abc123")
        suggestion_id = get_llm_suggestions(db_conn)[0]["id"]
        dismiss_llm_suggestion(db_conn, suggestion_id)
        assert get_llm_suggestions(db_conn) == []

    def test_dismiss_unknown_id_is_noop(self, db_conn):
        dismiss_llm_suggestion(db_conn, 9999)  # must not raise


class TestHideVideo:
    def test_hide_video_sets_flag(self, db_conn):
        from webapp.db import hide_video
        hide_video(db_conn, "aaaaaaaaaa1")
        row = db_conn.execute(
            "SELECT is_hidden FROM videos WHERE video_id = ?", ("aaaaaaaaaa1",)
        ).fetchone()
        assert row["is_hidden"] == 1

    def test_hidden_video_excluded_from_get_all_videos(self, db_conn):
        from webapp.db import get_all_videos, hide_video
        hide_video(db_conn, "aaaaaaaaaa1")
        videos = get_all_videos(db_conn)
        ids = [v["video_id"] for v in videos]
        assert "aaaaaaaaaa1" not in ids

    def test_unhide_video_restores_to_index(self, db_conn):
        from webapp.db import get_all_videos, hide_video, unhide_video
        hide_video(db_conn, "aaaaaaaaaa1")
        unhide_video(db_conn, "aaaaaaaaaa1")
        videos = get_all_videos(db_conn)
        ids = [v["video_id"] for v in videos]
        assert "aaaaaaaaaa1" in ids

    def test_delete_video_removes_row(self, db_conn):
        from webapp.db import delete_video
        delete_video(db_conn, "aaaaaaaaaa1")
        row = db_conn.execute(
            "SELECT id FROM videos WHERE video_id = ?", ("aaaaaaaaaa1",)
        ).fetchone()
        assert row is None

    def test_delete_video_cascades_video_tags(self, db_conn):
        from webapp.db import delete_video
        vid_id = db_conn.execute(
            "SELECT id FROM videos WHERE video_id = ?", ("aaaaaaaaaa1",)
        ).fetchone()["id"]
        delete_video(db_conn, "aaaaaaaaaa1")
        rows = db_conn.execute(
            "SELECT * FROM video_tags WHERE video_id_fk = ?", (vid_id,)
        ).fetchall()
        assert rows == []

    def test_get_hidden_videos_returns_hidden(self, db_conn):
        from webapp.db import get_hidden_videos, hide_video
        hide_video(db_conn, "aaaaaaaaaa1")
        hidden = get_hidden_videos(db_conn)
        assert len(hidden) == 1
        assert hidden[0]["video_id"] == "aaaaaaaaaa1"

    def test_count_hidden_videos(self, db_conn):
        from webapp.db import count_hidden_videos, hide_video
        assert count_hidden_videos(db_conn) == 0
        hide_video(db_conn, "aaaaaaaaaa1")
        assert count_hidden_videos(db_conn) == 1


class TestGetVideosStatusBatch:
    def test_known_video_returns_exists(self, db_conn):
        result = get_videos_status_batch(db_conn, ["aaaaaaaaaa1"])
        assert result == {"aaaaaaaaaa1": "exists"}

    def test_unknown_video_omitted(self, db_conn):
        result = get_videos_status_batch(db_conn, ["XXXXXXXXXXX"])
        assert result == {}

    def test_hidden_video_returns_hidden(self, db_conn):
        from webapp.db import hide_video
        hide_video(db_conn, "aaaaaaaaaa1")
        result = get_videos_status_batch(db_conn, ["aaaaaaaaaa1"])
        assert result == {"aaaaaaaaaa1": "hidden"}

    def test_mixed_known_and_unknown(self, db_conn):
        result = get_videos_status_batch(db_conn, ["aaaaaaaaaa1", "XXXXXXXXXXX", "aaaaaaaaaa2"])
        assert result["aaaaaaaaaa1"] == "exists"
        assert result["aaaaaaaaaa2"] == "exists"
        assert "XXXXXXXXXXX" not in result

    def test_empty_list_returns_empty(self, db_conn):
        assert get_videos_status_batch(db_conn, []) == {}


class TestConfirmAndDismissSuggestion:
    """Test the composite confirm_and_dismiss_suggestion function."""

    def _seed_raw_tags(self, db_conn, tag_names, video_id=1):
        """Helper to add raw (unclassified) tags to a video."""
        for name in tag_names:
            db_conn.execute("INSERT OR IGNORE INTO tags (name) VALUES (?)", (name,))
            db_conn.commit()
            tag_row = db_conn.execute("SELECT id FROM tags WHERE name = ?", (name,)).fetchone()
            db_conn.execute(
                "INSERT OR IGNORE INTO video_tags (video_id_fk, tag_id_fk) VALUES (?, ?)",
                (video_id, tag_row[0]),
            )
            db_conn.commit()

    def test_creates_canonical_and_aliases_atomically(self, db_conn):
        """Confirm and dismiss should create canonical, add aliases, and dismiss in one transaction."""
        self._seed_raw_tags(db_conn, ["python", "py", "python3"])

        confirm_and_dismiss_suggestion(
            db_conn,
            canonical_name="Python",
            accepted_members=["python", "py", "python3"],
            suggestion_id=1,  # dummy id
            all_suggestion_members=["python", "py", "python3"],
        )

        # Canonical tag should exist
        canonical = db_conn.execute(
            "SELECT id FROM tags WHERE name = ? AND is_canonical = 1", ("python",)
        ).fetchone()
        assert canonical is not None

        # Aliases should exist
        aliases = db_conn.execute(
            "SELECT pattern FROM tag_aliases WHERE canonical_tag_id = ?", (canonical[0],)
        ).fetchall()
        patterns = {a[0] for a in aliases}
        assert patterns == {"python", "py", "python3"}

    def test_removes_raw_tags_from_unclassified_list(self, db_conn):
        """After confirm, the raw tags should not appear in unclassified list (aliased exclusion)."""
        # Seed each tag to 2+ videos to meet min_videos threshold
        self._seed_raw_tags(db_conn, ["python", "py", "python3"], video_id=1)
        self._seed_raw_tags(db_conn, ["python", "py", "python3"], video_id=2)

        # Before confirm, they should be in unclassified
        tags_before, _ = get_unclassified_tags(db_conn)
        names_before = {t["name"] for t in tags_before}
        assert {"python", "py", "python3"}.issubset(names_before)

        # Confirm the suggestion
        confirm_and_dismiss_suggestion(
            db_conn,
            canonical_name="Python",
            accepted_members=["python", "py", "python3"],
            suggestion_id=1,
            all_suggestion_members=["python", "py", "python3"],
        )

        # After confirm, raw tags should NOT be in unclassified (excluded by alias pattern check)
        tags_after, _ = get_unclassified_tags(db_conn)
        names_after = {t["name"] for t in tags_after}
        assert not {"python", "py", "python3"}.intersection(names_after), \
            f"Raw tags should be excluded after aliasing, but found: {names_after & {'python', 'py', 'python3'}}"

    def test_records_rejections_for_non_accepted_members(self, db_conn):
        """Members not accepted should be recorded as rejections."""
        self._seed_raw_tags(db_conn, ["python", "py", "python3"])

        confirm_and_dismiss_suggestion(
            db_conn,
            canonical_name="Python",
            accepted_members=["python"],
            suggestion_id=1,
            all_suggestion_members=["python", "py", "python3"],
        )

        # Check rejections were recorded
        rejections = db_conn.execute(
            "SELECT member_tag FROM llm_suggestion_rejections WHERE canonical = ?",
            ("python",),
        ).fetchall()
        rejected_tags = {r[0] for r in rejections}
        assert rejected_tags == {"py", "python3"}

    def test_dismisses_suggestion(self, db_conn):
        """The suggestion should be deleted."""
        # First, add a suggestion
        save_llm_suggestions(
            db_conn,
            [{"canonical": "Python", "members": ["python", "py"], "confidence": "high"}],
            "test-hash",
        )
        suggestions = db_conn.execute("SELECT id FROM llm_suggestions WHERE canonical = 'Python'").fetchall()
        assert len(suggestions) == 1
        suggestion_id = suggestions[0][0]

        self._seed_raw_tags(db_conn, ["python", "py"])

        confirm_and_dismiss_suggestion(
            db_conn,
            canonical_name="Python",
            accepted_members=["python", "py"],
            suggestion_id=suggestion_id,
            all_suggestion_members=["python", "py"],
        )

        # Suggestion should be deleted
        remaining = db_conn.execute(
            "SELECT id FROM llm_suggestions WHERE id = ?", (suggestion_id,)
        ).fetchone()
        assert remaining is None

    def test_manual_assignment_without_suggestion(self, db_conn):
        """Manual assignment without a Smart Suggest should create aliases but not dismiss anything."""
        self._seed_raw_tags(db_conn, ["srv strat"], video_id=1)
        self._seed_raw_tags(db_conn, ["srv strat"], video_id=2)

        # Manually assign "srv strat" to existing canonical "Python" (no suggestion_id)
        confirm_and_dismiss_suggestion(
            db_conn,
            canonical_name="Python",
            accepted_members=["srv strat"],
            suggestion_id=None,  # No suggestion to dismiss
            all_suggestion_members=["srv strat"],
        )

        # Aliases should be created
        aliases = db_conn.execute(
            "SELECT pattern FROM tag_aliases WHERE pattern = 'srv strat'"
        ).fetchall()
        assert len(aliases) == 1

        # Raw tag should no longer appear in unclassified (excluded by alias pattern)
        tags, _ = get_unclassified_tags(db_conn)
        names = {t["name"] for t in tags}
        assert "srv strat" not in names


class TestAcceptNoiseAndDismissSuggestion:
    """Test the composite accept_noise_and_dismiss_suggestion function."""

    def _seed_raw_tags(self, db_conn, tag_names, video_id=1):
        for name in tag_names:
            db_conn.execute("INSERT OR IGNORE INTO tags (name) VALUES (?)", (name,))
            db_conn.commit()
            tag_row = db_conn.execute("SELECT id FROM tags WHERE name = ?", (name,)).fetchone()
            db_conn.execute(
                "INSERT OR IGNORE INTO video_tags (video_id_fk, tag_id_fk) VALUES (?, ?)",
                (video_id, tag_row[0]),
            )
            db_conn.commit()

    def test_marks_tags_as_noise(self, db_conn):
        """Accepted members should be marked as noise."""
        self._seed_raw_tags(db_conn, ["spam", "junk", "invalid"])

        accept_noise_and_dismiss_suggestion(
            db_conn,
            suggestion_id=1,
            noise_members=["spam", "junk"],
            rejected_members=["invalid"],
        )

        # Check tags are marked as noise
        noise_tags = db_conn.execute(
            "SELECT name FROM tags WHERE is_noise = 1 ORDER BY name"
        ).fetchall()
        noise_names = {t[0] for t in noise_tags}
        assert {"spam", "junk"}.issubset(noise_names)

    def test_records_rejections(self, db_conn):
        """Non-accepted members should be recorded as rejections."""
        self._seed_raw_tags(db_conn, ["spam", "junk", "invalid"])

        accept_noise_and_dismiss_suggestion(
            db_conn,
            suggestion_id=1,
            noise_members=["spam", "junk"],
            rejected_members=["invalid"],
        )

        # Check rejections
        rejections = db_conn.execute(
            "SELECT member_tag FROM llm_suggestion_rejections WHERE canonical = '_noise'"
        ).fetchall()
        rejected = {r[0] for r in rejections}
        assert rejected == {"invalid"}

    def test_dismisses_suggestion(self, db_conn):
        """The suggestion should be deleted."""
        save_llm_suggestions(
            db_conn,
            [{"canonical": "Noise", "members": ["spam", "junk"], "confidence": "high", "is_noise": True}],
            "test-hash",
        )
        suggestions = db_conn.execute("SELECT id FROM llm_suggestions WHERE is_noise = 1").fetchall()
        assert len(suggestions) == 1
        suggestion_id = suggestions[0][0]

        self._seed_raw_tags(db_conn, ["spam", "junk"])

        accept_noise_and_dismiss_suggestion(
            db_conn,
            suggestion_id=suggestion_id,
            noise_members=["spam", "junk"],
            rejected_members=[],
        )

        # Suggestion should be deleted
        remaining = db_conn.execute(
            "SELECT id FROM llm_suggestions WHERE id = ?", (suggestion_id,)
        ).fetchone()
        assert remaining is None


class TestReorderWatchLater:
    def _queue_ids(self, db_conn):
        from webapp.db import get_watch_later_queue
        return [v["video_id"] for v in get_watch_later_queue(db_conn)]

    def test_move_down_shifts_intermediate_items_up(self, db_conn):
        from webapp.db import add_to_watch_later, reorder_watch_later
        for vid in ("aaaaaaaaaa1", "aaaaaaaaaa2", "aaaaaaaaaa3"):
            add_to_watch_later(db_conn, vid)
        db_conn.commit()

        moved = reorder_watch_later(db_conn, "aaaaaaaaaa1", 3)
        db_conn.commit()

        assert moved is True
        assert self._queue_ids(db_conn) == ["aaaaaaaaaa2", "aaaaaaaaaa3", "aaaaaaaaaa1"]

    def test_move_up_shifts_intermediate_items_down(self, db_conn):
        from webapp.db import add_to_watch_later, reorder_watch_later
        for vid in ("aaaaaaaaaa1", "aaaaaaaaaa2", "aaaaaaaaaa3"):
            add_to_watch_later(db_conn, vid)
        db_conn.commit()

        moved = reorder_watch_later(db_conn, "aaaaaaaaaa3", 1)
        db_conn.commit()

        assert moved is True
        assert self._queue_ids(db_conn) == ["aaaaaaaaaa3", "aaaaaaaaaa1", "aaaaaaaaaa2"]

    def test_position_clamped_to_queue_size(self, db_conn):
        from webapp.db import add_to_watch_later, reorder_watch_later
        for vid in ("aaaaaaaaaa1", "aaaaaaaaaa2"):
            add_to_watch_later(db_conn, vid)
        db_conn.commit()

        moved = reorder_watch_later(db_conn, "aaaaaaaaaa1", 99)
        db_conn.commit()

        assert moved is True
        assert self._queue_ids(db_conn) == ["aaaaaaaaaa2", "aaaaaaaaaa1"]

    def test_unknown_video_returns_false(self, db_conn):
        from webapp.db import reorder_watch_later
        assert reorder_watch_later(db_conn, "XXXXXXXXXXX", 1) is False

    def test_video_not_in_queue_returns_false(self, db_conn):
        from webapp.db import add_to_watch_later, reorder_watch_later
        add_to_watch_later(db_conn, "aaaaaaaaaa1")
        db_conn.commit()
        assert reorder_watch_later(db_conn, "aaaaaaaaaa2", 1) is False


class TestGetWatchLaterQueue:
    def test_includes_personal_view_count(self, db_conn):
        from webapp.db import add_to_watch_later, get_watch_later_queue
        add_to_watch_later(db_conn, "aaaaaaaaaa2")  # seeded with personal_view_count=3
        db_conn.commit()

        queue = get_watch_later_queue(db_conn)

        assert queue[0]["personal_view_count"] == 3


def _seed_channel(conn, channel_id="UCtest123", channel_name="Test Channel",
                  description="A test channel"):
    conn.execute(
        "INSERT INTO channels (channel_id, channel_name, channel_url, description, fetch_status) "
        "VALUES (?, ?, ?, ?, 'ok')",
        (channel_id, channel_name,
         f"https://www.youtube.com/channel/{channel_id}", description),
    )
    conn.commit()


class TestGetAllChannelsEntity:
    def test_returns_list_of_dicts(self, db_conn):
        _seed_channel(db_conn)
        channels = get_all_channels(db_conn)
        assert isinstance(channels, list)
        assert isinstance(channels[0], dict)

    def test_returns_expected_channel(self, db_conn):
        _seed_channel(db_conn, channel_id="UCabc", channel_name="My Channel")
        channels = get_all_channels(db_conn)
        names = [c["channel_name"] for c in channels]
        assert "My Channel" in names

    def test_returns_empty_list_when_no_channels(self, db_conn):
        channels = get_all_channels(db_conn)
        assert channels == []

    def test_ordered_by_channel_name(self, db_conn):
        _seed_channel(db_conn, channel_id="UCzzz", channel_name="Zebra")
        _seed_channel(db_conn, channel_id="UCaaa", channel_name="Alpha")
        channels = get_all_channels(db_conn)
        assert channels[0]["channel_name"] == "Alpha"
        assert channels[1]["channel_name"] == "Zebra"


class TestGetChannel:
    def test_returns_dict_for_existing_channel(self, db_conn):
        _seed_channel(db_conn, channel_id="UCabc")
        ch = get_channel(db_conn, "UCabc")
        assert ch is not None
        assert ch["channel_id"] == "UCabc"

    def test_returns_none_for_missing_channel(self, db_conn):
        assert get_channel(db_conn, "UCmissing") is None


class TestUpsertChannel:
    def test_inserts_new_channel(self, db_conn):
        meta = ChannelMetadata(
            channel_id="UCaaa111", channel_name="Chan A",
            channel_url="https://www.youtube.com/channel/UCaaa111",
            description="hello", subscriber_count=42,
            thumbnail_url="https://img/x.jpg",
        )
        upsert_channel(db_conn, meta, source_url="https://www.youtube.com/@chanA")
        row = get_channel(db_conn, "UCaaa111")
        assert row["channel_name"] == "Chan A"
        assert row["description"] == "hello"
        assert row["subscriber_count"] == 42

    def test_upsert_preserves_source_url_when_refetched_without_one(self, db_conn):
        meta = ChannelMetadata(
            channel_id="UCbbb222", channel_name="Chan B",
            channel_url="https://www.youtube.com/channel/UCbbb222",
        )
        upsert_channel(db_conn, meta, source_url="https://www.youtube.com/@chanB")
        # Re-upsert with no source_url must not wipe the stored one (COALESCE).
        upsert_channel(db_conn, meta, source_url=None)
        found = get_bookmarked_channel(db_conn, "https://www.youtube.com/@chanB")
        assert found is not None
        assert found["channel_id"] == "UCbbb222"


class TestUpsertChannelKeepsTheFirstBookmarkAddress:
    def test_a_later_bookmark_address_does_not_replace_the_first(self, db_conn):
        meta = ChannelMetadata(channel_id="UCeee555", channel_name="E",
                               channel_url="https://www.youtube.com/channel/UCeee555")
        upsert_channel(db_conn, meta, source_url="https://www.youtube.com/user/first")
        upsert_channel(db_conn, meta, source_url="https://www.youtube.com/second")
        assert get_channel(db_conn, "UCeee555")["source_url"] == "https://www.youtube.com/user/first"

    def test_the_first_bookmark_sets_it(self, db_conn):
        meta = ChannelMetadata(channel_id="UCeee555", channel_name="E",
                               channel_url="https://www.youtube.com/channel/UCeee555")
        upsert_channel(db_conn, meta)
        upsert_channel(db_conn, meta, source_url="https://www.youtube.com/@first")
        assert get_channel(db_conn, "UCeee555")["source_url"] == "https://www.youtube.com/@first"


class TestUpsertChannelGuards:
    def test_refuses_an_empty_channel_id(self, db_conn):
        failed = ChannelMetadata(channel_id="", channel_name="", channel_url="https://www.youtube.com/@x")
        assert upsert_channel(db_conn, failed, source_url="https://www.youtube.com/@x") is False
        assert db_conn.execute("SELECT COUNT(*) FROM channels WHERE channel_id = ''").fetchone()[0] == 0

    def test_keeps_a_stored_handle_when_refetched_without_one(self, db_conn):
        meta = ChannelMetadata(
            channel_id="UCddd444", channel_name="Chan D",
            channel_url="https://www.youtube.com/channel/UCddd444", handle="@chand",
        )
        assert upsert_channel(db_conn, meta) is True
        meta.handle = None
        upsert_channel(db_conn, meta)
        assert get_channel(db_conn, "UCddd444")["handle"] == "@chand"


class TestGetBookmarkedChannel:
    def _meta(self):
        return ChannelMetadata(
            channel_id="UCccc333", channel_name="Chan C",
            channel_url="https://www.youtube.com/channel/UCccc333",
        )

    def test_matches_a_bookmarked_channel_by_its_channel_url(self, db_conn):
        upsert_channel(db_conn, self._meta(), source_url="https://www.youtube.com/@chanC")
        assert get_bookmarked_channel(
            db_conn, "https://www.youtube.com/channel/UCccc333"
        )["channel_id"] == "UCccc333"

    def test_matches_a_bookmarked_channel_by_the_url_it_was_bookmarked_under(self, db_conn):
        upsert_channel(db_conn, self._meta(), source_url="https://www.youtube.com/@chanC")
        assert get_bookmarked_channel(
            db_conn, "https://www.youtube.com/@chanC"
        )["channel_id"] == "UCccc333"

    def test_ignores_a_channel_that_was_never_bookmarked(self, db_conn):
        """A channel that is only in the library because one of its videos was saved
        has a channel_url but no source_url. It is not bookmarked."""
        upsert_channel(db_conn, self._meta(), source_url=None)
        assert get_bookmarked_channel(
            db_conn, "https://www.youtube.com/channel/UCccc333"
        ) is None

    def test_returns_none_for_unknown(self, db_conn):
        assert get_bookmarked_channel(db_conn, "https://www.youtube.com/@nobody") is None

    def _with_handle(self):
        meta = self._meta()
        meta.handle = "@oldstylename"
        return meta

    @pytest.mark.parametrize("url", [
        "https://www.youtube.com/@OldStyleName",
        "https://www.youtube.com/@OldStyleName/videos",
        "https://www.youtube.com/@oldstylename",
    ])
    def test_matches_a_bookmarked_channel_by_its_handle_ignoring_case(self, db_conn, url):
        upsert_channel(db_conn, self._with_handle(), source_url="https://www.youtube.com/OldStyleName")
        assert get_bookmarked_channel(db_conn, url)["channel_id"] == "UCccc333"

    def test_stores_and_matches_a_non_ascii_handle_from_a_browser_link(self, db_conn):
        meta = self._meta()
        meta.handle = "@Ñandú"
        upsert_channel(db_conn, meta, source_url="https://www.youtube.com/channel/UCccc333")
        assert get_channel(db_conn, "UCccc333")["handle"] == "@ñandú"
        assert get_bookmarked_channel(
            db_conn, "https://www.youtube.com/@%C3%B1and%C3%BA"
        )["channel_id"] == "UCccc333"

    def test_an_old_handle_address_stops_matching_once_a_new_handle_is_stored(self, db_conn):
        """A renamed channel releases its old handle, and another channel may claim it.
        The stored handle, kept current by refresh, decides; the old bookmark address
        must not."""
        meta = self._meta()
        meta.handle = "@newhandle"
        upsert_channel(db_conn, meta, source_url="https://www.youtube.com/@oldhandle")
        assert get_bookmarked_channel(db_conn, "https://www.youtube.com/@oldhandle") is None
        assert get_bookmarked_channel(db_conn, "https://www.youtube.com/@newhandle") is not None
        assert get_bookmarked_channel(db_conn, "https://www.youtube.com/channel/UCccc333") is not None

    def test_the_bookmark_address_matches_while_no_handle_is_stored(self, db_conn):
        upsert_channel(db_conn, self._meta(), source_url="https://www.youtube.com/@oldhandle")
        assert get_bookmarked_channel(db_conn, "https://www.youtube.com/@oldhandle") is not None

    def test_a_legacy_bookmark_address_still_matches_when_a_handle_is_stored(self, db_conn):
        upsert_channel(db_conn, self._with_handle(), source_url="https://www.youtube.com/OldStyleName")
        assert get_bookmarked_channel(db_conn, "https://www.youtube.com/OldStyleName") is not None

    def test_a_handle_match_still_requires_a_bookmark(self, db_conn):
        upsert_channel(db_conn, self._with_handle(), source_url=None)
        assert get_bookmarked_channel(db_conn, "https://www.youtube.com/@OldStyleName") is None


class TestGetChannelsPage:
    def _seed(self, conn):
        conn.executescript(
            """
            INSERT INTO channels (channel_id, channel_name, channel_url, subscriber_count, fetch_status) VALUES
              ('UCaaa', 'Alpha',   'https://youtube.com/channel/UCaaa', 1000, 'ok'),
              ('UCbbb', 'Bravo',   'https://youtube.com/channel/UCbbb', 5000, 'ok'),
              ('UCccc', 'Charlie', 'https://youtube.com/channel/UCccc', NULL, 'ok');
            INSERT INTO videos (video_id, url, title, channel_name, channel_id, date_added, fetch_status) VALUES
              ('chvid00001', 'u', 'V1', 'Alpha', 'UCaaa', '2024-01-01', 'ok'),
              ('chvid00002', 'u', 'V2', 'Alpha', 'UCaaa', '2024-01-02', 'ok'),
              ('chvid00003', 'u', 'V3', 'Bravo', 'UCbbb', '2024-01-03', 'ok');
            """
        )
        conn.commit()

    def test_computes_video_count(self, db_conn):
        self._seed(db_conn)
        rows = {r["channel_id"]: r["video_count"]
                for r in get_channels_page(db_conn, page_size=10)}
        assert rows == {"UCaaa": 2, "UCbbb": 1, "UCccc": 0}

    def test_has_videos_excludes_zero(self, db_conn):
        self._seed(db_conn)
        ids = [r["channel_id"] for r in get_channels_page(db_conn, has_videos=True, page_size=10)]
        assert "UCccc" not in ids
        assert set(ids) == {"UCaaa", "UCbbb"}

    def test_search_matches_name_substring(self, db_conn):
        self._seed(db_conn)
        ids = [r["channel_id"] for r in get_channels_page(db_conn, search="alp", page_size=10)]
        assert ids == ["UCaaa"]

    def test_sort_by_video_count_desc(self, db_conn):
        self._seed(db_conn)
        ids = [r["channel_id"] for r in get_channels_page(db_conn, sort_by="video_count", sort_dir="desc", page_size=10)]
        assert ids == ["UCaaa", "UCbbb", "UCccc"]

    def test_sort_by_subscriber_count_desc_nulls_last(self, db_conn):
        self._seed(db_conn)
        ids = [r["channel_id"] for r in get_channels_page(db_conn, sort_by="subscriber_count", sort_dir="desc", page_size=10)]
        assert ids == ["UCbbb", "UCaaa", "UCccc"]

    def test_sort_by_subscriber_count_asc_nulls_last(self, db_conn):
        self._seed(db_conn)
        ids = [r["channel_id"] for r in get_channels_page(db_conn, sort_by="subscriber_count", sort_dir="asc", page_size=10)]
        assert ids == ["UCaaa", "UCbbb", "UCccc"]

    def test_sort_by_channel_name_asc(self, db_conn):
        self._seed(db_conn)
        ids = [r["channel_id"] for r in get_channels_page(db_conn, sort_by="channel_name", sort_dir="asc", page_size=10)]
        assert ids == ["UCaaa", "UCbbb", "UCccc"]

    def test_invalid_sort_by_raises(self, db_conn):
        with pytest.raises(ValueError):
            get_channels_page(db_conn, sort_by="DROP TABLE", page_size=10)

    def test_invalid_sort_dir_raises(self, db_conn):
        with pytest.raises(ValueError):
            get_channels_page(db_conn, sort_dir="sideways", page_size=10)

    def test_pagination(self, db_conn):
        self._seed(db_conn)
        page1 = get_channels_page(db_conn, sort_by="channel_name", sort_dir="asc", page=1, page_size=2)
        page2 = get_channels_page(db_conn, sort_by="channel_name", sort_dir="asc", page=2, page_size=2)
        assert [r["channel_id"] for r in page1] == ["UCaaa", "UCbbb"]
        assert [r["channel_id"] for r in page2] == ["UCccc"]


class TestCountChannels:
    def _seed(self, conn):
        TestGetChannelsPage._seed(self, conn)

    def test_counts_all(self, db_conn):
        self._seed(db_conn)
        assert count_channels(db_conn) == 3

    def test_counts_has_videos(self, db_conn):
        self._seed(db_conn)
        assert count_channels(db_conn, has_videos=True) == 2

    def test_counts_search(self, db_conn):
        self._seed(db_conn)
        assert count_channels(db_conn, search="alp") == 1


class TestSetWatched:
    def test_sets_flag_without_touching_view_count(self, db_conn):
        before = db_conn.execute(
            "SELECT personal_view_count FROM videos WHERE video_id = 'aaaaaaaaaa2'"
        ).fetchone()[0]
        set_watched(db_conn, "aaaaaaaaaa2", False)
        row = db_conn.execute(
            "SELECT is_watched, personal_view_count FROM videos WHERE video_id = 'aaaaaaaaaa2'"
        ).fetchone()
        assert row["is_watched"] == 0
        assert row["personal_view_count"] == before   # history preserved

    def test_marks_unwatched_video_watched(self, db_conn):
        set_watched(db_conn, "aaaaaaaaaa1", True)
        assert db_conn.execute(
            "SELECT is_watched FROM videos WHERE video_id = 'aaaaaaaaaa1'"
        ).fetchone()[0] == 1


class TestRecordVisitSetsWatched:
    def test_record_visit_marks_watched(self, db_conn):
        record_visit(db_conn, "aaaaaaaaaa1")   # was unwatched (count 0, is_watched 0)
        row = db_conn.execute(
            "SELECT is_watched, personal_view_count FROM videos WHERE video_id = 'aaaaaaaaaa1'"
        ).fetchone()
        assert row["is_watched"] == 1
        assert row["personal_view_count"] == 1


class TestUnwatchedFilterUsesIsWatched:
    def test_unwatched_only_keys_off_is_watched(self, db_conn):
        # aaaaaaaaaa1 starts unwatched; mark it watched via the flag only.
        set_watched(db_conn, "aaaaaaaaaa1", True)
        ids = [r["video_id"] for r in get_all_videos(db_conn, unwatched_only=True)]
        assert "aaaaaaaaaa1" not in ids
        # A video with count 0 and is_watched 0 stays unwatched:
        assert "aaaaaaaaaa4" in ids


class TestGetTagIdByName:
    def test_returns_id_for_existing_tag(self, db_conn):
        assert get_tag_id_by_name(db_conn, "guitar") == 1

    def test_returns_none_for_unknown_tag(self, db_conn):
        assert get_tag_id_by_name(db_conn, "does-not-exist") is None

    def test_is_exact_not_partial(self, db_conn):
        # the route deletes by this id, so a partial match would remove the
        # wrong tag from the video
        assert get_tag_id_by_name(db_conn, "guit") is None
        assert get_tag_id_by_name(db_conn, "thai") is None


class TestTagsAreComputedEverywhere:
    """A video whose only stored link is the YouTube tag 'guitar', which the Tag
    'strings' includes. Every reader must agree that it has the Tag."""

    @pytest.fixture
    def strings(self, db_conn):
        tag_id = create_canonical_tag(db_conn, "strings")
        add_alias(db_conn, tag_id, "guitar")
        return tag_id

    def _remove(self, conn, tag_id):
        conn.execute(
            "INSERT INTO video_tag_edits (video_id_fk, tag_id_fk, kind) VALUES (1, ?, 'removed')",
            (tag_id,),
        )

    def _ids(self, conn, **filters):
        return {v["video_id"] for v in get_all_videos(conn, **filters)}

    def test_the_card_shows_it(self, db_conn, strings):
        by_id = {v["video_id"]: v["tags"] for v in get_all_videos(db_conn)}
        assert by_id["aaaaaaaaaa1"] == "strings"
        assert by_id["aaaaaaaaaa2"] == ""

    def test_the_filter_finds_it(self, db_conn, strings):
        assert self._ids(db_conn, tag="strings") == {"aaaaaaaaaa1", "aaaaaaaaaa3"}
        assert count_videos(db_conn, tag="strings") == 2

    def test_search_finds_it_by_tag_and_by_youtube_tag(self, db_conn, strings):
        db_conn.execute("UPDATE videos SET title = 'x', description = 'x'")
        assert "aaaaaaaaaa1" in self._ids(db_conn, search="strings")
        assert "aaaaaaaaaa1" in self._ids(db_conn, search="guitar")

    def test_counts_and_filter_lists_include_it(self, db_conn, strings):
        assert next(t for t in get_canonical_tags(db_conn) if t["name"] == "strings")["video_count"] == 2
        assert next(t for t in get_ungrouped_canonicals(db_conn) if t["name"] == "strings")["video_count"] == 2
        assert "strings" in get_canonical_tags_for_filter(db_conn)
        assert get_canonical_tags_for_filter_grouped(db_conn) == [{"name": None, "tags": ["strings"]}]

    def test_a_hand_removal_drops_it_everywhere_but_youtube_tag_search(self, db_conn, strings):
        self._remove(db_conn, strings)
        db_conn.execute("UPDATE videos SET title = 'x', description = 'x'")
        assert {v["video_id"]: v["tags"] for v in get_all_videos(db_conn)}["aaaaaaaaaa1"] == ""
        assert self._ids(db_conn, tag="strings") == {"aaaaaaaaaa3"}
        assert "aaaaaaaaaa1" not in self._ids(db_conn, search="strings")
        assert "aaaaaaaaaa1" in self._ids(db_conn, search="guitar")
        assert next(t for t in get_canonical_tags(db_conn) if t["name"] == "strings")["video_count"] == 1


class TestHandEdits:
    """Adding or removing a Tag on one video is recorded as a hand edit, and wins over
    whatever the includes say, whenever they were made."""

    V = "aaaaaaaaaa1"  # carries the YouTube tag 'guitar'

    @pytest.fixture
    def strings(self, db_conn):
        return create_canonical_tag(db_conn, "strings")

    def _tags(self, conn, video_id=V):
        return get_canonical_tags_for_video(conn, video_id)

    def _edits(self, conn):
        return [r[0] for r in conn.execute("SELECT kind FROM video_tag_edits")]

    def test_a_removed_tag_survives_every_later_include_change(self, db_conn, strings):
        alias = add_alias(db_conn, strings, "guitar")
        remove_video_tag(db_conn, self.V, strings)
        assert self._tags(db_conn) == []
        edit_alias(db_conn, alias, "guit", "prefix")
        assert self._tags(db_conn) == []
        delete_alias(db_conn, alias)
        add_alias(db_conn, strings, "guitar")
        assert self._tags(db_conn) == []
        assert self._tags(db_conn, "aaaaaaaaaa3") == ["strings"]  # only that one video

    def test_an_added_tag_shows_and_leaves_youtube_tags_alone(self, db_conn, strings):
        before = db_conn.execute("SELECT COUNT(*) FROM video_tags").fetchone()[0]
        add_video_tag(db_conn, self.V, strings)
        add_video_tag(db_conn, self.V, strings)
        assert self._tags(db_conn) == ["strings"]
        assert self._edits(db_conn) == ["added"]
        assert db_conn.execute("SELECT COUNT(*) FROM video_tags").fetchone()[0] == before

    def test_removing_an_added_tag_that_an_include_also_gives_hides_it(self, db_conn, strings):
        """Deleting only the 'added' edit would leave the include showing it."""
        add_video_tag(db_conn, self.V, strings)
        add_alias(db_conn, strings, "guitar")
        remove_video_tag(db_conn, self.V, strings)
        assert self._tags(db_conn) == []

    def test_removing_then_adding_back_leaves_no_edit(self, db_conn, strings):
        add_alias(db_conn, strings, "guitar")
        remove_video_tag(db_conn, self.V, strings)
        add_video_tag(db_conn, self.V, strings)
        assert self._tags(db_conn) == ["strings"]
        assert self._edits(db_conn) == []

    def test_adding_then_removing_leaves_no_edit(self, db_conn, strings):
        add_video_tag(db_conn, self.V, strings)
        remove_video_tag(db_conn, self.V, strings)
        assert self._edits(db_conn) == []

    def test_only_a_tag_can_be_added(self, db_conn):
        with pytest.raises(ValueError):
            add_video_tag(db_conn, self.V, create_tag(db_conn, "just a youtube tag"))

    def test_an_unknown_video_is_ignored(self, db_conn, strings):
        add_video_tag(db_conn, "doesnotexist", strings)
        remove_video_tag(db_conn, "doesnotexist", strings)
        assert self._edits(db_conn) == []


class TestIncludesApplyImmediately:
    def test_adding_editing_and_deleting_all_take_effect_both_ways(self, db_conn):
        cuisine = create_canonical_tag(db_conn, "cuisine")

        def videos():
            return {v["video_id"] for v in get_all_videos(db_conn, tag="cuisine")}

        alias = add_alias(db_conn, cuisine, "thai food")
        assert videos() == {"aaaaaaaaaa2", "aaaaaaaaaa4"}
        edit_alias(db_conn, alias, "guitar", "exact")
        assert videos() == {"aaaaaaaaaa1", "aaaaaaaaaa3"}
        delete_alias(db_conn, alias)
        assert videos() == set()

    def test_a_youtube_tag_saved_with_capitals_is_not_included_twice(self, db_conn):
        first, second = create_canonical_tag(db_conn, "a"), create_canonical_tag(db_conn, "b")
        db_conn.execute("INSERT INTO tag_aliases (pattern, canonical_tag_id) VALUES ('Guitar', ?)", (first,))
        add_alias(db_conn, second, "guitar")
        assert get_canonical_tags_for_video(db_conn, "aaaaaaaaaa1") == ["a"]

    def test_an_include_cannot_be_edited_onto_one_that_exists(self, db_conn):
        first, second = create_canonical_tag(db_conn, "a"), create_canonical_tag(db_conn, "b")
        db_conn.execute("INSERT INTO tag_aliases (pattern, canonical_tag_id) VALUES ('Guitar', ?)", (first,))
        alias = add_alias(db_conn, second, "thai food")
        assert edit_alias(db_conn, alias, "guitar", "exact") is False
        assert edit_alias(db_conn, alias, "Thai Food", "prefix") is True
        assert get_canonical_tags_for_video(db_conn, "aaaaaaaaaa1") == ["a"]


class TestMergeTags:
    # Videos 1 and 3 carry the YouTube tag 'guitar'; 2 and 4 carry 'thai food'.

    @pytest.fixture
    def pair(self, db_conn):
        return create_canonical_tag(db_conn, "guitar"), create_canonical_tag(db_conn, "strings")

    def _on(self, conn, n):
        return get_canonical_tags_for_video(conn, f"aaaaaaaaaa{n}")

    def test_the_target_takes_over_the_sources_includes_and_name(self, db_conn, pair):
        source, target = pair
        add_alias(db_conn, source, "thai food")
        merge_tags(db_conn, source, target)
        assert [self._on(db_conn, n) for n in (1, 2, 3, 4)] == [["strings"]] * 4
        assert [t["name"] for t in get_canonical_tags(db_conn)] == ["strings"]
        assert get_tags_for_video(db_conn, "aaaaaaaaaa1") == ["guitar"]

    def test_a_third_tag_that_includes_the_sources_name_keeps_it(self, db_conn, pair):
        """Two Tags can include one YouTube tag when the includes differ in case. Merging
        must not take the third Tag off videos without saying so."""
        source, target = pair
        add_alias(db_conn, target, "guitar")
        third = create_canonical_tag(db_conn, "third")
        db_conn.execute("INSERT INTO tag_aliases (pattern, canonical_tag_id) VALUES ('Guitar', ?)", (third,))
        merge_tags(db_conn, source, target)
        assert sorted(self._on(db_conn, 1)) == ["strings", "third"]

    def test_it_refuses_when_only_a_third_tag_includes_the_sources_name(self, db_conn, pair):
        source, target = pair
        add_alias(db_conn, create_canonical_tag(db_conn, "third"), "guitar")
        with pytest.raises(ValueError, match="third"):
            merge_tags(db_conn, source, target)
        assert sorted(self._on(db_conn, 1)) == ["guitar", "third"]

    def test_an_include_both_tags_had_is_left_once(self, db_conn, pair):
        source, target = pair
        add_alias(db_conn, target, "thai food")
        db_conn.execute("INSERT INTO tag_aliases (pattern, canonical_tag_id) VALUES ('Thai Food', ?)", (source,))
        merge_tags(db_conn, source, target)
        patterns = [r[0].lower() for r in db_conn.execute("SELECT pattern FROM tag_aliases")]
        assert sorted(patterns) == ["guitar", "thai food"]

    def test_hand_edits_move(self, db_conn, pair):
        source, target = pair
        remove_video_tag(db_conn, "aaaaaaaaaa1", source)
        add_video_tag(db_conn, "aaaaaaaaaa2", source)
        merge_tags(db_conn, source, target)
        assert self._on(db_conn, 1) == []
        assert self._on(db_conn, 2) == ["strings"]

    def test_the_targets_own_edit_wins(self, db_conn, pair):
        source, target = pair
        add_alias(db_conn, target, "thai food")
        add_video_tag(db_conn, "aaaaaaaaaa2", source)
        remove_video_tag(db_conn, "aaaaaaaaaa2", target)
        merge_tags(db_conn, source, target)
        assert self._on(db_conn, 2) == []

    def test_removing_the_source_by_hand_does_not_hide_a_target_already_shown(self, db_conn, pair):
        source, target = pair
        db_conn.execute("INSERT INTO tags (name) VALUES ('banjo')")
        link_youtube_tag(db_conn, "aaaaaaaaaa1", "banjo")
        add_alias(db_conn, target, "banjo")
        remove_video_tag(db_conn, "aaaaaaaaaa1", source)
        assert self._on(db_conn, 1) == ["strings"]
        merge_tags(db_conn, source, target)
        assert self._on(db_conn, 1) == ["strings"]

    @pytest.mark.parametrize("target_group, expected", [(None, "Music"), ("Other", "Other")])
    def test_the_group_passes_only_to_an_ungrouped_target(self, db_conn, pair, target_group, expected):
        source, target = pair
        add_canonical_to_group(db_conn, create_tag_group(db_conn, "Music"), source)
        if target_group:
            add_canonical_to_group(db_conn, create_tag_group(db_conn, target_group), target)
        merge_tags(db_conn, source, target)
        assert [g["name"] for g in get_tag_groups(db_conn) if g["members"]] == [expected]

    def test_refuses_itself_and_anything_that_is_not_a_tag(self, db_conn, pair):
        source, _ = pair
        for bad in (source, 2, 999):  # 2 is the YouTube tag 'thai food'
            with pytest.raises(ValueError):
                merge_tags(db_conn, source, bad)
        assert len(get_canonical_tags(db_conn)) == 2

    def test_a_failure_part_way_changes_nothing(self, db_conn, pair):
        source, target = pair
        add_alias(db_conn, source, "thai food")
        db_conn.execute("""CREATE TRIGGER boom BEFORE UPDATE OF is_canonical ON tags
                           BEGIN SELECT RAISE(ABORT, 'boom'); END""")
        with pytest.raises(sqlite3.IntegrityError):
            merge_tags(db_conn, source, target)
        assert self._on(db_conn, 2) == ["guitar"]
        assert self._on(db_conn, 1) == ["guitar"]


def test_collapsing_case_variants_keeps_hand_edits(db_conn):
    winner = create_canonical_tag(db_conn, "folk")
    loser = db_conn.execute("INSERT INTO tags (name, is_canonical) VALUES ('Folk', 1)").lastrowid
    add_video_tag(db_conn, "aaaaaaaaaa2", loser)
    collapse_case_variants(db_conn)
    assert get_canonical_tags_for_video(db_conn, "aaaaaaaaaa2") == ["folk"]
    assert winner == db_conn.execute("SELECT id FROM tags WHERE name = 'folk'").fetchone()[0]
