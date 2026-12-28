import argparse
import sqlite3
import sys
from contextlib import closing
from pathlib import Path
from typing import NoReturn

from webapp.app import create_app
from webapp.db import collapse_case_variants, init_webapp_tables
from webapp.db.tag_migration import (
    AlreadyMigrated,
    TagsWouldChange,
    migrate_computed_tags,
    review_overlaps,
)


def _fail(message: str) -> NoReturn:
    print(f"Error: {message}", file=sys.stderr)
    sys.exit(1)


def _open_for_maintenance(db_path: str) -> sqlite3.Connection:
    init_webapp_tables(db_path)  # an older database may not have the tag tables yet
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def _migrate_computed_tags(db_path: str, apply: bool) -> None:
    with closing(_open_for_maintenance(db_path)) as conn:
        try:
            report = migrate_computed_tags(conn, apply=apply)
        except AlreadyMigrated:
            _fail("this database already uses computed Tags.")
        except TagsWouldChange as exc:
            _fail(str(exc))
    print(f"Copies to delete, still given by an include:  {report.copies_deleted:>6,}")
    print(f"Copies to keep, because they earn another Tag:{report.overlap_copies_kept:>6,}")
    print(f"Links to keep, read as YouTube tags:          {report.unexplained_kept:>6,}")
    print(f"Tags to record as removed by hand:            {report.hand_removed:>6,}")
    for example in report.hand_removed_examples:
        print(f"    {example}")
    if report.hand_removed > len(report.hand_removed_examples):
        print("    ...")
    print(f"Duplicate includes to delete:                 {report.duplicate_includes_deleted:>6,}")
    print(f"Includes for a missing Tag to delete:         {report.dead_includes_deleted:>6,}")
    print("Checked: every video shows the Tags it did before updating.")
    if report.hand_removed and not apply:
        print("The Tags listed as removed by hand are ones a rule gives but the old version never\n"
              "showed. If you added a video or changed a rule since updating, they are not removals:\n"
              "delete the new rule or video, convert, then add it again.")
    print("Done." if apply else "Dry run, nothing changed. Add --apply to convert.")


def _review_tag_overlaps(db_path: str, dry_run: bool) -> None:
    with closing(_open_for_maintenance(db_path)) as conn:
        try:
            review_overlaps(conn, ask=None if dry_run else input, show=print)
        except RuntimeError as exc:
            _fail(str(exc))
        except (KeyboardInterrupt, EOFError):
            print("\nStopped. The answers so far are saved.")


def main(args=None):
    parser = argparse.ArgumentParser(description="Airchivist web server")
    parser.add_argument("--db", required=True, help="Path to SQLite database")
    parser.add_argument("--host", default="127.0.0.1", help="Bind host (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=5000, help="Bind port (default: 5000)")
    parser.add_argument("--debug", action="store_true", help="Enable Flask debug mode")
    parser.add_argument("--normalize-tags", action="store_true",
                        help="Lowercase tag names, merging ones that differ only in case, and exit")
    parser.add_argument("--migrate-computed-tags", action="store_true",
                        help="Convert stored Tag links to computed Tags and exit (one-time; "
                             "a dry run unless --apply). Run it before adding videos or changing any tag or rule")
    parser.add_argument("--apply", action="store_true",
                        help="With --migrate-computed-tags: make the changes")
    parser.add_argument("--review-tag-overlaps", action="store_true",
                        help="Merge or keep apart Tags whose name another Tag includes, one by one, and exit")
    parser.add_argument("--dry-run", action="store_true",
                        help="With --review-tag-overlaps: only list them")

    parsed = parser.parse_args(args)
    if parsed.migrate_computed_tags and parsed.review_tag_overlaps:
        parser.error("run --migrate-computed-tags and --review-tag-overlaps one at a time")
    if parsed.apply and not parsed.migrate_computed_tags:
        parser.error("--apply only goes with --migrate-computed-tags")
    if parsed.dry_run and not parsed.review_tag_overlaps:
        parser.error("--dry-run only goes with --review-tag-overlaps")

    if not Path(parsed.db).exists():
        print(f"Error: database not found: {parsed.db}", file=sys.stderr)
        sys.exit(1)

    if parsed.normalize_tags:
        with closing(_open_for_maintenance(parsed.db)) as conn:
            merged, renamed = collapse_case_variants(conn)
        print(f"Merged {merged} duplicate tags and lowercased {renamed} names.")
        return

    if parsed.migrate_computed_tags:
        _migrate_computed_tags(parsed.db, apply=parsed.apply)
        return
    if parsed.review_tag_overlaps:
        _review_tag_overlaps(parsed.db, dry_run=parsed.dry_run)
        return

    app = create_app(parsed.db, host=parsed.host)
    app.run(host=parsed.host, port=parsed.port, debug=parsed.debug)


if __name__ == "__main__":
    main()
