import sqlite3
from contextlib import closing
from datetime import datetime

import pytest

from tests.webapp.test_cli import make_db
from webapp import backup
from webapp.cli import main


def ask(path, sql):
    with closing(sqlite3.connect(path)) as conn:
        return conn.execute(sql).fetchall()


def change(path, sql):
    with closing(sqlite3.connect(path)) as conn, conn:
        conn.execute(sql)


def titles(path):
    return ask(path, "SELECT title FROM videos ORDER BY id")


@pytest.fixture
def db(tmp_path):
    return make_db(tmp_path)


@pytest.fixture
def folder(tmp_path):
    return tmp_path / "backups"


@pytest.fixture
def answer(monkeypatch):
    """Sets what the user types when asked, and keeps the question."""
    asked = []

    def say(text):
        monkeypatch.setattr("builtins.input", lambda prompt="": asked.append(prompt) or text)
        return asked
    return say


@pytest.fixture
def saved(db, folder):
    """A backup, after which every title in the library was lost."""
    path = backup.make_backup(db)
    change(db, "UPDATE videos SET title = 'spoiled'")
    return path


class TestBackup:
    def test_copies_the_library_into_a_dated_file_beside_it(self, db, folder):
        path = backup.make_backup(db, now=datetime(2026, 1, 2, 3, 4, 5))
        assert path == folder / "test-2026-01-02-030405.db"
        assert titles(path) == titles(db) != []

    def test_includes_changes_still_in_the_wal_file(self, db):
        with closing(sqlite3.connect(db)) as app:
            app.execute("PRAGMA wal_autocheckpoint = 0")
            app.execute("UPDATE videos SET title = 'just now'")
            app.commit()
            path = backup.make_backup(db)
        assert set(titles(path)) == {("just now",)}

    def test_is_a_single_file_that_needs_no_companions(self, db, folder):
        path = backup.make_backup(db)
        titles(path)
        assert [p.name for p in folder.iterdir()] == [path.name]

    def test_two_in_the_same_second_are_both_kept(self, db, folder):
        now = datetime(2026, 1, 2, 3, 4, 5)
        assert backup.make_backup(db, now=now) != backup.make_backup(db, now=now)
        assert len(list(folder.iterdir())) == 2

    def test_can_go_to_another_folder(self, db, tmp_path, capsys):
        main(["--db", db, "--backup", str(tmp_path / "usb drive")])
        [path] = (tmp_path / "usb drive").iterdir()
        assert titles(path) == titles(db)
        assert str(path) in capsys.readouterr().out

    def test_says_what_was_saved(self, db, folder, capsys):
        videos = len(titles(db))
        main(["--db", db, "--backup"])
        out = capsys.readouterr().out
        assert f"{videos} videos" in out
        assert str(next(folder.iterdir())) in out

    def test_a_damaged_library_is_reported_and_leaves_no_backup(self, tmp_path, folder, capsys):
        bad = tmp_path / "bad.db"
        bad.write_bytes(b"not a database" * 1000)
        with pytest.raises(SystemExit) as exc:
            main(["--db", str(bad), "--backup"])
        assert exc.value.code == 1
        assert "damaged" in capsys.readouterr().err
        assert list(folder.iterdir()) == []

    def test_a_copy_that_fails_its_check_is_deleted(self, db, folder, monkeypatch):
        def fail(path):
            raise backup.Damaged("it is damaged")
        monkeypatch.setattr(backup, "inspect", fail)
        with pytest.raises(backup.BackupError):
            backup.make_backup(db)
        assert list(folder.iterdir()) == []

    def test_a_folder_that_cannot_be_used_is_reported(self, db, capsys):
        with pytest.raises(SystemExit) as exc:
            main(["--db", db, "--backup", db])  # a file, not a folder
        assert exc.value.code == 1
        assert "Error:" in capsys.readouterr().err


class TestRestore:
    def test_puts_the_library_back(self, db, saved, answer):
        answer("y")
        main(["--db", db, "--restore", str(saved)])
        assert titles(db) == titles(saved)
        assert ("spoiled",) not in titles(db)

    def test_saves_the_current_library_first(self, db, saved, folder, answer, capsys):
        answer("y")
        main(["--db", db, "--restore", str(saved)])
        [before] = folder.glob("*-before-restore.db")
        assert set(titles(before)) == {("spoiled",)}
        assert str(before) in capsys.readouterr().out

    def test_an_open_web_app_sees_the_restored_library(self, db, saved, answer):
        answer("y")
        with closing(sqlite3.connect(db)) as app:
            assert set(app.execute("SELECT title FROM videos")) == {("spoiled",)}
            main(["--db", db, "--restore", str(saved)])
            assert app.execute("SELECT title FROM videos ORDER BY id").fetchall() == titles(saved)
            assert app.execute("PRAGMA journal_mode").fetchone()[0] == "wal"

    @pytest.mark.parametrize("reply", ["n", "", "maybe"])
    def test_anything_but_yes_changes_nothing(self, db, saved, folder, answer, capsys, reply):
        asked = answer(reply)
        main(["--db", db, "--restore", str(saved)])
        assert len(asked) == 1
        assert set(titles(db)) == {("spoiled",)}
        assert list(folder.iterdir()) == [saved]
        assert "Nothing was changed" in capsys.readouterr().out

    def test_with_nobody_to_ask_it_changes_nothing(self, db, saved, monkeypatch):
        def closed(prompt=""):
            raise EOFError
        monkeypatch.setattr("builtins.input", closed)
        main(["--db", db, "--restore", str(saved)])
        assert set(titles(db)) == {("spoiled",)}

    def test_an_older_backup_gets_the_tables_added_since(self, db, saved, answer):
        change(saved, "DROP TABLE watch_later")
        answer("y")
        main(["--db", db, "--restore", str(saved)])
        assert ask(db, "SELECT name FROM sqlite_master WHERE name = 'watch_later'")

    def test_restores_when_the_library_is_gone(self, db, saved, tmp_path, answer):
        for file in tmp_path.glob("test.db*"):
            file.unlink()
        answer("y")
        main(["--db", db, "--restore", str(saved)])
        assert titles(db) == titles(saved)

    def test_a_damaged_library_is_set_aside_not_deleted(self, db, saved, tmp_path, folder, answer):
        for file in tmp_path.glob("test.db-*"):
            file.unlink()
        (tmp_path / "test.db").write_bytes(b"not a database" * 1000)
        answer("y")
        main(["--db", db, "--restore", str(saved)])
        assert titles(db) == titles(saved)
        [aside] = folder.glob("*-damaged.db")
        assert aside.read_bytes().startswith(b"not a database")

    @pytest.mark.parametrize("make, says", [
        (lambda p: None, "no backup"),
        (lambda p: p.write_bytes(b"not a database" * 1000), "damaged"),
        (lambda p: change(p, "CREATE TABLE other (id)"), "isn't an Airchivist library"),
    ])
    def test_refuses_a_file_that_is_not_a_good_backup(self, db, tmp_path, answer, capsys, make, says):
        asked = answer("y")
        make(tmp_path / "wrong.db")
        before = titles(db)
        with pytest.raises(SystemExit) as exc:
            main(["--db", db, "--restore", str(tmp_path / "wrong.db")])
        assert exc.value.code == 1
        assert says in capsys.readouterr().err
        assert asked == []
        assert titles(db) == before

    def test_refuses_to_restore_the_library_onto_itself(self, db, answer, capsys):
        answer("y")
        with pytest.raises(SystemExit):
            main(["--db", db, "--restore", db])
        assert "itself" in capsys.readouterr().err

    def test_gives_up_when_something_keeps_the_library_busy(self, db, saved, answer, capsys, monkeypatch):
        monkeypatch.setattr(backup, "BUSY_SECONDS", 0.2)
        answer("y")
        with closing(sqlite3.connect(db)) as crawler:
            crawler.execute("BEGIN IMMEDIATE")
            with pytest.raises(SystemExit) as exc:
                main(["--db", db, "--restore", str(saved)])
            crawler.rollback()
        assert exc.value.code == 1
        assert "busy" in capsys.readouterr().err
        assert set(titles(db)) == {("spoiled",)}


def test_backup_and_restore_are_not_done_together(db, saved):
    with pytest.raises(SystemExit) as exc:
        main(["--db", db, "--backup", "--restore", str(saved)])
    assert exc.value.code == 2
