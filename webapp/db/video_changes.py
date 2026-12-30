"""What the user does to a video: favorite, queue, archive, take off Rediscover. And undoing it.

Each change says what it altered, so that `put_back` can restore exactly that.
"""

import json
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from enum import StrEnum
from typing import TypedDict


class VideoChange(StrEnum):
    FAVORITE = "favorite"
    UNFAVORITE = "unfavorite"
    QUEUE = "queue"
    UNQUEUE = "unqueue"
    ARCHIVE = "archive"
    RESTORE = "restore"
    UNSHELVE = "unshelve"  # off this week's Rediscover


class Was(TypedDict, total=False):
    """How a video was before a change. Holds only what the change altered."""

    favorite: bool
    archived: bool
    archived_at: str | None
    queue: int | None  # place in Watch Later, from 1. None: it wasn't there
    queued_at: str
    shelf: int  # place in Rediscover, from 1
    shelf_set: str  # when that set was picked


@contextmanager
def _writing(conn: sqlite3.Connection) -> Iterator[None]:
    """One transaction, locked before it reads so that two tabs can't both change the same list."""
    with conn:
        if not conn.in_transaction:
            conn.execute("BEGIN IMMEDIATE")
        yield


def _now() -> str:
    return datetime.now(UTC).isoformat()


# --- Watch Later. Always saved whole, so positions are 1 to n whatever was stored before.

def _get_queue(conn: sqlite3.Connection) -> list[int]:
    return [r[0] for r in conn.execute("SELECT video_id_fk FROM watch_later ORDER BY position, id")]


def _save_order(conn: sqlite3.Connection, queue: list[int]) -> None:
    conn.executemany("UPDATE watch_later SET position = ? WHERE video_id_fk = ?",
                     [(place, pk) for place, pk in enumerate(queue, 1)])


def _enqueue(conn: sqlite3.Connection, pk: int, place: int | None = None, queued_at: str | None = None) -> bool:
    queue = _get_queue(conn)
    if pk in queue:
        return False
    queue.insert(len(queue) if place is None else place - 1, pk)
    conn.execute("INSERT INTO watch_later (video_id_fk, position, added_at) VALUES (?, 0, ?)", (pk, queued_at or _now()))
    _save_order(conn, queue)
    return True


def _dequeue(conn: sqlite3.Connection, pk: int) -> Was:
    queue = _get_queue(conn)
    if pk not in queue:
        return {}
    was: Was = {
        "queue": queue.index(pk) + 1,
        "queued_at": conn.execute("SELECT added_at FROM watch_later WHERE video_id_fk = ?", (pk,)).fetchone()[0],
    }
    conn.execute("DELETE FROM watch_later WHERE video_id_fk = ?", (pk,))
    queue.remove(pk)
    _save_order(conn, queue)
    return was


# --- Rediscover

def _get_shelf(conn: sqlite3.Connection) -> tuple[int, str, list[str]] | None:
    row = conn.execute(
        "SELECT id, generated_at, video_ids FROM rediscover_shelf ORDER BY generated_at DESC LIMIT 1").fetchone()
    return (row[0], row[1], json.loads(row[2])) if row else None


def _save_shelf(conn: sqlite3.Connection, shelf_id: int, video_ids: list[str]) -> None:
    conn.execute("UPDATE rediscover_shelf SET video_ids = ? WHERE id = ?", (json.dumps(video_ids), shelf_id))


def _unshelve(conn: sqlite3.Connection, video_id: str) -> Was:
    shelf = _get_shelf(conn)
    if not shelf or video_id not in shelf[2]:
        return {}
    shelf_id, picked, video_ids = shelf
    place = video_ids.index(video_id)
    del video_ids[place]
    _save_shelf(conn, shelf_id, video_ids)
    return {"shelf": place + 1, "shelf_set": picked}


# --- Changing a video

def change_video(conn: sqlite3.Connection, video_id: str, change: VideoChange) -> Was | None:
    """Make a change. Returns what it altered, {} if it was already so, None for an unknown video."""
    with _writing(conn):
        row = conn.execute("SELECT id, is_favorite, is_hidden, date_hidden FROM videos WHERE video_id = ?",
                           (video_id,)).fetchone()
        if row is None:
            return None
        pk, favorite, archived, archived_at = row
        match change:
            case VideoChange.FAVORITE | VideoChange.UNFAVORITE:
                wanted = change is VideoChange.FAVORITE
                if bool(favorite) is wanted:
                    return {}
                conn.execute("UPDATE videos SET is_favorite = ? WHERE id = ?", (wanted, pk))
                return {"favorite": bool(favorite)}
            case VideoChange.QUEUE:
                return {"queue": None, **_unshelve(conn, video_id)} if _enqueue(conn, pk) else {}
            case VideoChange.UNQUEUE:
                return _dequeue(conn, pk)
            case VideoChange.UNSHELVE:
                return _unshelve(conn, video_id)
            case VideoChange.ARCHIVE:
                if archived:
                    return {}
                conn.execute("UPDATE videos SET is_hidden = 1, date_hidden = ? WHERE id = ?", (_now(), pk))
                return {"archived": False, "archived_at": archived_at, **_dequeue(conn, pk), **_unshelve(conn, video_id)}
            case VideoChange.RESTORE:
                if not archived:
                    return {}
                conn.execute("UPDATE videos SET is_hidden = 0 WHERE id = ?", (pk,))
                return {"archived": True, "archived_at": archived_at}


def put_back(conn: sqlite3.Connection, video_id: str, was: Was) -> None:
    """Undo a change. Lists may have changed since: a place past the end goes last, a video
    already back isn't added twice, and a newer Rediscover set is left alone."""
    with _writing(conn):
        row = conn.execute("SELECT id FROM videos WHERE video_id = ?", (video_id,)).fetchone()
        if row is None:
            return
        pk = row[0]
        if "favorite" in was:
            conn.execute("UPDATE videos SET is_favorite = ? WHERE id = ?", (was["favorite"], pk))
        if "archived" in was:
            conn.execute("UPDATE videos SET is_hidden = ?, date_hidden = ? WHERE id = ?",
                         (was["archived"], was.get("archived_at"), pk))
        if "queue" in was:
            if was["queue"] is None:
                _dequeue(conn, pk)
            else:
                _enqueue(conn, pk, was["queue"], was.get("queued_at"))
        if "shelf" in was:
            shelf = _get_shelf(conn)
            if shelf and shelf[1] == was["shelf_set"] and video_id not in shelf[2]:
                shelf[2].insert(was["shelf"] - 1, video_id)
                _save_shelf(conn, shelf[0], shelf[2])


def record_visit(conn: sqlite3.Connection, video_id: str) -> None:
    """The user opened the video from Airchivist."""
    with _writing(conn):
        conn.execute("UPDATE videos SET personal_view_count = personal_view_count + 1, date_last_viewed = ? "
                     "WHERE video_id = ?", (_now(), video_id))
        _unshelve(conn, video_id)


def reorder_watch_later(conn: sqlite3.Connection, video_id: str, new_position: int) -> bool:
    """Move a video to a place in the queue, or the nearest there is. False if it isn't queued."""
    with _writing(conn):
        queue = _get_queue(conn)
        row = conn.execute("SELECT id FROM videos WHERE video_id = ?", (video_id,)).fetchone()
        if row is None or row[0] not in queue:
            return False
        queue.remove(row[0])
        queue.insert(max(new_position, 1) - 1, row[0])
        _save_order(conn, queue)
        return True


# --- The same changes, as the extension's routes ask for them

def set_favorite(conn: sqlite3.Connection, video_id: str, value: bool) -> None:
    change_video(conn, video_id, VideoChange.FAVORITE if value else VideoChange.UNFAVORITE)


def add_to_watch_later(conn: sqlite3.Connection, video_id: str) -> bool:
    """False if it was already there."""
    return bool(change_video(conn, video_id, VideoChange.QUEUE))


def remove_from_watch_later(conn: sqlite3.Connection, video_id: str) -> bool:
    """False if it wasn't there."""
    return bool(change_video(conn, video_id, VideoChange.UNQUEUE))


def hide_video(conn: sqlite3.Connection, video_id: str) -> None:
    change_video(conn, video_id, VideoChange.ARCHIVE)


def unhide_video(conn: sqlite3.Connection, video_id: str) -> None:
    change_video(conn, video_id, VideoChange.RESTORE)
