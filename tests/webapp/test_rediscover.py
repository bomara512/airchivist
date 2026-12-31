"""Which videos Rediscover picks. Leaving it and coming back are in test_video_changes.py."""
from datetime import UTC, datetime, timedelta

import pytest

from webapp.db import refresh_rediscover_shelf


@pytest.fixture
def save(db_conn):
    db_conn.execute("DELETE FROM videos")

    def add(*ids, saved, opened=None, **columns):
        """`saved` and `opened` are days ago."""
        def ago(days):
            return (datetime.now(UTC) - timedelta(days=days)).isoformat()
        row = {"url": "u", "fetch_status": "ok", "date_added": saved if saved is None else ago(saved),
               "date_last_viewed": opened if opened is None else ago(opened), "personal_view_count": opened is not None, **columns}
        db_conn.executemany(f"INSERT INTO videos (video_id, {', '.join(row)}) VALUES (?, {', '.join('?' * len(row))})",
                            [(vid, *row.values()) for vid in ids])
        db_conn.commit()
    return add


def names(prefix, count):
    return [f"{prefix}{i}" for i in range(count)]


def picks(conn):
    return {v["video_id"] for v in refresh_rediscover_shelf(conn)["videos"]}


def test_only_forgotten_ones(db_conn, save):
    save(*names("old", 15), saved=400)
    save(*names("opened-long-ago", 5), saved=400, opened=200)
    save(*names("new", 30), saved=170)
    save(*names("opened-lately", 30), saved=400, opened=170)
    assert picks(db_conn) == {*names("old", 15), *names("opened-long-ago", 5)}


def test_never_ones_in_watch_later(db_conn, save):
    save("queued", "free", saved=400)
    db_conn.execute("INSERT INTO watch_later (video_id_fk, position, added_at) "
                    "SELECT id, 1, date_added FROM videos WHERE video_id = 'queued'")
    assert picks(db_conn) == {"free"}


def test_never_archived_or_unavailable_ones(db_conn, save):
    save("archived", saved=400, is_hidden=1)
    save("gone", saved=400, fetch_status="deleted")
    assert picks(db_conn) == set()


def test_too_few_are_made_up_from_those_left_alone_longest(db_conn, save):
    save(*names("old", 3), saved=400)
    save(*names("newish", 40), saved=100)
    save(*names("new", 40), saved=1)
    chosen = [picks(db_conn) for _ in range(5)]
    for each in chosen:
        assert len(each) == 20 and each >= {*names("old", 3)}
        assert not each & {*names("new", 40)}
    assert len(set.union(*chosen)) > 20  # so that asking for new ones brings some


def test_dates_without_a_time_zone_or_missing(db_conn, save):
    save("unknown", saved=None)
    save(*names("old", 19), saved=400)
    save(*names("new", 60), saved=1)
    db_conn.execute("UPDATE videos SET date_added = datetime('now', '-1 day') WHERE video_id LIKE 'new%'")
    db_conn.execute("UPDATE videos SET date_added = '2020-01-01T00:00:00' WHERE video_id LIKE 'old%'")
    assert picks(db_conn) == {"unknown", *names("old", 19)}
