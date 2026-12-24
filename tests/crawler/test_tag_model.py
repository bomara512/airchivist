import sqlite3
from contextlib import closing

import pytest

from crawler.datastore import _SCHEMA, Datastore
from crawler.tag_model import COMPUTED_TAGS_MIGRATION, ensure_tag_model, is_migration_applied
from webapp.db import init_webapp_tables


@pytest.fixture
def conn():
    with closing(sqlite3.connect(":memory:")) as c:
        c.execute("PRAGMA foreign_keys = ON")
        c.executescript(_SCHEMA)
        ensure_tag_model(c)
        c.execute("INSERT INTO videos (id, video_id, url) VALUES (1, 'v1', 'u'), (2, 'v2', 'u')")
        yield c


def _tag(conn, name, *, is_tag=False, on=()):
    tag_id = conn.execute(
        "INSERT INTO tags (name, is_canonical) VALUES (?, ?)", (name, is_tag)
    ).lastrowid
    conn.executemany("INSERT INTO video_tags VALUES (?, ?)", [(v, tag_id) for v in on])
    return tag_id


def _include(conn, tag_id, pattern, match_type="exact"):
    conn.execute(
        "INSERT INTO tag_aliases (pattern, match_type, canonical_tag_id) VALUES (?, ?, ?)",
        (pattern, match_type, tag_id),
    )


def _edit(conn, video, tag_id, kind):
    conn.execute(
        "INSERT INTO video_tag_edits (video_id_fk, tag_id_fk, kind) VALUES (?, ?, ?)",
        (video, tag_id, kind),
    )


def _computed(conn, video=1):
    return sorted(r[0] for r in conn.execute(
        "SELECT t.name FROM video_tag_computed c JOIN tags t ON t.id = c.tag_id_fk "
        "WHERE c.video_id_fk = ?", (video,)))


class TestComputedTags:
    @pytest.mark.parametrize("pattern, match_type, yt_tag", [
        ("bread recipe", "exact", "bread recipe"),
        ("Bread Recipe", "exact", "bread recipe"),
        ("bread", "prefix", "bread recipe"),
        ("Bread", "prefix", "bread recipe"),
        ("recipe", "contains", "easy recipe ideas"),
    ])
    def test_an_include_gives_the_tag(self, conn, pattern, match_type, yt_tag):
        _tag(conn, yt_tag, on=[1])
        _include(conn, _tag(conn, "baking", is_tag=True), pattern, match_type)
        assert _computed(conn) == ["baking"]
        assert _computed(conn, 2) == []

    @pytest.mark.parametrize("pattern, match_type", [
        ("bread", "exact"), ("read", "prefix"), ("b%d", "contains"), ("b_ead", "prefix"),
    ])
    def test_a_pattern_that_does_not_match_gives_nothing(self, conn, pattern, match_type):
        _tag(conn, "bread recipe", on=[1])
        _include(conn, _tag(conn, "baking", is_tag=True), pattern, match_type)
        assert _computed(conn) == []

    def test_a_tag_includes_the_youtube_tag_of_its_own_name(self, conn):
        _tag(conn, "baking", is_tag=True, on=[1])
        assert _computed(conn) == ["baking"]

    def test_a_youtube_tag_nothing_includes_is_not_a_tag(self, conn):
        _tag(conn, "bread recipe", on=[1])
        assert _computed(conn) == []

    def test_an_include_whose_target_is_no_longer_a_tag_gives_nothing(self, conn):
        _tag(conn, "bread recipe", on=[1])
        _include(conn, _tag(conn, "baking"), "bread recipe")
        assert _computed(conn) == []

    def test_a_hand_added_tag_shows_without_any_include(self, conn):
        _edit(conn, 1, _tag(conn, "baking", is_tag=True), "added")
        assert _computed(conn) == ["baking"]

    def test_a_hand_removed_tag_stays_hidden_when_another_include_gives_it(self, conn):
        _tag(conn, "bread recipe", on=[1])
        _tag(conn, "sourdough", on=[1])
        baking = _tag(conn, "baking", is_tag=True)
        _include(conn, baking, "bread recipe")
        _edit(conn, 1, baking, "removed")
        _include(conn, baking, "sourdough")
        assert _computed(conn) == []

    def test_includes_say_which_youtube_tag_gave_the_tag(self, conn):
        recipe = _tag(conn, "bread recipe", on=[1])
        baking = _tag(conn, "baking", is_tag=True, on=[1])
        _include(conn, baking, "bread recipe")
        rows = conn.execute("SELECT * FROM video_tag_includes ORDER BY via_tag_id").fetchall()
        assert rows == [(1, baking, recipe), (1, baking, baking)]

    def test_only_added_and_removed_are_valid_edits(self, conn):
        with pytest.raises(sqlite3.IntegrityError):
            _edit(conn, 1, _tag(conn, "baking", is_tag=True), "maybe")


class TestSchemaSetup:
    def test_the_crawler_alone_creates_the_model(self, tmp_path):
        with Datastore(tmp_path / "t.db") as ds:
            assert ds._conn.execute("SELECT * FROM video_tag_computed").fetchall() == []

    def test_an_outdated_view_is_replaced(self, conn):
        conn.executescript("""
            DROP VIEW video_tag_computed;
            CREATE VIEW video_tag_computed AS SELECT 1 AS video_id_fk, 2 AS tag_id_fk;
        """)
        ensure_tag_model(conn)
        assert conn.execute("SELECT * FROM video_tag_computed").fetchall() == []

    def test_a_new_database_needs_no_switch_over(self, conn):
        assert is_migration_applied(conn, COMPUTED_TAGS_MIGRATION)

    def test_a_database_with_stored_links_still_needs_it(self, tmp_path):
        path = tmp_path / "old.db"
        with closing(sqlite3.connect(path)) as c:
            c.executescript(_SCHEMA)
            c.execute("INSERT INTO videos (id, video_id, url) VALUES (1, 'v1', 'u')")
            _tag(c, "baking", is_tag=True, on=[1])
            c.commit()
        init_webapp_tables(str(path))
        with closing(sqlite3.connect(path)) as c:
            assert not is_migration_applied(c, COMPUTED_TAGS_MIGRATION)

    def test_a_legacy_database_opened_by_the_crawler_first_keeps_its_favorites(self, tmp_path):
        """SQLite refuses RENAME COLUMN while a view names a column that doesn't exist
        yet. That error used to be swallowed as "already renamed"."""
        path = tmp_path / "legacy.db"
        with closing(sqlite3.connect(path)) as c:
            c.executescript("""
                CREATE TABLE videos (id INTEGER PRIMARY KEY, video_id TEXT UNIQUE, url TEXT,
                    personal_view_count INTEGER DEFAULT 0, is_favourite BOOLEAN DEFAULT 0);
                CREATE TABLE tags (id INTEGER PRIMARY KEY, name TEXT UNIQUE);
                INSERT INTO videos (video_id, url, is_favourite) VALUES ('v1', 'u', 1);
            """)
        with Datastore(path):
            pass
        init_webapp_tables(str(path))
        with closing(sqlite3.connect(path)) as c:
            assert c.execute("SELECT is_favorite FROM videos").fetchone()[0] == 1
            assert c.execute("SELECT * FROM video_tag_computed").fetchall() == []

    def test_both_spellings_of_the_favorite_column_become_one(self, tmp_path):
        path = tmp_path / "both.db"
        with closing(sqlite3.connect(path)) as c:
            c.executescript(_SCHEMA)
            c.executescript("""
                ALTER TABLE videos ADD COLUMN is_favourite BOOLEAN DEFAULT 0;
                ALTER TABLE videos ADD COLUMN is_favorite BOOLEAN DEFAULT 0;
                INSERT INTO videos (video_id, url, is_favourite, is_favorite)
                VALUES ('v1', 'u', 1, 0), ('v2', 'u', 0, 1), ('v3', 'u', 0, 0);
            """)
        for _ in range(2):
            init_webapp_tables(str(path))
        with closing(sqlite3.connect(path)) as c:
            assert [r[0] for r in c.execute("SELECT is_favorite FROM videos ORDER BY video_id")] == [1, 1, 0]
            assert "is_favourite" not in {r[1] for r in c.execute("PRAGMA table_info(videos)")}
