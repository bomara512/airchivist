import logging
from datetime import datetime
from unittest.mock import MagicMock, patch

import pytest

from crawler.metadata_fetcher import (
    _CHANNEL_YDL_OPTS,
    _YDL_OPTS,
    fetch_channel_metadata,
    fetch_metadata,
)
from crawler.models import ChannelMetadata, VideoMetadata

_GOOD_INFO = {
    "id": "dQw4w9WgXcQ",
    "webpage_url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
    "title": "Rick Astley - Never Gonna Give You Up",
    "description": "The official video for Never Gonna Give You Up",
    "uploader": "RickAstleyVEVO",
    "channel_id": "UCuAXFkgsw1L7xaCfnd5JJOw",
    "view_count": 1_400_000_000,
    "duration": 213,
    "thumbnail": "https://i.ytimg.com/vi/dQw4w9WgXcQ/hqdefault.jpg",
    "upload_date": "20091025",
    "categories": ["Music"],
    "tags": ["rick astley", "never gonna give you up", "pop", "80s"],
}


def _make_ydl_mock(info=None, error=None):
    mock_ydl = MagicMock()
    if error:
        mock_ydl.__enter__.return_value.extract_info.side_effect = error
    else:
        mock_ydl.__enter__.return_value.extract_info.return_value = info or _GOOD_INFO
    return mock_ydl


class TestFetchMetadata:
    def test_returns_videometadata_on_success(self):
        with patch("crawler.metadata_fetcher.yt_dlp.YoutubeDL", return_value=_make_ydl_mock()):
            result = fetch_metadata("dQw4w9WgXcQ", delay=0)
        assert isinstance(result, VideoMetadata)

    def test_maps_video_id(self):
        with patch("crawler.metadata_fetcher.yt_dlp.YoutubeDL", return_value=_make_ydl_mock()):
            result = fetch_metadata("dQw4w9WgXcQ", delay=0)
        assert result.video_id == "dQw4w9WgXcQ"

    def test_maps_title(self):
        with patch("crawler.metadata_fetcher.yt_dlp.YoutubeDL", return_value=_make_ydl_mock()):
            result = fetch_metadata("dQw4w9WgXcQ", delay=0)
        assert result.title == "Rick Astley - Never Gonna Give You Up"

    def test_maps_yt_view_count(self):
        with patch("crawler.metadata_fetcher.yt_dlp.YoutubeDL", return_value=_make_ydl_mock()):
            result = fetch_metadata("dQw4w9WgXcQ", delay=0)
        assert result.yt_view_count == 1_400_000_000

    def test_maps_channel_name(self):
        with patch("crawler.metadata_fetcher.yt_dlp.YoutubeDL", return_value=_make_ydl_mock()):
            result = fetch_metadata("dQw4w9WgXcQ", delay=0)
        assert result.channel_name == "RickAstleyVEVO"

    def test_maps_channel_id(self):
        with patch("crawler.metadata_fetcher.yt_dlp.YoutubeDL", return_value=_make_ydl_mock()):
            result = fetch_metadata("dQw4w9WgXcQ", delay=0)
        assert result.channel_id == "UCuAXFkgsw1L7xaCfnd5JJOw"

    def test_maps_duration_seconds(self):
        with patch("crawler.metadata_fetcher.yt_dlp.YoutubeDL", return_value=_make_ydl_mock()):
            result = fetch_metadata("dQw4w9WgXcQ", delay=0)
        assert result.duration_seconds == 213

    def test_maps_thumbnail_url(self):
        with patch("crawler.metadata_fetcher.yt_dlp.YoutubeDL", return_value=_make_ydl_mock()):
            result = fetch_metadata("dQw4w9WgXcQ", delay=0)
        assert result.thumbnail_url == "https://i.ytimg.com/vi/dQw4w9WgXcQ/hqdefault.jpg"

    def test_maps_upload_date_to_datetime(self):
        with patch("crawler.metadata_fetcher.yt_dlp.YoutubeDL", return_value=_make_ydl_mock()):
            result = fetch_metadata("dQw4w9WgXcQ", delay=0)
        assert result.date_published == datetime(2009, 10, 25)

    def test_sets_fetch_status_ok_on_success(self):
        with patch("crawler.metadata_fetcher.yt_dlp.YoutubeDL", return_value=_make_ydl_mock()):
            result = fetch_metadata("dQw4w9WgXcQ", delay=0)
        assert result.fetch_status == "ok"

    def test_url_is_canonical_youtube_url(self):
        with patch("crawler.metadata_fetcher.yt_dlp.YoutubeDL", return_value=_make_ydl_mock()):
            result = fetch_metadata("dQw4w9WgXcQ", delay=0)
        assert result.url == "https://www.youtube.com/watch?v=dQw4w9WgXcQ"

    def test_maps_the_channel_handle_from_uploader_id(self):
        info = {**_GOOD_INFO, "uploader_id": "@RickAstleyYT"}
        with patch("crawler.metadata_fetcher.yt_dlp.YoutubeDL", return_value=_make_ydl_mock(info=info)):
            assert fetch_metadata("dQw4w9WgXcQ", delay=0).channel_handle == "@RickAstleyYT"

    def test_channel_handle_is_none_unless_uploader_id_is_a_handle(self):
        info = {**_GOOD_INFO, "uploader_id": "UCuAXFkgsw1L7xaCfnd5JJOw"}
        with patch("crawler.metadata_fetcher.yt_dlp.YoutubeDL", return_value=_make_ydl_mock(info=info)):
            assert fetch_metadata("dQw4w9WgXcQ", delay=0).channel_handle is None

    def test_handles_private_video(self):
        import yt_dlp
        error = yt_dlp.utils.DownloadError("ERROR: Private video")
        with patch("crawler.metadata_fetcher.yt_dlp.YoutubeDL", return_value=_make_ydl_mock(error=error)):
            result = fetch_metadata("dQw4w9WgXcQ", delay=0)
        assert result.fetch_status == "private"
        assert result.fetch_error is not None

    def test_handles_deleted_video(self):
        import yt_dlp
        error = yt_dlp.utils.DownloadError("ERROR: This video has been removed by the user")
        with patch("crawler.metadata_fetcher.yt_dlp.YoutubeDL", return_value=_make_ydl_mock(error=error)):
            result = fetch_metadata("dQw4w9WgXcQ", delay=0)
        assert result.fetch_status == "deleted"

    def test_handles_generic_network_error(self):
        import yt_dlp
        error = yt_dlp.utils.DownloadError("ERROR: Unable to download webpage")
        with patch("crawler.metadata_fetcher.yt_dlp.YoutubeDL", return_value=_make_ydl_mock(error=error)):
            result = fetch_metadata("dQw4w9WgXcQ", delay=0)
        assert result.fetch_status == "error"
        assert result.title is None

    @pytest.mark.parametrize("message", [
        "ERROR: [youtube] dQw4w9WgXcQ: Video unavailable",
        "ERROR: [youtube] dQw4w9WgXcQ: Video unavailable. This video is no longer available",
        # yt-dlp's wording as of 2026: neither contains "video unavailable".
        "ERROR: [youtube] dQw4w9WgXcQ: This video is unavailable",
        "ERROR: [youtube] dQw4w9WgXcQ: This video is not available",
    ])
    def test_every_unavailable_wording_is_deleted(self, message):
        import yt_dlp
        error = yt_dlp.utils.DownloadError(message)
        with patch("crawler.metadata_fetcher.yt_dlp.YoutubeDL", return_value=_make_ydl_mock(error=error)):
            result = fetch_metadata("dQw4w9WgXcQ", delay=0)
        assert result.fetch_status == "deleted"

    def test_geo_block_is_not_deleted(self):
        """The video still exists, just not here — badging it as gone would be wrong."""
        import yt_dlp
        error = yt_dlp.utils.DownloadError(
            "ERROR: [youtube] dQw4w9WgXcQ: The uploader has not made this video available in your country"
        )
        with patch("crawler.metadata_fetcher.yt_dlp.YoutubeDL", return_value=_make_ydl_mock(error=error)):
            result = fetch_metadata("dQw4w9WgXcQ", delay=0)
        assert result.fetch_status == "error"

    def test_strips_terminal_color_codes_from_fetch_error(self):
        """yt-dlp colors "ERROR:" when run from a terminal; the escape codes must not
        reach the database, and must not change how the message is classified."""
        import yt_dlp
        error = yt_dlp.utils.DownloadError(
            "\x1b[0;31mERROR:\x1b[0m [youtube] dQw4w9WgXcQ: This video is not available"
        )
        with patch("crawler.metadata_fetcher.yt_dlp.YoutubeDL", return_value=_make_ydl_mock(error=error)):
            result = fetch_metadata("dQw4w9WgXcQ", delay=0)
        assert result.fetch_error == "ERROR: [youtube] dQw4w9WgXcQ: This video is not available"
        assert result.fetch_status == "deleted"

    def test_maps_yt_categories(self):
        with patch("crawler.metadata_fetcher.yt_dlp.YoutubeDL", return_value=_make_ydl_mock()):
            result = fetch_metadata("dQw4w9WgXcQ", delay=0)
        assert result.yt_categories == ["Music"]

    def test_maps_yt_tags(self):
        with patch("crawler.metadata_fetcher.yt_dlp.YoutubeDL", return_value=_make_ydl_mock()):
            result = fetch_metadata("dQw4w9WgXcQ", delay=0)
        assert "rick astley" in result.yt_tags
        assert "80s" in result.yt_tags

    def test_yt_categories_defaults_to_empty_list_when_missing(self):
        info = {**_GOOD_INFO}
        del info["categories"]
        with patch("crawler.metadata_fetcher.yt_dlp.YoutubeDL", return_value=_make_ydl_mock(info=info)):
            result = fetch_metadata("dQw4w9WgXcQ", delay=0)
        assert result.yt_categories == []

    def test_yt_tags_defaults_to_empty_list_when_missing(self):
        info = {**_GOOD_INFO}
        del info["tags"]
        with patch("crawler.metadata_fetcher.yt_dlp.YoutubeDL", return_value=_make_ydl_mock(info=info)):
            result = fetch_metadata("dQw4w9WgXcQ", delay=0)
        assert result.yt_tags == []

    def test_yt_categories_handles_none_value(self):
        info = {**_GOOD_INFO, "categories": None}
        with patch("crawler.metadata_fetcher.yt_dlp.YoutubeDL", return_value=_make_ydl_mock(info=info)):
            result = fetch_metadata("dQw4w9WgXcQ", delay=0)
        assert result.yt_categories == []

    def test_handles_missing_optional_fields(self):
        sparse_info = {
            "id": "dQw4w9WgXcQ",
            "webpage_url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
            "title": "Some Video",
        }
        with patch("crawler.metadata_fetcher.yt_dlp.YoutubeDL", return_value=_make_ydl_mock(info=sparse_info)):
            result = fetch_metadata("dQw4w9WgXcQ", delay=0)
        assert result.fetch_status == "ok"
        assert result.yt_view_count is None
        assert result.duration_seconds is None
        assert result.date_published is None


_GOOD_CHANNEL_INFO = {
    "channel_id": "UCuAXFkgsw1L7xaCfnd5JJOw",
    "channel": "RickAstleyVEVO",
    "uploader": "RickAstleyVEVO",
    "channel_url": "https://www.youtube.com/channel/UCuAXFkgsw1L7xaCfnd5JJOw",
    "description": "The official Rick Astley YouTube channel.",
    "channel_follower_count": 4_200_000,
    "thumbnail": "https://yt3.ggpht.com/rick-avatar.jpg",
}

class TestYtDlpOutput:
    """yt-dlp must not print on its own. It writes "ERROR:" lines straight to stderr,
    which splits one run's output across two streams, and the same message is
    already returned to the caller as `fetch_error` and logged from there."""

    @pytest.mark.parametrize("opts", [_YDL_OPTS, _CHANNEL_YDL_OPTS])
    def test_does_not_print_errors_itself(self, opts, capsys):
        import yt_dlp
        with yt_dlp.YoutubeDL(opts) as ydl:
            ydl.to_stderr("ERROR: [youtube] dQw4w9WgXcQ: This video is unavailable")
        captured = capsys.readouterr()
        assert captured.err == ""
        assert captured.out == ""

    def test_failed_video_fetch_is_logged_as_a_warning(self, caplog):
        import yt_dlp
        error = yt_dlp.utils.DownloadError("ERROR: [youtube] dQw4w9WgXcQ: This video is unavailable")
        with patch("crawler.metadata_fetcher.yt_dlp.YoutubeDL", return_value=_make_ydl_mock(error=error)):
            with caplog.at_level(logging.WARNING, logger="crawler.metadata_fetcher"):
                fetch_metadata("dQw4w9WgXcQ", delay=0)
        [record] = [r for r in caplog.records if r.levelno == logging.WARNING]
        assert "deleted" in record.getMessage()
        assert "dQw4w9WgXcQ: This video is unavailable" in record.getMessage()

    def test_successful_fetch_logs_no_warning(self, caplog):
        with patch("crawler.metadata_fetcher.yt_dlp.YoutubeDL", return_value=_make_ydl_mock()):
            with caplog.at_level(logging.WARNING, logger="crawler.metadata_fetcher"):
                fetch_metadata("dQw4w9WgXcQ", delay=0)
        assert caplog.records == []


_CHANNEL_URL = "https://www.youtube.com/channel/UCuAXFkgsw1L7xaCfnd5JJOw"


def _make_channel_ydl_mock(info=None, error=None):
    mock_ydl = MagicMock()
    if error:
        mock_ydl.__enter__.return_value.extract_info.side_effect = error
    else:
        mock_ydl.__enter__.return_value.extract_info.return_value = (
            info if info is not None else _GOOD_CHANNEL_INFO
        )
    return mock_ydl


class TestFetchChannelMetadata:
    def test_returns_channelmetadata_on_success(self):
        with patch("crawler.metadata_fetcher.yt_dlp.YoutubeDL",
                   return_value=_make_channel_ydl_mock()):
            result = fetch_channel_metadata(_CHANNEL_URL, delay=0)
        assert isinstance(result, ChannelMetadata)

    def test_maps_channel_id(self):
        with patch("crawler.metadata_fetcher.yt_dlp.YoutubeDL",
                   return_value=_make_channel_ydl_mock()):
            result = fetch_channel_metadata(_CHANNEL_URL, delay=0)
        assert result.channel_id == "UCuAXFkgsw1L7xaCfnd5JJOw"

    def test_maps_the_handle_from_uploader_id(self):
        info = {**_GOOD_CHANNEL_INFO, "uploader_id": "@oldstylename"}
        with patch("crawler.metadata_fetcher.yt_dlp.YoutubeDL",
                   return_value=_make_channel_ydl_mock(info=info)):
            result = fetch_channel_metadata(_CHANNEL_URL, delay=0)
        assert result.handle == "@oldstylename"

    @pytest.mark.parametrize("uploader_id", [None, "UCuAXFkgsw1L7xaCfnd5JJOw", ""])
    def test_handle_is_none_unless_uploader_id_is_a_handle(self, uploader_id):
        info = {**_GOOD_CHANNEL_INFO, "uploader_id": uploader_id}
        with patch("crawler.metadata_fetcher.yt_dlp.YoutubeDL",
                   return_value=_make_channel_ydl_mock(info=info)):
            result = fetch_channel_metadata(_CHANNEL_URL, delay=0)
        assert result.handle is None

    def test_maps_channel_name_from_channel_field(self):
        with patch("crawler.metadata_fetcher.yt_dlp.YoutubeDL",
                   return_value=_make_channel_ydl_mock()):
            result = fetch_channel_metadata(_CHANNEL_URL, delay=0)
        assert result.channel_name == "RickAstleyVEVO"

    def test_maps_channel_name_from_uploader_when_channel_missing(self):
        info = {**_GOOD_CHANNEL_INFO}
        del info["channel"]
        with patch("crawler.metadata_fetcher.yt_dlp.YoutubeDL",
                   return_value=_make_channel_ydl_mock(info=info)):
            result = fetch_channel_metadata(_CHANNEL_URL, delay=0)
        assert result.channel_name == "RickAstleyVEVO"

    def test_maps_channel_url(self):
        with patch("crawler.metadata_fetcher.yt_dlp.YoutubeDL",
                   return_value=_make_channel_ydl_mock()):
            result = fetch_channel_metadata(_CHANNEL_URL, delay=0)
        assert result.channel_url == "https://www.youtube.com/channel/UCuAXFkgsw1L7xaCfnd5JJOw"

    def test_falls_back_to_input_url_when_channel_url_missing(self):
        info = {**_GOOD_CHANNEL_INFO}
        del info["channel_url"]
        with patch("crawler.metadata_fetcher.yt_dlp.YoutubeDL",
                   return_value=_make_channel_ydl_mock(info=info)):
            result = fetch_channel_metadata(_CHANNEL_URL, delay=0)
        assert result.channel_url == _CHANNEL_URL

    def test_maps_description(self):
        with patch("crawler.metadata_fetcher.yt_dlp.YoutubeDL",
                   return_value=_make_channel_ydl_mock()):
            result = fetch_channel_metadata(_CHANNEL_URL, delay=0)
        assert result.description == "The official Rick Astley YouTube channel."

    def test_maps_subscriber_count(self):
        with patch("crawler.metadata_fetcher.yt_dlp.YoutubeDL",
                   return_value=_make_channel_ydl_mock()):
            result = fetch_channel_metadata(_CHANNEL_URL, delay=0)
        assert result.subscriber_count == 4_200_000

    def test_maps_thumbnail_url(self):
        with patch("crawler.metadata_fetcher.yt_dlp.YoutubeDL",
                   return_value=_make_channel_ydl_mock()):
            result = fetch_channel_metadata(_CHANNEL_URL, delay=0)
        assert result.thumbnail_url == "https://yt3.ggpht.com/rick-avatar.jpg"

    def test_derives_thumbnail_from_thumbnails_list_when_singular_absent(self):
        # Real channels: yt-dlp leaves the singular "thumbnail" unset and puts the
        # avatar in the "thumbnails" list alongside the wide banner. Prefer the avatar.
        info = {k: v for k, v in _GOOD_CHANNEL_INFO.items() if k != "thumbnail"}
        info["thumbnails"] = [
            {"id": "0", "width": 1060, "height": 175, "url": "https://yt3/banner_small.jpg"},
            {"id": "5", "width": 2560, "height": 424, "url": "https://yt3/banner_big.jpg"},
            {"id": "7", "width": 900, "height": 900, "url": "https://yt3/avatar_square.jpg"},
            {"id": "avatar_uncropped", "url": "https://yt3/avatar_uncropped.jpg"},
        ]
        with patch("crawler.metadata_fetcher.yt_dlp.YoutubeDL",
                   return_value=_make_channel_ydl_mock(info=info)):
            result = fetch_channel_metadata(_CHANNEL_URL, delay=0)
        assert result.thumbnail_url == "https://yt3/avatar_uncropped.jpg"

    def test_thumbnail_falls_back_to_square_avatar_when_no_uncropped(self):
        info = {k: v for k, v in _GOOD_CHANNEL_INFO.items() if k != "thumbnail"}
        info["thumbnails"] = [
            {"id": "0", "width": 1060, "height": 175, "url": "https://yt3/banner.jpg"},
            {"id": "7", "width": 900, "height": 900, "url": "https://yt3/avatar_square.jpg"},
        ]
        with patch("crawler.metadata_fetcher.yt_dlp.YoutubeDL",
                   return_value=_make_channel_ydl_mock(info=info)):
            result = fetch_channel_metadata(_CHANNEL_URL, delay=0)
        assert result.thumbnail_url == "https://yt3/avatar_square.jpg"

    def test_thumbnail_none_when_no_thumbnail_fields(self):
        info = {k: v for k, v in _GOOD_CHANNEL_INFO.items() if k != "thumbnail"}
        with patch("crawler.metadata_fetcher.yt_dlp.YoutubeDL",
                   return_value=_make_channel_ydl_mock(info=info)):
            result = fetch_channel_metadata(_CHANNEL_URL, delay=0)
        assert result.thumbnail_url is None

    def test_sets_fetch_status_ok_on_success(self):
        with patch("crawler.metadata_fetcher.yt_dlp.YoutubeDL",
                   return_value=_make_channel_ydl_mock()):
            result = fetch_channel_metadata(_CHANNEL_URL, delay=0)
        assert result.fetch_status == "ok"

    def test_returns_error_status_on_download_error(self):
        import yt_dlp
        error = yt_dlp.utils.DownloadError("ERROR: Unable to download webpage")
        with patch("crawler.metadata_fetcher.yt_dlp.YoutubeDL",
                   return_value=_make_channel_ydl_mock(error=error)):
            result = fetch_channel_metadata(_CHANNEL_URL, delay=0)
        assert result.fetch_status == "error"
        assert result.fetch_error is not None

    def test_strips_terminal_color_codes_from_fetch_error(self):
        import yt_dlp
        error = yt_dlp.utils.DownloadError("\x1b[0;31mERROR:\x1b[0m Unable to download webpage")
        with patch("crawler.metadata_fetcher.yt_dlp.YoutubeDL",
                   return_value=_make_channel_ydl_mock(error=error)):
            result = fetch_channel_metadata(_CHANNEL_URL, delay=0)
        assert result.fetch_error == "ERROR: Unable to download webpage"

    def test_failed_channel_fetch_is_logged_as_a_warning(self, caplog):
        import yt_dlp
        error = yt_dlp.utils.DownloadError("ERROR: Unable to download webpage")
        with patch("crawler.metadata_fetcher.yt_dlp.YoutubeDL",
                   return_value=_make_channel_ydl_mock(error=error)):
            with caplog.at_level(logging.WARNING, logger="crawler.metadata_fetcher"):
                fetch_channel_metadata(_CHANNEL_URL, delay=0)
        [record] = [r for r in caplog.records if r.levelno == logging.WARNING]
        assert _CHANNEL_URL in record.getMessage()
        assert "Unable to download webpage" in record.getMessage()

    def test_handles_missing_optional_fields(self):
        sparse = {"channel_id": "UCabc", "channel": "Test",
                  "channel_url": "https://www.youtube.com/channel/UCabc"}
        with patch("crawler.metadata_fetcher.yt_dlp.YoutubeDL",
                   return_value=_make_channel_ydl_mock(info=sparse)):
            result = fetch_channel_metadata(_CHANNEL_URL, delay=0)
        assert result.fetch_status == "ok"
        assert result.description is None
        assert result.subscriber_count is None
        assert result.thumbnail_url is None

    def test_maps_channel_id_from_id_field_when_channel_id_missing(self):
        info = {**_GOOD_CHANNEL_INFO}
        del info["channel_id"]
        info["id"] = "UCuAXFkgsw1L7xaCfnd5JJOw"
        with patch("crawler.metadata_fetcher.yt_dlp.YoutubeDL",
                   return_value=_make_channel_ydl_mock(info=info)):
            result = fetch_channel_metadata(_CHANNEL_URL, delay=0)
        assert result.channel_id == "UCuAXFkgsw1L7xaCfnd5JJOw"

    def test_maps_channel_name_from_title_when_channel_and_uploader_missing(self):
        info = {**_GOOD_CHANNEL_INFO}
        del info["channel"]
        del info["uploader"]
        info["title"] = "RickAstleyVEVO"
        with patch("crawler.metadata_fetcher.yt_dlp.YoutubeDL",
                   return_value=_make_channel_ydl_mock(info=info)):
            result = fetch_channel_metadata(_CHANNEL_URL, delay=0)
        assert result.channel_name == "RickAstleyVEVO"
