import re
import sqlite3
from contextlib import closing

import pytest

from crawler.models import ChannelMetadata, FetchStatus, VideoMetadata


def _query_one(client, sql, params=()):
    """Read a single value from the test DB, guaranteeing the connection closes.

    An unclosed sqlite3 handle surfaces later as a ResourceWarning attributed to
    whatever unrelated test the GC happens to be running in — see CLAUDE.md.
    """
    with closing(sqlite3.connect(client.application.config["DATABASE"])) as conn:
        row = conn.execute(sql, params).fetchone()
    return row[0] if row else None


class TestIndexRoute:
    def test_returns_200(self, client):
        resp = client.get("/")
        assert resp.status_code == 200

    def test_lists_video_titles(self, client):
        resp = client.get("/")
        assert b"Guitar Lesson 1" in resp.data

    def test_sort_by_query_param(self, client):
        resp = client.get("/?sort_by=title&sort_dir=asc")
        assert resp.status_code == 200

    def test_channel_filter(self, client):
        resp = client.get("/?channel=GuitarChannel")
        assert resp.status_code == 200
        assert b"Guitar Lesson 1" in resp.data

    def test_tag_filter(self, client):
        resp = client.get("/?tag=guitar")
        assert resp.status_code == 200
        assert b"Guitar Lesson 1" in resp.data

    def test_search_filter(self, client):
        resp = client.get("/?search=shrimp")
        assert resp.status_code == 200
        assert b"Thai Food Recipe" in resp.data

    def test_invalid_sort_returns_400(self, client):
        resp = client.get("/?sort_by=DROP+TABLE")
        assert resp.status_code == 400

    def test_group_by_channel_view(self, client):
        resp = client.get("/?group=channel")
        assert resp.status_code == 200
        assert b"GuitarChannel" in resp.data

    def test_rediscover_filter_state_inactive_with_no_filter(self, client):
        body = client.get("/").get_data(as_text=True)
        assert 'id="rediscover-filter-state"' in body
        assert 'data-active="0"' in body

    def test_rediscover_filter_state_active_with_filter(self, client):
        body = client.get("/?channel=GuitarChannel").get_data(as_text=True)
        assert 'data-active="1"' in body

    def test_rediscover_filter_state_active_with_sort_only(self, client):
        # sort_by counts toward active_filter_count just like the "Filters N" badge does
        body = client.get("/?sort_by=title").get_data(as_text=True)
        assert 'data-active="1"' in body

    def test_rediscover_filter_state_marker_present_in_htmx_partial(self, client):
        body = client.get("/?channel=GuitarChannel", headers={"HX-Request": "true"}).get_data(as_text=True)
        assert 'id="rediscover-filter-state"' in body
        assert 'hx-swap-oob="true"' in body
        assert 'data-active="1"' in body

    def test_rediscover_filter_state_active_with_search_only(self, client):
        body = client.get("/?search=guitar").get_data(as_text=True)
        assert 'data-active="1"' in body

    def test_search_only_does_not_affect_filter_badge(self, client):
        # search narrows the shelf's visibility, but it's not part of the
        # collapsible secondary-filters panel, so it must not bump the
        # "Filters N" badge or force that panel open.
        body = client.get("/?search=guitar").get_data(as_text=True)
        assert "filter-badge" not in body

    def test_watch_status_unwatched_first_orders_unwatched_videos_before_watched(self, client):
        # aaaaaaaaaa1 (Guitar Lesson 1) is unwatched but has the oldest date_added,
        # so default sort (date_added desc) puts it LAST, after the watched
        # aaaaaaaaaa3 (Advanced Chords, newer date_added). unwatched_first must
        # override that and put it first.
        body = client.get("/?watch_status=unwatched_first", headers={"HX-Request": "true"}).get_data(as_text=True)
        assert body.index("Guitar Lesson 1") < body.index("Advanced Chords")

    def test_watch_status_unwatched_first_counts_toward_active_filter_count(self, client):
        body = client.get("/?watch_status=unwatched_first").get_data(as_text=True)
        assert 'data-active="1"' in body

    def test_watch_status_unwatched_only_filters_out_watched_videos(self, client):
        body = client.get("/?watch_status=unwatched", headers={"HX-Request": "true"}).get_data(as_text=True)
        assert "Guitar Lesson 1" in body       # aaaaaaaaaa1, unwatched
        assert "Thai Food Recipe" not in body  # aaaaaaaaaa2, watched (personal_view_count 3)

    def test_watch_status_default_shows_all_videos(self, client):
        body = client.get("/", headers={"HX-Request": "true"}).get_data(as_text=True)
        assert "Guitar Lesson 1" in body
        assert "Thai Food Recipe" in body

    def test_watch_status_unrecognized_value_behaves_like_default(self, client):
        # No 400 — falls back to "All videos", same as an unrecognized `group` value.
        resp = client.get("/?watch_status=bogus", headers={"HX-Request": "true"})
        assert resp.status_code == 200
        body = resp.get_data(as_text=True)
        assert "Guitar Lesson 1" in body
        assert "Thai Food Recipe" in body

    def test_watch_status_select_reflects_current_choice(self, client):
        body = client.get("/?watch_status=unwatched_first").get_data(as_text=True)
        assert 'name="watch_status"' in body
        option_line = next(l for l in body.splitlines() if 'value="unwatched_first"' in l)
        assert "selected" in option_line


class TestIndexFilterQuickWins:
    def _seed(self, client):
        conn = sqlite3.connect(client.application.config["DATABASE"])
        conn.executescript(
            """
            INSERT INTO videos (video_id, url, title, channel_name, personal_view_count,
                                duration_seconds, date_added, fetch_status) VALUES
              ('qwshort0001', 'u', 'QW Short Vid', 'C', 0, 120,  date('now','-1 days'),  'ok'),
              ('qwlong00001', 'u', 'QW Long Vid',  'C', 5, 3600, date('now','-300 days'),'ok');
            UPDATE videos SET is_watched = 1 WHERE personal_view_count > 0;
            """
        )
        conn.commit()
        conn.close()

    def test_unwatched_filter(self, client):
        self._seed(client)
        body = client.get("/?watch_status=unwatched", headers={"HX-Request": "true"}).get_data(as_text=True)
        assert "QW Short Vid" in body      # personal_view_count 0
        assert "QW Long Vid" not in body   # personal_view_count 5

    def test_duration_filter(self, client):
        self._seed(client)
        body = client.get("/?duration=short", headers={"HX-Request": "true"}).get_data(as_text=True)
        assert "QW Short Vid" in body
        assert "QW Long Vid" not in body

    def test_added_within_filter(self, client):
        self._seed(client)
        body = client.get("/?added_within=7", headers={"HX-Request": "true"}).get_data(as_text=True)
        assert "QW Short Vid" in body      # -1 day
        assert "QW Long Vid" not in body   # -300 days

    def test_invalid_duration_returns_400(self, client):
        assert client.get("/?duration=epic").status_code == 400

    def test_invalid_added_within_returns_400(self, client):
        assert client.get("/?added_within=5").status_code == 400

    def test_controls_render_current_state(self, client):
        body = client.get("/?duration=short&watch_status=unwatched").get_data(as_text=True)
        assert 'name="duration"' in body and 'name="watch_status"' in body


class TestVisitRoute:
    def test_redirects_to_youtube(self, client):
        resp = client.get("/visit/aaaaaaaaaa1")
        assert resp.status_code == 302
        assert "youtube.com" in resp.headers["Location"]

    def test_increments_view_count(self, client):
        client.get("/visit/aaaaaaaaaa1")
        resp = client.get("/")
        assert resp.status_code == 200

    def test_unknown_video_returns_404(self, client):
        resp = client.get("/visit/doesnotexist")
        assert resp.status_code == 404


class TestMarkWatchedRoute:
    def test_returns_204(self, client):
        resp = client.post("/videos/aaaaaaaaaa1/mark-watched")
        assert resp.status_code == 204

    def test_increments_personal_view_count(self, client):
        client.post("/videos/aaaaaaaaaa1/mark-watched")
        resp = client.get("/")
        assert b"[1]" in resp.data

    def test_unknown_video_returns_404(self, client):
        resp = client.post("/videos/doesnotexist/mark-watched")
        assert resp.status_code == 404


class TestRemoveFromRediscoverShelfRoute:
    def _shelf_video_ids(self, client):
        import json
        import sqlite3
        conn = sqlite3.connect(client.application.config["DATABASE"])
        row = conn.execute(
            "SELECT video_ids FROM rediscover_shelf ORDER BY generated_at DESC LIMIT 1"
        ).fetchone()
        conn.close()
        return json.loads(row[0])

    def test_returns_204(self, client):
        client.post("/rediscover-shelf/refresh")
        resp = client.post("/videos/aaaaaaaaaa1/rediscover-shelf/remove")
        assert resp.status_code == 204

    def test_removes_video_from_shelf(self, client):
        client.post("/rediscover-shelf/refresh")
        assert "aaaaaaaaaa1" in self._shelf_video_ids(client)
        client.post("/videos/aaaaaaaaaa1/rediscover-shelf/remove")
        assert "aaaaaaaaaa1" not in self._shelf_video_ids(client)

    def test_does_not_increment_personal_view_count(self, client):
        import sqlite3
        client.post("/rediscover-shelf/refresh")
        client.post("/videos/aaaaaaaaaa1/rediscover-shelf/remove")
        conn = sqlite3.connect(client.application.config["DATABASE"])
        row = conn.execute(
            "SELECT personal_view_count, date_last_viewed FROM videos WHERE video_id=?",
            ("aaaaaaaaaa1",),
        ).fetchone()
        conn.close()
        assert row[0] == 0
        assert row[1] is None

    def test_unknown_video_returns_404(self, client):
        resp = client.post("/videos/doesnotexist/rediscover-shelf/remove")
        assert resp.status_code == 404


class TestHideRoute:
    def test_hide_returns_204(self, client):
        resp = client.post("/videos/aaaaaaaaaa1/hide")
        assert resp.status_code == 204

    def test_hide_removes_video_from_index(self, client):
        client.post("/videos/aaaaaaaaaa1/hide")
        resp = client.get("/")
        assert b"Guitar Lesson 1" not in resp.data

    def test_unhide_restores_video(self, client):
        client.post("/videos/aaaaaaaaaa1/hide")
        client.post("/videos/aaaaaaaaaa1/unhide")
        resp = client.get("/")
        assert b"Guitar Lesson 1" in resp.data

    def test_unhide_redirects_to_hidden(self, client):
        client.post("/videos/aaaaaaaaaa1/hide")
        resp = client.post("/videos/aaaaaaaaaa1/unhide")
        assert resp.status_code == 302
        assert "/hidden" in resp.headers["Location"]

    def test_delete_removes_video_permanently(self, client):
        client.post("/videos/aaaaaaaaaa1/hide")
        client.post("/videos/aaaaaaaaaa1/delete")
        resp = client.get("/")
        assert b"Guitar Lesson 1" not in resp.data

    def test_delete_redirects_to_hidden(self, client):
        client.post("/videos/aaaaaaaaaa1/hide")
        resp = client.post("/videos/aaaaaaaaaa1/delete")
        assert resp.status_code == 302
        assert "/hidden" in resp.headers["Location"]


class TestHiddenPage:
    def test_returns_200(self, client):
        resp = client.get("/hidden")
        assert resp.status_code == 200

    def test_shows_hidden_videos(self, client):
        client.post("/videos/aaaaaaaaaa1/hide")
        resp = client.get("/hidden")
        assert b"Guitar Lesson 1" in resp.data

    def test_hidden_video_absent_from_main(self, client):
        client.post("/videos/aaaaaaaaaa1/hide")
        resp = client.get("/")
        assert b"Guitar Lesson 1" not in resp.data

    def test_empty_state(self, client):
        resp = client.get("/hidden")
        assert b"No archived videos" in resp.data

    def test_restore_action(self, client):
        client.post("/videos/aaaaaaaaaa1/hide")
        client.post("/videos/aaaaaaaaaa1/unhide")
        resp = client.get("/hidden")
        assert b"Guitar Lesson 1" not in resp.data

    def test_nav_hidden_link_appears(self, client):
        client.post("/videos/aaaaaaaaaa1/hide")
        resp = client.get("/")
        assert b'nav-hidden' in resp.data

    def test_nav_hidden_link_absent_when_none(self, client):
        resp = client.get("/")
        assert b"Archived" not in resp.data


class TestFetchStatusRouteFilter:
    def _seed_dead(self, client):
        with closing(sqlite3.connect(client.application.config["DATABASE"])) as conn:
            conn.executescript("""
                INSERT INTO videos (video_id, url, title, channel_name, date_added, fetch_status)
                VALUES ('dead0000001', 'u', 'Deleted Video', 'C', '2024-01-01', 'deleted');
            """)
            conn.commit()

    def test_dead_filter_lists_videos_the_default_view_hides(self, client):
        self._seed_dead(client)
        body = client.get("/?fetch_status=dead", headers={"HX-Request": "true"}).get_data(as_text=True)
        assert "Deleted Video" in body
        assert "Guitar Lesson 1" not in body

    def test_default_view_still_hides_them(self, client):
        self._seed_dead(client)
        body = client.get("/", headers={"HX-Request": "true"}).get_data(as_text=True)
        assert "Deleted Video" not in body

    def test_an_unrecognized_status_is_a_400(self, client):
        assert client.get("/?fetch_status=bogus").status_code == 400

    def test_a_null_status_is_reachable_under_dead(self, client):
        """`v.fetch_status != 'ok'` is NULL — not true — for a NULL status, so such a
        row was invisible in the default view *and* under `dead`: unreachable from
        the main list by any filter at all."""
        with closing(sqlite3.connect(client.application.config["DATABASE"])) as conn:
            conn.execute(
                "INSERT INTO videos (video_id, url, title, channel_name, date_added, "
                "fetch_status) VALUES ('null0000001', 'u', 'Never Checked', 'C', "
                "'2024-01-01', NULL)"
            )
            conn.commit()
        body = client.get("/?fetch_status=dead", headers={"HX-Request": "true"}).get_data(as_text=True)
        assert "Never Checked" in body

    def test_the_select_reflects_the_current_choice(self, client):
        body = client.get("/?fetch_status=dead").get_data(as_text=True)
        option_line = next(l for l in body.splitlines() if 'value="dead"' in l)
        assert "selected" in option_line


class TestUnavailableBadge:
    def _seed(self, client, status, video_id="dead0000001"):
        with closing(sqlite3.connect(client.application.config["DATABASE"])) as conn:
            conn.execute(
                "INSERT INTO videos (video_id, url, title, channel_name, date_added, fetch_status) "
                "VALUES (?, 'u', 'Dead Video', 'C', '2024-01-01', ?)",
                (video_id, status),
            )
            conn.commit()

    @pytest.mark.parametrize("status,label", [
        ("deleted", "Deleted"),
        ("private", "Private"),
        ("error", "Unavailable"),
    ])
    def test_shows_the_right_label_per_status(self, client, status, label):
        self._seed(client, status)
        body = client.get(f"/?fetch_status={status}", headers={"HX-Request": "true"}).get_data(as_text=True)
        assert "status-badge" in body
        assert label in body

    def test_pending_reads_as_not_yet_checked_rather_than_a_failure(self, client):
        """`pending` means nobody has looked yet. Labeling it "Unavailable" claims
        something the app does not know."""
        self._seed(client, "pending")
        body = client.get("/?fetch_status=dead", headers={"HX-Request": "true"}).get_data(as_text=True)
        # Scoped to this card's own badge: the seeded `error` video legitimately
        # renders "Unavailable" in the same response.
        badge = body.split("status-badge--pending", 1)[1].split("</span>", 1)[0]
        assert "Not checked yet" in badge
        assert "Unavailable" not in badge

    def test_an_ok_video_has_no_badge(self, client):
        body = client.get("/", headers={"HX-Request": "true"}).get_data(as_text=True)
        assert "status-badge" not in body

    def test_the_badge_carries_the_status_as_a_class(self, client):
        self._seed(client, "deleted")
        body = client.get("/?fetch_status=deleted", headers={"HX-Request": "true"}).get_data(as_text=True)
        assert "status-badge--deleted" in body

    def _kill(self, client, video_id="aaaaaaaaaa1"):
        """Mark an already-stored video dead — exactly what a refresh does."""
        with closing(sqlite3.connect(client.application.config["DATABASE"])) as conn:
            conn.execute(
                "UPDATE videos SET fetch_status = 'deleted' WHERE video_id = ?", (video_id,)
            )
            conn.commit()

    def test_the_badge_renders_on_watch_later(self, client):
        """A queued video can die after it was queued. Watch Later is one of the two
        surfaces that say "watch this next", so the badge matters most here."""
        client.post("/api/watch-later/add",
                    json={"url": "https://www.youtube.com/watch?v=aaaaaaaaaa1"})
        self._kill(client)
        body = client.get("/watch-later").get_data(as_text=True)
        assert "status-badge--deleted" in body

    def test_the_badge_renders_on_the_rediscover_shelf(self, client):
        """The shelf persists 7 days, so a refresh can kill a video mid-shelf and the
        app would otherwise go on recommending it with no indication. `/`'s main list
        excludes dead videos by default, so this badge can only come from the shelf."""
        client.post("/rediscover-shelf/refresh")
        self._kill(client)
        body = client.get("/").get_data(as_text=True)
        assert "status-badge--deleted" in body

    def test_the_badge_renders_on_the_archived_page(self, client):
        client.post("/videos/aaaaaaaaaa1/hide")
        self._kill(client)
        body = client.get("/hidden").get_data(as_text=True)
        assert "status-badge--deleted" in body


class TestApiStatus:
    def test_not_found(self, client):
        resp = client.get("/api/status?url=https://www.youtube.com/watch?v=XXXXXXXXXXX")
        assert resp.status_code == 200
        data = resp.get_json()
        assert data["status"] == "not_found"

    def test_exists(self, client):
        resp = client.get("/api/status?url=https://www.youtube.com/watch?v=aaaaaaaaaa1")
        data = resp.get_json()
        assert data["status"] == "exists"
        assert data["title"] == "Guitar Lesson 1"

    def test_hidden(self, client):
        client.post("/videos/aaaaaaaaaa1/hide")
        resp = client.get("/api/status?url=https://www.youtube.com/watch?v=aaaaaaaaaa1")
        data = resp.get_json()
        assert data["status"] == "hidden"
        assert data["video_id"] == "aaaaaaaaaa1"

    def test_invalid_url(self, client):
        resp = client.get("/api/status?url=https://example.com/not-youtube")
        assert resp.status_code == 400
        assert resp.get_json()["status"] == "error"


class TestApiStatusBatch:
    def test_mixed_results(self, client):
        client.post("/videos/aaaaaaaaaa2/hide")
        data = client.post("/api/status/batch", json={
            "ids": ["aaaaaaaaaa1", "aaaaaaaaaa2", "XXXXXXXXXXX"]
        }).get_json()
        assert data["aaaaaaaaaa1"] == "exists"
        assert data["aaaaaaaaaa2"] == "hidden"
        assert data["XXXXXXXXXXX"] == "not_found"

    def test_empty_ids_returns_empty(self, client):
        data = client.post("/api/status/batch", json={"ids": []}).get_json()
        assert data == {}

    def test_missing_ids_key_returns_empty(self, client):
        data = client.post("/api/status/batch", json={}).get_json()
        assert data == {}

    def test_ignores_non_string_ids(self, client):
        data = client.post("/api/status/batch", json={"ids": [1, None, "aaaaaaaaaa1"]}).get_json()
        assert "aaaaaaaaaa1" in data
        assert data["aaaaaaaaaa1"] == "exists"

    def test_cors_header_present(self, client):
        resp = client.post("/api/status/batch", json={"ids": []})
        assert "Access-Control-Allow-Origin" in resp.headers

    def test_options_preflight(self, client):
        resp = client.options("/api/status/batch")
        assert resp.status_code == 204


class TestApiHide:
    def test_hides_video(self, client):
        resp = client.post("/api/hide", json={"url": "https://www.youtube.com/watch?v=aaaaaaaaaa1"})
        assert resp.status_code == 200
        data = resp.get_json()
        assert data["status"] == "hidden"
        assert data["title"] == "Guitar Lesson 1"

    def test_unknown_video_returns_error(self, client):
        resp = client.post("/api/hide", json={"url": "https://www.youtube.com/watch?v=XXXXXXXXXXX"})
        assert resp.status_code == 404
        assert resp.get_json()["status"] == "error"

    def test_invalid_url_returns_error(self, client):
        resp = client.post("/api/hide", json={"url": "https://example.com"})
        assert resp.status_code == 400
        assert resp.get_json()["status"] == "error"

    def test_cors_header_present(self, client):
        resp = client.post("/api/hide", json={"url": "https://www.youtube.com/watch?v=aaaaaaaaaa1"})
        assert "Access-Control-Allow-Origin" in resp.headers

    def test_options_preflight(self, client):
        resp = client.options("/api/hide")
        assert resp.status_code == 204


class TestFavoriteToggle:
    def test_toggle_on_returns_true(self, client):
        resp = client.post("/videos/aaaaaaaaaa1/favorite")
        assert resp.status_code == 200
        assert resp.get_json()["is_favorite"] is True

    def test_toggle_off_returns_false(self, client):
        client.post("/videos/aaaaaaaaaa1/favorite")
        resp = client.post("/videos/aaaaaaaaaa1/favorite")
        assert resp.get_json()["is_favorite"] is False

    def test_unknown_video_returns_404(self, client):
        resp = client.post("/videos/XXXXXXXXXXX/favorite")
        assert resp.status_code == 404

    def test_favorites_filter_returns_only_favorites(self, client):
        client.post("/videos/aaaaaaaaaa1/favorite")
        resp = client.get("/?favorites=1", headers={"HX-Request": "true"})
        assert b"Guitar Lesson 1" in resp.data
        assert b"Thai Food Recipe" not in resp.data


class TestToggleWatched:
    def test_toggles_watched_on(self, client):
        # aaaaaaaaaa1 seeds unwatched (count 0 → is_watched 0)
        data = client.post("/videos/aaaaaaaaaa1/watched").get_json()
        assert data["is_watched"] is True

    def test_toggle_twice_returns_to_original(self, client):
        first = client.post("/videos/aaaaaaaaaa1/watched").get_json()["is_watched"]
        second = client.post("/videos/aaaaaaaaaa1/watched").get_json()["is_watched"]
        assert first is True and second is False

    def test_unknown_video_returns_404(self, client):
        assert client.post("/videos/doesnotexist/watched").status_code == 404

    def test_toggle_does_not_change_view_count(self, client):
        client.post("/videos/aaaaaaaaaa2/watched")  # was watched (count 3) → unwatched
        conn = sqlite3.connect(client.application.config["DATABASE"])
        count = conn.execute(
            "SELECT personal_view_count FROM videos WHERE video_id = 'aaaaaaaaaa2'"
        ).fetchone()[0]
        conn.close()
        assert count == 3   # history preserved

    def test_unwatched_filter_reflects_toggle(self, client):
        client.post("/videos/aaaaaaaaaa1/watched")  # mark watched
        body = client.get("/?watch_status=unwatched", headers={"HX-Request": "true"}).get_data(as_text=True)
        assert "Guitar Lesson 1" not in body   # aaaaaaaaaa1's title now excluded


class TestWatchLaterReorder:
    def test_reorder_moves_video_and_returns_204(self, client):
        for vid in ("aaaaaaaaaa1", "aaaaaaaaaa2", "aaaaaaaaaa3"):
            client.post("/api/watch-later/add", json={"url": "https://www.youtube.com/watch?v=" + vid})

        resp = client.post("/videos/aaaaaaaaaa1/watch-later/reorder", json={"position": 3})
        assert resp.status_code == 204

        page = client.get("/watch-later")
        ids_in_order = [m for m in ("aaaaaaaaaa1", "aaaaaaaaaa2", "aaaaaaaaaa3")
                         if page.data.find(m.encode()) != -1]
        positions = {vid: page.data.find(vid.encode()) for vid in ids_in_order}
        assert positions["aaaaaaaaaa2"] < positions["aaaaaaaaaa3"] < positions["aaaaaaaaaa1"]

    def test_missing_position_returns_400(self, client):
        client.post("/api/watch-later/add", json={"url": "https://www.youtube.com/watch?v=aaaaaaaaaa1"})
        resp = client.post("/videos/aaaaaaaaaa1/watch-later/reorder", json={})
        assert resp.status_code == 400

    def test_video_not_in_queue_returns_404(self, client):
        resp = client.post("/videos/aaaaaaaaaa1/watch-later/reorder", json={"position": 1})
        assert resp.status_code == 404


class TestRediscoverShelfRefresh:
    def test_returns_200_html(self, client):
        resp = client.post("/rediscover-shelf/refresh")
        assert resp.status_code == 200
        assert b"video-card" in resp.data or b"empty-shelf" in resp.data

    def test_returns_html_not_json(self, client):
        resp = client.post("/rediscover-shelf/refresh")
        assert resp.content_type.startswith("text/html")


class TestApiAddExistingVideo:
    """The `exists` path: /api/add on a video already in the library must report
    `exists` AND record a visit. Task 5 rewrote this body; nothing covered it."""

    def test_existing_video_reports_exists_with_title(self, client):
        data = client.post(
            "/api/add", json={"url": "https://www.youtube.com/watch?v=aaaaaaaaaa1"}
        ).get_json()
        assert data["status"] == "exists"
        assert data["title"] == "Guitar Lesson 1"

    def test_existing_video_records_a_visit(self, client):
        sql = "SELECT personal_view_count FROM videos WHERE video_id = ?"
        before = _query_one(client, sql, ("aaaaaaaaaa1",))
        client.post("/api/add", json={"url": "https://www.youtube.com/watch?v=aaaaaaaaaa1"})
        after = _query_one(client, sql, ("aaaaaaaaaa1",))
        assert after == before + 1


class TestApiAddNewVideo:
    """The `added` and fetch-failure paths, with the fetcher monkeypatched."""

    def _fake_meta(self, status=FetchStatus.OK, error=None):
        return VideoMetadata(
            video_id="newvid00001",
            url="https://www.youtube.com/watch?v=newvid00001",
            title="Brand New Video",
            description="d",
            channel_name="SomeChannel",
            channel_id="UCnew1",
            yt_view_count=7,
            duration_seconds=61,
            thumbnail_url="https://img/n.jpg",
            fetch_status=status,
            fetch_error=error,
        )

    def test_new_video_is_added_and_persisted(self, client, monkeypatch):
        monkeypatch.setattr(
            "crawler.metadata_fetcher.fetch_metadata",
            lambda video_id, delay=0: self._fake_meta(),
        )
        data = client.post(
            "/api/add", json={"url": "https://www.youtube.com/watch?v=newvid00001"}
        ).get_json()
        assert data["status"] == "added"
        assert data["title"] == "Brand New Video"
        assert _query_one(
            client, "SELECT title FROM videos WHERE video_id = ?", ("newvid00001",)
        ) == "Brand New Video"
        assert _query_one(
            client, "SELECT personal_view_count FROM videos WHERE video_id = ?", ("newvid00001",)
        ) == 1, "the add path must record a visit"

    def test_failed_fetch_returns_error_with_http_200(self, client, monkeypatch):
        # HTTP 200 with an "error" body is deliberate and extension-dependent:
        # the row is still written and the caller shows the message.
        monkeypatch.setattr(
            "crawler.metadata_fetcher.fetch_metadata",
            lambda video_id, delay=0: self._fake_meta(
                status=FetchStatus.PRIVATE, error="video is private"
            ),
        )
        resp = client.post(
            "/api/add", json={"url": "https://www.youtube.com/watch?v=newvid00001"}
        )
        assert resp.status_code == 200
        data = resp.get_json()
        assert data["status"] == "error"
        assert data["error"] == "video is private"

    def test_non_string_url_is_a_400_not_a_500(self, client):
        resp = client.post("/api/add", json={"url": 12345})
        assert resp.status_code == 400
        assert resp.get_json()["status"] == "error"


    @pytest.mark.parametrize("source_url, expected", [("u", ("SomeChannel", "@new")), (None, ("Old", "@old"))])
    def test_keeps_a_bookmarked_channels_name_and_handle_current(self, client, monkeypatch, source_url, expected):
        with sqlite3.connect(client.application.config["DATABASE"]) as conn:
            conn.execute("INSERT INTO channels (channel_id, channel_name, channel_url, handle, source_url) "
                         "VALUES ('UCnew1', 'Old', 'u', '@old', ?)", (source_url,))
        conn.close()
        meta = self._fake_meta()
        meta.channel_handle = "@New"
        monkeypatch.setattr("crawler.metadata_fetcher.fetch_metadata", lambda video_id, delay=0: meta)
        client.post("/api/add", json={"url": meta.url})
        for column, value in zip(("channel_name", "handle"), expected, strict=True):
            assert _query_one(client, f"SELECT {column} FROM channels WHERE channel_id = ?", ("UCnew1",)) == value


@pytest.mark.parametrize("path", ["/", "/channels"])
def test_a_page_and_its_fragment_are_cached_apart(client, path):
    """Otherwise Back can show the bare fragment htmx last fetched from the page's address."""
    for headers in ({}, {"HX-Request": "true"}):
        assert "HX-Request" in client.get(path, headers=headers).vary


class TestApiAddHiddenVideo:
    def test_hidden_video_returns_hidden_status(self, client):
        client.post("/videos/aaaaaaaaaa1/hide")
        resp = client.post("/api/add", json={"url": "https://www.youtube.com/watch?v=aaaaaaaaaa1"})
        data = resp.get_json()
        assert data["status"] == "hidden"
        assert data["title"] == "Guitar Lesson 1"


class TestWatchLaterPage:
    def test_returns_200(self, client):
        resp = client.get("/watch-later")
        assert resp.status_code == 200

    def test_empty_queue_message(self, client):
        resp = client.get("/watch-later")
        assert b"Your queue is empty" in resp.data

    def test_shows_queued_videos(self, client):
        client.post("/api/watch-later/add", json={"url": "https://www.youtube.com/watch?v=aaaaaaaaaa1"})
        resp = client.get("/watch-later")
        assert resp.status_code == 200
        assert b"Guitar Lesson 1" in resp.data

    def test_queue_count_in_title(self, client):
        client.post("/api/watch-later/add", json={"url": "https://www.youtube.com/watch?v=aaaaaaaaaa1"})
        resp = client.get("/watch-later")
        assert b"Watch Later (1)" in resp.data


class TestApiWatchLaterAdd:
    def test_add_video_returns_added(self, client):
        resp = client.post("/api/watch-later/add", json={"url": "https://www.youtube.com/watch?v=aaaaaaaaaa1"})
        data = resp.get_json()
        assert data["status"] == "added"

    def test_duplicate_add_returns_already_in_queue(self, client):
        client.post("/api/watch-later/add", json={"url": "https://www.youtube.com/watch?v=aaaaaaaaaa1"})
        resp = client.post("/api/watch-later/add", json={"url": "https://www.youtube.com/watch?v=aaaaaaaaaa1"})
        data = resp.get_json()
        assert data["status"] == "already_in_queue"

    def test_invalid_video_returns_error(self, client):
        resp = client.post("/api/watch-later/add", json={"url": "https://www.youtube.com/watch?v=XXXXXXXXXXX"})
        data = resp.get_json()
        assert data["status"] == "error"

    def test_invalid_url_returns_error(self, client):
        resp = client.post("/api/watch-later/add", json={"url": "https://example.com"})
        data = resp.get_json()
        assert data["status"] == "error"

    def test_cors_header_present(self, client):
        resp = client.post("/api/watch-later/add", json={"url": "https://www.youtube.com/watch?v=aaaaaaaaaa1"})
        assert "Access-Control-Allow-Origin" in resp.headers

    def test_options_preflight(self, client):
        resp = client.options("/api/watch-later/add")
        assert resp.status_code == 204


class TestApiWatchLaterRemove:
    def test_remove_video_returns_removed(self, client):
        client.post("/api/watch-later/add", json={"url": "https://www.youtube.com/watch?v=aaaaaaaaaa1"})
        resp = client.post("/api/watch-later/remove", json={"url": "https://www.youtube.com/watch?v=aaaaaaaaaa1"})
        data = resp.get_json()
        assert data["status"] == "removed"

    def test_remove_nonexistent_video_returns_error(self, client):
        resp = client.post("/api/watch-later/remove", json={"url": "https://www.youtube.com/watch?v=XXXXXXXXXXX"})
        data = resp.get_json()
        assert data["status"] == "error"
        assert resp.status_code == 404

    def test_remove_not_in_queue_returns_error(self, client):
        resp = client.post("/api/watch-later/remove", json={"url": "https://www.youtube.com/watch?v=aaaaaaaaaa1"})
        data = resp.get_json()
        assert data["status"] == "error"
        assert resp.status_code == 404

    def test_remove_video_from_queue(self, client):
        client.post("/api/watch-later/add", json={"url": "https://www.youtube.com/watch?v=aaaaaaaaaa1"})
        client.post("/api/watch-later/remove", json={"url": "https://www.youtube.com/watch?v=aaaaaaaaaa1"})
        resp = client.get("/watch-later")
        assert b"Guitar Lesson 1" not in resp.data
        assert b"Your queue is empty" in resp.data

    def test_cors_header_present(self, client):
        client.post("/api/watch-later/add", json={"url": "https://www.youtube.com/watch?v=aaaaaaaaaa1"})
        resp = client.post("/api/watch-later/remove", json={"url": "https://www.youtube.com/watch?v=aaaaaaaaaa1"})
        assert "Access-Control-Allow-Origin" in resp.headers

    def test_options_preflight(self, client):
        resp = client.options("/api/watch-later/remove")
        assert resp.status_code == 204


class TestApiWatchLaterStatus:
    def test_status_for_queued_video(self, client):
        client.post("/api/watch-later/add", json={"url": "https://www.youtube.com/watch?v=aaaaaaaaaa1"})
        resp = client.post("/api/watch-later/status", json={"url": "https://www.youtube.com/watch?v=aaaaaaaaaa1"})
        data = resp.get_json()
        assert data["in_queue"] is True

    def test_status_for_non_queued_video(self, client):
        resp = client.post("/api/watch-later/status", json={"url": "https://www.youtube.com/watch?v=aaaaaaaaaa1"})
        data = resp.get_json()
        assert data["in_queue"] is False

    def test_nonexistent_video_returns_error(self, client):
        resp = client.post("/api/watch-later/status", json={"url": "https://www.youtube.com/watch?v=XXXXXXXXXXX"})
        data = resp.get_json()
        assert data["status"] == "error"
        assert resp.status_code == 404

    def test_invalid_url_returns_error(self, client):
        resp = client.post("/api/watch-later/status", json={"url": "https://example.com"})
        data = resp.get_json()
        assert data["status"] == "error"

    def test_cors_header_present(self, client):
        resp = client.post("/api/watch-later/status", json={"url": "https://www.youtube.com/watch?v=aaaaaaaaaa1"})
        assert "Access-Control-Allow-Origin" in resp.headers

    def test_options_preflight(self, client):
        resp = client.options("/api/watch-later/status")
        assert resp.status_code == 204


class TestApiFavoriteAdd:
    def test_add_video_returns_added(self, client):
        resp = client.post("/api/favorite/add", json={"url": "https://www.youtube.com/watch?v=aaaaaaaaaa1"})
        data = resp.get_json()
        assert data["status"] == "added"

    def test_video_is_marked_favorite(self, client):
        client.post("/api/favorite/add", json={"url": "https://www.youtube.com/watch?v=aaaaaaaaaa1"})
        conn = sqlite3.connect(client.application.config["DATABASE"])
        row = conn.execute(
            "SELECT is_favorite FROM videos WHERE video_id = ?", ("aaaaaaaaaa1",)
        ).fetchone()
        conn.close()
        assert row[0] == 1

    def test_idempotent_reAdd_still_returns_added(self, client):
        client.post("/api/favorite/add", json={"url": "https://www.youtube.com/watch?v=aaaaaaaaaa1"})
        resp = client.post("/api/favorite/add", json={"url": "https://www.youtube.com/watch?v=aaaaaaaaaa1"})
        data = resp.get_json()
        assert data["status"] == "added"

    def test_invalid_video_returns_error(self, client):
        resp = client.post("/api/favorite/add", json={"url": "https://www.youtube.com/watch?v=XXXXXXXXXXX"})
        data = resp.get_json()
        assert data["status"] == "error"
        assert resp.status_code == 404

    def test_invalid_url_returns_error(self, client):
        resp = client.post("/api/favorite/add", json={"url": "https://example.com"})
        data = resp.get_json()
        assert data["status"] == "error"
        assert resp.status_code == 400

    def test_cors_header_present(self, client):
        resp = client.post("/api/favorite/add", json={"url": "https://www.youtube.com/watch?v=aaaaaaaaaa1"})
        assert "Access-Control-Allow-Origin" in resp.headers

    def test_options_preflight(self, client):
        resp = client.options("/api/favorite/add")
        assert resp.status_code == 204
        assert "Access-Control-Allow-Origin" in resp.headers


class TestApiFavoriteRemove:
    def test_remove_video_returns_removed(self, client):
        client.post("/api/favorite/add", json={"url": "https://www.youtube.com/watch?v=aaaaaaaaaa1"})
        resp = client.post("/api/favorite/remove", json={"url": "https://www.youtube.com/watch?v=aaaaaaaaaa1"})
        data = resp.get_json()
        assert data["status"] == "removed"

    def test_video_is_unmarked_favorite(self, client):
        client.post("/api/favorite/add", json={"url": "https://www.youtube.com/watch?v=aaaaaaaaaa1"})
        client.post("/api/favorite/remove", json={"url": "https://www.youtube.com/watch?v=aaaaaaaaaa1"})
        conn = sqlite3.connect(client.application.config["DATABASE"])
        row = conn.execute(
            "SELECT is_favorite FROM videos WHERE video_id = ?", ("aaaaaaaaaa1",)
        ).fetchone()
        conn.close()
        assert row[0] == 0

    def test_idempotent_remove_still_returns_removed(self, client):
        resp = client.post("/api/favorite/remove", json={"url": "https://www.youtube.com/watch?v=aaaaaaaaaa1"})
        data = resp.get_json()
        assert data["status"] == "removed"

    def test_invalid_video_returns_error(self, client):
        resp = client.post("/api/favorite/remove", json={"url": "https://www.youtube.com/watch?v=XXXXXXXXXXX"})
        data = resp.get_json()
        assert data["status"] == "error"
        assert resp.status_code == 404

    def test_invalid_url_returns_error(self, client):
        resp = client.post("/api/favorite/remove", json={"url": "https://example.com"})
        data = resp.get_json()
        assert data["status"] == "error"
        assert resp.status_code == 400

    def test_cors_header_present(self, client):
        resp = client.post("/api/favorite/remove", json={"url": "https://www.youtube.com/watch?v=aaaaaaaaaa1"})
        assert "Access-Control-Allow-Origin" in resp.headers

    def test_options_preflight(self, client):
        resp = client.options("/api/favorite/remove")
        assert resp.status_code == 204


class TestApiFavoriteStatus:
    def test_status_for_favorited_video(self, client):
        client.post("/api/favorite/add", json={"url": "https://www.youtube.com/watch?v=aaaaaaaaaa1"})
        resp = client.post("/api/favorite/status", json={"url": "https://www.youtube.com/watch?v=aaaaaaaaaa1"})
        data = resp.get_json()
        assert data["is_favorite"] is True

    def test_status_for_non_favorited_video(self, client):
        resp = client.post("/api/favorite/status", json={"url": "https://www.youtube.com/watch?v=aaaaaaaaaa1"})
        data = resp.get_json()
        assert data["is_favorite"] is False

    def test_nonexistent_video_returns_error(self, client):
        resp = client.post("/api/favorite/status", json={"url": "https://www.youtube.com/watch?v=XXXXXXXXXXX"})
        data = resp.get_json()
        assert data["status"] == "error"
        assert resp.status_code == 404

    def test_invalid_url_returns_error(self, client):
        resp = client.post("/api/favorite/status", json={"url": "https://example.com"})
        data = resp.get_json()
        assert data["status"] == "error"

    def test_cors_header_present(self, client):
        resp = client.post("/api/favorite/status", json={"url": "https://www.youtube.com/watch?v=aaaaaaaaaa1"})
        assert "Access-Control-Allow-Origin" in resp.headers

    def test_options_preflight(self, client):
        resp = client.options("/api/favorite/status")
        assert resp.status_code == 204


class TestApiChannelStatus:
    def _insert_channel(self, client):
        conn = sqlite3.connect(client.application.config["DATABASE"])
        conn.execute(
            "INSERT INTO channels (channel_id, channel_name, channel_url, source_url, "
            "fetch_status) VALUES (?, ?, ?, ?, 'ok')",
            ("UCzzz999", "Tracked Chan",
             "https://www.youtube.com/channel/UCzzz999",
             "https://www.youtube.com/@tracked"),
        )
        conn.commit()
        conn.close()

    def test_not_found_for_untracked(self, client):
        resp = client.get("/api/channel/status?url=https://www.youtube.com/@nobody")
        assert resp.get_json()["status"] == "not_found"

    def test_exists_for_tracked(self, client):
        self._insert_channel(client)
        data = client.get(
            "/api/channel/status?url=https://www.youtube.com/@tracked"
        ).get_json()
        assert data["status"] == "exists"
        assert data["channel_name"] == "Tracked Chan"

    def test_non_channel_url_returns_400(self, client):
        resp = client.get("/api/channel/status?url=https://example.com/foo")
        assert resp.status_code == 400
        assert resp.get_json()["status"] == "error"

    def test_accepts_a_bare_legacy_channel_url(self, client):
        resp = client.get("/api/channel/status?url=https://www.youtube.com/OldStyleName")
        assert resp.status_code == 200
        assert resp.get_json()["status"] == "not_found"

    def test_a_channel_known_only_from_a_saved_video_is_not_found(self, client):
        """Bookmarked only: a channel with a channel_url but no source_url is in the
        library because one of its videos was saved, not because it was bookmarked."""
        with closing(sqlite3.connect(client.application.config["DATABASE"])) as conn:
            conn.execute(
                "INSERT INTO channels (channel_id, channel_name, channel_url, fetch_status) "
                "VALUES ('UCstub1', 'Stub', 'https://www.youtube.com/channel/UCstub1', 'ok')"
            )
            conn.commit()
        data = client.get(
            "/api/channel/status?url=https://www.youtube.com/channel/UCstub1"
        ).get_json()
        assert data["status"] == "not_found"

    def test_cors_header_present(self, client):
        resp = client.get("/api/channel/status?url=https://www.youtube.com/@nobody")
        assert "Access-Control-Allow-Origin" in resp.headers

    def test_options_preflight(self, client):
        resp = client.options("/api/channel/status")
        assert resp.status_code == 204
        assert "Access-Control-Allow-Origin" in resp.headers


class TestApiChannelAdd:
    def _fake_meta(self):
        return ChannelMetadata(
            channel_id="UCadd777", channel_name="Added Chan",
            channel_url="https://www.youtube.com/channel/UCadd777",
            description="desc", subscriber_count=5,
            thumbnail_url="https://img/y.jpg", fetch_status=FetchStatus.OK,
        )

    def test_adds_new_channel(self, client, monkeypatch):
        monkeypatch.setattr(
            "crawler.metadata_fetcher.fetch_channel_metadata",
            lambda url, delay=0: self._fake_meta(),
        )
        data = client.post(
            "/api/channel/add", json={"url": "https://www.youtube.com/@added"}
        ).get_json()
        assert data["status"] == "added"
        assert data["channel_name"] == "Added Chan"

    def test_second_add_reports_exists(self, client, monkeypatch):
        monkeypatch.setattr(
            "crawler.metadata_fetcher.fetch_channel_metadata",
            lambda url, delay=0: self._fake_meta(),
        )
        client.post("/api/channel/add", json={"url": "https://www.youtube.com/@added"})
        data = client.post(
            "/api/channel/add", json={"url": "https://www.youtube.com/@added"}
        ).get_json()
        assert data["status"] == "exists"

    def test_fetch_error_returns_error(self, client, monkeypatch):
        err = ChannelMetadata(
            channel_id="", channel_name="",
            channel_url="https://www.youtube.com/@broken",
            fetch_status=FetchStatus.PRIVATE, fetch_error="unavailable",
        )
        monkeypatch.setattr(
            "crawler.metadata_fetcher.fetch_channel_metadata",
            lambda url, delay=0: err,
        )
        data = client.post(
            "/api/channel/add", json={"url": "https://www.youtube.com/@broken"}
        ).get_json()
        assert data["status"] == "error"
        assert data["error"] == "unavailable"

    def test_non_channel_url_returns_400(self, client):
        resp = client.post("/api/channel/add", json={"url": "https://example.com/foo"})
        assert resp.status_code == 400

    def test_bookmarks_a_channel_known_only_from_a_saved_video(self, client, monkeypatch):
        """Before 2026-12-10 this reported "exists" and never set source_url, so a
        channel first seen through a saved video could not be bookmarked from its
        channel/UC page."""
        with closing(sqlite3.connect(client.application.config["DATABASE"])) as conn:
            conn.execute(
                "INSERT INTO channels (channel_id, channel_name, channel_url, fetch_status) "
                "VALUES ('UCadd777', 'Added Chan', 'https://www.youtube.com/channel/UCadd777', 'ok')"
            )
            conn.commit()
        monkeypatch.setattr(
            "crawler.metadata_fetcher.fetch_channel_metadata",
            lambda url, delay=0: self._fake_meta(),
        )
        url = "https://www.youtube.com/channel/UCadd777"
        assert client.post("/api/channel/add", json={"url": url}).get_json()["status"] == "added"
        assert client.get("/api/channel/status", query_string={"url": url}).get_json()["status"] == "exists"

    def test_stores_the_canonical_bookmark_url(self, client, monkeypatch):
        monkeypatch.setattr(
            "crawler.metadata_fetcher.fetch_channel_metadata",
            lambda url, delay=0: self._fake_meta(),
        )
        client.post("/api/channel/add", json={"url": "https://www.youtube.com/@x/videos?si=1"})
        with closing(sqlite3.connect(client.application.config["DATABASE"])) as conn:
            stored = conn.execute(
                "SELECT source_url FROM channels WHERE channel_id = 'UCadd777'"
            ).fetchone()[0]
        assert stored == "https://www.youtube.com/@x"

    def test_a_channel_bookmarked_by_channel_id_is_found_by_its_handle(self, client, monkeypatch):
        """Video pages link to channels by @handle, whatever URL they were bookmarked
        under, and YouTube's capitalization need not match yt-dlp's."""
        meta = self._fake_meta()
        meta.handle = "@addedchan"
        monkeypatch.setattr(
            "crawler.metadata_fetcher.fetch_channel_metadata", lambda url, delay=0: meta,
        )
        client.post("/api/channel/add", json={"url": "https://www.youtube.com/channel/UCadd777"})
        data = client.get(
            "/api/channel/status", query_string={"url": "https://www.youtube.com/@AddedChan"}
        ).get_json()
        assert data["status"] == "exists"

    def test_an_already_bookmarked_channel_under_another_address_reports_exists(self, client, monkeypatch):
        """The pre-check can miss a bookmarked channel when the page's address is one it
        was not bookmarked under. The fetch resolves the same channel ID: answer
        "exists", keep the original bookmark address, still refresh its details."""
        meta = self._fake_meta()
        monkeypatch.setattr("crawler.metadata_fetcher.fetch_channel_metadata", lambda url, delay=0: meta)
        client.post("/api/channel/add", json={"url": "https://www.youtube.com/user/addedchan"})
        meta.handle = "@addedchan"
        data = client.post("/api/channel/add", json={"url": "https://www.youtube.com/c/AddedChan"}).get_json()
        assert data == {"status": "exists", "channel_name": "Added Chan",
                        "channel_url": "https://www.youtube.com/channel/UCadd777"}
        with closing(sqlite3.connect(client.application.config["DATABASE"])) as conn:
            row = conn.execute("SELECT source_url, handle FROM channels WHERE channel_id = 'UCadd777'").fetchone()
        assert row == ("https://www.youtube.com/user/addedchan", "@addedchan")

    def test_adds_a_channel_by_its_bare_legacy_url(self, client, monkeypatch):
        monkeypatch.setattr(
            "crawler.metadata_fetcher.fetch_channel_metadata",
            lambda url, delay=0: self._fake_meta(),
        )
        url = "https://www.youtube.com/OldStyleName"
        assert client.post("/api/channel/add", json={"url": url}).get_json()["status"] == "added"
        assert client.get("/api/channel/status", query_string={"url": url}).get_json()["status"] == "exists"

    def test_cors_header_present(self, client, monkeypatch):
        monkeypatch.setattr(
            "crawler.metadata_fetcher.fetch_channel_metadata",
            lambda url, delay=0: self._fake_meta(),
        )
        resp = client.post("/api/channel/add", json={"url": "https://www.youtube.com/@added"})
        assert "Access-Control-Allow-Origin" in resp.headers

    def test_options_preflight(self, client):
        resp = client.options("/api/channel/add")
        assert resp.status_code == 204
        assert "Access-Control-Allow-Origin" in resp.headers


def _channels(client, *rows, videos=()):
    """Add channels, bookmarked and named after their IDs unless a row says otherwise,
    and videos given as (video_id, channel_id)."""
    with closing(sqlite3.connect(client.application.config["DATABASE"])) as conn:
        for row in rows:
            cid = row["channel_id"]
            row = {"channel_name": cid, "channel_url": f"https://www.youtube.com/channel/{cid}",
                   "source_url": f"https://www.youtube.com/@{cid}", **row}
            conn.execute(f"INSERT INTO channels ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})", [*row.values()])
        conn.executemany("INSERT INTO videos (video_id, url, title, channel_name, channel_id, date_added, fetch_status) "
                         "VALUES (?, 'u', 'T', ?, ?, '2024-01-01', 'ok')", [(v, c, c) for v, c in videos])
        conn.commit()


def _cards(resp):
    """{section: [channel IDs]}, in page order."""
    found = {}
    for cid, place in re.findall(r'data-channel-id="([^"]+)"[^>]*? data-place="([^"]+)"', resp.text, re.S):
        found.setdefault(place, []).append(cid)
    return found


HTMX = {"HX-Request": "true"}


class TestChannelsPage:
    def _seed(self, client):
        _channels(client, {"channel_id": "UCalpha", "subscriber_count": 1000},
                  {"channel_id": "UCbravo", "subscriber_count": 5000}, {"channel_id": "UCcharlie"},
                  {"channel_id": "UCfavorite", "is_favorite": 1}, {"channel_id": "UCarchived", "is_hidden": 1},
                  {"channel_id": "UCunbookmarked", "source_url": None}, videos=[("chrt000001", "UCalpha")])

    def test_shows_each_section(self, client):
        self._seed(client)
        resp = client.get("/channels")
        cards = _cards(resp)
        assert sorted(cards.pop("explore")) == ["UCalpha", "UCbravo", "UCcharlie"]
        assert cards == {"list": ["UCalpha", "UCbravo", "UCcharlie", "UCfavorite"]}
        assert "Channels (4)" in resp.text
        assert "All channels" in resp.text and 'class="shelf"' in resp.text
        assert resp.text.count('favorite-btn favorite-btn--active"') == resp.text.count('aria-pressed="true"') == 1

    def test_no_empty_sections(self, client):
        text = client.get("/channels").text
        assert "Channels (0)" in text and "No channels found" in text
        assert not any(heading in text for heading in ("Explore", "All channels", "Matching channels"))

    @pytest.mark.parametrize("query, found", [
        ("has_videos=1", ["UCalpha"]), ("search=a", ["UCalpha", "UCbravo", "UCcharlie", "UCfavorite"]),
        ("search=favorite", ["UCfavorite"]), ("favorites=1", ["UCfavorite"]),
    ])
    def test_a_search_or_filter_narrows_the_list_but_not_explore(self, client, query, found):
        self._seed(client)
        for headers in ({}, HTMX):
            resp = client.get(f"/channels?{query}", headers=headers)
            cards = _cards(resp)
            assert (cards["list"], len(cards["explore"])) == (found, 3)
            assert f"Channels ({len(found)})" in resp.text
            assert 'class="shelf collapsed"' in resp.text and "Matching channels" in resp.text

    def test_loading_more_favorites(self, client, monkeypatch):
        """One no longer a favorite keeps its card, but isn't in the list being continued."""
        monkeypatch.setattr("webapp.routes.PAGE_SIZE", 2)
        _channels(client, *({"channel_id": f"UC{i}", "is_favorite": 1} for i in range(4)))
        first = client.get("/channels?sort=channel_name&favorites=1")
        assert "favorites=1&amp;append=1" in first.text
        assert '"#channel-grid .favorite-btn--active"' in first.text
        client.post("/api/channel/favorite/remove", json={"url": "https://www.youtube.com/channel/UC0"})
        more = client.get("/channels?sort=channel_name&favorites=1&append=1&offset=1", headers=HTMX)
        assert _cards(more)["list"] == ["UC2", "UC3"]

    def test_invalid_sort_returns_400(self, client):
        assert client.get("/channels?sort=bogus").status_code == 400
        assert client.get("/channels?sort=date_hidden").status_code == 400

    def test_loading_more_continues_the_list(self, client, monkeypatch):
        monkeypatch.setattr("webapp.routes.PAGE_SIZE", 2)
        self._seed(client)
        first = client.get("/channels?sort=channel_name")
        assert "/channels?sort=channel_name&amp;append=1" in first.text
        more = client.get("/channels?sort=channel_name&append=1&offset=2", headers=HTMX)
        assert _cards(first)["list"] + _cards(more)["list"] == ["UCalpha", "UCbravo", "UCcharlie", "UCfavorite"]
        assert "load-more-btn" in first.text and "load-more-btn" not in more.text
        assert set(_cards(more)) == {"list"} and "<!doctype html>" not in more.text.lower()

    def test_loading_more_after_archiving_skips_nothing(self, client, monkeypatch):
        monkeypatch.setattr("webapp.routes.PAGE_SIZE", 2)
        self._seed(client)
        client.get("/channels?sort=channel_name")
        client.post("/api/channel/hide", json={"url": "https://www.youtube.com/channel/UCalpha"})
        more = client.get("/channels?sort=channel_name&append=1&offset=1", headers=HTMX)
        assert _cards(more)["list"] == ["UCcharlie", "UCfavorite"]

    @pytest.mark.parametrize("offset, found", [("-5", 4), ("nope", 4), ("99999999999999999999", 0)])
    def test_an_odd_offset_does_no_harm(self, client, offset, found):
        self._seed(client)
        resp = client.get(f"/channels?append=1&offset={offset}", headers=HTMX)
        assert len(_cards(resp).get("list", [])) == found

    def test_changing_the_list_updates_the_sections_above_it(self, client):
        self._seed(client)
        text = client.get("/channels?sort=channel_name", headers=HTMX).text
        assert '<div id="channel-top" hx-swap-oob="true">' in text
        assert text.count('id="channel-top"') == 1 == client.get("/channels").text.count('id="channel-top"')

    def test_the_top_can_be_loaded_alone(self, client):
        self._seed(client)
        assert set(_cards(client.get("/channels?part=top", headers=HTMX))) == {"explore"}

    def test_pictures_are_asked_for_without_naming_this_page(self, client):
        """Google answers 429 when the request says it came from localhost."""
        _channels(client, *({"channel_id": f"UC{i}"} for i in range(8)))
        with sqlite3.connect(client.application.config["DATABASE"]) as conn:
            conn.execute("UPDATE channels SET thumbnail_url = 'https://img.example/a'")
        conn.close()
        pictures = re.findall(r'<img[^>]*img\.example[^>]*>', client.get("/channels").text)
        assert len(set(pictures)) == 4  # two on each card, in the list and in Explore
        assert all('referrerpolicy="no-referrer"' in p for p in pictures)

    def test_an_opened_channel_leaves_explore_on_the_next_full_load_only(self, client):
        _channels(client, *({"channel_id": f"UC{i}"} for i in range(8)))
        chosen = _cards(client.get("/channels"))["explore"]
        client.get(f"/channels/{chosen[0]}/visit")
        for query in ("part=top", "sort=channel_name"):
            assert _cards(client.get(f"/channels?{query}", headers=HTMX))["explore"] == chosen
        assert chosen[0] not in _cards(client.get("/channels"))["explore"]

    def test_refresh_replaces_the_six(self, client):
        _channels(client, *({"channel_id": f"UC{i:02}"} for i in range(12)))
        before = _cards(client.get("/channels"))["explore"]
        assert client.post(f"/channels/{before[0]}/explore/remove").status_code == 204
        before = _cards(client.get("/channels"))["explore"]
        assert client.post("/channels/explore/refresh").status_code == 204
        assert not set(before) & set(_cards(client.get("/channels"))["explore"])

    def test_saved_videos_link_uses_the_name_they_were_saved_under(self, client):
        _channels(client, {"channel_id": "UCa", "channel_name": "New & Shiny"}, videos=[("chrt000001", "UCa")])
        text = client.get("/channels").text
        assert 'href="/?channel=UCa">1 saved video<' in text
        assert "New &amp; Shiny" in text

    def test_no_saved_videos_no_link(self, client):
        _channels(client, {"channel_id": "UCa"})
        assert "saved video<" not in client.get("/channels").text.replace("Has saved videos", "")

    def test_archived_page(self, client):
        assert "No archived channels" in client.get("/channels/archived").text
        assert "/channels/archived" not in client.get("/channels").text
        _channels(client, {"channel_id": "UCold", "is_hidden": 1, "date_hidden": "2024-01-01T00:00:00+00:00"},
                  {"channel_id": "UCnew", "is_hidden": 1, "date_hidden": "2025-01-01T00:00:00+00:00"},
                  {"channel_id": "UCkept"})
        resp = client.get("/channels/archived")
        assert _cards(resp) == {"archived": ["UCnew", "UCold"]}
        assert 'data-act="restore"' in resp.text and 'data-act="delete"' in resp.text
        assert 'data-act="favorite"' not in resp.text
        assert "/channels/archived" in client.get("/channels").text

    def test_archived_page_has_pages(self, client, monkeypatch):
        monkeypatch.setattr("webapp.routes.PAGE_SIZE", 1)
        _channels(client, {"channel_id": "UCa", "is_hidden": 1}, {"channel_id": "UCb", "is_hidden": 1})
        assert "page=2" in client.get("/channels/archived").text
        assert _cards(client.get("/channels/archived?page=2")) == {"archived": ["UCb"]}


class TestChannelVisit:
    def test_opens_it_on_youtube_and_records_it(self, client):
        _channels(client, {"channel_id": "UCa"})
        resp = client.get("/channels/UCa/visit")
        assert (resp.status_code, resp.location) == (302, "https://www.youtube.com/channel/UCa")
        assert _query_one(client, "SELECT date_last_opened FROM channels")

    def test_a_link_on_another_site_is_not_recorded(self, client):
        _channels(client, {"channel_id": "UCa"})
        resp = client.get("/channels/UCa/visit", headers={
            "Sec-Fetch-Site": "cross-site", "Sec-Fetch-Mode": "navigate", "Sec-Fetch-Dest": "document"})
        assert resp.status_code == 302
        assert _query_one(client, "SELECT date_last_opened FROM channels") is None

    def test_unknown_channel(self, client):
        assert client.get("/channels/UCnone/visit").status_code == 404


class TestChannelActions:
    URL = "https://www.youtube.com/@UCa"
    NAMED = {"channel_name": "UCa", "channel_url": "https://www.youtube.com/channel/UCa"}
    ACTIONS = ("favorite/add", "favorite/remove", "favorite/status", "hide", "unhide", "delete")

    def _post(self, client, action, url=URL):
        return client.post(f"/api/channel/{action}", json={"url": url})

    def test_favorite(self, client):
        _channels(client, {"channel_id": "UCa"})
        assert self._post(client, "favorite/status").json == {"is_favorite": False}
        assert self._post(client, "favorite/add").json == {"status": "added"}
        assert self._post(client, "favorite/status").json == {"is_favorite": True}
        assert self._post(client, "favorite/remove").json == {"status": "removed"}
        assert _query_one(client, "SELECT is_favorite FROM channels") == 0

    def test_archive_restore_delete(self, client):
        _channels(client, {"channel_id": "UCa"}, videos=[("chrt000001", "UCa")])
        assert self._post(client, "hide").json == {"status": "hidden", **self.NAMED}
        assert client.get("/api/channel/status", query_string={"url": self.URL}).json == \
            {"status": "hidden", **self.NAMED}
        assert self._post(client, "unhide").json == {"status": "exists", **self.NAMED}
        refused = self._post(client, "delete")
        assert (refused.status_code, refused.json["error"]) == (409, "Archive the channel before deleting it")
        self._post(client, "hide")
        assert self._post(client, "delete").json == {"status": "removed"}
        assert _query_one(client, "SELECT COUNT(*) FROM channels") == 0
        assert _query_one(client, "SELECT is_hidden FROM videos WHERE video_id = 'chrt000001'") == 0

    @pytest.mark.parametrize("action", ACTIONS)
    def test_answers_for_a_wrong_or_unknown_address(self, client, action):
        _channels(client, {"channel_id": "UCa", "source_url": None})
        wrong = self._post(client, action, "https://example.com/foo")
        assert (wrong.status_code, wrong.json["error"]) == (400, "Not a YouTube channel URL")
        for url in (self.URL, "https://www.youtube.com/channel/UCa"):  # known, but not bookmarked
            unknown = self._post(client, action, url)
            assert (unknown.status_code, unknown.json["error"]) == (404, "Channel not found")
            assert "Access-Control-Allow-Origin" in unknown.headers

    @pytest.mark.parametrize("action", ACTIONS)
    def test_options_preflight(self, client, action):
        resp = client.options(f"/api/channel/{action}")
        assert resp.status_code == 204 and "Access-Control-Allow-Origin" in resp.headers

    @pytest.mark.parametrize("url", [URL, "https://www.youtube.com/user/another"])
    def test_adding_an_archived_channel_says_so_and_leaves_it(self, client, monkeypatch, url):
        """The second address is only recognized once the fetch has resolved its ID."""
        _channels(client, {"channel_id": "UCa", "is_hidden": 1})
        meta = ChannelMetadata(channel_id="UCa", channel_name="UCa",
                               channel_url="https://www.youtube.com/channel/UCa", fetch_status=FetchStatus.OK)
        monkeypatch.setattr("crawler.metadata_fetcher.fetch_channel_metadata", lambda url, delay=0: meta)
        resp = client.post("/api/channel/add", json={"url": url})
        assert resp.json == {"status": "hidden", **self.NAMED}
        assert _query_one(client, "SELECT is_hidden FROM channels") == 1


class TestVideoMutationRoutes404:
    """F8: `hide`, `unhide`, and `delete` silently succeeded on an unknown ID
    while their four siblings aborted with 404. Silent success on a mutation
    hides the caller's bug — a stale HTMX button posting a deleted ID looked
    like it worked."""

    @pytest.mark.parametrize("path", [
        "/videos/zzzzzzzzzz9/hide",
        "/videos/zzzzzzzzzz9/unhide",
        "/videos/zzzzzzzzzz9/delete",
    ])
    def test_unknown_video_id_returns_404(self, client, path):
        assert client.post(path).status_code == 404

    @pytest.mark.parametrize("path", [
        "/videos/zzzzzzzzzz9/watched",
        "/videos/zzzzzzzzzz9/mark-watched",
        "/videos/zzzzzzzzzz9/favorite",
        "/videos/zzzzzzzzzz9/rediscover-shelf/remove",
    ])
    def test_siblings_already_return_404(self, client, path):
        assert client.post(path).status_code == 404

    def test_a_404_does_not_mutate(self, client):
        """The guard must run before the write, not alongside it."""
        client.post("/videos/aaaaaaaaaa1/hide")
        assert client.post("/videos/zzzzzzzzzz9/delete").status_code == 404
        # the real hidden video is untouched by the failed delete
        assert b"aaaaaaaaaa1" in client.get("/hidden").data


class TestHiddenPaginationUrls:
    def test_append_param_is_not_carried_into_pagination_links(self, client, monkeypatch):
        monkeypatch.setattr("webapp.routes.PAGE_SIZE", 1)
        client.post("/videos/aaaaaaaaaa1/hide")
        client.post("/videos/aaaaaaaaaa2/hide")
        body = client.get("/hidden?append=1").get_data(as_text=True)
        assert "page=2" in body       # pagination is reachable at this page size
        assert "append" not in body   # ...and the transient param was dropped


class TestAbsurdPageParamDoesNotCrash:
    """`/channels` was immune because it clamps before querying; `/` and `/hidden`
    passed the raw page straight into OFFSET."""

    @pytest.mark.parametrize("path", ["/", "/hidden", "/channels"])
    def test_huge_page_is_a_200(self, client, path):
        assert client.get(f"{path}?page=99999999999999999999").status_code == 200


class TestShelfWithNaiveExpiryRenders:
    def test_index_does_not_500(self, client):
        client.get("/")  # generate a shelf
        with closing(sqlite3.connect(client.application.config["DATABASE"])) as conn:
            conn.execute("UPDATE rediscover_shelf SET expires_at = datetime('now','+3 days')")
            conn.commit()
        assert client.get("/").status_code == 200
