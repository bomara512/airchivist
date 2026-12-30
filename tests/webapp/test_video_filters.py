"""The library's filters: reading them, putting them in words, and what each choice would leave."""

import pytest

from webapp.db import count_choices, count_videos, create_canonical_tag, get_all_videos
from webapp.video_filters import CHOICES, SORTS, VideoListFilters, group_videos


class TestFromArgs:
    def test_nothing_chosen(self):
        assert VideoListFilters.from_args({}) == VideoListFilters()

    def test_empty_values_are_nothing_chosen(self):
        names = ("sort", "group", "channel", "tag", "search", "favorites", *CHOICES)
        assert VideoListFilters.from_args(dict.fromkeys(names, "")) == VideoListFilters()

    def test_available_is_the_default(self):
        assert VideoListFilters.from_args({"fetch_status": "ok"}) == VideoListFilters()

    @pytest.mark.parametrize("name", ["sort", *CHOICES])
    def test_a_choice_there_isnt(self, name):
        with pytest.raises(ValueError, match=name):
            VideoListFilters.from_args({name: "bogus"})


def test_active_filters_in_words():
    filters = VideoListFilters.from_args({
        "fetch_status": "deleted", "added_within": "30", "opened": "no", "duration": "short",
        "channel": "Example Channel", "tag": "guitar", "search": "x", "sort": "title", "group": "tag", "favorites": "1"})
    assert [tuple(f) for f in filters.active()] == [
        ("tag", "Tag: guitar"), ("channel", "Channel: Example Channel"), ("duration", "Under 5 minutes"),
        ("opened", "Not opened"), ("added_within", "Saved in the last 30 days"), ("fetch_status", "Deleted")]


@pytest.fixture
def library(db_conn):
    """Videos that differ in everything that can be filtered, on top of the usual five."""
    create_canonical_tag(db_conn, "guitar")
    create_canonical_tag(db_conn, "thai food")
    db_conn.executescript("""
        UPDATE videos SET is_favorite = 1, duration_seconds = 200 WHERE video_id IN ('aaaaaaaaaa1', 'aaaaaaaaaa2');
        UPDATE videos SET channel_id = 'UCthai' WHERE channel_name = 'ThaiCooking';
        INSERT INTO videos (video_id, url, title, channel_name, channel_id, personal_view_count, duration_seconds,
                            date_added, fetch_status, is_favorite, is_hidden) VALUES
          ('v1', 'u', 'Guitar solo', 'Renamed Cooking', 'UCthai', 0, 299, date('now', '-2 days'), 'ok', 1, 0),
          ('v2', 'u', 'Guitar jam', 'Quiet', '', 2, 300, date('now', '-20 days'), 'ok', 0, 0),
          ('v3', 'u', 'Long talk', NULL, NULL, 0, 1200, date('now', '-80 days'), 'ok', 1, 0),
          ('v4', 'u', 'Guitar gone', 'Quiet', '', 0, NULL, date('now', '-300 days'), 'deleted', 1, 0),
          ('v5', 'u', 'Guitar secret', 'Quiet', '', 1, 100, NULL, 'private', 0, 0),
          ('v6', 'u', 'Guitar unknown', 'Quiet', '', 0, 100, date('now'), NULL, 0, 0),
          ('v7', 'u', 'Guitar archived', 'Quiet', '', 0, 100, date('now'), 'ok', 1, 1);
        INSERT INTO video_tags (video_id_fk, tag_id_fk) SELECT id, 1 FROM videos WHERE video_id IN ('v1', 'v4', 'v7');
        INSERT INTO video_tags (video_id_fk, tag_id_fk) SELECT id, 2 FROM videos WHERE video_id IN ('v1', 'v2');
    """)
    return db_conn


@pytest.mark.parametrize("others", [
    {}, {"search": "guitar"}, {"tag": "guitar"}, {"favorites_only": True}, {"channel": "ThaiCooking"},
    {"channel": "nobody"}, {"fetch_status": "dead"}, {"duration": "short", "opened": "no"},
    {"search": "guitar", "tag": "guitar", "favorites_only": True, "added_within": "365"},
], ids=str)
def test_choice_counts_match_choosing_it(library, others):
    filters = VideoListFilters(**others)
    counts = count_choices(library, filters)
    choices = {name: list(options) for name, options in CHOICES.items()}
    choices |= {"tag": ["guitar", "thai food"],
                "channel": ["GuitarChannel", "ThaiCooking", "Renamed Cooking", "Quiet", "OtherChannel"]}
    assert set(counts) == set(choices)
    for name, options in choices.items():
        chosen = {o: count_videos(library, VideoListFilters(**{**others, name: o})) for o in options}
        assert counts[name] == {o: n for o, n in chosen.items() if n}, name


def _ids(conn, sort, **more):
    return [v["video_id"] for v in get_all_videos(conn, VideoListFilters(sort=sort), **more)]


@pytest.mark.parametrize("sort", SORTS)
def test_every_sort_has_a_fixed_order(db_conn, sort):
    db_conn.execute("DELETE FROM videos")
    db_conn.executemany("INSERT INTO videos (video_id, url, title, fetch_status) VALUES (?, 'u', 'Same', 'ok')",
                        [(f"v{n}",) for n in range(10)])
    halves = _ids(db_conn, sort, limit=5) + _ids(db_conn, sort, limit=5, offset=5)
    assert halves == [f"v{n}" for n in reversed(range(10))]


@pytest.mark.parametrize("sort, order", [
    ("newest", "cba"), ("oldest", "abc"), ("published", "bca"), ("published-oldest", "acb"),
    ("title", "acb"), ("title-z", "bca"), ("views", "bac"), ("opened", "cba"), ("last-opened", "bca"),
    ("longest-unopened", "acb"), ("not-opened", "acb"),
])
def test_sorts(db_conn, sort, order):
    db_conn.execute("DELETE FROM videos")
    db_conn.executescript("""
        INSERT INTO videos (video_id, url, fetch_status, title, date_added, date_published, yt_view_count,
                            personal_view_count, date_last_viewed) VALUES
          ('a', 'u', 'ok', 'apple', '2024-01-01', '2020-01-01', 20, 0, '2024-01-01'),
          ('b', 'u', 'ok', 'Éclair', '2024-01-02', '2022-01-01', 30, 1, '2024-03-01'),
          ('c', 'u', 'ok', 'Banana', '2024-01-03', '2021-01-01', 10, 2, '2024-02-01'),
          ('d', 'u', 'ok', NULL, NULL, NULL, NULL, 0, NULL);
    """)
    assert "".join(i for i in _ids(db_conn, sort) if i != "d") == order


@pytest.mark.parametrize("sort", ["newest", "oldest", "published", "published-oldest", "title", "title-z", "views",
                                  "last-opened", "longest-unopened"])
def test_missing_values_sort_last(db_conn, sort):
    db_conn.execute("INSERT INTO videos (video_id, url, fetch_status, personal_view_count) VALUES ('none', 'u', 'ok', 0)")
    db_conn.execute("UPDATE videos SET date_published = '2020-01-01', date_last_viewed = '2024-01-01' WHERE video_id != 'none'")
    assert _ids(db_conn, sort)[-1] == "none"


def test_groups_ignore_capitals(db_conn):
    db_conn.execute("UPDATE videos SET channel_name = 'éclairs' WHERE video_id = 'aaaaaaaaaa1'")
    db_conn.execute("UPDATE videos SET channel_name = 'ÉCLAIRS' WHERE video_id = 'aaaaaaaaaa2'")
    names = [v["channel_name"] for v in get_all_videos(db_conn, VideoListFilters(group="channel"))]
    assert names == ["GuitarChannel", "ThaiCooking", "ÉCLAIRS", "éclairs"]


class TestGroupVideos:
    VIDEOS = [
        {"video_id": "v1", "channel_name": "A", "tags": "x,y"},
        {"video_id": "v2", "channel_name": "B", "tags": ""},
        {"video_id": "v3", "channel_name": "A", "tags": "x"},
    ]

    def test_returns_none_when_not_grouping(self):
        assert group_videos(self.VIDEOS, None) is None
        assert group_videos(self.VIDEOS, "") is None

    def test_groups_by_channel(self):
        groups = group_videos(self.VIDEOS, "channel")
        assert [g["tag"]["name"] for g in groups] == ["A", "B"]
        assert len(groups[0]["videos"]) == 2

    def test_missing_channel_name_becomes_unknown(self):
        groups = group_videos([{"video_id": "v9", "channel_name": None, "tags": ""}], "channel")
        assert groups[0]["tag"]["name"] == "Unknown"

    def test_groups_by_tag_with_untagged_last(self):
        groups = group_videos(self.VIDEOS, "tag")
        assert [g["tag"]["name"] for g in groups] == ["x", "y", "Untagged"]

    def test_a_video_with_two_tags_appears_in_both_groups(self):
        groups = {g["tag"]["name"]: g["videos"] for g in group_videos(self.VIDEOS, "tag")}
        assert groups["x"] == [self.VIDEOS[0], self.VIDEOS[2]]
        assert groups["y"] == [self.VIDEOS[0]]
