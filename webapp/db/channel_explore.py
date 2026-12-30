"""Explore: a set of channels put in front of the user until they are dealt with.

`explore_since` is when a channel joined the set; it is set only while a channel is showing.
`date_last_explored` is when it last left them. Favoriting or archiving a channel hides it from
Explore without clearing `explore_since`, so that undoing it brings the channel straight back.
The next visit to the page makes it final.

Both, and `date_last_opened`, are only ever written as datetime.now(UTC).isoformat(), so SQLite
can compare them as text.
"""

import sqlite3
from datetime import UTC, datetime

from webapp.db.channels import CARD_SELECT

EXPLORE_SIZE = 20  # as many as Rediscover

_CAN_SHOW = "c.source_url IS NOT NULL AND c.is_favorite = 0 AND c.is_hidden = 0"
_DEALT_WITH = "c.is_favorite = 1 OR c.is_hidden = 1 OR c.date_last_opened > c.explore_since"


def _ids(conn: sqlite3.Connection, sql: str, *params) -> list[str]:
    return [r[0] for r in conn.execute(sql, params)]


def _retire(conn: sqlite3.Connection, ids: list[str]) -> None:
    now = datetime.now(UTC).isoformat()
    conn.executemany("UPDATE channels SET explore_since = NULL, date_last_explored = ? WHERE channel_id = ?",
                     [(now, i) for i in ids])


def _fill_places(conn: sqlite3.Connection) -> None:
    showing = _ids(conn, f"SELECT c.channel_id FROM channels c WHERE c.explore_since IS NOT NULL AND {_CAN_SHOW} "
                         "ORDER BY c.explore_since, c.channel_id")
    # Too many after an Undo: the replacement goes, and still counts as never having been shown.
    conn.executemany("UPDATE channels SET explore_since = NULL WHERE channel_id = ?",
                     [(i,) for i in showing[EXPLORE_SIZE:]])
    if len(showing) >= EXPLORE_SIZE:
        return
    # Longest unseen first, where never seen ('') is longest of all.
    chosen = _ids(conn, f"""
        SELECT c.channel_id FROM channels c WHERE c.explore_since IS NULL AND {_CAN_SHOW}
         ORDER BY MAX(COALESCE(c.date_last_explored, ''), COALESCE(c.date_last_opened, '')),
                  EXISTS (SELECT 1 FROM videos v WHERE v.channel_id = c.channel_id), RANDOM()
         LIMIT ?""", EXPLORE_SIZE - len(showing))
    now = datetime.now(UTC).isoformat()
    conn.executemany("UPDATE channels SET explore_since = ? WHERE channel_id = ?", [(now, i) for i in chosen])


def get_explore(conn: sqlite3.Connection, *, new_visit: bool) -> list[dict]:
    """The channels showing. A `new_visit` first replaces those opened or otherwise dealt with."""
    dealt_with = f"SELECT c.channel_id FROM channels c WHERE c.explore_since IS NOT NULL AND ({_DEALT_WITH})"
    showing = _ids(conn, f"SELECT c.channel_id FROM channels c WHERE c.explore_since IS NOT NULL AND {_CAN_SHOW}")
    waiting = f"SELECT c.channel_id FROM channels c WHERE c.explore_since IS NULL AND {_CAN_SHOW} LIMIT 1"
    # Asked first because writing waits for anything else that is, such as a long import.
    if (len(showing) > EXPLORE_SIZE or (len(showing) < EXPLORE_SIZE and _ids(conn, waiting))
            or (new_visit and _ids(conn, dealt_with))):
        with conn:
            # Taken before reading again: a transaction that reads first can't write once
            # another has, and fails rather than waits.
            conn.execute("BEGIN IMMEDIATE")
            if new_visit:
                _retire(conn, _ids(conn, dealt_with))
            _fill_places(conn)
    rows = conn.execute(f"{CARD_SELECT} WHERE c.explore_since IS NOT NULL AND {_CAN_SHOW} "
                        "GROUP BY c.channel_id ORDER BY c.explore_since, c.channel_id")
    return [{**r, "opened": (r["date_last_opened"] or "") > r["explore_since"]} for r in map(dict, rows)]


def refresh_explore(conn: sqlite3.Connection) -> None:
    """Make room for a different set."""
    with conn:
        _retire(conn, _ids(conn, "SELECT channel_id FROM channels WHERE explore_since IS NOT NULL"))


def skip_explore(conn: sqlite3.Connection, channel_id: str) -> dict:
    """Not now: its place goes to another, and it waits its turn again. Returns its dates as they
    were, for `put_channel_back`, or {} if it wasn't showing."""
    with conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT explore_since, date_last_explored FROM channels "
                           "WHERE channel_id = ? AND explore_since IS NOT NULL", (channel_id,)).fetchone()
        if row is None:
            return {}
        _retire(conn, [channel_id])
    # With its old date it takes its old place again, and the newcomer, now one too many, leaves.
    return {"explore_since": row[0], "date_last_explored": row[1]}
