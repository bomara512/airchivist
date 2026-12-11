import logging
import sqlite3
import sys
from contextlib import closing
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from crawler import cli
from crawler.datastore import Datastore
from crawler.models import ChannelMetadata, VideoMetadata

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture(autouse=True)
def _restore_root_logging():
    """`main()` installs a stdout handler on the root logger. Left in place it would
    outlive this test, bound to a captured stdout that pytest closes, and print
    "--- Logging error ---" from whichever later test logs something."""
    root = logging.getLogger()
    level = root.level
    yield
    for handler in [h for h in root.handlers if type(h) is logging.StreamHandler]:
        root.removeHandler(handler)
        handler.close()
    root.setLevel(level)

_GOOD_CHANNEL_META = ChannelMetadata(
    channel_id="UCuAXFkgsw1L7xaCfnd5JJOw",
    channel_name="RickAstleyVEVO",
    channel_url="https://www.youtube.com/channel/UCuAXFkgsw1L7xaCfnd5JJOw",
    description="The official Rick Astley channel",
    subscriber_count=4_000_000,
    thumbnail_url="https://yt3.ggpht.com/rick.jpg",
)

_GOOD_METADATA = VideoMetadata(
    video_id="dQw4w9WgXcQ",
    url="https://www.youtube.com/watch?v=dQw4w9WgXcQ",
    title="Rick Astley",
    channel_name="RickAstleyVEVO",
    yt_view_count=1_000_000,
    fetch_status="ok",
)


def _run_main(args: list[str], mock_fetch=None, mock_channel_fetch=None):
    if mock_fetch is None:
        mock_fetch = MagicMock(return_value=_GOOD_METADATA)
    if mock_channel_fetch is None:
        mock_channel_fetch = MagicMock(return_value=_GOOD_CHANNEL_META)
    with patch("crawler.cli.fetch_metadata", mock_fetch):
        with patch("crawler.cli.fetch_channel_metadata", mock_channel_fetch):
            with patch.object(sys, "argv", ["crawler"] + args):
                try:
                    cli.main()
                    return 0
                except SystemExit as e:
                    return e.code


class TestCliExitCodes:
    def test_exits_1_when_input_file_missing(self, tmp_path):
        code = _run_main(["-i", str(tmp_path / "missing.json"), "-o", str(tmp_path / "out.db")])
        assert code == 1

    def test_exits_2_when_input_format_unknown(self, tmp_path):
        bad = tmp_path / "bookmarks.csv"
        bad.write_text("url\nhttps://youtube.com")
        code = _run_main(["-i", str(bad), "-o", str(tmp_path / "out.db")])
        assert code == 2

    def test_exits_0_on_valid_json_input(self, tmp_path):
        code = _run_main([
            "-i", str(FIXTURES / "sample_bookmarks.json"),
            "-o", str(tmp_path / "out.db"),
        ])
        assert code == 0

    def test_exits_0_on_valid_html_input(self, tmp_path):
        code = _run_main([
            "-i", str(FIXTURES / "sample_bookmarks.html"),
            "-o", str(tmp_path / "out.db"),
        ])
        assert code == 0


class TestCliDatabase:
    def test_creates_output_db(self, tmp_path):
        out = tmp_path / "out.db"
        _run_main(["-i", str(FIXTURES / "sample_bookmarks.json"), "-o", str(out)])
        assert out.exists()

    def test_populates_db_with_rows(self, tmp_path):
        out = tmp_path / "out.db"
        _run_main(["-i", str(FIXTURES / "sample_bookmarks.json"), "-o", str(out)])
        conn = sqlite3.connect(str(out))
        count = conn.execute("SELECT COUNT(*) FROM videos").fetchone()[0]
        conn.close()
        assert count > 0

    def test_new_rows_have_zero_personal_view_count(self, tmp_path):
        out = tmp_path / "out.db"
        _run_main(["-i", str(FIXTURES / "sample_bookmarks.json"), "-o", str(out)])
        conn = sqlite3.connect(str(out))
        rows = conn.execute("SELECT personal_view_count FROM videos").fetchall()
        conn.close()
        assert all(r[0] == 0 for r in rows)

    def test_new_rows_have_null_date_last_viewed(self, tmp_path):
        out = tmp_path / "out.db"
        _run_main(["-i", str(FIXTURES / "sample_bookmarks.json"), "-o", str(out)])
        conn = sqlite3.connect(str(out))
        rows = conn.execute("SELECT date_last_viewed FROM videos").fetchall()
        conn.close()
        assert all(r[0] is None for r in rows)

    def test_limit_flag_restricts_processing(self, tmp_path):
        out = tmp_path / "out.db"
        _run_main([
            "-i", str(FIXTURES / "sample_bookmarks.json"),
            "-o", str(out),
            "--limit", "1",
        ])
        conn = sqlite3.connect(str(out))
        count = conn.execute("SELECT COUNT(*) FROM videos").fetchone()[0]
        conn.close()
        assert count == 1

    def test_skips_already_fetched_by_default(self, tmp_path):
        out = tmp_path / "out.db"
        mock_fetch = MagicMock(return_value=_GOOD_METADATA)
        _run_main([
            "-i", str(FIXTURES / "sample_bookmarks.json"),
            "-o", str(out), "--limit", "1",
        ], mock_fetch=mock_fetch)
        first_call_count = mock_fetch.call_count
        # second run — same video already in DB
        _run_main([
            "-i", str(FIXTURES / "sample_bookmarks.json"),
            "-o", str(out), "--limit", "1",
        ], mock_fetch=mock_fetch)
        assert mock_fetch.call_count == first_call_count  # no additional calls

    def test_force_refresh_re_fetches(self, tmp_path):
        out = tmp_path / "out.db"
        mock_fetch = MagicMock(return_value=_GOOD_METADATA)
        _run_main([
            "-i", str(FIXTURES / "sample_bookmarks.json"),
            "-o", str(out), "--limit", "1",
        ], mock_fetch=mock_fetch)
        first_call_count = mock_fetch.call_count
        _run_main([
            "-i", str(FIXTURES / "sample_bookmarks.json"),
            "-o", str(out), "--limit", "1", "--force-refresh",
        ], mock_fetch=mock_fetch)
        assert mock_fetch.call_count > first_call_count


class TestCliErrorHandling:
    def test_logs_errors_but_continues(self, tmp_path, capsys):
        out = tmp_path / "out.db"
        error_meta = VideoMetadata(
            video_id="dQw4w9WgXcQ",
            url="https://www.youtube.com/watch?v=dQw4w9WgXcQ",
            fetch_status="error",
            fetch_error="Network timeout",
        )
        mock_fetch = MagicMock(return_value=error_meta)
        code = _run_main([
            "-i", str(FIXTURES / "sample_bookmarks.json"),
            "-o", str(out),
        ], mock_fetch=mock_fetch)
        assert code == 0  # crawler does not crash on individual video errors

    def test_prints_progress_to_stdout(self, tmp_path, capsys):
        out = tmp_path / "out.db"
        _run_main([
            "-i", str(FIXTURES / "sample_bookmarks.json"),
            "-o", str(out), "--limit", "1",
        ])
        captured = capsys.readouterr()
        assert "[1/" in captured.out


class TestCliChannelBookmarks:
    def test_a_video_s_channel_stub_records_the_channel_handle(self, tmp_path):
        out = tmp_path / "out.db"
        meta = VideoMetadata(video_id="dQw4w9WgXcQ", url="https://www.youtube.com/watch?v=dQw4w9WgXcQ",
                             channel_name="Rick", channel_id="UCuAXFkgsw1L7xaCfnd5JJOw",
                             channel_handle="@RickAstleyYT", fetch_status="ok")
        _run_main(["-i", str(FIXTURES / "sample_bookmarks.json"), "-o", str(out)],
                  mock_fetch=MagicMock(return_value=meta))
        with closing(sqlite3.connect(str(out))) as conn:
            assert conn.execute(
                "SELECT handle FROM channels WHERE channel_id = 'UCuAXFkgsw1L7xaCfnd5JJOw'"
            ).fetchone()[0] == "@rickastleyyt"

    def test_a_channel_bookmark_is_stored_under_its_canonical_url(self, tmp_path):
        out = tmp_path / "out.db"
        suffixed = tmp_path / "suffixed.json"
        suffixed.write_text("""{
  "guid": "root________", "title": "", "id": 1,
  "dateAdded": 1600000000000000, "lastModified": 1700000000000000,
  "type": "text/x-moz-place-container", "root": "placesRoot",
  "children": [{"guid": "bm1", "title": "C", "id": 2,
    "dateAdded": 1620000000000000, "lastModified": 1700000000000000,
    "type": "text/x-moz-place", "typeCode": 1,
    "uri": "https://www.youtube.com/@rickastley/videos?si=abc"}]
}""")
        _run_main(["-i", str(suffixed), "-o", str(out)])
        with closing(sqlite3.connect(str(out))) as conn:
            stored = conn.execute("SELECT source_url FROM channels").fetchone()[0]
        assert stored == "https://www.youtube.com/@rickastley"

    def test_a_failed_channel_fetch_is_not_stored(self, tmp_path):
        """A failed fetch returns channel_id "". Storing it wrote a junk row keyed on
        the empty string, which every later failure then overwrote."""
        out = tmp_path / "out.db"
        failed = ChannelMetadata(
            channel_id="", channel_name="",
            channel_url="https://www.youtube.com/@rickastley",
            fetch_status="error", fetch_error="ERROR: This channel does not exist.",
        )
        _run_main(
            ["-i", str(FIXTURES / "sample_bookmarks.json"), "-o", str(out)],
            mock_channel_fetch=MagicMock(return_value=failed),
        )
        with closing(sqlite3.connect(str(out))) as conn:
            assert conn.execute("SELECT COUNT(*) FROM channels WHERE channel_id = ''").fetchone()[0] == 0

    def test_channel_bookmark_stored_in_channels_table(self, tmp_path):
        out = tmp_path / "out.db"
        _run_main(["-i", str(FIXTURES / "sample_bookmarks.json"), "-o", str(out)])
        conn = sqlite3.connect(str(out))
        row = conn.execute(
            "SELECT * FROM channels WHERE channel_id = 'UCuAXFkgsw1L7xaCfnd5JJOw'"
        ).fetchone()
        conn.close()
        assert row is not None

    def test_channel_bookmark_has_full_metadata(self, tmp_path):
        out = tmp_path / "out.db"
        _run_main(["-i", str(FIXTURES / "sample_bookmarks.json"), "-o", str(out)])
        conn = sqlite3.connect(str(out))
        row = conn.execute(
            "SELECT description FROM channels WHERE channel_id = 'UCuAXFkgsw1L7xaCfnd5JJOw'"
        ).fetchone()
        conn.close()
        assert row[0] == "The official Rick Astley channel"

    def test_fetch_channel_metadata_called_for_channel_bookmark(self, tmp_path):
        out = tmp_path / "out.db"
        mock_ch = MagicMock(return_value=_GOOD_CHANNEL_META)
        _run_main(["-i", str(FIXTURES / "sample_bookmarks.json"), "-o", str(out)],
                  mock_channel_fetch=mock_ch)
        mock_ch.assert_called()
        called_url = mock_ch.call_args[0][0]
        assert "rickastley" in called_url

    def test_channel_bookmark_skipped_on_second_run(self, tmp_path):
        """Second run skips @handle channel already fetched (source_url match)."""
        out = tmp_path / "out.db"
        mock_ch = MagicMock(return_value=_GOOD_CHANNEL_META)
        _run_main(["-i", str(FIXTURES / "sample_bookmarks.json"), "-o", str(out)],
                  mock_channel_fetch=mock_ch)
        first_call_count = mock_ch.call_count

        mock_ch2 = MagicMock(return_value=_GOOD_CHANNEL_META)
        _run_main(["-i", str(FIXTURES / "sample_bookmarks.json"), "-o", str(out)],
                  mock_channel_fetch=mock_ch2)
        assert mock_ch2.call_count == 0, "channel should be skipped on second run"
        _ = first_call_count  # used above


class TestCliChannelStubSideEffect:
    def test_video_processing_creates_channel_stub(self, tmp_path):
        out = tmp_path / "out.db"
        video_only_json = tmp_path / "video_only.json"
        video_only_json.write_text("""{
  "guid": "root________", "title": "", "id": 1,
  "dateAdded": 1600000000000000, "lastModified": 1700000000000000,
  "type": "text/x-moz-place-container", "root": "placesRoot",
  "children": [{"guid": "bm1", "title": "V", "id": 2,
    "dateAdded": 1620000000000000, "lastModified": 1700000000000000,
    "type": "text/x-moz-place", "typeCode": 1,
    "uri": "https://www.youtube.com/watch?v=dQw4w9WgXcQ"}]
}""")
        meta = MagicMock(return_value=VideoMetadata(
            video_id="dQw4w9WgXcQ",
            url="https://www.youtube.com/watch?v=dQw4w9WgXcQ",
            channel_name="RickAstleyVEVO",
            channel_id="UCuAXFkgsw1L7xaCfnd5JJOw",
            fetch_status="ok",
        ))
        _run_main(["-i", str(video_only_json), "-o", str(out)], mock_fetch=meta)
        conn = sqlite3.connect(str(out))
        row = conn.execute(
            "SELECT channel_name FROM channels WHERE channel_id = 'UCuAXFkgsw1L7xaCfnd5JJOw'"
        ).fetchone()
        conn.close()
        assert row is not None

    def test_stub_has_no_description(self, tmp_path):
        out = tmp_path / "out.db"
        video_only_json = tmp_path / "video_only.json"
        video_only_json.write_text("""{
  "guid": "root________", "title": "", "id": 1,
  "dateAdded": 1600000000000000, "lastModified": 1700000000000000,
  "type": "text/x-moz-place-container", "root": "placesRoot",
  "children": [{"guid": "bm1", "title": "V", "id": 2,
    "dateAdded": 1620000000000000, "lastModified": 1700000000000000,
    "type": "text/x-moz-place", "typeCode": 1,
    "uri": "https://www.youtube.com/watch?v=dQw4w9WgXcQ"}]
}""")
        meta = MagicMock(return_value=VideoMetadata(
            video_id="dQw4w9WgXcQ",
            url="https://www.youtube.com/watch?v=dQw4w9WgXcQ",
            channel_name="RickAstleyVEVO",
            channel_id="UCuAXFkgsw1L7xaCfnd5JJOw",
            fetch_status="ok",
        ))
        _run_main(["-i", str(video_only_json), "-o", str(out)], mock_fetch=meta)
        conn = sqlite3.connect(str(out))
        row = conn.execute(
            "SELECT description FROM channels WHERE channel_id = 'UCuAXFkgsw1L7xaCfnd5JJOw'"
        ).fetchone()
        conn.close()
        assert row[0] is None


class TestCliBackfillChannels:
    def test_backfill_fetches_full_metadata_for_stubs(self, tmp_path):
        out = tmp_path / "out.db"
        video_only_json = tmp_path / "video_only.json"
        video_only_json.write_text("""{
  "guid": "root________", "title": "", "id": 1,
  "dateAdded": 1600000000000000, "lastModified": 1700000000000000,
  "type": "text/x-moz-place-container", "root": "placesRoot",
  "children": [{"guid": "bm1", "title": "V", "id": 2,
    "dateAdded": 1620000000000000, "lastModified": 1700000000000000,
    "type": "text/x-moz-place", "typeCode": 1,
    "uri": "https://www.youtube.com/watch?v=dQw4w9WgXcQ"}]
}""")
        first_meta = MagicMock(return_value=VideoMetadata(
            video_id="dQw4w9WgXcQ",
            url="https://www.youtube.com/watch?v=dQw4w9WgXcQ",
            channel_name="RickAstleyVEVO",
            channel_id="UCuAXFkgsw1L7xaCfnd5JJOw",
            fetch_status="ok",
        ))
        _run_main(["-i", str(video_only_json), "-o", str(out)], mock_fetch=first_meta)

        mock_ch = MagicMock(return_value=_GOOD_CHANNEL_META)
        _run_main(["-i", str(video_only_json), "-o", str(out), "--backfill-channels"],
                  mock_fetch=MagicMock(return_value=VideoMetadata(
                      video_id="dQw4w9WgXcQ",
                      url="https://www.youtube.com/watch?v=dQw4w9WgXcQ",
                      fetch_status="ok",
                  )),
                  mock_channel_fetch=mock_ch)
        mock_ch.assert_called()
        conn = sqlite3.connect(str(out))
        row = conn.execute(
            "SELECT description FROM channels WHERE channel_id = 'UCuAXFkgsw1L7xaCfnd5JJOw'"
        ).fetchone()
        conn.close()
        assert row[0] == "The official Rick Astley channel"

    def test_a_failed_backfill_fetch_is_not_stored(self, tmp_path):
        """The --backfill-channels loop upserted failed fetches too, writing a row keyed
        on the empty channel ID."""
        out = tmp_path / "out.db"
        with Datastore(out) as ds:
            ds.upsert_channel_stub("UCstub1", "Stub", "https://www.youtube.com/channel/UCstub1")
        failed = ChannelMetadata(
            channel_id="", channel_name="", channel_url="https://www.youtube.com/channel/UCstub1",
            fetch_status="error", fetch_error="ERROR: gone",
        )
        _run_main(
            ["-i", str(FIXTURES / "sample_bookmarks.json"), "-o", str(out), "--backfill-channels"],
            mock_channel_fetch=MagicMock(return_value=failed),
        )
        with closing(sqlite3.connect(str(out))) as conn:
            assert conn.execute("SELECT COUNT(*) FROM channels WHERE channel_id = ''").fetchone()[0] == 0

    def test_backfill_not_run_without_flag(self, tmp_path):
        out = tmp_path / "out.db"
        video_only_json = tmp_path / "video_only.json"
        video_only_json.write_text("""{
  "guid": "root________", "title": "", "id": 1,
  "dateAdded": 1600000000000000, "lastModified": 1700000000000000,
  "type": "text/x-moz-place-container", "root": "placesRoot",
  "children": [{"guid": "bm1", "title": "V", "id": 2,
    "dateAdded": 1620000000000000, "lastModified": 1700000000000000,
    "type": "text/x-moz-place", "typeCode": 1,
    "uri": "https://www.youtube.com/watch?v=dQw4w9WgXcQ"}]
}""")
        first_meta = MagicMock(return_value=VideoMetadata(
            video_id="dQw4w9WgXcQ",
            url="https://www.youtube.com/watch?v=dQw4w9WgXcQ",
            channel_name="RickAstleyVEVO",
            channel_id="UCuAXFkgsw1L7xaCfnd5JJOw",
            fetch_status="ok",
        ))
        _run_main(["-i", str(video_only_json), "-o", str(out)], mock_fetch=first_meta)

        mock_ch = MagicMock(return_value=_GOOD_CHANNEL_META)
        _run_main(["-i", str(video_only_json), "-o", str(out)],
                  mock_fetch=MagicMock(return_value=VideoMetadata(
                      video_id="dQw4w9WgXcQ",
                      url="https://www.youtube.com/watch?v=dQw4w9WgXcQ",
                      fetch_status="ok",
                  )),
                  mock_channel_fetch=mock_ch)
        mock_ch.assert_not_called()


class TestRefreshSubcommand:
    def test_refresh_calls_run_refresh_with_the_parsed_options(self, tmp_path, monkeypatch):
        db = tmp_path / "t.db"
        with Datastore(db):
            pass
        captured = {}

        def fake_run_refresh(ds, limit, delay, **kwargs):
            captured["limit"] = limit
            captured["delay"] = delay
            from crawler.refresh import RefreshSummary
            return RefreshSummary(attempted=0, library_total=0, counts={}, elapsed_seconds=0.0)

        monkeypatch.setattr("crawler.cli.run_refresh", fake_run_refresh)
        monkeypatch.setattr(
            "sys.argv",
            ["airchivist-crawler", "refresh", "--db", str(db), "--limit", "5", "--delay", "0"],
        )
        cli.main()
        assert captured == {"limit": 5, "delay": 0.0}

    def test_refresh_defaults_to_200(self, tmp_path, monkeypatch):
        db = tmp_path / "t.db"
        with Datastore(db):
            pass
        captured = {}

        def fake_run_refresh(ds, limit, delay, **kwargs):
            captured["limit"] = limit
            from crawler.refresh import RefreshSummary
            return RefreshSummary(attempted=0, library_total=0, counts={}, elapsed_seconds=0.0)

        monkeypatch.setattr("crawler.cli.run_refresh", fake_run_refresh)
        monkeypatch.setattr("sys.argv", ["airchivist-crawler", "refresh", "--db", str(db)])
        cli.main()
        assert captured["limit"] == 200

    def test_refresh_prints_the_summary_line(self, tmp_path, monkeypatch, capsys):
        db = tmp_path / "t.db"
        with Datastore(db):
            pass
        monkeypatch.setattr("sys.argv", ["airchivist-crawler", "refresh", "--db", str(db)])
        cli.main()
        assert "refreshed 0 of 0" in capsys.readouterr().out

    def test_refresh_writes_all_its_output_to_stdout(self, tmp_path, monkeypatch, capsys):
        """So `refresh > refresh.log` captures a whole run: why each video failed, and
        the summary line."""
        import yt_dlp

        from crawler.models import Bookmark

        db = tmp_path / "t.db"
        with Datastore(db) as ds:
            ds.upsert_video(_GOOD_METADATA, Bookmark(url=_GOOD_METADATA.url, title="T"))
        mock_ydl = MagicMock()
        mock_ydl.__enter__.return_value.extract_info.side_effect = yt_dlp.utils.DownloadError(
            "ERROR: [youtube] dQw4w9WgXcQ: This video is unavailable"
        )
        monkeypatch.setattr("crawler.metadata_fetcher.yt_dlp.YoutubeDL", MagicMock(return_value=mock_ydl))
        monkeypatch.setattr(
            "sys.argv", ["airchivist-crawler", "refresh", "--db", str(db), "--delay", "0"]
        )
        cli.main()
        captured = capsys.readouterr()
        assert "dQw4w9WgXcQ: This video is unavailable" in captured.out
        assert "refreshed 1 of 1 (1 deleted)" in captured.out
        assert captured.err == ""

    def test_refresh_exits_1_when_the_database_is_missing(self, tmp_path, monkeypatch):
        monkeypatch.setattr(
            "sys.argv",
            ["airchivist-crawler", "refresh", "--db", str(tmp_path / "nope.db")],
        )
        with pytest.raises(SystemExit) as exc:
            cli.main()
        assert exc.value.code == 1

    def test_refresh_does_not_require_an_input_file(self, tmp_path, monkeypatch):
        """The whole reason for subcommands: -i is meaningless for a refresh."""
        db = tmp_path / "t.db"
        with Datastore(db):
            pass
        monkeypatch.setattr("sys.argv", ["airchivist-crawler", "refresh", "--db", str(db)])
        cli.main()  # must not raise SystemExit(2) for a missing -i


class TestBackfillHandlesSubcommand:
    def _seed(self, db, *channel_ids):
        with Datastore(db) as ds:
            for cid in channel_ids:
                ds.upsert_channel(
                    ChannelMetadata(channel_id=cid, channel_name=cid,
                                    channel_url=f"https://www.youtube.com/channel/{cid}"),
                    source_url=f"https://www.youtube.com/{cid}",
                )
            ds.upsert_channel_stub("UCstub", "Stub", "https://www.youtube.com/channel/UCstub")

    def _meta(self, cid):
        return ChannelMetadata(channel_id=cid, channel_name=cid,
                               channel_url=f"https://www.youtube.com/channel/{cid}",
                               handle=f"@{cid.lower()}")

    def _run(self, monkeypatch, db, fetch, *extra):
        monkeypatch.setattr("crawler.cli.fetch_channel_metadata", fetch)
        monkeypatch.setattr("sys.argv", ["airchivist-crawler", "backfill-handles",
                                         "--db", str(db), "--delay", "0", *extra])
        cli.main()

    def _stored(self, db):
        with closing(sqlite3.connect(str(db))) as conn:
            return dict(conn.execute(
                "SELECT channel_id, handle || ' ' || source_url FROM channels "
                "WHERE handle IS NOT NULL"
            ).fetchall())

    def test_fills_the_handle_of_each_bookmarked_channel(self, tmp_path, monkeypatch, capsys):
        db = tmp_path / "t.db"
        self._seed(db, "UCa")
        fetch = MagicMock(side_effect=lambda url, delay: self._meta(url.rsplit("/", 1)[1]))
        self._run(monkeypatch, db, fetch)
        fetch.assert_called_once_with("https://www.youtube.com/channel/UCa", delay=0.0)
        # The handle is stored and the bookmark's own URL is kept.
        assert self._stored(db) == {"UCa": "@uca https://www.youtube.com/UCa"}
        assert "[backfill-handles 1/1] UCa" in capsys.readouterr().out

    def test_continues_past_a_failed_fetch(self, tmp_path, monkeypatch):
        db = tmp_path / "t.db"
        self._seed(db, "UCa", "UCb")
        failed = ChannelMetadata(channel_id="", channel_name="", channel_url="u",
                                 fetch_status="error", fetch_error="ERROR: gone")
        fetch = MagicMock(side_effect=lambda url, delay: (
            failed if url.endswith("UCa") else self._meta("UCb")))
        self._run(monkeypatch, db, fetch)
        assert set(self._stored(db)) == {"UCb"}

    def test_honors_limit(self, tmp_path, monkeypatch):
        db = tmp_path / "t.db"
        self._seed(db, "UCa", "UCb")
        fetch = MagicMock(side_effect=lambda url, delay: self._meta(url.rsplit("/", 1)[1]))
        self._run(monkeypatch, db, fetch, "--limit", "1")
        assert fetch.call_count == 1

    def test_exits_1_when_the_database_is_missing(self, tmp_path, monkeypatch):
        with pytest.raises(SystemExit) as exc:
            self._run(monkeypatch, tmp_path / "nope.db", MagicMock())
        assert exc.value.code == 1

    def test_all_refetches_channels_that_already_have_a_handle(self, tmp_path, monkeypatch):
        db = tmp_path / "t.db"
        self._seed(db, "UCa")
        fetch = MagicMock(side_effect=lambda url, delay: self._meta(url.rsplit("/", 1)[1]))
        self._run(monkeypatch, db, fetch)
        renamed = self._meta("UCa")
        renamed.handle = "@renamed"
        fetch = MagicMock(return_value=renamed)
        self._run(monkeypatch, db, fetch, "--all")
        fetch.assert_called_once()
        assert self._stored(db)["UCa"].startswith("@renamed ")

    def test_ctrl_c_stops_cleanly(self, tmp_path, monkeypatch, capsys):
        db = tmp_path / "t.db"
        self._seed(db, "UCa")
        with pytest.raises(SystemExit) as exc:
            self._run(monkeypatch, db, MagicMock(side_effect=KeyboardInterrupt))
        assert exc.value.code == 0
        assert "Interrupted. Progress saved." in capsys.readouterr().err


class TestFlagsBeforeTheSubcommand:
    """argparse copies a subparser's parsed values over the top-level namespace, so
    a subparser flag carrying its own default silently overwrote one already parsed
    before the subcommand. `--delay 0 refresh --db X` ran at delay=1.5 — a
    5-minute run for someone with muscle memory from the bare ingest form, with
    nothing explaining why."""

    def _run(self, tmp_path, monkeypatch, argv_tail):
        db = tmp_path / "t.db"
        with Datastore(db):
            pass
        captured = {}

        def fake_run_refresh(ds, limit, delay, **kwargs):
            captured["limit"] = limit
            captured["delay"] = delay
            from crawler.refresh import RefreshSummary
            return RefreshSummary(attempted=0, library_total=0, counts={}, elapsed_seconds=0.0)

        monkeypatch.setattr("crawler.cli.run_refresh", fake_run_refresh)
        monkeypatch.setattr("sys.argv", ["airchivist-crawler", *argv_tail(db)])
        cli.main()
        return captured

    def test_delay_before_the_subcommand_survives(self, tmp_path, monkeypatch):
        captured = self._run(tmp_path, monkeypatch,
                             lambda db: ["--delay", "0", "refresh", "--db", str(db)])
        assert captured["delay"] == 0.0

    def test_delay_after_the_subcommand_still_works(self, tmp_path, monkeypatch):
        captured = self._run(tmp_path, monkeypatch,
                             lambda db: ["refresh", "--db", str(db), "--delay", "0"])
        assert captured["delay"] == 0.0

    def test_a_post_subcommand_delay_wins_over_a_pre_subcommand_one(self, tmp_path, monkeypatch):
        captured = self._run(
            tmp_path, monkeypatch,
            lambda db: ["--delay", "9", "refresh", "--db", str(db), "--delay", "0"],
        )
        assert captured["delay"] == 0.0

    def test_limit_before_the_subcommand_survives(self, tmp_path, monkeypatch):
        captured = self._run(tmp_path, monkeypatch,
                             lambda db: ["--limit", "7", "refresh", "--db", str(db)])
        assert captured["limit"] == 7

    def test_limit_after_the_subcommand_still_works(self, tmp_path, monkeypatch):
        captured = self._run(tmp_path, monkeypatch,
                             lambda db: ["refresh", "--db", str(db), "--limit", "7"])
        assert captured["limit"] == 7

    def test_a_post_subcommand_limit_wins_over_a_pre_subcommand_one(self, tmp_path, monkeypatch):
        captured = self._run(
            tmp_path, monkeypatch,
            lambda db: ["--limit", "9", "refresh", "--db", str(db), "--limit", "7"],
        )
        assert captured["limit"] == 7

    def test_refresh_still_defaults_to_200_when_no_limit_is_given_anywhere(
        self, tmp_path, monkeypatch
    ):
        captured = self._run(tmp_path, monkeypatch, lambda db: ["refresh", "--db", str(db)])
        assert captured["limit"] == 200

    def test_log_level_before_the_subcommand_survives(self, tmp_path, monkeypatch):
        args = cli._build_parser().parse_args(["--log-level", "DEBUG", "refresh", "--db", "x"])
        assert args.log_level == "DEBUG"

    def test_force_refresh_before_the_ingest_subcommand_survives(self, tmp_path):
        """Same shape, ingest side: a store_true default of False overwrote a True."""
        args = cli._build_parser().parse_args(
            ["--force-refresh", "ingest", "-i", "a.json", "-o", "b.db"]
        )
        assert args.force_refresh is True

    def test_api_key_is_not_accepted_on_refresh(self, tmp_path):
        """Nothing under crawler/ reads args.api_key, and the flag was never
        implemented for refresh at all."""
        with pytest.raises(SystemExit):
            cli._build_parser().parse_args(["refresh", "--db", "x", "--api-key", "AIza"])


class TestIngestStaysBackwardCompatible:
    def test_a_bare_input_output_invocation_still_ingests(self, tmp_path, monkeypatch):
        """The README documents this exact form; it must keep working verbatim."""
        bookmarks = tmp_path / "bm.json"
        bookmarks.write_text("[]")
        called = {}

        def fake_parse(path):
            called["parsed"] = path
            return []

        monkeypatch.setattr("crawler.cli.parse", fake_parse)
        monkeypatch.setattr(
            "sys.argv",
            ["airchivist-crawler", "-i", str(bookmarks), "-o", str(tmp_path / "out.db")],
        )
        cli.main()
        assert called["parsed"] == bookmarks

    def test_an_explicit_ingest_subcommand_also_works(self, tmp_path, monkeypatch):
        bookmarks = tmp_path / "bm.json"
        bookmarks.write_text("[]")
        monkeypatch.setattr("crawler.cli.parse", lambda path: [])
        monkeypatch.setattr(
            "sys.argv",
            ["airchivist-crawler", "ingest", "-i", str(bookmarks), "-o", str(tmp_path / "out.db")],
        )
        cli.main()  # must not raise
