"""Changing a video, and putting it back as it was."""

import json

import pytest

from webapp.db import (
    VideoChange,
    add_to_watch_later,
    change_video,
    generate_rediscover_shelf,
    get_all_videos,
    get_current_rediscover_shelf,
    get_watch_later_queue,
    hide_video,
    put_back,
    record_visit,
    reorder_watch_later,
    set_favorite,
)
from webapp.video_filters import VideoListFilters

A, B, C, D, E = (f"aaaaaaaaaa{n}" for n in range(1, 6))


@pytest.fixture
def conn(db_conn):
    """All five videos in Watch Later and in Rediscover, in order."""
    for video_id in (A, B, C, D, E):
        add_to_watch_later(db_conn, video_id)
    db_conn.execute("UPDATE watch_later SET added_at = '2024-05-0' || position || 'T00:00:00+00:00'")
    db_conn.execute("DELETE FROM rediscover_shelf")
    db_conn.execute("INSERT INTO rediscover_shelf (generated_at, expires_at, pool, video_ids) VALUES "
                    "('2026-01-01T00:00:00+00:00', '2099-01-01T00:00:00+00:00', '[]', ?)",
                    (json.dumps([A, B, C, D, E]),))
    db_conn.commit()
    return db_conn


def _queue(conn):
    rows = conn.execute("SELECT v.video_id, w.position FROM watch_later w JOIN videos v ON v.id = w.video_id_fk "
                        "ORDER BY w.position").fetchall()
    assert [r["position"] for r in rows] == list(range(1, len(rows) + 1))
    return [r["video_id"] for r in rows]


def _shelf(conn):
    return json.loads(conn.execute("SELECT video_ids FROM rediscover_shelf").fetchone()[0])


def _everything(conn):
    return [[tuple(r) for r in conn.execute(sql)] for sql in (
        "SELECT * FROM videos ORDER BY id", "SELECT * FROM rediscover_shelf",
        "SELECT video_id_fk, position, added_at FROM watch_later ORDER BY position")]


@pytest.mark.parametrize("first, change", [
    (None, VideoChange.FAVORITE), (VideoChange.FAVORITE, VideoChange.UNFAVORITE),
    (VideoChange.UNQUEUE, VideoChange.QUEUE), (None, VideoChange.UNQUEUE),
    (None, VideoChange.ARCHIVE), (VideoChange.ARCHIVE, VideoChange.RESTORE),
    (None, VideoChange.UNSHELVE),
])
def test_each_change_can_be_put_back(conn, first, change):
    if first:
        change_video(conn, B, first)
    before = _everything(conn)
    was = change_video(conn, B, change)
    assert _everything(conn) != before
    put_back(conn, B, was)
    assert _everything(conn) == before


@pytest.mark.parametrize("change", VideoChange)
def test_asking_twice_changes_nothing_more(conn, change):
    change_video(conn, B, change)
    before = _everything(conn)
    assert change_video(conn, B, change) == {}
    assert _everything(conn) == before


def test_unknown_video(conn):
    assert change_video(conn, "zzzzzzzzzz9", VideoChange.FAVORITE) is None


def test_favoriting_only_favorites(conn):
    assert change_video(conn, B, VideoChange.FAVORITE) == {"favorite": False}
    assert B in _queue(conn) and B in _shelf(conn)
    row = conn.execute("SELECT personal_view_count, date_last_viewed FROM videos WHERE video_id = ?", (B,)).fetchone()
    assert tuple(row) == (3, None)


@pytest.mark.parametrize("archive", [lambda c: hide_video(c, B), lambda c: change_video(c, B, VideoChange.ARCHIVE)])
def test_archiving_leaves_every_list(conn, archive):
    archive(conn)
    assert _queue(conn) == [A, C, D, E] and _shelf(conn) == [A, C, D, E]


def test_queueing_leaves_rediscover(conn):
    change_video(conn, B, VideoChange.UNQUEUE)
    change_video(conn, B, VideoChange.QUEUE)
    assert _queue(conn) == [A, C, D, E, B] and _shelf(conn) == [A, C, D, E]


def test_put_back_after_the_list_changed(conn):
    was = change_video(conn, D, VideoChange.UNQUEUE)
    change_video(conn, A, VideoChange.UNQUEUE)
    change_video(conn, B, VideoChange.UNQUEUE)
    put_back(conn, D, was)
    assert _queue(conn) == [C, E, D]
    put_back(conn, D, was)
    assert _queue(conn) == [C, E, D]


def test_a_new_rediscover_set_is_left_alone(conn):
    was = change_video(conn, B, VideoChange.UNSHELVE)
    generate_rediscover_shelf(conn)
    before = _shelf(conn)
    put_back(conn, B, was)
    assert _shelf(conn) == before


def test_no_rediscover_set_yet(conn):
    conn.execute("DELETE FROM rediscover_shelf")
    assert change_video(conn, B, VideoChange.UNSHELVE) == {}


def test_gaps_left_by_older_versions_close(conn):
    conn.execute("UPDATE watch_later SET position = position * 10")
    reorder_watch_later(conn, A, 2)
    assert _queue(conn) == [B, A, C, D, E]


def test_both_lists_say_what_is_a_favorite(conn):
    set_favorite(conn, B, True)
    for rows in (get_watch_later_queue(conn), get_current_rediscover_shelf(conn)["videos"]):
        assert {r["video_id"] for r in rows if r["is_favorite"]} == {B}


def test_not_opened_means_never_opened(conn):
    """An old version let videos be marked watched by hand. That no longer counts."""
    conn.execute("UPDATE videos SET is_watched = personal_view_count = 0")
    assert {r["video_id"] for r in get_all_videos(conn, VideoListFilters(opened="no"))} == {A, D}
    first = get_all_videos(conn, VideoListFilters(sort="not-opened"))
    assert [r["video_id"] for r in first] == [D, A, C, B]
    generate_rediscover_shelf(conn)
    assert json.loads(conn.execute("SELECT pool FROM rediscover_shelf").fetchone()[0])[:2] == [A, D]


def test_opening_leaves_rediscover_only(conn):
    record_visit(conn, B)
    assert B not in _shelf(conn) and B in _queue(conn)
