import sqlite3
from contextlib import closing
from unittest.mock import patch

import pytest

from webapp.cli import main


def make_db(tmp_path):
    from tests.webapp.conftest import SEED_SQL, _setup_db
    db_path = str(tmp_path / "test.db")
    _setup_db(db_path)
    conn = sqlite3.connect(db_path)
    conn.executescript(SEED_SQL)
    conn.close()
    return db_path


class TestWebappCLI:
    def test_starts_with_valid_db(self, tmp_path):
        db_path = make_db(tmp_path)
        with patch("webapp.cli.create_app") as mock_app:
            mock_app.return_value.run = lambda **kw: None
            main(["--db", db_path])
            mock_app.assert_called_once_with(db_path, host="127.0.0.1")

    def test_default_host_and_port(self, tmp_path):
        db_path = make_db(tmp_path)
        run_kwargs = {}
        with patch("webapp.cli.create_app") as mock_app:
            mock_app.return_value.run = lambda **kw: run_kwargs.update(kw)
            main(["--db", db_path])
        assert run_kwargs.get("host") == "127.0.0.1"
        assert run_kwargs.get("port") == 5000

    def test_custom_host_and_port(self, tmp_path):
        db_path = make_db(tmp_path)
        run_kwargs = {}
        with patch("webapp.cli.create_app") as mock_app:
            mock_app.return_value.run = lambda **kw: run_kwargs.update(kw)
            main(["--db", db_path, "--host", "0.0.0.0", "--port", "8080"])
        assert run_kwargs.get("host") == "0.0.0.0"
        assert run_kwargs.get("port") == 8080

    def test_debug_flag(self, tmp_path):
        db_path = make_db(tmp_path)
        run_kwargs = {}
        with patch("webapp.cli.create_app") as mock_app:
            mock_app.return_value.run = lambda **kw: run_kwargs.update(kw)
            main(["--db", db_path, "--debug"])
        assert run_kwargs.get("debug") is True

    def test_missing_db_exits(self, tmp_path):
        with pytest.raises(SystemExit) as exc_info:
            main(["--db", str(tmp_path / "nonexistent.db")])
        assert exc_info.value.code == 1


class TestTagMaintenance:
    @pytest.fixture
    def db(self, tmp_path):
        """'guitar' is a Tag that 'strings' includes, with the copy the old code stored."""
        path = make_db(tmp_path)
        with closing(sqlite3.connect(path)) as conn:
            conn.executescript("""
                UPDATE tags SET is_canonical = 1 WHERE name = 'guitar';
                INSERT INTO tags (id, name, is_canonical) VALUES (3, 'strings', 1);
                INSERT INTO tag_aliases (pattern, canonical_tag_id) VALUES ('guitar', 3);
                INSERT INTO video_tags VALUES (1, 3), (3, 3);
                DELETE FROM one_off_migrations;
            """)
        return path

    def _links(self, path):
        with closing(sqlite3.connect(path)) as conn:
            return conn.execute("SELECT COUNT(*) FROM video_tags").fetchone()[0]

    def test_migrating_is_a_dry_run_until_apply(self, db, capsys):
        main(["--db", db, "--migrate-computed-tags"])
        assert self._links(db) == 6
        assert "--apply" in capsys.readouterr().out
        main(["--db", db, "--migrate-computed-tags", "--apply"])
        assert self._links(db) == 4

    def test_migrating_twice_exits_1(self, db, capsys):
        main(["--db", db, "--migrate-computed-tags", "--apply"])
        with pytest.raises(SystemExit) as exc:
            main(["--db", db, "--migrate-computed-tags", "--apply"])
        assert exc.value.code == 1
        assert "already" in capsys.readouterr().err

    def test_reviewing_before_migrating_exits_1(self, db, capsys):
        with pytest.raises(SystemExit) as exc:
            main(["--db", db, "--review-tag-overlaps"])
        assert exc.value.code == 1
        assert "--migrate-computed-tags" in capsys.readouterr().err

    def test_reviewing_asks_and_merges(self, db, monkeypatch, capsys):
        main(["--db", db, "--migrate-computed-tags", "--apply"])
        main(["--db", db, "--review-tag-overlaps", "--dry-run"])
        assert "guitar" in capsys.readouterr().out
        monkeypatch.setattr("builtins.input", lambda _: "")
        main(["--db", db, "--review-tag-overlaps"])
        with closing(sqlite3.connect(db)) as conn:
            assert conn.execute("SELECT name FROM tags WHERE is_canonical = 1").fetchall() == [("strings",)]

    def test_ctrl_c_during_the_review_stops_cleanly(self, db, monkeypatch, capsys):
        main(["--db", db, "--migrate-computed-tags", "--apply"])
        def interrupt(_):
            raise KeyboardInterrupt
        monkeypatch.setattr("builtins.input", interrupt)
        main(["--db", db, "--review-tag-overlaps"])
        assert "saved" in capsys.readouterr().out

    @pytest.mark.parametrize("args", [
        ["--apply"], ["--dry-run"], ["--review-tag-overlaps", "--apply"],
        ["--migrate-computed-tags", "--dry-run"], ["--migrate-computed-tags", "--review-tag-overlaps"],
    ])
    def test_flags_that_do_not_go_together_are_refused(self, db, args):
        with pytest.raises(SystemExit) as exc:
            main(["--db", db, *args])
        assert exc.value.code == 2

    def test_normalizing_works_on_a_database_from_before_computed_tags(self, tmp_path):
        from crawler.datastore import _SCHEMA
        path = str(tmp_path / "old.db")
        with closing(sqlite3.connect(path)) as conn:
            conn.executescript(_SCHEMA)
            conn.executescript("INSERT INTO tags (name) VALUES ('folk'), ('Folk');")
        main(["--db", path, "--normalize-tags"])
        with closing(sqlite3.connect(path)) as conn:
            assert conn.execute("SELECT name FROM tags").fetchall() == [("folk",)]
