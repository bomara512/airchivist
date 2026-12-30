import sqlite3
import threading

import pytest

from webapp.db import (
    archive_channel,
    channel_explore,
    get_explore,
    put_channel_back,
    record_channel_opened,
    refresh_explore,
    refresh_rediscover_shelf,
    restore_channel,
    set_channel_favorite,
    skip_explore,
)

REAL_SIZE = channel_explore.EXPLORE_SIZE


@pytest.fixture(autouse=True)
def six_at_a_time(monkeypatch):
    """How channels take turns doesn't depend on how many show, and six are easier to follow."""
    monkeypatch.setattr(channel_explore, "EXPLORE_SIZE", 6)


@pytest.fixture
def real_size(six_at_a_time, monkeypatch):
    monkeypatch.setattr(channel_explore, "EXPLORE_SIZE", REAL_SIZE)


@pytest.fixture
def keep(db_conn):
    def add(*ids, **columns):
        for cid in ids:
            row = {"channel_id": cid, "channel_name": cid, "channel_url": "u", "source_url": cid, **columns}
            db_conn.execute(
                f"INSERT INTO channels ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})", [*row.values()])
        db_conn.commit()
    return add


def showing(conn, new_visit=False):
    return [r["channel_id"] for r in get_explore(conn, new_visit=new_visit)]


def names(count, prefix="UC"):
    return [f"{prefix}{i:02}" for i in range(count)]


def test_shows_as_many_as_rediscover(db_conn, keep, real_size):
    keep(*names(30))
    db_conn.executemany("INSERT INTO videos (video_id, url, date_added, fetch_status) VALUES (?, 'u', '2024-01-01', 'ok')",
                        [(f"more{i}",) for i in range(30)])
    db_conn.commit()
    assert len(showing(db_conn)) == len(refresh_rediscover_shelf(db_conn)["videos"]) == 20


def test_a_smaller_set_already_showing_is_added_to(db_conn, keep, real_size):
    keep(*names(6, "UCshown"), explore_since="2024-01-01T00:00:00+00:00")
    keep(*names(30))
    got = showing(db_conn)
    assert got[:6] == names(6, "UCshown") and len(got) == 20


def test_a_set_is_kept(db_conn, keep):
    keep(*names(10))
    first = showing(db_conn, new_visit=True)
    assert len(set(first)) == 6
    assert showing(db_conn, new_visit=True) == first == showing(db_conn)


def test_is_not_always_the_same_set(db_conn, keep):
    keep(*names(60))
    first = showing(db_conn)
    db_conn.execute("UPDATE channels SET explore_since = NULL")
    db_conn.commit()
    assert showing(db_conn) != first


def test_channels_without_saved_videos_come_first(db_conn, keep):
    keep(*names(6, "UCvideo"))
    keep(*names(3, "UCnone"))
    for i, cid in enumerate(names(6, "UCvideo")):
        db_conn.execute("INSERT INTO videos (video_id, url, channel_id, date_added, fetch_status) "
                        "VALUES (?, 'u', ?, '2024-01-01', 'ok')", (f"v{i}", cid))
    db_conn.commit()
    assert set(names(3, "UCnone")) < set(showing(db_conn))


def test_ones_never_seen_come_before_ones_seen_long_ago(db_conn, keep):
    keep(*names(4, "UCopened"), date_last_opened="2020-01-01T00:00:00+00:00")
    keep(*names(4, "UCexplored"), date_last_explored="2019-01-01T00:00:00+00:00")
    keep(*names(3, "UCnew"))
    got = showing(db_conn)
    assert set(names(3, "UCnew")) < set(got)
    assert sum(c.startswith("UCexplored") for c in got) == 3


def test_every_channel_gets_a_turn_before_any_repeats(db_conn, keep):
    keep(*names(12))
    first = showing(db_conn)
    refresh_explore(db_conn)
    assert sorted(first + showing(db_conn)) == names(12)
    refresh_explore(db_conn)
    assert sorted(showing(db_conn)) == sorted(first)


def test_an_opened_channel_stays_until_the_next_visit(db_conn, keep):
    keep(*names(8))
    first = get_explore(db_conn, new_visit=True)
    assert not any(r["opened"] for r in first)
    record_channel_opened(db_conn, first[2]["channel_id"])
    again = get_explore(db_conn, new_visit=False)
    assert [r["channel_id"] for r in again if r["opened"]] == [first[2]["channel_id"]]
    assert len(again) == 6
    later = showing(db_conn, new_visit=True)
    assert first[2]["channel_id"] not in later and len(later) == 6


@pytest.mark.parametrize("act, undo", [
    (lambda c, i: set_channel_favorite(c, i, True), lambda c, i: set_channel_favorite(c, i, False)),
    (archive_channel, restore_channel),
])
class TestDealingWithOne:
    def test_brings_the_next(self, db_conn, keep, act, undo):
        keep(*names(8))
        first = showing(db_conn)
        act(db_conn, first[0])
        now = showing(db_conn)
        assert now[:5] == first[1:] and len(now) == 6 and first[0] not in now

    def test_undo_brings_it_back_and_removes_its_replacement(self, db_conn, keep, act, undo):
        keep(*names(8))
        first = showing(db_conn)
        act(db_conn, first[0])
        [replacement] = set(showing(db_conn)) - set(first)
        undo(db_conn, first[0])
        assert showing(db_conn) == first
        row = db_conn.execute("SELECT explore_since, date_last_explored FROM channels WHERE channel_id = ?",
                              (replacement,)).fetchone()
        assert tuple(row) == (None, None)  # so it still counts as never seen

    def test_changing_your_mind_much_later_does_not(self, db_conn, keep, act, undo):
        keep(*names(8))
        first = showing(db_conn)
        act(db_conn, first[0])
        after = showing(db_conn, new_visit=True)
        undo(db_conn, first[0])
        assert showing(db_conn, new_visit=True) == after


def test_fewer_channels_than_places(db_conn, keep):
    refresh_explore(db_conn)
    assert showing(db_conn, new_visit=True) == []
    keep(*names(4))
    assert showing(db_conn, new_visit=True) == names(4)
    refresh_explore(db_conn)
    assert showing(db_conn) == names(4)


def test_never_offers_unbookmarked_favorite_or_archived(db_conn, keep):
    keep("UCunbookmarked", source_url=None)
    keep("UCfavorite", is_favorite=1)
    keep("UCarchived", is_hidden=1)
    keep("UCok")
    assert showing(db_conn, new_visit=True) == ["UCok"]


def test_looking_again_writes_nothing(db_conn, keep):
    keep(*names(8))
    showing(db_conn, new_visit=True)
    before = db_conn.total_changes
    showing(db_conn, new_visit=True)
    assert db_conn.total_changes == before


def test_two_pages_opened_at_once_both_load(db_conn, keep, tmp_path):
    """Reading before writing, in one transaction, fails at once if another page wrote in between."""
    keep(*names(20))
    results = []

    def load(start):
        conn = sqlite3.connect(tmp_path / "test.db")
        conn.row_factory = sqlite3.Row
        try:
            start.wait()
            results.append(len(get_explore(conn, new_visit=True)))
        except sqlite3.OperationalError as err:
            results.append(str(err))
        finally:
            conn.close()

    for _ in range(15):
        db_conn.execute("UPDATE channels SET explore_since = NULL")
        db_conn.commit()
        start = threading.Barrier(4)
        pages = [threading.Thread(target=load, args=(start,)) for _ in range(4)]
        for page in pages:
            page.start()
        for page in pages:
            page.join()
    assert set(results) == {6}


@pytest.mark.parametrize("channels", [8, 4])  # more than there are places for, and fewer
def test_opens_while_an_import_is_writing(db_conn, keep, tmp_path, channels):
    """So the page still opens while a long import holds the library."""
    db_conn.execute("PRAGMA busy_timeout = 50")
    keep(*names(channels))
    first = showing(db_conn, new_visit=True)
    other = sqlite3.connect(tmp_path / "test.db")
    try:
        other.execute("BEGIN IMMEDIATE")
        assert showing(db_conn, new_visit=True) == first
    finally:
        other.close()


def test_skipping_brings_another_and_waits_its_turn(db_conn, keep):
    keep(*names(8))
    first = showing(db_conn)
    skip_explore(db_conn, first[0])
    after = showing(db_conn)
    assert after[:5] == first[1:] and first[0] not in after
    skip_explore(db_conn, after[5])
    assert showing(db_conn)[5] not in (first[0], after[5])  # the one never seen


def test_skipping_a_channel_not_showing_changes_nothing(db_conn, keep):
    keep(*names(8))
    first = showing(db_conn)
    assert skip_explore(db_conn, next(i for i in names(8) if i not in first)) == {}
    assert showing(db_conn) == first
    assert db_conn.execute("SELECT COUNT(date_last_explored) FROM channels").fetchone()[0] == 0


def test_not_now_can_be_undone(db_conn, keep):
    keep(*names(10))
    before = showing(db_conn)
    was = skip_explore(db_conn, before[2])
    replaced = showing(db_conn)
    newcomer = (set(replaced) - set(before)).pop()
    put_channel_back(db_conn, before[2], was)
    assert showing(db_conn) == before
    dates = "SELECT explore_since, date_last_explored FROM channels WHERE channel_id = ?"
    assert tuple(db_conn.execute(dates, (newcomer,)).fetchone()) == (None, None)
    assert db_conn.execute(dates, (before[2],)).fetchone()["date_last_explored"] is None
