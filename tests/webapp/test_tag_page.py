import pytest

from webapp.db import add_video_tag, hide_video, remove_video_tag
from webapp.db import tag_actions as act
from webapp.db import tag_page as page
from webapp.db.tag_suggestions import save_suggestions

MUSIC, FOOD = 10, 11
ODD = ["100%", "a_b", 'say "hi"', "it's", "back\\slash", "a/b", "<b>x</b>", "🍞 loaf", "éclair", "寿司"]


@pytest.fixture
def conn(db_conn):
    """Videos 1 and 3 have guitar, chords and riffs; 2 and 4 have thai food and spicy."""
    db_conn.executescript("""
        INSERT INTO tags (id, name, is_canonical) VALUES (10, 'music', 1), (11, 'food', 1),
            (12, 'chords', 0), (13, 'spicy', 0), (14, 'riffs', 0), (15, 'live music', 0),
            (16, 'silence', 1);
        INSERT INTO video_tags VALUES (1, 12), (3, 12), (2, 13), (4, 13), (1, 14), (3, 14), (3, 15);
        INSERT INTO tag_aliases (pattern, canonical_tag_id) VALUES
            ('Guitar', 10), ('thai food', 11), ('phantom', 11);
        INSERT INTO tag_groups (id, name, sort_order) VALUES (1, 'hobbies', 2), (2, 'kitchen', 1);
        INSERT INTO tag_group_members VALUES (2, 11);
        UPDATE tags SET is_noise = 1 WHERE name = 'spicy';
    """)
    return db_conn


def _names(rows):
    return [r["name"] for r in rows]


class TestSidebar:
    def test_everything_in_its_place(self, conn):
        side = page.get_sidebar(conn)
        assert (side["unsorted"], side["ignored"]) == (2, 1)
        assert [(g["name"], g["tags"]) for g in side["groups"]] == [
            ("kitchen", [{"id": FOOD, "name": "food", "videos": 2}]), ("hobbies", [])]
        assert [(t["name"], t["videos"]) for t in side["ungrouped"]] == [("music", 2), ("silence", 0)]


class TestUnsorted:
    def test_rows_and_suggestions(self, conn):
        save_suggestions(conn, ["chords"], [{"name": "chords", "kind": "tag", "tag": "music", "new_name": None}])
        assert page.get_unsorted(conn) == [
            {"name": "chords", "videos": 2, "suggestion": {"kind": "tag", "tag_id": MUSIC, "name": "music"},
             "asked": True},
            {"name": "riffs", "videos": 2, "suggestion": None, "asked": False}]
        act.exclude(conn, MUSIC, ["chords"])
        assert page.get_unsorted(conn)[0]["suggestion"] is None

    def test_follows_the_actions(self, conn):
        undo = act.include(conn, MUSIC, ["chords"]).undo
        assert _names(page.get_unsorted(conn)) == ["riffs"]
        act.undo_action(conn, undo)
        act.ignore(conn, ["riffs"])
        act.unignore(conn, ["spicy"])
        assert _names(page.get_unsorted(conn)) == ["chords", "spicy"]


class TestTag:
    def test_detail(self, conn):
        add_video_tag(conn, "aaaaaaaaaa5", FOOD)
        remove_video_tag(conn, "aaaaaaaaaa2", FOOD)
        tag = page.get_tag(conn, FOOD)
        assert (tag["name"], tag["videos"], tag["group_id"]) == ("food", 2, 2)
        assert [v["video_id"] for v in page.get_videos(conn, tag_id=tag["id"])] == ["aaaaaaaaaa4", "aaaaaaaaaa5"]
        assert [(e["video_id"], e["kind"]) for e in tag["edits"]] == [
            ("aaaaaaaaaa5", "added"), ("aaaaaaaaaa2", "removed")]
        assert tag["counts"] == {"included": 2, "could": 0, "excluded": 0, "shared": 0}

    @pytest.mark.parametrize("tag_id", [1, 999])
    def test_not_a_tag(self, conn, tag_id):
        assert page.get_tag(conn, tag_id) is None

    def test_included(self, conn):
        rows = page.get_tag_list(conn, FOOD, "included")
        assert [(r["name"], r["videos"], r["own"]) for r in rows] == [
            ("food", 0, True), ("thai food", 2, False), ("phantom", 0, False)]
        assert _names(page.get_tag_list(conn, FOOD, "included", "THAI")) == ["thai food"]

    def test_also_in(self, conn):
        conn.execute("INSERT INTO tag_aliases (pattern, canonical_tag_id) VALUES ('guitar', 11)")
        row = next(r for r in page.get_tag_list(conn, FOOD, "included") if r["name"] == "guitar")
        assert row["also_in"] == ["music"]
        assert page.get_tag(conn, FOOD)["counts"]["shared"] == 1

    def test_could_include(self, conn):
        rows = page.get_tag_list(conn, MUSIC, "could")
        # 'live music' shares a word, so it leads although it shares fewer videos.
        assert _names(rows) == ["live music", "chords", "riffs"]
        act.exclude(conn, MUSIC, ["chords"])
        act.ignore(conn, ["riffs"])
        assert _names(page.get_tag_list(conn, MUSIC, "could")) == ["live music"]

    def test_could_include_search_finds_any_youtube_tag(self, conn):
        act.exclude(conn, MUSIC, ["chords"])
        found = {r["name"]: r for q in ("thai", "spicy", "chords", "silence", "guitar")
                 for r in page.get_tag_list(conn, MUSIC, "could", q)}
        assert found["thai food"]["also_in"] == ["food"]
        assert found["spicy"]["ignored"] and found["chords"]["excluded"] and found["silence"]["is_tag"]
        assert "guitar" not in found  # already included

    def test_excluded(self, conn):
        act.exclude(conn, MUSIC, ["thai food"])
        assert [(r["name"], r["also_in"]) for r in page.get_tag_list(conn, MUSIC, "excluded")] == [
            ("thai food", ["food"])]
        assert page.get_tag_list(conn, MUSIC, "excluded", "zzz") == []

    def test_search_is_capped(self, conn):
        conn.executemany("INSERT INTO tags (name) VALUES (?)", [(f"bulk {i}",) for i in range(600)])
        assert len(page.get_tag_list(conn, MUSIC, "could", "bulk")) == 500

    @pytest.mark.parametrize("name", ODD)
    def test_odd_names(self, conn, name):
        conn.execute("INSERT INTO tags (id, name) VALUES (99, ?)", (name,))
        conn.execute("INSERT INTO video_tags VALUES (1, 99)")
        assert _names(page.get_tag_list(conn, MUSIC, "could", name.upper())) == [name]
        act.include(conn, MUSIC, [name])
        assert name in _names(page.get_tag_list(conn, MUSIC, "included", name))
        assert page.get_youtube_tag(conn, name, MUSIC)["videos"] == 1
        act.ignore(conn, [name])
        assert _names(page.get_ignored(conn, name)) == [name]


class TestYoutubeTag:
    def test_detail(self, conn):
        yt = page.get_youtube_tag(conn, "Chords")
        assert (yt["name"], yt["videos"], yt["ignored"], yt["is_tag"]) == ("chords", 2, False, False)
        assert yt["related"] == ["guitar", "riffs", "live music"]
        assert yt["common_tags"] == [{"id": MUSIC, "name": "music", "videos": 2}]
        assert yt["included_by"] == [] and yt["effect"] is None

    def test_an_excluded_tag_is_not_offered(self, conn):
        act.exclude(conn, MUSIC, ["chords"])
        assert page.get_youtube_tag(conn, "chords")["common_tags"] == []

    def test_unknown(self, conn):
        assert page.get_youtube_tag(conn, "never heard of it") is None

    def test_an_include_youtube_never_used(self, conn):
        yt = page.get_youtube_tag(conn, "phantom", FOOD)
        assert (yt["videos"], yt["included"], yt["effect"]) == (0, True, 0)

    def test_archived_videos_come_last(self, conn):
        hide_video(conn, "aaaaaaaaaa1")  # the most viewed of the two
        assert [v["video_id"] for v in page.get_videos(conn, name="chords")] == [
            "aaaaaaaaaa3", "aaaaaaaaaa1"]

    @pytest.mark.parametrize("setup", [
        lambda c: None,
        lambda c: act.include(c, MUSIC, ["chords"]),                  # a second reason
        lambda c: act.include(c, MUSIC, ["live music"]),              # one on some videos
        lambda c: add_video_tag(c, "aaaaaaaaaa5", MUSIC),
        lambda c: remove_video_tag(c, "aaaaaaaaaa1", MUSIC),
        lambda c: c.execute("INSERT INTO video_tag_edits (video_id_fk, tag_id_fk, kind) VALUES (1, 10, 'added')"),
        lambda c: c.execute("INSERT INTO video_tags VALUES (1, 10)"),  # its own name
    ])
    @pytest.mark.parametrize("name", ["guitar", "chords", "riffs", "live music", "thai food"])
    def test_effect_is_what_happens(self, conn, setup, name):
        setup(conn)
        conn.commit()

        def shown():
            return conn.execute(
                "SELECT COUNT(*) FROM video_tag_computed WHERE tag_id_fk = ?", (MUSIC,)).fetchone()[0]

        yt, before = page.get_youtube_tag(conn, name, MUSIC), shown()
        (act.exclude if yt["included"] else act.include)(conn, MUSIC, [name])
        assert yt["effect"] == abs(shown() - before)


class TestIgnored:
    def test_list(self, conn):
        assert page.get_ignored(conn) == [{"name": "spicy", "videos": 2}]
        assert page.get_ignored(conn, "x") == []


class TestReasons:
    def test_shown_and_removed(self, conn):
        act.include(conn, MUSIC, ["chords"])
        add_video_tag(conn, "aaaaaaaaaa1", FOOD)
        reasons = page.get_tag_reasons(conn, "aaaaaaaaaa1")
        assert reasons["shown"] == [
            {"id": FOOD, "name": "food", "via": [], "by_hand": True},
            {"id": MUSIC, "name": "music", "via": ["chords", "guitar"], "by_hand": False}]
        remove_video_tag(conn, "aaaaaaaaaa1", MUSIC)
        reasons = page.get_tag_reasons(conn, "aaaaaaaaaa1")
        assert _names(reasons["shown"]) == ["food"]
        assert reasons["removed"] == [{"id": MUSIC, "name": "music"}]

    def test_a_removal_that_no_longer_matters_is_not_offered(self, conn):
        remove_video_tag(conn, "aaaaaaaaaa1", MUSIC)
        act.exclude(conn, MUSIC, ["guitar"])
        assert page.get_tag_reasons(conn, "aaaaaaaaaa1")["removed"] == []

    def test_unknown_video(self, conn):
        assert page.get_tag_reasons(conn, "nope") is None


class TestCouldIncludeForAnEmptyTag:
    def _could(self, conn, name):
        tag = conn.execute("INSERT INTO tags (name, is_canonical) VALUES (?, 1)", (name,)).lastrowid
        return tag, lambda: [r["name"] for r in page.get_tag_list(conn, tag, "could")]

    def test_offers_youtube_tags_sharing_a_word_from_the_whole_library(self, conn):
        conn.executescript("""
            INSERT INTO tags (name, is_noise) VALUES ('banjo tabs', 0), ('easy banjo', 0), ('banjo hero', 1),
                ('ukulele', 0), ('banjo not on any video', 0);
            INSERT INTO video_tags SELECT 1, id FROM tags WHERE name IN ('banjo tabs', 'easy banjo', 'banjo hero', 'ukulele');
            INSERT INTO video_tags SELECT 2, id FROM tags WHERE name = 'easy banjo';
        """)
        tag, could = self._could(conn, "banjos")
        assert could() == ["easy banjo", "banjo tabs"]
        assert page.get_tag(conn, tag)["counts"]["could"] == 2
        conn.execute("INSERT INTO tag_exclusions (tag_id_fk, youtube_tag_id_fk) "
                     "SELECT ?, id FROM tags WHERE name = 'easy banjo'", (tag,))
        assert could() == ["banjo tabs"]

    def test_none(self, conn):
        assert self._could(conn, "zither")[1]() == []
