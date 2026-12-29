"""Dated, checked copies of the library, and putting one back.

Both directions use SQLite's own copying, never a file copy. It includes what is still in the
`-wal` file, and it writes a restored library as one transaction, so the web app can stay open.
"""
import sqlite3
import time
from contextlib import closing
from datetime import datetime
from pathlib import Path
from typing import NamedTuple

from webapp.db import init_webapp_tables

BUSY_SECONDS = 10.0


class BackupError(Exception):
    """Nothing was copied. The message is shown to the user."""


class Damaged(BackupError):
    pass


class Contents(NamedTuple):
    videos: int
    tags: int
    channels: int

    def __str__(self) -> str:
        return f"{self.videos:,} videos, {self.channels:,} channels"


def _open_read_only(path: Path) -> sqlite3.Connection:
    return sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)


def _explain(path: Path, exc: sqlite3.Error) -> BackupError:
    if exc.sqlite_errorcode & 0xFF in (sqlite3.SQLITE_CORRUPT, sqlite3.SQLITE_NOTADB):
        return Damaged(f"{path} is damaged or isn't a database")
    return BackupError(f"couldn't read or write {path}: {exc}")


def inspect(path: Path) -> Contents:
    """Check every page of a library and count what is in it."""
    try:
        with closing(_open_read_only(path)) as conn:
            if conn.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise Damaged(f"{path} is damaged")
            tables = {name for (name,) in conn.execute("SELECT name FROM sqlite_master")}
            if not {"videos", "tags", "channels"} <= tables:
                raise BackupError(f"{path} isn't an Airchivist library")
            return Contents(*(conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
                              for table in Contents._fields))
    except sqlite3.Error as exc:
        raise _explain(path, exc) from exc


def _copy(source: Path, target: Path) -> None:
    give_up = time.monotonic() + BUSY_SECONDS

    def check_time(status: int, remaining: int, total: int) -> None:
        # Without this, sqlite3 waits for a busy database forever.
        if status != sqlite3.SQLITE_DONE and time.monotonic() > give_up:
            raise BackupError(f"{target} is busy. Is the crawler running? Try again when it's done")

    try:
        with closing(_open_read_only(source)) as src, closing(sqlite3.connect(target)) as dst:
            src.backup(dst, progress=check_time)
    except sqlite3.Error as exc:
        problem = _explain(source, exc)
        raise problem if isinstance(problem, Damaged) else BackupError(
            f"couldn't copy {source} to {target}: {exc}") from exc


def _new_path(folder: Path, name: str) -> Path:
    path, n = folder / f"{name}.db", 2
    while path.exists():
        path, n = folder / f"{name}-{n}.db", n + 1
    return path


def _name(library: Path, now: datetime | None) -> str:
    return f"{library.stem}-{now or datetime.now():%Y-%m-%d-%H%M%S}"


def make_backup(library: str | Path, folder: str | Path | None = None, *,
                now: datetime | None = None, note: str = "") -> Path:
    """Copy the library to a new dated file, check the copy, and return its path."""
    library = Path(library)
    folder = Path(folder) if folder else library.resolve().parent / "backups"
    folder.mkdir(parents=True, exist_ok=True)
    path = _new_path(folder, _name(library, now) + note)
    try:
        _copy(library, path)
        # The copy inherits WAL mode; without this, opening it would create companion files.
        with closing(sqlite3.connect(path)) as conn:
            conn.execute("PRAGMA journal_mode = DELETE")
        path.with_name(f"{path.name}-shm").unlink(missing_ok=True)  # left behind by leaving WAL mode
        inspect(path)
    except BaseException:
        for leftover in folder.glob(f"{path.name}*"):
            leftover.unlink()
        raise
    return path


def _set_aside(library: Path) -> Path:
    folder = library.resolve().parent / "backups"
    folder.mkdir(exist_ok=True)
    aside = _new_path(folder, _name(library, None) + "-damaged")
    for suffix in ("", "-wal", "-shm"):
        part = library.with_name(library.name + suffix)
        if part.exists():
            part.rename(f"{aside}{suffix}")
    return aside


def check_restore(library: str | Path, backup: str | Path) -> Contents:
    """What the backup holds, or BackupError if it can't be restored."""
    library, backup = Path(library), Path(backup)
    if not backup.is_file():
        raise BackupError(f"there is no backup at {backup}")
    if library.exists() and library.samefile(backup):
        raise BackupError("a library can't be restored from itself")
    return inspect(backup)


def restore(library: str | Path, backup: str | Path) -> Path | None:
    """Replace the library with a backup. Returns where the replaced one was kept, if there was one."""
    library, backup = Path(library), Path(backup)
    check_restore(library, backup)
    kept = None
    if library.exists():
        try:
            kept = make_backup(library, note="-before-restore")
        except Damaged:
            kept = _set_aside(library)
    _copy(backup, library)
    init_webapp_tables(str(library))  # an older backup may lack newer tables
    return kept
