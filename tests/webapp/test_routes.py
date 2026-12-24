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


class TestAddTagRoute:
    def _seed_canonical(self, client, name):
        import sqlite3
        conn = sqlite3.connect(client.application.config["DATABASE"])
        conn.execute("INSERT INTO tags (name, is_canonical) VALUES (?, 1)", (name,))
        conn.commit()
        conn.close()

    def test_attach_existing_canonical_tag(self, client):
        self._seed_canonical(client, "music")
        resp = client.post("/videos/aaaaaaaaaa1/tags/add", data={"tag_name": "music"})
        assert resp.status_code == 200
        assert b'data-tag-name="music"' in resp.data

    def test_creates_brand_new_tag(self, client):
        resp = client.post("/videos/aaaaaaaaaa1/tags/add", data={"tag_name": "synthwave"})
        assert resp.status_code == 200
        assert b'data-tag-name="synthwave"' in resp.data

    def test_promotes_existing_raw_tag_and_affects_other_videos(self, client):
        # seed tag 'guitar' (id=1) is raw, used by both aaaaaaaaaa1 and aaaaaaaaaa3
        resp = client.post("/videos/aaaaaaaaaa1/tags/add", data={"tag_name": "guitar"})
        assert resp.status_code == 200
        assert b'data-tag-name="guitar"' in resp.data
        import sqlite3
        conn = sqlite3.connect(client.application.config["DATABASE"])
        rows = conn.execute(
            "SELECT t.name FROM tags t JOIN video_tags vt ON vt.tag_id_fk = t.id "
            "JOIN videos v ON v.id = vt.video_id_fk "
            "WHERE v.video_id = 'aaaaaaaaaa3' AND t.is_canonical = 1"
        ).fetchall()
        conn.close()
        assert ("guitar",) in rows

    def test_idempotent_reattach(self, client):
        self._seed_canonical(client, "music")
        client.post("/videos/aaaaaaaaaa1/tags/add", data={"tag_name": "music"})
        resp = client.post("/videos/aaaaaaaaaa1/tags/add", data={"tag_name": "music"})
        assert resp.status_code == 200
        assert resp.data.count(b'data-tag-name="music"') == 1

    def test_blank_tag_name_returns_400(self, client):
        resp = client.post("/videos/aaaaaaaaaa1/tags/add", data={"tag_name": "   "})
        assert resp.status_code == 400

    def test_unknown_video_returns_404(self, client):
        resp = client.post("/videos/doesnotexist/tags/add", data={"tag_name": "music"})
        assert resp.status_code == 404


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
        assert data == {"status": "exists", "channel_name": "Added Chan"}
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


class TestChannelsPage:
    def _seed(self, client):
        conn = sqlite3.connect(client.application.config["DATABASE"])
        conn.executescript(
            """
            INSERT INTO channels (channel_id, channel_name, channel_url, subscriber_count, fetch_status) VALUES
              ('UCaaa', 'AlphaChan',   'https://youtube.com/channel/UCaaa', 1000, 'ok'),
              ('UCbbb', 'BravoChan',   'https://youtube.com/channel/UCbbb', 5000, 'ok'),
              ('UCccc', 'CharlieChan', 'https://youtube.com/channel/UCccc', NULL, 'ok');
            INSERT INTO videos (video_id, url, title, channel_name, channel_id, date_added, fetch_status) VALUES
              ('chrt000001', 'u', 'V1', 'AlphaChan', 'UCaaa', '2024-01-01', 'ok');
            """
        )
        conn.commit()
        conn.close()

    def test_returns_200_and_lists_channels(self, client):
        self._seed(client)
        resp = client.get("/channels")
        assert resp.status_code == 200
        body = resp.get_data(as_text=True)
        assert "AlphaChan" in body and "CharlieChan" in body

    def test_has_videos_filter_hides_zero(self, client):
        self._seed(client)
        body = client.get("/channels?has_videos=1").get_data(as_text=True)
        assert "AlphaChan" in body
        assert "CharlieChan" not in body

    def test_search_filters_by_name(self, client):
        self._seed(client)
        body = client.get("/channels?search=alpha").get_data(as_text=True)
        assert "AlphaChan" in body
        assert "BravoChan" not in body

    def test_invalid_sort_returns_400(self, client):
        self._seed(client)
        assert client.get("/channels?sort=bogus").status_code == 400

    def test_append_fragment_omits_page_chrome(self, client):
        self._seed(client)
        resp = client.get("/channels?append=1", headers={"HX-Request": "true"})
        body = resp.get_data(as_text=True)
        assert "AlphaChan" in body
        assert "<!doctype html>" not in body.lower()

    def test_out_of_range_page_shows_the_last_page_not_an_empty_grid(self, client):
        """This route clamps the page *before* querying, unlike `/` and `/hidden`,
        which query with the raw page and clamp only for display. Pinning it
        because the shared pagination helper makes the difference easy to erase."""
        self._seed(client)
        body = client.get("/channels?page=99").get_data(as_text=True)
        assert "AlphaChan" in body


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


class TestLlmErrorSurfacing:
    """The old code interpolated `str(e)` into a redirect URL, which lands in the
    address bar, browser history, and any access log — and `tags.html` rendered it
    verbatim. Both routes now emit a stable code, and anything that isn't an
    LLMError is left to 500 so it surfaces in the server log instead of the URL."""

    def _error_box(self, client, code):
        """Just the `.error-notice` div — the page's own "set ANTHROPIC_API_KEY to
        enable smart suggestions" hint renders whenever the key is absent, which it
        is under test, so a whole-page search would always match it."""
        body = client.get(f"/tags?llm_error={code}").get_data(as_text=True)
        start = body.index('<div class="error-notice">')
        return body[start:body.index("</div>", start)]

    def _boom(self, exc):
        def raiser(*a, **kw):
            raise exc
        return raiser

    def test_llm_error_redirects_with_a_code_not_exception_text(self, client, monkeypatch):
        import webapp.llm_tagger as llm

        monkeypatch.setattr(
            "webapp.llm_tagger.get_suggestions",
            self._boom(llm.LLMUnavailableError("key sk-ant-secret-value is invalid")),
        )
        resp = client.post("/tags/llm-suggest")
        assert resp.status_code == 302
        assert "llm_error=unavailable" in resp.headers["Location"]
        assert "secret" not in resp.headers["Location"]

    def test_an_unexpected_error_is_not_swallowed_into_the_url(self, client, monkeypatch):
        # Not an LLMError, so the route does not catch it: it propagates and the
        # server logs a 500, rather than becoming a query param nobody reads.
        monkeypatch.setattr(
            "webapp.llm_tagger.get_suggestions",
            self._boom(RuntimeError("connection string with a secret in it")),
        )
        with pytest.raises(RuntimeError, match="secret"):
            client.post("/tags/llm-suggest")

    def test_auto_assign_uses_the_same_code(self, client, monkeypatch):
        import webapp.llm_tagger as llm

        # The route returns early when there are no ungrouped canonicals, so give
        # it one: 'guitar' from the seed is unclassified, not canonical — promote it.
        with closing(sqlite3.connect(client.application.config["DATABASE"])) as conn:
            conn.execute("UPDATE tags SET is_canonical = 1 WHERE name = 'guitar'")
            conn.commit()
        monkeypatch.setattr(
            "webapp.llm_tagger.suggest_group_assignments",
            self._boom(llm.LLMUnavailableError("boom")),
        )
        resp = client.post("/tags/groups/auto-assign")
        assert resp.status_code == 302
        assert "llm_error=unavailable" in resp.headers["Location"]

    def test_the_page_renders_copy_not_the_raw_code(self, client):
        assert "ANTHROPIC_API_KEY is set" in self._error_box(client, "unavailable")

    def test_a_request_failure_gets_its_own_code_and_copy(self, client, monkeypatch):
        """A timeout or rate limit is not a setup problem — telling the user to check
        their API key when the key is fine sends them to debug the wrong thing."""
        import webapp.llm_tagger as llm

        monkeypatch.setattr(
            "webapp.llm_tagger.get_suggestions",
            self._boom(llm.LLMRequestError("Connection error.")),
        )
        resp = client.post("/tags/llm-suggest")
        assert "llm_error=request_failed" in resp.headers["Location"]
        box = self._error_box(client, "request_failed")
        assert "ANTHROPIC_API_KEY" not in box
        assert "try again" in box.lower()

    def test_a_bad_response_gets_its_own_code_and_copy(self, client, monkeypatch):
        import webapp.llm_tagger as llm

        monkeypatch.setattr(
            "webapp.llm_tagger.get_suggestions",
            self._boom(llm.LLMResponseError("LLM did not call the categorize_tags tool")),
        )
        resp = client.post("/tags/llm-suggest")
        assert "llm_error=bad_response" in resp.headers["Location"]
        box = self._error_box(client, "bad_response")
        assert "ANTHROPIC_API_KEY" not in box
        assert "unusable reply" in box

    def test_an_unknown_code_gets_generic_copy(self, client):
        assert "Check the server log for details" in self._error_box(client, "something-else")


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


class TestTagRulesHaveNoApplyStep:
    def test_the_apply_route_and_button_are_gone(self, client):
        assert client.post("/tags/retroactive").status_code == 404
        assert b"Re-apply" not in client.get("/tags").data

    def test_an_include_added_on_the_page_shows_on_the_card_at_once(self, client):
        client.post("/tags", data={"name": "strings"})
        with closing(sqlite3.connect(client.application.config["DATABASE"])) as conn:
            tag_id = conn.execute("SELECT id FROM tags WHERE name = 'strings'").fetchone()[0]
        client.post(f"/tags/{tag_id}/alias", data={"pattern": "guitar", "match_type": "exact"})
        assert b'data-tag-name="strings"' in client.get("/").data
        client.post("/videos/aaaaaaaaaa1/tags/remove", data={"tag_name": "strings"})
        client.post("/videos/aaaaaaaaaa3/tags/remove", data={"tag_name": "strings"})
        assert b'data-tag-name="strings"' not in client.get("/").data

    @pytest.mark.parametrize("path", ["/tags/{b}/alias", "/tags/{b}/alias/{alias}/edit"])
    def test_an_include_another_tag_has_is_refused_with_its_name(self, client, path):
        with closing(sqlite3.connect(client.application.config["DATABASE"])) as conn:
            a, b = (conn.execute("INSERT INTO tags (name, is_canonical) VALUES (?, 1)", (n,)).lastrowid
                    for n in ("strings", "cuisine"))
            conn.execute("INSERT INTO tag_aliases (pattern, canonical_tag_id) VALUES ('Guitar', ?)", (a,))
            alias = conn.execute("INSERT INTO tag_aliases (pattern, canonical_tag_id) VALUES ('thai food', ?)", (b,)).lastrowid
            conn.commit()
        resp = client.post(path.format(b=b, alias=alias), data={"pattern": "guitar", "match_type": "exact"},
                           follow_redirects=True)
        assert resp.status_code == 200
        assert b"already belongs to 'strings'" in resp.data

