import argparse
import json
import sqlite3
from contextlib import closing

from crawler.datastore import Datastore
from crawler.models import Bookmark, FetchStatus, VideoMetadata
from tools.tag_categorizer import cmd_apply, load_tags_to_suggest, open_db
from webapp.db import get_canonical_tags_for_video


def test_apply_writes_lowercase_includes_and_no_copies(tmp_path, capsys):
    """Includes saved with capitals let one YouTube tag belong to two Tags."""
    db, approved = tmp_path / "t.db", tmp_path / "approved.json"
    with Datastore(db) as ds:
        ds.upsert_video(
            VideoMetadata(video_id="aaaaaaaaaa1", url="u", fetch_status=FetchStatus.OK,
                          yt_tags=["bread recipe", "vlog"]),
            Bookmark(url="u", title="T"),
        )
    approved.write_text(json.dumps([
        {"canonical": "Baking", "members": ["Bread Recipe"]},
        {"canonical": "cooking", "members": ["bread recipe"]},
        {"canonical": "noise", "members": ["vlog"], "is_noise": True},
    ]))
    cmd_apply(argparse.Namespace(db=str(db), approved_file=str(approved)))
    with closing(sqlite3.connect(db)) as conn:
        conn.row_factory = sqlite3.Row
        assert [tuple(r) for r in conn.execute("SELECT pattern FROM tag_aliases")] == [("bread recipe",)]
        assert get_canonical_tags_for_video(conn, "aaaaaaaaaa1") == ["baking"]
        assert conn.execute("SELECT COUNT(*) FROM video_tags").fetchone()[0] == 2
        assert conn.execute("SELECT is_noise FROM tags WHERE name = 'vlog'").fetchone()[0] == 1


def test_suggesting_skips_covered_tags_and_counts_computed_ones(tmp_path):
    """'bread recipe' is covered by an include saved with capitals. Offering it again is
    how one YouTube tag came to belong to two Tags."""
    db = tmp_path / "t.db"
    with Datastore(db) as ds:
        for n in (1, 2):
            ds.upsert_video(
                VideoMetadata(video_id=f"aaaaaaaaaa{n}", url="u", fetch_status=FetchStatus.OK,
                              yt_tags=["bread recipe", "vlog"]),
                Bookmark(url="u", title="T"),
            )
        ds._conn.execute("INSERT INTO tags (id, name, is_canonical) VALUES (99, 'baking', 1)")
        ds._conn.execute("INSERT INTO tag_aliases (pattern, canonical_tag_id) VALUES ('Bread Recipe', 99)")
        ds._conn.commit()
    with closing(open_db(str(db))) as conn:
        tags, unsorted = load_tags_to_suggest(conn, min_videos=2)
    assert tags == [{"name": "baking", "video_count": 2}]
    assert [r["name"] for r in unsorted] == ["vlog"]


def test_it_opens_a_database_from_before_computed_tags(tmp_path):
    from crawler.datastore import _SCHEMA
    db = tmp_path / "old.db"
    with closing(sqlite3.connect(db)) as conn:
        conn.executescript(_SCHEMA)
    with closing(open_db(str(db))) as conn:
        assert load_tags_to_suggest(conn, min_videos=1) == ([], [])
