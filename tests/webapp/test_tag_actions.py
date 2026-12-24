import json

import pytest

from webapp.db import add_video_tag, delete_tag, merge_tags
from webapp.db import tag_actions as act
from webapp.db.errors import TagActionError, TagNameTaken
from webapp.db.groups import rename_tag_group
from webapp.db.tag_page import get_videos

MUSIC, FOOD, GUITAR, THAI = 10, 11, 1, 2


@pytest.fixture
def conn(db_conn):
    # guitar is included by both Tags, which is only possible as two capitalizations.
    db_conn.executescript("""
        INSERT INTO tags (id, name, is_canonical) VALUES (10, 'music', 1), (11, 'food', 1),
            (12, 'chords', 0), (13, 'spicy', 0);
        INSERT INTO video_tags VALUES (1, 12), (3, 12), (2, 13), (4, 13);
        INSERT INTO tag_aliases (pattern, canonical_tag_id) VALUES
            ('guitar', 10), ('Guitar', 11), ('thai food', 11);
        INSERT INTO tag_groups (id, name) VALUES (1, 'hobbies'), (2, 'kitchen');
        INSERT INTO tag_group_members VALUES (2, 11);
        UPDATE tags SET is_noise = 1 WHERE name = 'spicy';
        INSERT INTO tag_exclusions (tag_id_fk, youtube_tag_id_fk) VALUES (10, 12);
    """)
    return db_conn


def _dump(conn):
    return {name: sorted(map(tuple, conn.execute(sql))) for name, sql in {
        "tags": "SELECT id, name, is_canonical, is_noise FROM tags",
        "includes": "SELECT pattern, match_type, canonical_tag_id FROM tag_aliases",
        "exclusions": "SELECT tag_id_fk, youtube_tag_id_fk FROM tag_exclusions",
        "groups": "SELECT * FROM tag_group_members",
        "links": "SELECT * FROM video_tags",
        "shown": "SELECT * FROM video_tag_computed",
    }.items()}


def _includes(conn, name):
    return sorted(r[0] for r in conn.execute(
        "SELECT canonical_tag_id FROM tag_aliases WHERE LOWER(pattern) = ?", (name,)))


def _excluded(conn, tag_id):
    return sorted(r[0] for r in conn.execute(
        "SELECT t.name FROM tag_exclusions e JOIN tags t ON t.id = e.youtube_tag_id_fk "
        "WHERE e.tag_id_fk = ?", (tag_id,)))


def _ignored(conn):
    return sorted(r[0] for r in conn.execute("SELECT name FROM tags WHERE is_noise = 1"))


class TestInclude:
    def test_ends_in_that_tag_only(self, conn):
        result = act.include(conn, MUSIC, ["guitar"])
        assert _includes(conn, "guitar") == [MUSIC]
        assert (result.names, result.tag_id) == (["guitar"], MUSIC)

    def test_clears_ignored_and_the_exclusion(self, conn):
        act.include(conn, MUSIC, ["chords", "spicy"])
        assert _includes(conn, "chords") == _includes(conn, "spicy") == [MUSIC]
        assert _ignored(conn) == [] and _excluded(conn, MUSIC) == []

    def test_a_tags_name_must_be_merged_instead(self, conn):
        with pytest.raises(TagActionError, match="[Mm]erge"):
            act.include(conn, MUSIC, ["chords", "food"])
        assert _includes(conn, "chords") == []

    def test_its_own_name_and_no_change_are_not_reported(self, conn):
        act.include(conn, FOOD, ["thai food"])
        assert act.include(conn, FOOD, ["food", "thai food"]).names == []

    def test_many(self, conn):
        names = [f"yt {i} %_'\"/<é🍞" for i in range(500)]
        conn.executemany("INSERT INTO tags (name) VALUES (?)", [(n,) for n in names])
        before = _dump(conn)
        result = act.include(conn, MUSIC, names)
        assert result.names == names
        act.undo_action(conn, result.undo)
        assert _dump(conn) == before


class TestExclude:
    def test_keeps_the_other_tags_include(self, conn):
        act.exclude(conn, MUSIC, ["guitar"])
        assert _includes(conn, "guitar") == [FOOD]
        assert _excluded(conn, MUSIC) == ["chords", "guitar"]

    def test_can_refuse_something_not_included(self, conn):
        assert act.exclude(conn, FOOD, ["chords"]).names == ["chords"]
        assert _excluded(conn, FOOD) == ["chords"]

    def test_not_its_own_name(self, conn):
        with pytest.raises(TagActionError, match="own name"):
            act.exclude(conn, FOOD, ["food"])


    def test_an_include_youtube_never_used(self, conn):
        """Its name has no row of its own, but it is listed and can be acted on."""
        conn.execute("INSERT INTO tag_aliases (pattern, canonical_tag_id) VALUES ('phantom', 10)")
        conn.commit()
        undo = act.exclude(conn, MUSIC, ["phantom"]).undo
        assert _includes(conn, "phantom") == [] and "phantom" in _excluded(conn, MUSIC)
        act.undo_action(conn, undo)
        assert _includes(conn, "phantom") == [MUSIC]


class TestIgnore:
    def test_ignore_removes_every_include(self, conn):
        act.ignore(conn, ["guitar"])
        assert _includes(conn, "guitar") == [] and _ignored(conn) == ["guitar", "spicy"]

    def test_unignore(self, conn):
        assert act.unignore(conn, ["spicy", "chords"]).names == ["spicy"]
        assert _ignored(conn) == []

    def test_not_a_tag(self, conn):
        with pytest.raises(TagActionError, match="is a Tag"):
            act.ignore(conn, ["food"])


class TestNewTag:
    def test_from_a_selection(self, conn):
        result = act.include_in_new_tag(conn, " Strings ", ["guitar", "chords"], 1)
        name, is_tag = conn.execute(
            "SELECT name, is_canonical FROM tags WHERE id = ?", (result.tag_id,)).fetchone()
        assert (name, is_tag) == ("strings", 1)
        assert _includes(conn, "guitar") == _includes(conn, "chords") == [result.tag_id]
        assert (1, result.tag_id) in _dump(conn)["groups"]

    def test_named_after_one_of_the_selection(self, conn):
        result = act.include_in_new_tag(conn, "guitar", ["guitar", "chords"], None)
        assert result.tag_id == GUITAR
        assert _includes(conn, "guitar") == [] and _includes(conn, "chords") == [GUITAR]

    def test_takes_its_name_from_the_tag_that_includes_it(self, conn):
        assert act.new_tag(conn, "Thai Food", None) == THAI
        assert _includes(conn, "thai food") == []

    @pytest.mark.parametrize("call", [
        lambda c: act.new_tag(c, "MUSIC", None),
        lambda c: act.include_in_new_tag(c, "MUSIC", ["chords"], None),
    ])
    def test_an_existing_tag_is_refused(self, conn, call):
        before = _dump(conn)
        with pytest.raises(TagNameTaken) as e:
            call(conn)
        assert e.value.tag_id == MUSIC and _dump(conn) == before

    @pytest.mark.parametrize("name, group", [("  ", None), ("fresh", 99), ("a, b", None)])
    def test_bad_name_or_group(self, conn, name, group):
        before = _dump(conn)
        with pytest.raises(TagActionError):
            act.include_in_new_tag(conn, name, ["chords"], group)
        assert _dump(conn) == before


class TestMoveTag:
    def test_to_a_group_and_out(self, conn):
        act.move_tag(conn, FOOD, 1)
        assert _dump(conn)["groups"] == [(1, FOOD)]
        act.move_tag(conn, FOOD, None)
        assert _dump(conn)["groups"] == []

    def test_several_and_one_undo(self, conn):
        before = _dump(conn)
        result = act.move_tags(conn, {FOOD: 1, MUSIC: 1})
        assert _dump(conn)["groups"] == [(1, MUSIC), (1, FOOD)]
        act.undo_action(conn, result.undo)
        assert _dump(conn) == before

    def test_unknown_group(self, conn):
        with pytest.raises(TagActionError):
            act.move_tag(conn, FOOD, 99)
        assert _dump(conn)["groups"] == [(2, FOOD)]


ACTIONS = {
    "include": lambda c: act.include(c, MUSIC, ["guitar", "chords", "spicy"]),
    "exclude": lambda c: act.exclude(c, FOOD, ["guitar", "thai food", "chords"]),
    "ignore": lambda c: act.ignore(c, ["guitar", "chords"]),
    "unignore": lambda c: act.unignore(c, ["spicy"]),
    "move": lambda c: act.move_tag(c, FOOD, 1),
    "ungroup": lambda c: act.move_tag(c, FOOD, None),
    "new": lambda c: act.include_in_new_tag(c, "strings", ["guitar", "chords"], 1),
    "new, own name": lambda c: act.include_in_new_tag(c, "guitar", ["guitar", "chords"], None),
    "new, included name": lambda c: act.include_in_new_tag(c, "thai food", ["spicy"], 2),
}


class TestUndo:
    @pytest.mark.parametrize("name", ACTIONS)
    def test_restores_everything(self, conn, name):
        before = _dump(conn)
        result = ACTIONS[name](conn)
        assert _dump(conn) != before
        act.undo_action(conn, json.loads(json.dumps(result.undo)))
        assert _dump(conn) == before

    @pytest.mark.parametrize("name", ACTIONS)
    def test_twice_is_refused(self, conn, name):
        undo = ACTIONS[name](conn).undo
        act.undo_action(conn, undo)
        before = _dump(conn)
        with pytest.raises(TagActionError):
            act.undo_action(conn, undo)
        assert _dump(conn) == before

    def _refused(self, conn, undo):
        before = _dump(conn)
        with pytest.raises(TagActionError, match="changed since"):
            act.undo_action(conn, undo)
        assert _dump(conn) == before

    def test_refused_when_one_of_several_changed_since(self, conn):
        undo = act.ignore(conn, ["guitar", "chords"]).undo
        act.unignore(conn, ["chords"])
        self._refused(conn, undo)

    def test_refused_when_the_tag_it_came_from_is_gone(self, conn):
        undo = act.include(conn, MUSIC, ["thai food"]).undo
        conn.execute("UPDATE tags SET is_canonical = 0 WHERE id = ?", (FOOD,))
        conn.commit()
        self._refused(conn, undo)

    def test_refused_when_the_new_tag_was_given_more_since(self, conn):
        result = act.include_in_new_tag(conn, "strings", ["guitar"], None)
        act.include(conn, result.tag_id, ["chords"])
        self._refused(conn, result.undo)

    @pytest.mark.parametrize("sql", [
        "INSERT INTO video_tag_edits (video_id_fk, tag_id_fk, kind) VALUES (5, ?, 'added')",
        "INSERT INTO tag_exclusions (tag_id_fk, youtube_tag_id_fk) VALUES (?, 13)",
        "INSERT INTO tag_group_members (group_id, canonical_tag_id) VALUES (1, ?)",
    ])
    def test_refused_when_the_new_tag_was_used_since(self, conn, sql):
        result = act.include_in_new_tag(conn, "strings", ["guitar"], None)
        conn.execute(sql, (result.tag_id,))
        conn.commit()
        self._refused(conn, result.undo)

    def test_a_new_tags_name_youtube_has_used_since_stays_a_youtube_tag(self, conn):
        result = act.include_in_new_tag(conn, "strings", ["guitar"], None)
        conn.execute("INSERT INTO video_tags VALUES (5, ?)", (result.tag_id,))
        act.undo_action(conn, result.undo)
        assert conn.execute("SELECT is_canonical FROM tags WHERE name = 'strings'").fetchone()[0] == 0

    @pytest.mark.parametrize("undo", [
        {}, {"before": 1}, [], None, "x", {"before": {"guitar": {}}, "after": {}},
        {"before": {"guitar": None}, "after": {"guitar": None}},
        {"moves": [{"tag": "x", "before": [1], "after": [2]}]}, {"moves": 3},
    ])
    def test_nonsense_is_refused(self, conn, undo):
        before = _dump(conn)
        with pytest.raises(TagActionError):
            act.undo_action(conn, undo)
        assert _dump(conn) == before


@pytest.mark.parametrize("call", [
    lambda c, n: act.include(c, MUSIC, n), lambda c, n: act.exclude(c, MUSIC, n),
    lambda c, n: act.ignore(c, n), lambda c, n: act.unignore(c, n),
    lambda c, n: act.include_in_new_tag(c, "fresh", n, None),
])
@pytest.mark.parametrize("names", [[], ["guitar", "never heard of it"]])
def test_nothing_or_something_unknown(conn, call, names):
    before = _dump(conn)
    with pytest.raises(TagActionError):
        call(conn, names)
    assert _dump(conn) == before


@pytest.mark.parametrize("tag_id", [GUITAR, 999])
def test_not_a_tag(conn, tag_id):
    for call in (act.include, act.exclude):
        with pytest.raises(TagActionError):
            call(conn, tag_id, ["chords"])
    with pytest.raises(TagActionError):
        act.move_tag(conn, tag_id, 1)


def _shown(conn, tag_id):
    return sorted(r[0] for r in conn.execute(
        "SELECT video_id_fk FROM video_tag_computed WHERE tag_id_fk = ?", (tag_id,)))


def _changed_videos(conn, call):
    sql = "SELECT video_id_fk, group_concat(name) FROM (SELECT c.video_id_fk, t.name FROM video_tag_computed c " \
          "JOIN tags t ON t.id = c.tag_id_fk ORDER BY 1, 2) GROUP BY 1"
    before = dict(map(tuple, conn.execute(sql)))
    call()
    after = dict(map(tuple, conn.execute(sql)))
    return sum(before.get(v) != after.get(v) for v in before.keys() | after.keys())


class TestRename:
    def test_keeps_everything(self, conn):
        conn.executescript("""
            INSERT INTO video_tag_edits (video_id_fk, tag_id_fk, kind) VALUES (5, 11, 'added'), (4, 11, 'removed');
            INSERT INTO tag_exclusions (tag_id_fk, youtube_tag_id_fk) VALUES (11, 12);
            INSERT INTO tag_suggestions (youtube_tag_id_fk, kind, tag_id_fk) VALUES (13, 'tag', 11);
            INSERT INTO video_tags VALUES (3, 11);
        """)
        shown = _shown(conn, FOOD)
        new = act.rename_tag(conn, FOOD, " Cuisine ")
        assert _shown(conn, new) == shown
        dump = _dump(conn)
        assert (2, new) in dump["groups"] and (new, 12) in dump["exclusions"]
        assert ("food", "exact", new) in dump["includes"] and (3, FOOD) in dump["links"]
        assert (FOOD, "food", 0, 0) in dump["tags"] and (new, "cuisine", 1, 0) in dump["tags"]
        assert conn.execute("SELECT tag_id_fk FROM tag_suggestions").fetchone()[0] == new

    def test_a_hand_removal_outlasts_a_new_name_youtube_uses(self, conn):
        conn.executescript("INSERT INTO video_tag_edits (video_id_fk, tag_id_fk, kind) VALUES (2, 11, 'removed')")
        new = act.rename_tag(conn, FOOD, "spicy")  # on videos 2 and 4
        assert 2 not in _shown(conn, new) and 4 in _shown(conn, new)

    def test_same_name_in_capitals(self, conn):
        before = _dump(conn)
        assert act.rename_tag(conn, FOOD, "FOOD") == FOOD and _dump(conn) == before

    def test_taken(self, conn):
        before = _dump(conn)
        with pytest.raises(TagNameTaken) as e:
            act.rename_tag(conn, FOOD, "Music")
        assert e.value.tag_id == MUSIC and _dump(conn) == before

    def test_to_a_name_another_tag_includes(self, conn):
        new = act.rename_tag(conn, MUSIC, "thai food")
        assert new == THAI and _includes(conn, "thai food") == []

    def test_refusal_part_way_changes_nothing(self, conn):
        conn.execute("INSERT INTO tag_aliases (pattern, canonical_tag_id) VALUES ('music', 11)")
        conn.commit()
        before = _dump(conn)
        with pytest.raises(TagActionError, match="food"):
            act.rename_tag(conn, MUSIC, "tunes")
        assert _dump(conn) == before


class TestMerge:
    def test_exclusions_and_suggestions_move(self, conn):
        conn.executescript("""
            INSERT INTO tag_exclusions (tag_id_fk, youtube_tag_id_fk) VALUES (10, 2), (10, 11), (11, 13);
            INSERT INTO tag_suggestions (youtube_tag_id_fk, kind, tag_id_fk) VALUES (12, 'tag', 10);
        """)
        merge_tags(conn, MUSIC, FOOD)
        # food includes thai food, and its own name; those includes win.
        assert _excluded(conn, FOOD) == ["chords", "spicy"]
        assert _excluded(conn, MUSIC) == []
        assert conn.execute("SELECT tag_id_fk FROM tag_suggestions").fetchone()[0] == FOOD

    def test_what_the_source_included_stops_being_excluded(self, conn):
        conn.executescript("INSERT INTO tag_exclusions (tag_id_fk, youtube_tag_id_fk) VALUES (10, 2)")
        merge_tags(conn, FOOD, MUSIC)
        assert _excluded(conn, MUSIC) == ["chords"]

    def test_taking_the_name_from_a_third_tag(self, conn):
        conn.executescript("""
            INSERT INTO tags (id, name, is_canonical) VALUES (20, 'concerts', 1);
            INSERT INTO tag_aliases (pattern, canonical_tag_id) VALUES ('Music', 20);
        """)
        with pytest.raises(TagActionError, match="concerts"):
            merge_tags(conn, MUSIC, FOOD)
        assert act.preview_merge(conn, MUSIC, FOOD)["third_tag"] == "concerts"
        merge_tags(conn, MUSIC, FOOD, take_name=True)
        assert _includes(conn, "music") == [FOOD]

    def test_preview_is_what_happens(self, conn):
        before = _dump(conn)
        preview = act.preview_merge(conn, MUSIC, FOOD)
        assert _dump(conn) == before and preview["third_tag"] is None
        assert preview["videos"] == _changed_videos(conn, lambda: merge_tags(conn, MUSIC, FOOD)) > 0


class TestDelete:
    def test_forgets_exclusions_and_suggestions(self, conn):
        conn.executescript("INSERT INTO tag_suggestions (youtube_tag_id_fk, kind, tag_id_fk) VALUES (12, 'tag', 10)")
        delete_tag(conn, MUSIC)
        assert _excluded(conn, MUSIC) == []
        assert conn.execute("SELECT COUNT(*) FROM tag_suggestions").fetchone()[0] == 0


class TestPreviewNewTag:
    @pytest.mark.parametrize("name, expected", [
        ("Chords", {"videos": 2, "taken_from": None, "existing_tag_id": None}),
        ("thai food", {"videos": 2, "taken_from": "food", "existing_tag_id": None}),
        ("unheard of", {"videos": 0, "taken_from": None, "existing_tag_id": None}),
        ("music", {"videos": 0, "taken_from": None, "existing_tag_id": MUSIC}),
    ])
    def test_preview(self, conn, name, expected):
        assert act.preview_new_tag(conn, name) == expected
        if expected["existing_tag_id"] is None:
            assert len(_shown(conn, act.new_tag(conn, name, None))) == expected["videos"]


class TestRenameGroup:
    def test_rename(self, conn):
        rename_tag_group(conn, 1, " Pastimes ")
        assert conn.execute("SELECT name FROM tag_groups WHERE id = 1").fetchone()[0] == "Pastimes"

    @pytest.mark.parametrize("group, name", [(1, "kitchen"), (1, "Kitchen"), (1, " "), (99, "x")])
    def test_refused(self, conn, group, name):
        with pytest.raises(TagActionError):
            rename_tag_group(conn, group, name)

    def test_only_its_capitals(self, conn):
        rename_tag_group(conn, 1, "Hobbies")


class TestVideosOfATag:
    """guitar (videos 1 and 3) gives music; food also includes it."""

    def _rows(self, conn, **where):
        return {v["video_id"][-1]: (v["shown"], v["edit"], v["via"]) for v in get_videos(conn, tag_id=MUSIC, **where)}

    def test_each_says_why(self, conn):
        act.include(conn, MUSIC, ["chords"])
        assert self._rows(conn) == {"1": (True, None, ["chords", "guitar"]), "3": (True, None, ["chords", "guitar"])}

    def test_remove_and_undo(self, conn):
        before = _dump(conn)
        result = act.remove_from_videos(conn, MUSIC, ["aaaaaaaaaa1", "aaaaaaaaaa3"])
        assert self._rows(conn) == {}
        assert self._rows(conn, name="guitar") == {n: (False, "removed", ["guitar"]) for n in "13"}
        assert _includes(conn, "guitar") == [MUSIC, FOOD] and result.changed == 2
        act.undo_action(conn, json.loads(json.dumps(result.undo)))
        assert _dump(conn) == before

    def test_one_added_by_hand_is_just_forgotten(self, conn):
        add_video_tag(conn, "aaaaaaaaaa2", MUSIC)
        assert self._rows(conn)["2"] == (True, "added", [])
        undo = act.remove_from_videos(conn, MUSIC, ["aaaaaaaaaa2"]).undo
        assert conn.execute("SELECT COUNT(*) FROM video_tag_edits").fetchone()[0] == 0
        act.undo_action(conn, undo)
        assert self._rows(conn)["2"] == (True, "added", [])

    def test_put_back(self, conn):
        act.remove_from_videos(conn, MUSIC, ["aaaaaaaaaa1"])
        result = act.put_back_on_videos(conn, MUSIC, ["aaaaaaaaaa1", "aaaaaaaaaa3"])
        assert result.changed == 1 and set(self._rows(conn)) == {"1", "3"}
        act.undo_action(conn, result.undo)
        assert set(self._rows(conn)) == {"3"}

    def test_nothing_to_do_and_refusals(self, conn):
        assert act.remove_from_videos(conn, MUSIC, ["aaaaaaaaaa2"]).changed == 0
        for tag, videos in ((MUSIC, []), (MUSIC, ["aaaaaaaaaa1", "nope"]), (GUITAR, ["aaaaaaaaaa1"])):
            with pytest.raises(TagActionError):
                act.remove_from_videos(conn, tag, videos)
        assert set(self._rows(conn)) == {"1", "3"}

    def test_undo_after_another_edit_is_refused(self, conn):
        undo = act.remove_from_videos(conn, MUSIC, ["aaaaaaaaaa1", "aaaaaaaaaa3"]).undo
        add_video_tag(conn, "aaaaaaaaaa1", MUSIC)
        with pytest.raises(TagActionError, match="changed since"):
            act.undo_action(conn, undo)
        assert set(self._rows(conn)) == {"1"}

    def test_a_removal_survives_removing_again_after_an_exclude(self, conn):
        act.remove_from_videos(conn, MUSIC, ["aaaaaaaaaa1"])
        act.exclude(conn, MUSIC, ["guitar"])
        assert act.remove_from_videos(conn, MUSIC, ["aaaaaaaaaa1", "aaaaaaaaaa3"]).changed == 0
        act.include(conn, MUSIC, ["guitar"])
        assert set(self._rows(conn)) == {"3"}

    def test_put_back_really_puts_it_back(self, conn):
        act.remove_from_videos(conn, MUSIC, ["aaaaaaaaaa1"])
        act.exclude(conn, MUSIC, ["guitar"])
        before = _dump(conn)
        result = act.put_back_on_videos(conn, MUSIC, ["aaaaaaaaaa1"])
        assert result.changed == 1 and self._rows(conn) == {"1": (True, "added", [])}
        act.undo_action(conn, result.undo)
        assert _dump(conn) == before

    def test_forgetting_an_edit_can_be_undone(self, conn):
        act.remove_from_videos(conn, MUSIC, ["aaaaaaaaaa1"])
        result = act.forget_edits(conn, MUSIC, ["aaaaaaaaaa1"])
        assert set(self._rows(conn)) == {"1", "3"}
        act.undo_action(conn, result.undo)
        assert set(self._rows(conn)) == {"3"}
