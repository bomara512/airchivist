import re
from datetime import datetime
from pathlib import Path

import pytest

from crawler.models import (
    YT_CHANNEL_RE,
    Bookmark,
    ChannelMetadata,
    VideoMetadata,
    bookmarked_channel_match,
    canonical_channel_url,
    extract_video_id,
    normalize_handle,
)


class TestBookmark:
    def test_construct_with_required_fields(self):
        b = Bookmark(url="https://www.youtube.com/watch?v=dQw4w9WgXcQ", title="Test")
        assert b.url == "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
        assert b.title == "Test"
        assert b.date_added is None

    def test_construct_with_date(self):
        dt = datetime(2024, 1, 15)
        b = Bookmark(url="https://www.youtube.com/watch?v=dQw4w9WgXcQ", title="Test", date_added=dt)
        assert b.date_added == dt

    def test_youtube_video_id_watch_url(self):
        b = Bookmark(url="https://www.youtube.com/watch?v=dQw4w9WgXcQ", title="T")
        assert b.youtube_video_id == "dQw4w9WgXcQ"

    def test_youtube_video_id_with_extra_params(self):
        b = Bookmark(url="https://www.youtube.com/watch?v=dQw4w9WgXcQ&t=42s&list=PLabc", title="T")
        assert b.youtube_video_id == "dQw4w9WgXcQ"

    def test_youtube_video_id_short_url(self):
        b = Bookmark(url="https://youtu.be/dQw4w9WgXcQ", title="T")
        assert b.youtube_video_id == "dQw4w9WgXcQ"

    def test_youtube_video_id_embed_url(self):
        b = Bookmark(url="https://www.youtube.com/embed/dQw4w9WgXcQ", title="T")
        assert b.youtube_video_id == "dQw4w9WgXcQ"

    def test_youtube_video_id_shorts_url(self):
        b = Bookmark(url="https://www.youtube.com/shorts/dQw4w9WgXcQ", title="T")
        assert b.youtube_video_id == "dQw4w9WgXcQ"

    def test_youtube_video_id_non_youtube_url(self):
        b = Bookmark(url="https://www.google.com", title="T")
        assert b.youtube_video_id is None

    def test_youtube_video_id_vimeo_url(self):
        b = Bookmark(url="https://vimeo.com/123456789", title="T")
        assert b.youtube_video_id is None


class TestVideoMetadata:
    def test_construct_with_required_fields(self):
        m = VideoMetadata(video_id="dQw4w9WgXcQ", url="https://www.youtube.com/watch?v=dQw4w9WgXcQ")
        assert m.video_id == "dQw4w9WgXcQ"
        assert m.fetch_status == "pending"
        assert m.yt_view_count is None

    def test_yt_view_count_valid(self):
        m = VideoMetadata(video_id="abc", url="https://youtube.com/watch?v=abc", yt_view_count=1000000)
        assert m.yt_view_count == 1000000

    def test_yt_view_count_zero_is_valid(self):
        m = VideoMetadata(video_id="abc", url="https://youtube.com/watch?v=abc", yt_view_count=0)
        assert m.yt_view_count == 0

    def test_yt_view_count_negative_raises(self):
        with pytest.raises(ValueError, match="yt_view_count"):
            VideoMetadata(video_id="abc", url="https://youtube.com/watch?v=abc", yt_view_count=-1)

    def test_fetch_status_default(self):
        m = VideoMetadata(video_id="abc", url="https://youtube.com/watch?v=abc")
        assert m.fetch_status == "pending"

    def test_all_optional_fields_none_by_default(self):
        m = VideoMetadata(video_id="abc", url="https://youtube.com/watch?v=abc")
        assert m.title is None
        assert m.description is None
        assert m.channel_name is None
        assert m.channel_id is None
        assert m.duration_seconds is None
        assert m.thumbnail_url is None
        assert m.date_published is None
        assert m.fetch_error is None

    def test_yt_categories_defaults_to_empty_list(self):
        m = VideoMetadata(video_id="abc", url="https://youtube.com/watch?v=abc")
        assert m.yt_categories == []

    def test_yt_tags_defaults_to_empty_list(self):
        m = VideoMetadata(video_id="abc", url="https://youtube.com/watch?v=abc")
        assert m.yt_tags == []

    def test_yt_categories_stores_values(self):
        m = VideoMetadata(video_id="abc", url="https://youtube.com/watch?v=abc",
                          yt_categories=["Music", "Education"])
        assert m.yt_categories == ["Music", "Education"]

    def test_yt_tags_stores_values(self):
        m = VideoMetadata(video_id="abc", url="https://youtube.com/watch?v=abc",
                          yt_tags=["guitar", "tutorial", "fingerstyle"])
        assert m.yt_tags == ["guitar", "tutorial", "fingerstyle"]

    def test_yt_categories_and_tags_are_independent_instances(self):
        # each instance must get its own list, not a shared default
        m1 = VideoMetadata(video_id="aaa", url="https://youtube.com/watch?v=aaa")
        m2 = VideoMetadata(video_id="bbb", url="https://youtube.com/watch?v=bbb")
        m1.yt_categories.append("Music")
        assert m2.yt_categories == []


class TestYtChannelRe:
    def test_matches_at_handle(self):
        assert YT_CHANNEL_RE.search("https://www.youtube.com/@rickastley")

    def test_matches_at_handle_with_path(self):
        assert YT_CHANNEL_RE.search("https://www.youtube.com/@rickastley/videos")

    def test_matches_c_prefix(self):
        assert YT_CHANNEL_RE.search("https://www.youtube.com/c/RickAstleyVEVO")

    def test_matches_user_prefix(self):
        assert YT_CHANNEL_RE.search("https://www.youtube.com/user/RickAstleyVEVO")

    def test_matches_channel_id(self):
        assert YT_CHANNEL_RE.search(
            "https://www.youtube.com/channel/UCuAXFkgsw1L7xaCfnd5JJOw"
        )

    def test_does_not_match_video_url(self):
        assert not YT_CHANNEL_RE.search(
            "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
        )

    def test_does_not_match_non_youtube(self):
        assert not YT_CHANNEL_RE.search("https://vimeo.com/@rickastley")

    def test_does_not_match_shorts_url(self):
        assert not YT_CHANNEL_RE.search(
            "https://www.youtube.com/shorts/dQw4w9WgXcQ"
        )

    @pytest.mark.parametrize("url", [
        "https://www.youtube.com/OldStyleName",
        "https://www.youtube.com/OldStyleName/videos",
        "https://www.youtube.com/thirdoldname/featured",
        "https://www.youtube.com/AnotherOldName?sub_confirmation=1",
    ])
    def test_matches_a_bare_legacy_channel_name(self, url):
        """Old-style custom URLs have no @, c/ or user/ prefix. YouTube still serves
        them, and redirects some @handles to them."""
        assert YT_CHANNEL_RE.search(url)

    @pytest.mark.parametrize("url", [
        "https://www.youtube.com/",
        "https://www.youtube.com",
        "https://www.youtube.com/feed/subscriptions",
        "https://www.youtube.com/results?search_query=bread",
        "https://www.youtube.com/playlist?list=PL123",
        "https://www.youtube.com/embed/dQw4w9WgXcQ",
        "https://www.youtube.com/premium",
        "https://www.youtube.com/c",
        "https://www.youtube.com/robots.txt",
        "https://www.youtube.com/account_notifications",
        "https://www.youtube.com/account_privacy",
        "https://www.youtube.com/channel_switcher",
        "https://www.youtube.com/watch_videos?video_ids=a",
        "https://www.youtube.com/create_channel",
    ])
    def test_does_not_mistake_youtube_pages_for_a_bare_channel_name(self, url):
        assert not YT_CHANNEL_RE.search(url)

    def test_captures_the_canonical_path_segment(self):
        # The extension builds https://www.youtube.com/<group 1>, so a trailing
        # /videos must not be part of the bare name.
        m = YT_CHANNEL_RE.search("https://www.youtube.com/OldStyleName/videos")
        assert m.group(1) == "OldStyleName"


    @pytest.mark.parametrize("url", [
        "https://notyoutube.com/foo",
        "https://x.com/?u=https://www.youtube.com/foo",
        "https://music.youtube.com/OldStyleName",
    ])
    def test_requires_a_youtube_host(self, url):
        assert not YT_CHANNEL_RE.search(url)

    @pytest.mark.parametrize("url", [
        "https://m.youtube.com/@someone",
        "http://www.youtube.com/@someone",
        "https://youtube.com/@someone",
        # Two real channel bookmarks in the user's library use this host.
        "https://music.youtube.com/channel/UCabcdefghijklmnopqrstuv",
        "https://music.youtube.com/@someone",
    ])
    def test_accepts_youtube_host_variants(self, url):
        assert YT_CHANNEL_RE.search(url)

    @pytest.mark.parametrize("url", [
        "https://music.youtube.com/explore",
        "https://music.youtube.com/library",
    ])
    def test_bare_names_are_not_channels_on_youtube_music(self, url):
        """YouTube Music's own pages are bare top-level paths too, and the exclusion
        list only knows www.youtube.com's."""
        assert not YT_CHANNEL_RE.search(url)


class TestCanonicalChannelUrl:
    @pytest.mark.parametrize("url, expected", [
        ("https://www.youtube.com/@x/videos?si=1", "https://www.youtube.com/@x"),
        ("https://www.youtube.com/OldStyleName", "https://www.youtube.com/OldStyleName"),
        ("https://m.youtube.com/channel/UCabc/featured", "https://www.youtube.com/channel/UCabc"),
        ("https://www.youtube.com/c/Name?view_as=subscriber", "https://www.youtube.com/c/Name"),
        ("https://music.youtube.com/channel/UCabc", "https://www.youtube.com/channel/UCabc"),
    ])
    def test_reduces_to_the_canonical_segment(self, url, expected):
        assert canonical_channel_url(url) == expected

    def test_returns_none_for_a_non_channel_url(self):
        assert canonical_channel_url("https://www.youtube.com/watch?v=dQw4w9WgXcQ") is None


class TestBookmarkedChannelMatch:
    def test_requires_a_bookmark(self):
        sql, _ = bookmarked_channel_match("https://www.youtube.com/@x")
        assert sql.startswith("source_url IS NOT NULL AND ")

    def test_handle_address_passes_the_normalized_handle(self):
        _, params = bookmarked_channel_match("https://www.youtube.com/@OldStyleName/videos")
        canon = "https://www.youtube.com/@OldStyleName"
        assert params == (canon, "@oldstylename", canon, "@oldstylename")

    @pytest.mark.parametrize("url", [
        "https://www.youtube.com/@%C3%B1and%C3%BA",   # what link.href reads in a browser
        "https://www.youtube.com/@%C3%91and%C3%BA",   # ...with a capital Ç
        "https://www.youtube.com/@ñandú",
    ])
    def test_handle_is_percent_decoded_and_case_folded(self, url):
        """SQLite's NOCASE only folds ASCII, and a browser percent-encodes non-ASCII
        handles in link.href, so the comparison is done on one normalized form."""
        _, params = bookmarked_channel_match(url)
        assert params[1] == "@ñandú"

    def test_other_addresses_pass_no_handle(self):
        _, params = bookmarked_channel_match("https://www.youtube.com/channel/UCabc")
        canon = "https://www.youtube.com/channel/UCabc"
        assert params == (canon, None, canon, None)


class TestNormalizeHandle:
    @pytest.mark.parametrize("raw, expected", [
        ("@RickAstleyYT", "@rickastleyyt"),
        ("@%C3%91and%C3%BA", "@ñandú"),
        (None, None),
        ("", None),
    ])
    def test_normalizes(self, raw, expected):
        assert normalize_handle(raw) == expected


class TestYtChannelReCopiesInSync:
    """The extension cannot import Python, so it carries its own copies. A copy that
    drifts makes the extension and the server disagree about what a channel is."""

    @pytest.mark.parametrize("path", ["extension/content/content.js", "extension/popup/popup.js"])
    def test_js_copy_matches_the_python_pattern(self, path):
        source = (Path(__file__).resolve().parents[2] / path).read_text()
        m = re.search(r"^const YT_CHANNEL_RE = /(.*)/;$", source, re.M)
        assert m, f"no YT_CHANNEL_RE literal in {path}"
        assert m.group(1).replace(r"\/", "/") == YT_CHANNEL_RE.pattern


class TestBookmarkYoutubeChannelUrl:
    def test_returns_url_for_at_handle(self):
        b = Bookmark(url="https://www.youtube.com/@rickastley", title="Rick")
        assert b.youtube_channel_url == "https://www.youtube.com/@rickastley"

    def test_returns_url_for_channel_id(self):
        url = "https://www.youtube.com/channel/UCuAXFkgsw1L7xaCfnd5JJOw"
        b = Bookmark(url=url, title="Rick")
        assert b.youtube_channel_url == url

    def test_returns_url_for_bare_legacy_name(self):
        url = "https://www.youtube.com/OldStyleName"
        assert Bookmark(url=url, title="OldStyleName").youtube_channel_url == url

    def test_returns_none_for_video_bookmark(self):
        b = Bookmark(url="https://www.youtube.com/watch?v=dQw4w9WgXcQ", title="V")
        assert b.youtube_channel_url is None

    def test_returns_none_for_non_youtube(self):
        b = Bookmark(url="https://docs.python.org/3/", title="Docs")
        assert b.youtube_channel_url is None


class TestChannelMetadata:
    def test_handle_defaults_to_none(self):
        assert ChannelMetadata(channel_id="UC1", channel_name="n", channel_url="u").handle is None

    def test_construct_required_fields(self):
        m = ChannelMetadata(
            channel_id="UCuAXFkgsw1L7xaCfnd5JJOw",
            channel_name="RickAstleyVEVO",
            channel_url="https://www.youtube.com/channel/UCuAXFkgsw1L7xaCfnd5JJOw",
        )
        assert m.channel_id == "UCuAXFkgsw1L7xaCfnd5JJOw"
        assert m.channel_name == "RickAstleyVEVO"
        assert m.fetch_status == "ok"

    def test_optional_fields_default_to_none(self):
        m = ChannelMetadata(
            channel_id="UCabc", channel_name="Test", channel_url="https://youtube.com/channel/UCabc"
        )
        assert m.description is None
        assert m.subscriber_count is None
        assert m.thumbnail_url is None
        assert m.fetch_error is None

    def test_full_construction(self):
        m = ChannelMetadata(
            channel_id="UCabc",
            channel_name="Test",
            channel_url="https://youtube.com/channel/UCabc",
            description="A channel",
            subscriber_count=42000,
            thumbnail_url="https://example.com/thumb.jpg",
            fetch_status="ok",
        )
        assert m.subscriber_count == 42000
        assert m.description == "A channel"


class TestExtractVideoId:
    def test_returns_id_from_watch_url(self):
        assert extract_video_id("https://www.youtube.com/watch?v=aaaaaaaaaa1") == "aaaaaaaaaa1"

    def test_returns_id_from_short_url(self):
        assert extract_video_id("https://youtu.be/aaaaaaaaaa1") == "aaaaaaaaaa1"

    def test_returns_none_for_non_youtube_url(self):
        assert extract_video_id("https://example.com") is None

    def test_returns_none_for_empty_string(self):
        assert extract_video_id("") is None

    def test_returns_none_for_none(self):
        assert extract_video_id(None) is None

    def test_returns_none_for_non_string(self):
        # A client sending {"url": 123} must reach a 400, not crash the route.
        assert extract_video_id(12345) is None
        assert extract_video_id(["https://youtu.be/aaaaaaaaaa1"]) is None
