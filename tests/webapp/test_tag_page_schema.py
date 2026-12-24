import sqlite3
from contextlib import closing

import pytest

from crawler.datastore import _SCHEMA
from webapp.db import delete_tag, init_webapp_tables, tag_actions
from webapp.db import schema as schema_module
from webapp.db.tag_suggestions import get_suggestions_by_id, names_to_ask, save_suggestions

COMPUTED = "SELECT video_id_fk, tag_id_fk FROM video_tag_computed ORDER BY 1, 2"


@pytest.fixture
def old_db(tmp_path):
    """A database from before the new tag page, not yet migrated to it."""
    path = str(tmp_path / "old.db")
    with closing(sqlite3.connect(path)) as c:
        c.executescript(_SCHEMA)
    init_webapp_tables(path)
    with closing(sqlite3.connect(path)) as c:
        c.executescript("""
            DELETE FROM one_off_migrations WHERE name = 'tag_page';
            CREATE TABLE IF NOT EXISTS llm_suggestion_rejections (
                id INTEGER PRIMARY KEY, member_tag TEXT NOT NULL, canonical TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT '', UNIQUE(member_tag, canonical));
            INSERT INTO videos (id, video_id, url) VALUES (1, 'v1', 'u'), (2, 'v2', 'u');
            INSERT INTO tags (id, name, is_canonical, is_noise) VALUES
                (1, 'baking', 1, 0), (2, 'bread', 0, 1), (3, 'oven', 0, 0), (4, 'vlog', 0, 1);
            INSERT INTO video_tags VALUES (1, 2), (2, 2), (1, 3), (2, 4);
            INSERT INTO tag_aliases (pattern, canonical_tag_id) VALUES ('Bread', 1);
            INSERT INTO llm_suggestion_rejections (member_tag, canonical) VALUES
                ('Oven', 'Baking'), ('oven', '_noise'), ('oven', 'gone'), ('bread', 'baking');
        """)
    return path


def _all(path, sql):
    with closing(sqlite3.connect(path)) as c:
        return c.execute(sql).fetchall()


class TestMigration:
    def test_rejections_become_exclusions(self, old_db):
        init_webapp_tables(old_db)
        # Not 'bread': baking includes it, and an include wins.
        assert _all(old_db, "SELECT tag_id_fk, youtube_tag_id_fk FROM tag_exclusions") == [(1, 3)]

    def test_an_included_youtube_tag_stops_being_ignored(self, old_db):
        before = _all(old_db, COMPUTED)
        assert before == [(1, 1), (2, 1)]
        init_webapp_tables(old_db)
        assert _all(old_db, "SELECT name FROM tags WHERE is_noise = 1") == [("vlog",)]
        assert _all(old_db, COMPUTED) == before

    def test_runs_once(self, old_db):
        init_webapp_tables(old_db)
        with closing(sqlite3.connect(old_db)) as c, c:
            c.execute("UPDATE tags SET is_noise = 1 WHERE id = 2")
        init_webapp_tables(old_db)
        assert _all(old_db, "SELECT is_noise FROM tags WHERE id = 2") == [(1,)]

    def test_a_failure_changes_nothing(self, old_db, monkeypatch):
        monkeypatch.setattr(schema_module, "_TAG_PAGE_STEPS",
                            [*schema_module._TAG_PAGE_STEPS, "SELECT * FROM no_such_table"])
        with pytest.raises(sqlite3.OperationalError):
            init_webapp_tables(old_db)
        assert _all(old_db, "SELECT COUNT(*) FROM tag_exclusions") == [(0,)]
        assert _all(old_db, "SELECT is_noise FROM tags WHERE id = 2") == [(1,)]
        assert _all(old_db, "SELECT COUNT(*) FROM llm_suggestion_rejections") == [(4,)]

    def test_the_old_tables_go(self, old_db):
        init_webapp_tables(old_db)
        assert _all(old_db, "SELECT name FROM sqlite_master WHERE name LIKE 'llm%'") == []


@pytest.fixture
def conn(db_conn):
    db_conn.executescript("""
        INSERT INTO tags (id, name, is_canonical) VALUES (10, 'music', 1), (11, 'chords', 0),
            (12, 'strumming', 0), (13, 'once', 0);
        INSERT INTO video_tags VALUES (1, 11), (3, 11), (1, 12), (3, 12), (1, 13);
        UPDATE tags SET is_noise = 1 WHERE id = 2;
    """)
    return db_conn


def _row(name, kind, tag=None, new_name=None):
    return {"name": name, "kind": kind, "tag": tag, "new_name": new_name}


class TestSuggestions:
    def test_asks_only_about_unsorted_names_without_an_answer(self, conn):
        assert names_to_ask(conn) == ["chords", "guitar", "strumming"]
        save_suggestions(conn, ["chords", "guitar"], [_row("chords", "tag", tag="music")])
        assert names_to_ask(conn) == ["strumming"]
        assert names_to_ask(conn, retry_none=True) == ["guitar", "strumming"]

    def test_kinds(self, conn):
        save_suggestions(conn, ["chords", "guitar", "strumming"], [
            _row("chords", "tag", tag="Music"), _row("guitar", "new", new_name="Strings"),
            _row("strumming", "ignore")])
        assert get_suggestions_by_id(conn).get(11) == {"kind": "tag", "tag_id": 10, "name": "music"}
        assert get_suggestions_by_id(conn).get(1) == {"kind": "new", "tag_id": None, "name": "strings"}
        assert get_suggestions_by_id(conn).get(12) == {"kind": "ignore", "tag_id": None, "name": None}

    @pytest.mark.parametrize("answer, expected", [
        (_row("chords", "new", new_name="MUSIC"), {"kind": "tag", "tag_id": 10, "name": "music"}),
        (_row("chords", "tag", tag="no such tag"), None),
        (_row("chords", "new", new_name="  "), None),
        (_row("chords", "nonsense"), None),
    ])
    def test_odd_answers(self, conn, answer, expected):
        save_suggestions(conn, ["chords"], [answer])
        assert get_suggestions_by_id(conn).get(11) == expected
        assert "chords" not in names_to_ask(conn)

    def test_ignores_names_it_was_not_asked_about(self, conn):
        save_suggestions(conn, ["chords"], [_row("guitar", "ignore"), _row("invented", "ignore")])
        assert get_suggestions_by_id(conn).get(1) is None
        assert "guitar" in names_to_ask(conn)

    def test_an_excluded_tag_is_not_suggested_but_can_be_asked_again(self, conn):
        save_suggestions(conn, ["chords"], [_row("chords", "tag", tag="music")])
        conn.execute("INSERT INTO tag_exclusions (tag_id_fk, youtube_tag_id_fk) VALUES (10, 11)")
        assert get_suggestions_by_id(conn).get(11) is None
        assert "chords" not in names_to_ask(conn)
        assert "chords" in names_to_ask(conn, retry_none=True)

    def test_a_new_name_that_has_since_become_a_tag(self, conn):
        save_suggestions(conn, ["chords"], [_row("chords", "new", new_name="guitar")])
        conn.execute("UPDATE tags SET is_canonical = 1 WHERE name = 'guitar'")
        assert get_suggestions_by_id(conn).get(11) == {"kind": "tag", "tag_id": 1, "name": "guitar"}


class TestASuggestedNewTagOnceItExists:
    def _suggest(self, conn):
        save_suggestions(conn, ["chords", "strumming"],
                         [_row(n, "new", new_name="banjo") for n in ("chords", "strumming")])

    def _kinds(self, conn):
        return {i: (s["kind"], s["name"]) for i, s in get_suggestions_by_id(conn).items()}

    def test_it_follows_a_rename_and_goes_with_a_delete(self, conn):
        self._suggest(conn)
        tag = tag_actions.include_in_new_tag(conn, "banjo", ["chords"], None).tag_id
        assert self._kinds(conn)[12] == ("tag", "banjo")
        tag = tag_actions.rename_tag(conn, tag, "bluegrass")
        assert self._kinds(conn)[12] == ("tag", "bluegrass")
        delete_tag(conn, tag)
        assert self._kinds(conn) == {}

    def test_undoing_the_tag_makes_it_a_new_one_again(self, conn):
        self._suggest(conn)
        tag_actions.undo_action(conn, tag_actions.include_in_new_tag(conn, "banjo", ["chords"], None).undo)
        assert self._kinds(conn) == {11: ("new", "banjo"), 12: ("new", "banjo")}

    def test_a_name_with_a_comma_is_no_suggestion(self, conn):
        save_suggestions(conn, ["chords"], [_row("chords", "new", new_name="a, b")])
        assert get_suggestions_by_id(conn) == {} and "chords" in names_to_ask(conn, retry_none=True)
