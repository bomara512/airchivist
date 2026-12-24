import pytest

import webapp.db.tag_migration as tag_migration
from crawler.tag_model import COMPUTED_TAGS_MIGRATION, is_migration_applied
from webapp.db import (
    add_alias,
    add_video_tag,
    create_canonical_tag,
    get_canonical_tags,
    get_canonical_tags_for_video,
    get_tags_for_video,
    remove_video_tag,
)
from webapp.db.tag_migration import (
    AlreadyMigrated,
    TagsWouldChange,
    find_overlaps,
    migrate_computed_tags,
    review_overlaps,
)

V1, V2, V3, V4 = (f"aaaaaaaaaa{n}" for n in (1, 2, 3, 4))


def _shown(conn):
    return {v: sorted(get_canonical_tags_for_video(conn, v)) for v in (V1, V2, V3, V4)}


def _dump(conn):
    return [
        [tuple(r) for r in conn.execute(f"SELECT * FROM {t} ORDER BY 1, 2")]
        for t in ("video_tags", "tag_aliases", "video_tag_edits", "one_off_migrations")
    ]


@pytest.fixture
def old(db_conn):
    """A library as the old code left it, with Tags stored as links.

    1 and 3 carry YouTube tag 'guitar'; 2 and 4 carry 'thai food'.
    """
    db_conn.execute("DELETE FROM one_off_migrations")
    db_conn.commit()
    return db_conn


def _store(conn, tag_id, *videos):
    conn.executemany("INSERT INTO video_tags VALUES (?, ?)", [(v, tag_id) for v in videos])
    conn.commit()


class TestMigrateComputedTags:
    @pytest.fixture
    def library(self, old):
        strings = create_canonical_tag(old, "strings")   # copies, from its include
        add_alias(old, strings, "guitar")
        _store(old, strings, 1)                          # ...but missing from video 3
        folk = create_canonical_tag(old, "folk")         # nothing explains this one
        _store(old, folk, 1)
        noodles = create_canonical_tag(old, "noodles")   # a copy that itself earns 'dinner'
        dinner = create_canonical_tag(old, "dinner")
        add_alias(old, noodles, "thai food")
        add_alias(old, dinner, "noodles")
        _store(old, noodles, 2, 4)
        _store(old, dinner, 2, 4)
        old.execute("INSERT INTO tag_aliases (pattern, canonical_tag_id) VALUES ('Guitar', ?)", (strings,))
        old.commit()  # SQLite ignores the next line inside a transaction
        old.execute("PRAGMA foreign_keys = OFF")
        old.execute("INSERT INTO tag_aliases (pattern, canonical_tag_id) VALUES ('gone', 0)")
        old.commit()
        old.execute("PRAGMA foreign_keys = ON")
        return old

    BEFORE = {V1: ["folk", "strings"], V2: ["dinner", "noodles"], V3: [], V4: ["dinner", "noodles"]}

    def test_every_video_shows_the_same_tags(self, library):
        report = migrate_computed_tags(library, apply=True)
        assert _shown(library) == self.BEFORE
        assert (report.copies_deleted, report.overlap_copies_kept, report.unexplained_kept,
                report.hand_removed, report.duplicate_includes_deleted,
                report.dead_includes_deleted) == (3, 2, 1, 1, 1, 1)
        assert get_tags_for_video(library, V1) == ["guitar", "folk"]
        assert is_migration_applied(library, COMPUTED_TAGS_MIGRATION)

    def test_a_dry_run_reports_the_same_and_changes_nothing(self, library):
        before = _dump(library)
        report = migrate_computed_tags(library, apply=False)
        assert _dump(library) == before
        assert report == migrate_computed_tags(library, apply=True)

    def test_hand_edits_made_before_it_runs_are_kept(self, library):
        remove_video_tag(library, V1, library.execute("SELECT id FROM tags WHERE name='strings'").fetchone()[0])
        add_video_tag(library, V3, library.execute("SELECT id FROM tags WHERE name='folk'").fetchone()[0])
        migrate_computed_tags(library, apply=True)
        assert _shown(library) == {**self.BEFORE, V1: ["folk"], V3: ["folk"]}

    def test_it_names_what_it_records_as_removed_by_hand(self, library):
        """A rule changed after upgrading shows up here, so the dry run must say what."""
        assert migrate_computed_tags(library, apply=False).hand_removed_examples == (
            "'strings' on Advanced Chords",)

    def test_it_refuses_to_run_twice(self, library):
        """Afterwards a link to a Tag's row is a real YouTube tag, not a copy."""
        migrate_computed_tags(library, apply=True)
        before = _dump(library)
        for apply in (True, False):
            with pytest.raises(AlreadyMigrated):
                migrate_computed_tags(library, apply=apply)
        assert _dump(library) == before

    def test_it_rolls_back_if_any_video_would_change(self, library, monkeypatch):
        monkeypatch.setattr(tag_migration, "_OVERLAPPING_TAGS", "SELECT NULL WHERE 0")
        before = _dump(library)
        with pytest.raises(TagsWouldChange):
            migrate_computed_tags(library, apply=True)
        assert _dump(library) == before


class TestReviewOverlaps:
    @pytest.fixture
    def pairs(self, db_conn):
        """'guitar' and 'thai food' are Tags whose names other Tags include."""
        ids = {n: create_canonical_tag(db_conn, n) for n in ("guitar", "strings", "thai food", "dinner")}
        add_alias(db_conn, ids["strings"], "guitar")
        add_alias(db_conn, ids["dinner"], "thai food")
        return db_conn

    def _review(self, conn, *answers):
        shown, replies = [], iter(answers)
        review_overlaps(conn, ask=lambda _: next(replies), show=shown.append)
        return "\n".join(shown)

    def _tags(self, conn):
        return {t["name"] for t in get_canonical_tags(conn)}

    def test_finds_each_pair(self, pairs):
        assert [(o.source, o.target) for o in find_overlaps(pairs)] == [
            ("guitar", "strings"), ("thai food", "dinner")]

    def test_enter_merges_and_k_keeps_separate(self, pairs):
        text = self._review(pairs, "", "k")
        assert self._tags(pairs) == {"strings", "thai food", "dinner"}
        assert get_canonical_tags_for_video(pairs, V1) == ["strings"]
        assert get_canonical_tags_for_video(pairs, V2) == ["thai food"]
        assert find_overlaps(pairs) == []
        assert "Guitar Lesson 1" in text

    def test_skip_and_quit_leave_pairs_alone(self, pairs):
        self._review(pairs, "s", "q")
        assert len(find_overlaps(pairs)) == 2

    def test_quitting_half_way_keeps_earlier_answers(self, pairs):
        self._review(pairs, "m", "q")
        assert self._tags(pairs) == {"strings", "thai food", "dinner"}

    def test_an_unknown_answer_asks_again(self, pairs):
        self._review(pairs, "yes?", "m", "q")
        assert "guitar" not in self._tags(pairs)

    def test_a_pair_an_earlier_merge_settled_is_not_asked(self, db_conn):
        a, b, c = (create_canonical_tag(db_conn, n) for n in ("a", "b", "c"))
        add_alias(db_conn, b, "a")
        db_conn.execute("INSERT INTO tag_aliases (pattern, canonical_tag_id) VALUES ('A', ?)", (c,))
        assert len(find_overlaps(db_conn)) == 2
        self._review(db_conn, "m")  # a second question would exhaust the replies
        assert find_overlaps(db_conn) == []

    def test_it_says_what_each_answer_costs(self, pairs):
        third = create_canonical_tag(pairs, "third")
        pairs.execute("INSERT INTO tag_aliases (pattern, canonical_tag_id) VALUES ('Guitar', ?)", (third,))
        text = self._review(pairs, "m", "q")
        assert "'third' includes it too and keeps it" in text
        assert "Keeping them separate takes 'strings' off 2 videos" in text
        assert sorted(get_canonical_tags_for_video(pairs, V1)) == ["strings", "third"]

    def test_a_tag_that_is_also_ignored_stays_a_tag(self, pairs):
        pairs.execute("UPDATE tags SET is_noise = 1 WHERE name = 'strings'")
        text = self._review(pairs, "q")
        assert pairs.execute("SELECT COUNT(*) FROM tags WHERE is_noise").fetchone()[0] == 0
        assert "1 Tag" in text

    def test_a_dry_run_asks_and_changes_nothing(self, pairs):
        pairs.execute("UPDATE tags SET is_noise = 1 WHERE name = 'strings'")
        pairs.commit()
        before = _dump(pairs)
        shown = []
        review_overlaps(pairs, ask=None, show=shown.append)
        assert _dump(pairs) == before
        assert "guitar" in "\n".join(shown)
        assert pairs.execute("SELECT COUNT(*) FROM tags WHERE is_noise").fetchone()[0] == 1

    def test_it_waits_for_the_switch_over(self, pairs):
        pairs.execute("DELETE FROM one_off_migrations")
        with pytest.raises(RuntimeError, match="migrate-computed-tags"):
            review_overlaps(pairs, ask=None, show=print)
