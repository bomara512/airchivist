import html
import json
import re
import sqlite3
from contextlib import closing

import pytest
from bs4 import BeautifulSoup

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

    @pytest.mark.parametrize("address", ["/?sort=bogus", "/?opened=bogus", "/hidden?sort=bogus"])
    def test_an_unknown_choice_is_a_400(self, client, address):
        assert client.get(address).status_code == 400

    @pytest.mark.parametrize("address", ["/", "/hidden"])
    def test_an_old_address_opens_the_library(self, client, address):
        old = client.get(f"{address}?sort_by=title&sort_dir=asc&watch_status=unwatched")
        assert old.status_code == 200
        order = lambda page: re.findall(r'data-video-id="(\w+)"', page.text.split('id="video-container"')[-1])
        assert order(old) == order(client.get(address))

    def test_group_by_channel_view(self, client):
        resp = client.get("/?group=channel")
        assert resp.status_code == 200
        assert b"GuitarChannel" in resp.data


class TestIndexFilterQuickWins:
    def _seed(self, client):
        conn = sqlite3.connect(client.application.config["DATABASE"])
        conn.executescript(
            """
            INSERT INTO videos (video_id, url, title, channel_name, personal_view_count,
                                duration_seconds, date_added, fetch_status) VALUES
              ('qwshort0001', 'u', 'QW Short Vid', 'C', 0, 120,  date('now','-1 days'),  'ok'),
              ('qwlong00001', 'u', 'QW Long Vid',  'C', 5, 3600, date('now','-300 days'),'ok');
            """
        )
        conn.commit()
        conn.close()

    def test_unwatched_filter(self, client):
        self._seed(client)
        body = client.get("/?opened=no", headers={"HX-Request": "true"}).get_data(as_text=True)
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

FRAGMENT = {"HX-Request": "true"}


def _state(page):
    return json.loads(re.search(r'id="filter-state"[^>]*>(.*?)</script>', page.text, re.S)[1])


def _count(page):
    return re.search(r'id="video-count"[^>]*>(.*?)</', page.text, re.S)[1].strip()


def _run(client, sql):
    with closing(sqlite3.connect(client.application.config["DATABASE"])) as conn:
        conn.executescript(sql)


class TestTheFilterPanel:
    def test_every_control_has_a_name(self, client):
        page = client.get("/").text
        form = page[page.index('id="filter-form"'):page.index("</form>")]
        controls = [c for c in re.findall(r"<(?:input|select)[^>]*>", form) if 'type="hidden"' not in c]
        names = {re.search(r'name="(\w+)"', c)[1] for c in controls}
        assert names == {"search", "tag", "channel", "duration", "opened", "added_within", "fetch_status", "sort", "group"}
        for label in re.findall(r"<label.*?</label>", form, re.S):
            controls = [c for c in controls if c not in label]
        assert [c for c in controls if "aria-label=" not in c] == []

    @pytest.mark.parametrize("address, count, active", [
        ("/", "4 videos", 0),
        ("/?search=thai", "2 of 4 videos", 0),
        ("/?opened=no&channel=ThaiCooking&sort=title&group=tag", "1 of 4 videos", 2),
        ("/?favorites=1", "1 video", 0),
        ("/?favorites=1&opened=yes", "0 of 1 video", 1),
        ("/?fetch_status=dead", "1 video", 1),
    ])
    @pytest.mark.parametrize("headers", [{}, FRAGMENT], ids=["page", "fragment"])
    def test_how_many(self, client, address, count, active, headers):
        _run(client, "UPDATE videos SET is_favorite = 1 WHERE video_id = 'aaaaaaaaaa1'")
        page = client.get(address, headers=headers)
        assert _count(page) == count
        assert _state(page)["active"] == active

    def test_the_state_for_the_page_script(self, client):
        state = _state(client.get("/?opened=no&search=guitar&sort=title"))
        assert state["counts"]["opened"] == {"no": 1, "yes": 1}
        assert state["values"] == {"search": "guitar", "tag": "", "channel": "", "duration": "", "opened": "no",
                                   "added_within": "", "fetch_status": "", "sort": "title", "group": ""}

    def test_a_label_for_each_filter(self, client):
        page = client.get("/?tag=guitar&opened=no&favorites=1").text
        assert re.findall(r'data-remove="(\w+)"', page) == ["tag", "opened"]
        assert "Tag: guitar" in page

    def test_clear_all_keeps_the_rest(self, client):
        page = client.get("/?favorites=1&sort=title&group=tag&search=x&tag=guitar").text
        assert 'href="/?favorites=1&amp;sort=title&amp;group=tag" data-clear' in page
        assert "data-clear" not in client.get("/?favorites=1&sort=title&group=tag").text
        assert "data-clear" in client.get("/?search=guitar").text

    @pytest.mark.parametrize("address, message", [
        ("/?search=nothing", "No videos match"), ("/?opened=yes&favorites=1", "No videos match"),
        ("/?favorites=1", "Add to favorites"),
    ])
    def test_nothing_to_show(self, client, address, message):
        assert message in client.get(address, headers=FRAGMENT).text

    def test_favorites_is_its_own_page(self, client):
        page = client.get("/?favorites=1").text
        assert "<title>Favorites" in page and "rediscover-shelf" not in page
        assert '<input type="hidden" name="favorites" value="1">' in page
        assert 'name="favorites"' not in client.get("/").text

    def test_only_the_filter_line(self, client):
        page = client.get("/?opened=no&part=filters", headers=FRAGMENT)
        assert _count(page) == "2 of 4 videos" and "video-card" not in page.text


class TestLoadMore:
    def _library(self, client, count):
        _run(client, "DELETE FROM videos")
        with closing(sqlite3.connect(client.application.config["DATABASE"])) as conn:
            conn.executemany("INSERT INTO videos (video_id, url, title, fetch_status) VALUES (?, 'u', 'V', 'ok')",
                             [(f"v{n:010}",) for n in range(count)])
            conn.commit()

    def _more(self, client, page, shown):
        address = html.unescape(re.search(r'load-more-btn"\s+hx-get="([^"]+)"', page.text)[1])
        return client.get(address, headers={**FRAGMENT, "Shown-Videos": ",".join(shown)})

    def _ids(self, page):
        return re.findall(r'data-video-id="(\w+)"', page.text[page.text.find('id="video-grid"') + 1:])

    def test_load_more_after_archiving(self, client):
        self._library(client, 101)
        first = client.get("/?sort=oldest")
        shown = self._ids(first)
        assert len(shown) == 100
        gone = shown.pop(3)
        client.post(f"/videos/{gone}/change", json={"change": "archive"})
        more = self._more(client, first, shown)
        assert self._ids(more) == ["v0000000000"]
        assert "load-more-btn" not in more.text and "<html" not in more.text

    def test_load_more_after_opening_one(self, client):
        """An opened video no longer fits "Not opened" but stays on the page. Counting the cards would skip one."""
        self._library(client, 101)
        first = client.get("/?opened=no")
        shown = self._ids(first)
        client.get(f"/visit/{shown[0]}")
        assert self._ids(self._more(client, first, shown)) == ["v0000000000"]

    def test_the_button_stays_while_there_are_more(self, client, monkeypatch):
        monkeypatch.setattr("webapp.routes.PAGE_SIZE", 2)
        self._library(client, 5)
        first = client.get("/")
        second = self._more(client, first, self._ids(first))
        assert "load-more-btn" in second.text
        third = self._more(client, first, self._ids(first) + self._ids(second))
        assert self._ids(third) == ["v0000000000"] and "load-more-btn" not in third.text

    def test_the_button_is_replaced_only_after_load_more(self, client, monkeypatch):
        """htmx takes marked elements out of an answer, so a new list would arrive without its button."""
        monkeypatch.setattr("webapp.routes.PAGE_SIZE", 2)
        new_list = client.get("/", headers=FRAGMENT)
        assert "hx-swap-oob" not in new_list.text[new_list.text.index('id="video-container"'):]
        assert 'id="load-more" hx-swap-oob="true"' in self._more(client, new_list, []).text

    def test_groups_have_pages(self, client, monkeypatch):
        monkeypatch.setattr("webapp.routes.PAGE_SIZE", 3)
        first = client.get("/?group=channel&opened=no").text
        assert "load-more-btn" not in first and "page-btn" not in first
        assert 'href="/?group=channel&amp;page=2"' in client.get("/?group=channel").text


class TestVisitRoute:
    def test_redirects_to_youtube(self, client):
        resp = client.get("/visit/aaaaaaaaaa1")
        assert resp.status_code == 302
        assert "youtube.com" in resp.headers["Location"]

    def test_increments_view_count(self, client):
        client.get("/visit/aaaaaaaaaa2")
        assert _query_one(client, "SELECT personal_view_count FROM videos WHERE video_id = 'aaaaaaaaaa2'") == 4

    def test_unknown_video_returns_404(self, client):
        resp = client.get("/visit/doesnotexist")
        assert resp.status_code == 404


class TestHideRoute:
    def test_hide_removes_video_from_index(self, client):
        client.post("/videos/aaaaaaaaaa1/change", json={"change": "archive"})
        resp = client.get("/")
        assert b"Guitar Lesson 1" not in resp.data

    def test_unhide_restores_video(self, client):
        client.post("/videos/aaaaaaaaaa1/change", json={"change": "archive"})
        client.post("/videos/aaaaaaaaaa1/unhide")
        resp = client.get("/")
        assert b"Guitar Lesson 1" in resp.data

    def test_unhide_redirects_to_hidden(self, client):
        client.post("/videos/aaaaaaaaaa1/change", json={"change": "archive"})
        resp = client.post("/videos/aaaaaaaaaa1/unhide")
        assert resp.status_code == 302
        assert "/hidden" in resp.headers["Location"]

    def test_delete_removes_video_permanently(self, client):
        client.post("/videos/aaaaaaaaaa1/change", json={"change": "archive"})
        client.post("/videos/aaaaaaaaaa1/delete")
        resp = client.get("/")
        assert b"Guitar Lesson 1" not in resp.data

    def test_delete_redirects_to_hidden(self, client):
        client.post("/videos/aaaaaaaaaa1/change", json={"change": "archive"})
        resp = client.post("/videos/aaaaaaaaaa1/delete")
        assert resp.status_code == 302
        assert "/hidden" in resp.headers["Location"]


class TestHiddenPage:
    def test_returns_200(self, client):
        resp = client.get("/hidden")
        assert resp.status_code == 200

    def test_shows_hidden_videos(self, client):
        client.post("/videos/aaaaaaaaaa1/change", json={"change": "archive"})
        resp = client.get("/hidden")
        assert b"Guitar Lesson 1" in resp.data

    def test_hidden_video_absent_from_main(self, client):
        client.post("/videos/aaaaaaaaaa1/change", json={"change": "archive"})
        resp = client.get("/")
        assert b"Guitar Lesson 1" not in resp.data

    def test_empty_state(self, client):
        resp = client.get("/hidden")
        assert b"No archived videos" in resp.data

    def test_restore_action(self, client):
        client.post("/videos/aaaaaaaaaa1/change", json={"change": "archive"})
        client.post("/videos/aaaaaaaaaa1/unhide")
        resp = client.get("/hidden")
        assert b"Guitar Lesson 1" not in resp.data


class TestLeftMenu:
    @pytest.mark.parametrize("address, current", [
        ("/", "Library"), ("/?tag=guitar", "Library"), ("/?channel=GuitarChannel", "Library"),
        ("/?favorites=1", "Favorites"), ("/watch-later", "Watch Later"),
        ("/channels", "Channels"), ("/tags", "Tags"),
        ("/hidden", "Archived"), ("/channels/archived", "Archived"), ("/install", "Bookmarklet"),
    ])
    def test_every_page_says_where_you_are(self, client, address, current):
        page = BeautifulSoup(client.get(address).text, "html.parser")
        assert page.html["lang"] == "en"
        assert len(page.find_all("h1")) == 1
        [link] = page.select('.main-menu [aria-current="page"]')
        assert link.find(string=True).strip() == current
        assert page.select_one("a.skip-link")["href"] == "#main" and page.select_one("main#main")

    def test_counts(self, client):
        client.post("/api/favorite/add", json={"url": "https://www.youtube.com/watch?v=aaaaaaaaaa1"})
        counts = client.get("/counts").json
        assert counts["favorites"] == 1 and counts["videos"] == 4
        page = BeautifulSoup(client.get("/").text, "html.parser")
        assert {el["data-count"]: int(el.text) for el in page.select("nav [data-count]")} == {
            k: v for k, v in counts.items() if k not in ("videos", "archived_videos", "archived_channels")}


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


class TestVideoCard:
    def _card(self, client, address="/", title="Guitar Lesson 1"):
        page = client.get(address, headers={"HX-Request": "true"}).text
        return next(c for c in page.split("<article")[1:] if f'data-title="{title}"' in c).split("</article>")[0]

    def test_one_button_for_everything(self, client):
        card = self._card(client)
        assert card.count("<button") == card.count('aria-label="Actions for Guitar Lesson 1"') == 1

    def test_first_tag_and_how_many_more(self, client):
        for name in ("zither", "acoustic", "blues"):
            client.post("/videos/aaaaaaaaaa4/tags/add", json={"name": name, "create": True})
        with closing(sqlite3.connect(client.application.config["DATABASE"])) as conn:
            title, = conn.execute("SELECT title FROM videos WHERE video_id = 'aaaaaaaaaa4'").fetchone()
            names = [r[0] for r in conn.execute(
                "SELECT t.name FROM video_tag_computed c JOIN tags t ON t.id = c.tag_id_fk JOIN videos v "
                "ON v.id = c.video_id_fk WHERE v.video_id = 'aaaaaaaaaa4' ORDER BY t.name")]
        card = self._card(client, title=title)
        assert re.findall(r'<a [^>]*class="tag-pill"[^>]*>([^<]+)<', card) == names[:1]
        assert f">+{len(names) - 1}</button>" in card

    def test_the_channel_shows_its_videos(self, client):
        assert re.search(r'href="/\?channel=[^"]+" class="video-channel"', self._card(client))

    def test_the_line_below_follows_the_sort(self, client):
        assert " views" not in self._card(client) and "Not opened yet" in self._card(client)
        assert " views" in self._card(client, "/?sort=views")

    @pytest.mark.parametrize("address, place", [("/", "list"), ("/?favorites=1", "favorites")])
    def test_says_where_it_is(self, client, address, place):
        client.post("/videos/aaaaaaaaaa1/change", json={"change": "favorite"})
        client.post("/videos/aaaaaaaaaa1/change", json={"change": "queue"})
        card = self._card(client, address)
        assert f'data-place="{place}"' in card and "data-favorite" in card and "data-queued" in card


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
        client.post("/videos/aaaaaaaaaa1/change", json={"change": "archive"})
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
        client.post("/videos/aaaaaaaaaa1/change", json={"change": "archive"})
        resp = client.get("/api/status?url=https://www.youtube.com/watch?v=aaaaaaaaaa1")
        data = resp.get_json()
        assert data["status"] == "hidden"
        assert data["video_id"] == "aaaaaaaaaa1"


class TestApiStatusBatch:
    def test_mixed_results(self, client):
        client.post("/videos/aaaaaaaaaa2/change", json={"change": "archive"})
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


class TestApiHide:
    def test_hides_video(self, client):
        resp = client.post("/api/hide", json={"url": "https://www.youtube.com/watch?v=aaaaaaaaaa1"})
        assert resp.status_code == 200
        data = resp.get_json()
        assert data["status"] == "hidden"
        assert data["title"] == "Guitar Lesson 1"


class TestChangeVideo:
    def test_a_change_and_its_undo(self, client):
        address = "/videos/aaaaaaaaaa1"
        resp = client.post(f"{address}/change", json={"change": "favorite"})
        assert resp.json == {"was": {"favorite": False}}
        assert "Guitar Lesson 1" in client.get("/?favorites=1").text
        assert client.post(f"{address}/put-back", json=resp.json).status_code == 204
        assert "Guitar Lesson 1" not in client.get("/?favorites=1", headers={"HX-Request": "true"}).text

    @pytest.mark.parametrize("path, body", [
        ("change", {}), ("change", {"change": "explode"}), ("change", {"change": ["favorite"]}), ("change", ["favorite"]),
        ("put-back", {}), ("put-back", {"was": {}}), ("put-back", {"was": {"views": 3}}),
        ("put-back", {"was": {"queue": "first"}}), ("put-back", {"was": {"queue": True}}),
        ("put-back", {"was": {"queue": 0}}), ("put-back", {"was": {"favorite": "no"}}),
        ("put-back", {"was": {"shelf": 1}}),  # without saying which set
    ])
    def test_a_request_that_makes_no_sense(self, client, path, body):
        assert client.post(f"/videos/aaaaaaaaaa1/{path}", json=body).status_code == 400

    @pytest.mark.parametrize("path, body", [("change", {"change": "favorite"}), ("put-back", {"was": {"favorite": True}})])
    def test_unknown_video(self, client, path, body):
        assert client.post(f"/videos/zzzzzzzzzz9/{path}", json=body).status_code == 404


class TestFavoritesFilter:
    def test_favorites_filter_returns_only_favorites(self, client):
        client.post("/videos/aaaaaaaaaa1/change", json={"change": "favorite"})
        resp = client.get("/?favorites=1", headers={"HX-Request": "true"})
        assert b"Guitar Lesson 1" in resp.data
        assert b"Thai Food Recipe" not in resp.data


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


class TestRediscoverPanel:
    def test_new_picks_are_the_whole_panel(self, client):
        resp = client.post("/rediscover-shelf/refresh")
        assert resp.status_code == 200 and resp.text.lstrip().startswith("<section")
        assert resp.text.count('data-place="rediscover"') == 4
        assert "New picks in 6 days" in resp.text

    def test_used_up_it_still_offers_new_ones(self, client):
        client.post("/rediscover-shelf/refresh")
        _run(client, "UPDATE rediscover_shelf SET video_ids = '[]'")
        page = client.get("/").text
        assert '<p class="shelf-empty">Nothing here right now.</p>' in page
        assert "New picks in 6 days" in page and 'data-act="new-picks"' in page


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

    def test_saves_the_videos_youtube_tags_and_category(self, client, monkeypatch):
        meta = self._fake_meta()
        meta.yt_tags, meta.yt_categories = ["Widgetry"], ["Education"]
        monkeypatch.setattr("crawler.metadata_fetcher.fetch_metadata", lambda video_id, delay=0: meta)
        client.post("/api/add", json={"url": meta.url})
        assert _query_one(client, "SELECT group_concat(name) FROM (SELECT t.name FROM tags t "
                          "JOIN video_tags vt ON vt.tag_id_fk = t.id JOIN videos v ON v.id = vt.video_id_fk "
                          "WHERE v.video_id = 'newvid00001' ORDER BY t.name)") == "education,widgetry"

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
        client.post("/videos/aaaaaaaaaa1/change", json={"change": "archive"})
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
        assert b"Nothing in your queue yet" in resp.data

    def test_shows_queued_videos(self, client):
        client.post("/api/watch-later/add", json={"url": "https://www.youtube.com/watch?v=aaaaaaaaaa1"})
        resp = client.get("/watch-later")
        assert resp.status_code == 200
        assert b"Guitar Lesson 1" in resp.data

    def test_queue_count_in_menu(self, client):
        client.post("/api/watch-later/add", json={"url": "https://www.youtube.com/watch?v=aaaaaaaaaa1"})
        resp = client.get("/watch-later")
        assert b'data-count="watch_later">1<' in resp.data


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


class TestApiWatchLaterRemove:
    def test_remove_video_returns_removed(self, client):
        client.post("/api/watch-later/add", json={"url": "https://www.youtube.com/watch?v=aaaaaaaaaa1"})
        resp = client.post("/api/watch-later/remove", json={"url": "https://www.youtube.com/watch?v=aaaaaaaaaa1"})
        data = resp.get_json()
        assert data["status"] == "removed"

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
        assert b"Nothing in your queue yet" in resp.data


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
        page = BeautifulSoup(resp.text, "html.parser")
        assert page.select_one("#channel-count").text.strip() == "4 channels"
        assert "All channels" in resp.text and "data-searching" not in resp.text
        assert [c["data-channel-id"] for c in page.select(".channel-card[data-favorite]")] == ["UCfavorite"]

    def test_no_empty_sections(self, client):
        text = client.get("/channels").text
        assert "0 channels" in text and "No channels yet" in text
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
            place = "favorites" if "favorites" in query else "list"
            assert (cards[place], len(cards["explore"])) == (found, 3)
            assert BeautifulSoup(resp.text, "html.parser").select_one("#channel-count").text.strip() == \
                (f"{len(found)} of 4 channels" if len(found) < 4 else "4 channels")
            assert "data-searching" in resp.text and "Matching channels" in resp.text

    def test_loading_more_favorites(self, client, monkeypatch):
        """One no longer a favorite has left the page, so it isn't counted."""
        monkeypatch.setattr("webapp.routes.PAGE_SIZE", 2)
        _channels(client, *({"channel_id": f"UC{i}", "is_favorite": 1} for i in range(4)))
        first = client.get("/channels?sort=channel_name&favorites=1")
        assert "favorites=1&amp;append=1" in first.text
        client.post("/api/channel/favorite/remove", json={"url": "https://www.youtube.com/channel/UC0"})
        more = client.get("/channels?sort=channel_name&favorites=1&append=1&offset=1", headers=HTMX)
        assert _cards(more)["favorites"] == ["UC2", "UC3"]

    def test_the_filters_are_buttons(self, client):
        self._seed(client)
        page = BeautifulSoup(client.get("/channels?has_videos=1&sort=date_added").text, "html.parser")
        assert {b.text.strip(): b["aria-pressed"] for b in page.select("button[data-filter]")} == {
            "Favorites": "false", "Has saved videos": "true"}
        assert [o.text for o in page.select("[name=sort] option")] == [
            "Most saved videos", "Most subscribers", "Name, A to Z", "Newest saved"]
        assert page.select_one("[name=sort] option[selected]")["value"] == "date_added"

    def test_a_card_says_when_it_was_saved(self, client):
        _channels(client, {"channel_id": "UCa", "date_added": "2020-01-01", "subscriber_count": 1200, "description": "Songs"},
                  videos=[("chrt000001", "UCa")])
        for card in BeautifulSoup(client.get("/channels").text, "html.parser").select(".channel-card"):
            text = " ".join(card.text.split())
            assert re.search(r"UCa .*Saved \d+ years ago 1 saved video · 1\.2K subscribers Songs", text), text
            assert card.select_one(".card-title")["href"] == "/channels/UCa/visit"
            assert card.select_one("[data-act=menu]")["aria-label"] == "Actions for UCa"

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
        assert '<div id="channel-top" hx-swap-oob="innerHTML">' in text
        assert text.count('id="channel-count"') == 1 == client.get("/channels").text.count('id="channel-count"')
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
        assert len(pictures) == 32 and len(set(pictures)) == 2  # two on each card, in the list and in Explore
        assert all('referrerpolicy="no-referrer"' in p for p in pictures)

    def test_an_opened_channel_leaves_explore_on_the_next_full_load_only(self, client):
        _channels(client, *({"channel_id": f"UC{i:02}"} for i in range(22)))
        chosen = _cards(client.get("/channels"))["explore"]
        client.get(f"/channels/{chosen[0]}/visit")
        for query in ("part=top", "sort=channel_name"):
            assert _cards(client.get(f"/channels?{query}", headers=HTMX))["explore"] == chosen
        assert chosen[0] not in _cards(client.get("/channels"))["explore"]

    def test_refresh_replaces_the_whole_set(self, client):
        _channels(client, *({"channel_id": f"UC{i:02}"} for i in range(44)))
        before = _cards(client.get("/channels"))["explore"]
        assert client.post(f"/channels/{before[0]}/explore/remove").status_code == 200
        before = _cards(client.get("/channels"))["explore"]
        assert client.post("/channels/explore/refresh").status_code == 204
        assert not set(before) & set(_cards(client.get("/channels"))["explore"])

    def test_saved_videos_link_uses_the_name_they_were_saved_under(self, client):
        _channels(client, {"channel_id": "UCa", "channel_name": "New & Shiny"}, videos=[("chrt000001", "UCa")])
        text = client.get("/channels").text
        assert 'href="/?channel=UCa">1 saved video</a>' in text
        assert "New &amp; Shiny" in text

    def test_no_saved_videos_no_link(self, client):
        _channels(client, {"channel_id": "UCa"})
        assert "saved video</a>" not in client.get("/channels").text

    def test_archived_page(self, client):
        assert "No archived channels" in client.get("/channels/archived").text
        _channels(client, {"channel_id": "UCold", "is_hidden": 1, "date_hidden": "2024-01-01T00:00:00+00:00"},
                  {"channel_id": "UCnew", "is_hidden": 1, "date_hidden": "2025-01-01T00:00:00+00:00"},
                  {"channel_id": "UCkept"})
        resp = client.get("/channels/archived")
        assert _cards(resp) == {"archived": ["UCnew", "UCold"]}
        assert resp.text.count('data-act="restore"') == 2 and "Archived " in resp.text

    def test_the_archived_pages_are_two_tabs(self, client):
        _channels(client, {"channel_id": "UCa", "is_hidden": 1}, {"channel_id": "UCb", "is_hidden": 1})
        with closing(sqlite3.connect(client.application.config["DATABASE"])) as conn:
            already = conn.execute("SELECT COUNT(*) FROM videos WHERE is_hidden = 1").fetchone()[0]
        for address, current in (("/hidden", "Videos"), ("/channels/archived", "Channels")):
            page = BeautifulSoup(client.get(address).text, "html.parser")
            tabs = page.select(".tabs a")
            assert [(t["href"], " ".join(t.text.split())) for t in tabs] == [
                ("/hidden", f"Videos {already}"), ("/channels/archived", "Channels 2")]
            assert [t.contents[0].strip() for t in tabs if t.get("aria-current") == "page"] == [current]
            assert page.h1.text == "Archived"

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


class TestChannelPutBack:
    def _row(self, client):
        with closing(sqlite3.connect(client.application.config["DATABASE"])) as conn:
            return conn.execute("SELECT is_hidden, date_hidden, explore_since, date_last_explored FROM channels "
                                "WHERE channel_id = 'UCa'").fetchone()

    def test_not_now(self, client):
        _channels(client, {"channel_id": "UCa"})
        client.get("/channels")
        before = self._row(client)
        was = client.post("/channels/UCa/explore/remove").json["was"]
        assert self._row(client) != before
        assert client.post("/channels/UCa/put-back", json={"was": was}).status_code == 204
        assert self._row(client) == before

    def test_restoring_keeps_the_date_it_was_archived(self, client):
        when = "2024-01-01T00:00:00+00:00"
        _channels(client, {"channel_id": "UCa", "is_hidden": 1, "date_hidden": when})
        client.post("/api/channel/unhide", json={"url": "https://www.youtube.com/channel/UCa"})
        assert client.post("/channels/UCa/put-back", json={"was": {"date_hidden": when}}).status_code == 204
        assert self._row(client)[:2] == (1, when)

    @pytest.mark.parametrize("was", [None, {}, [], {"channel_name": "x"}, {"date_hidden": 5}, {"date_hidden": "soon"}])
    def test_anything_else_is_refused(self, client, was):
        _channels(client, {"channel_id": "UCa"})
        assert client.post("/channels/UCa/put-back", json={"was": was}).status_code == 400

    def test_unknown_channel(self, client):
        assert client.post("/channels/UCnone/put-back", json={"was": {"date_hidden": None}}).status_code == 404
        assert client.post("/channels/UCnone/explore/remove").status_code == 404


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
    """Silent success on a mutation hides the caller's bug: a stale button posting a
    deleted ID would look like it worked."""

    @pytest.mark.parametrize("path", [
        "/videos/zzzzzzzzzz9/unhide",
        "/videos/zzzzzzzzzz9/delete",
    ])
    def test_unknown_video_id_returns_404(self, client, path):
        assert client.post(path).status_code == 404

    def test_a_404_does_not_mutate(self, client):
        """The guard must run before the write, not alongside it."""
        client.post("/videos/aaaaaaaaaa1/change", json={"change": "archive"})
        assert client.post("/videos/zzzzzzzzzz9/delete").status_code == 404
        # the real hidden video is untouched by the failed delete
        assert b"aaaaaaaaaa1" in client.get("/hidden").data


class TestHiddenPaginationUrls:
    def test_append_param_is_not_carried_into_pagination_links(self, client, monkeypatch):
        monkeypatch.setattr("webapp.routes.PAGE_SIZE", 1)
        client.post("/videos/aaaaaaaaaa1/change", json={"change": "archive"})
        client.post("/videos/aaaaaaaaaa2/change", json={"change": "archive"})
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


@pytest.mark.parametrize("page, form", [("/", "filter-form"), ("/channels", "channel-filter-form")])
def test_only_the_forms_own_choices_change_the_list(client, page, form):
    """The theme choice in the left menu is a <select> too."""
    trigger = re.search(rf'id="{form}".*?hx-trigger="(.*?)"', client.get(page).text, re.S)[1]
    assert f"change from:(#{form} select)" in trigger
    assert "from:select" not in trigger and "from:input[type" not in trigger


def test_every_answer_replaces_the_video_container_itself(client, monkeypatch):
    """The answer has the container in it, so put inside the old one it would be there twice."""
    _run(client, "UPDATE videos SET channel_name = 'Channel ' || video_id")
    monkeypatch.setattr("webapp.routes.PAGE_SIZE", 1)
    page = client.get("/?group=channel&page=2").text
    swaps = re.findall(r'hx-target="#video-container"\s+hx-swap="(\w+)', page)
    assert len(swaps) == 3 and set(swaps) == {"outerHTML"}
