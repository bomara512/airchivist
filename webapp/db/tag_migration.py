"""One-off conversions to computed Tags. See docs/adr/0001-compute-video-tags.md.

Run by hand through `airchivist-web`; nothing in the app calls them.
"""

import sqlite3
from collections.abc import Callable
from dataclasses import dataclass

from crawler.tag_model import COMPUTED_TAGS_MIGRATION, is_migration_applied
from webapp.db.aliases import delete_alias
from webapp.db.tags import get_video_titles_for_tag, merge_tags


class AlreadyMigrated(Exception):
    pass


class TagsWouldChange(Exception):
    pass


@dataclass(frozen=True)
class MigrationReport:
    copies_deleted: int
    overlap_copies_kept: int
    unexplained_kept: int
    hand_removed: int
    duplicate_includes_deleted: int
    dead_includes_deleted: int
    hand_removed_examples: tuple[str, ...] = ()


_STORED_TAGS = """
    SELECT vt.video_id_fk, vt.tag_id_fk FROM video_tags vt
      JOIN tags t ON t.id = vt.tag_id_fk WHERE t.is_canonical = 1"""

# What a video showed under the old code, plus any hand edit made since the upgrade. A rule
# or video added in between is not in here, so its Tags end up recorded as hand-removed.
_BASELINE = _STORED_TAGS + """
    UNION SELECT video_id_fk, tag_id_fk FROM video_tag_edits WHERE kind = 'added'
    EXCEPT SELECT video_id_fk, tag_id_fk FROM video_tag_edits WHERE kind = 'removed'"""

_EXPLAINED = """
    SELECT video_id_fk, tag_id_fk FROM video_tag_includes WHERE via_tag_id != tag_id_fk"""

# Tags another Tag includes by name. A stored copy of one is what earns the video that
# other Tag, so deleting the copy could take both away.
_OVERLAPPING_TAGS = """
    SELECT t.id FROM tags t JOIN tag_aliases a ON a.canonical_tag_id != t.id
       AND ((a.match_type = 'exact'    AND LOWER(a.pattern) = t.name)
         OR (a.match_type = 'prefix'   AND substr(t.name, 1, length(a.pattern)) = LOWER(a.pattern))
         OR (a.match_type = 'contains' AND instr(t.name, LOWER(a.pattern)) > 0))
      JOIN tags o ON o.id = a.canonical_tag_id AND o.is_canonical = 1
     WHERE t.is_canonical = 1"""


def _pairs(conn: sqlite3.Connection, sql: str) -> set[tuple[int, int]]:
    return {(r[0], r[1]) for r in conn.execute(sql)}


def migrate_computed_tags(conn: sqlite3.Connection, *, apply: bool) -> MigrationReport:
    """Convert stored Tag links so that every video's computed Tags equal what it showed.

    Runs once: afterwards a link to a Tag's row means YouTube tagged the video that, and
    this would delete it. A dry run does all the work and rolls it back, so its counts and
    its check are the real ones.
    """
    if is_migration_applied(conn, COMPUTED_TAGS_MIGRATION):
        raise AlreadyMigrated
    conn.execute("BEGIN IMMEDIATE")
    try:
        baseline = _pairs(conn, _BASELINE)
        stored = _pairs(conn, _STORED_TAGS)
        explained = _pairs(conn, _EXPLAINED)
        overlapping = {r[0] for r in conn.execute(_OVERLAPPING_TAGS)}
        copies = {p for p in stored & explained if p[1] not in overlapping}

        conn.executemany("DELETE FROM video_tags WHERE video_id_fk = ? AND tag_id_fk = ?", copies)
        removed = conn.executemany(
            "INSERT OR IGNORE INTO video_tag_edits (video_id_fk, tag_id_fk, kind) VALUES (?, ?, 'removed')",
            explained - stored,
        ).rowcount
        examples = tuple(sorted(
            "'{}' on {}".format(*conn.execute(
                "SELECT t.name, COALESCE(v.title, v.video_id) FROM tags t, videos v WHERE v.id = ? AND t.id = ?",
                pair).fetchone())
            for pair in sorted(explained - baseline)[:10]
        ))
        duplicates = conn.execute("""
            DELETE FROM tag_aliases WHERE id NOT IN (
                SELECT MIN(id) FROM tag_aliases GROUP BY LOWER(pattern), match_type, canonical_tag_id)
        """).rowcount
        dead = conn.execute(
            "DELETE FROM tag_aliases WHERE canonical_tag_id NOT IN (SELECT id FROM tags WHERE is_canonical = 1)"
        ).rowcount

        changed = _pairs(conn, "SELECT video_id_fk, tag_id_fk FROM video_tag_computed") ^ baseline
        if changed:
            raise TagsWouldChange(f"{len(changed)} Tags would change; nothing was written")
        conn.execute("INSERT INTO one_off_migrations (name) VALUES (?)", (COMPUTED_TAGS_MIGRATION,))
    except BaseException:
        conn.rollback()
        raise
    if apply:
        conn.commit()
    else:
        conn.rollback()
    return MigrationReport(
        copies_deleted=len(copies),
        overlap_copies_kept=len(stored & explained) - len(copies),
        unexplained_kept=len(stored - explained),
        hand_removed=max(removed, 0),  # executemany reports -1 for an empty list
        duplicate_includes_deleted=duplicates,
        dead_includes_deleted=dead,
        hand_removed_examples=examples,
    )


@dataclass(frozen=True)
class Overlap:
    """The Tag `target` includes the YouTube tag that `source`, also a Tag, is named after."""
    alias_id: int
    source_id: int
    source: str
    target_id: int
    target: str


def find_overlaps(conn: sqlite3.Connection) -> list[Overlap]:
    return [Overlap(*r) for r in conn.execute("""
        SELECT a.id, s.id, s.name, t.id, t.name
          FROM tag_aliases a
          JOIN tags s ON s.name = LOWER(a.pattern) AND s.is_canonical = 1
          JOIN tags t ON t.id = a.canonical_tag_id AND t.is_canonical = 1
         WHERE a.match_type = 'exact' AND s.id != t.id
         ORDER BY s.name, t.name
    """)]


def _video_count(conn: sqlite3.Connection, tag_id: int) -> int:
    return conn.execute(
        "SELECT COUNT(*) FROM video_tag_computed WHERE tag_id_fk = ?", (tag_id,)
    ).fetchone()[0]


def _cost_of_separating(conn: sqlite3.Connection, o: Overlap) -> int:
    """How many videos show the target only because they carry the source's YouTube tag."""
    return conn.execute("""
        SELECT COUNT(*) FROM video_tag_computed c
         WHERE c.tag_id_fk = :target
           AND EXISTS (SELECT 1 FROM video_tag_includes i
                        WHERE i.video_id_fk = c.video_id_fk AND i.tag_id_fk = :target AND i.via_tag_id = :source)
           AND NOT EXISTS (SELECT 1 FROM video_tag_includes i
                        WHERE i.video_id_fk = c.video_id_fk AND i.tag_id_fk = :target AND i.via_tag_id != :source)
           AND NOT EXISTS (SELECT 1 FROM video_tag_edits e
                        WHERE e.video_id_fk = c.video_id_fk AND e.tag_id_fk = :target)
    """, {"target": o.target_id, "source": o.source_id}).fetchone()[0]


def review_overlaps(
    conn: sqlite3.Connection, *, ask: Callable[[str], str] | None, show: Callable[[str], object],
) -> None:
    """Ask, for each overlapping pair, whether to merge it. `ask=None` only lists them."""
    if not is_migration_applied(conn, COMPUTED_TAGS_MIGRATION):
        raise RuntimeError("run --migrate-computed-tags --apply first")

    ignored = conn.execute("SELECT COUNT(*) FROM tags WHERE is_canonical = 1 AND is_noise = 1").fetchone()[0]
    if ignored:
        if ask is not None:
            conn.execute("UPDATE tags SET is_noise = 0 WHERE is_canonical = 1 AND is_noise = 1")
            conn.commit()
        verb = "no longer ignored" if ask is not None else "also ignored"
        show(f"{ignored} Tag{'s' if ignored != 1 else ''} {verb}.")

    skipped: set[int] = set()
    while pending := [o for o in find_overlaps(conn) if o.alias_id not in skipped]:
        o = pending[0]
        show(f"\n[{len(pending)} left] '{o.source}' ({_video_count(conn, o.source_id)} videos) "
             f"is included by '{o.target}' ({_video_count(conn, o.target_id)} videos)")
        for title in get_video_titles_for_tag(conn, o.source, limit=3):
            show(f"    {title}")
        for other in pending:
            if other.source_id == o.source_id and other.target_id != o.target_id:
                show(f"  '{other.target}' includes it too and keeps it, whichever you choose here.")
        cost = _cost_of_separating(conn, o)
        show(f"  Keeping them separate takes '{o.target}' off {cost} video{'s' if cost != 1 else ''}.")
        if ask is None:
            skipped.add(o.alias_id)
            continue
        answer = ask(f"  [M]erge '{o.source}' into '{o.target}' / [k]eep separate / [s]kip / [q]uit: ")
        match answer.strip().lower():
            case "" | "m":
                merge_tags(conn, o.source_id, o.target_id)
            case "k":
                delete_alias(conn, o.alias_id)
            case "s":
                skipped.add(o.alias_id)
            case "q":
                return
    if ask is not None:
        show("\nNo more overlapping Tags to review.")
