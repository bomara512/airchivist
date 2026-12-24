# Computed Video Tags Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Work out a video's Tags from includes and hand edits instead of storing copies, and convert the user's library without changing what any video shows.

**Architecture:** A leaf module, `crawler/tag_model.py`, owns the new tables and two SQL views, and both schema setups call it. Every reader uses the `video_tag_computed` view. Card edits write `video_tag_edits`. Two one-off `airchivist-web` flags convert and clean up existing data.

**Tech Stack:** Python 3, SQLite views, Flask/Jinja, pytest.

**Spec:** `docs/superpowers/specs/2026-12-23-computed-video-tags-design.md` (also `docs/adr/0001-compute-video-tags.md`, `GLOSSARY.md`)

## Global Constraints

- One definition of a video's Tags: the `video_tag_computed` view. Nothing else derives them.
- Hand edits always win over includes.
- Never delete a `tags` row to stop it being a Tag; it is also a YouTube tag.
- Never open `airchivist.db` for writing before Task 7, and there only after a verified backup.
- Invented tag names in tests, docs and commit messages. US English. `with`/`closing` for every SQLite connection in tests. No pytest warnings.
- Keep existing column names (`is_canonical`, `is_noise`, `canonical_tag_id`).
- Work on branch `feature/computed-video-tags`. Commit only when the user asks.

## Review Focus

1. Removing a hand-added Tag that an include also gives: the Tag must disappear, not reappear because only the `added` edit was deleted.
2. An include saved with capitals must still match.
3. An older database opened first by the crawler, and one that still has `is_favourite`: a view over a missing table makes SQLite's `RENAME COLUMN` fail, which today's code would swallow, losing favorites.
4. Running the switch-over twice, or on a new database, must not delete real YouTube tag links.
5. Merging a Tag that was hand-removed from a video that already shows the target must not hide the target.

---

### Task 1: The tag model module

**Files:** Create `crawler/tag_model.py`, `tests/crawler/test_tag_model.py`. Modify `crawler/datastore.py` (`_init_db`), `webapp/db/schema.py`.

**Produces:**
- `ensure_tag_model(conn) -> None`, idempotent. Creates `tag_aliases` (moved from `webapp/db/schema.py`), `video_tag_edits(video_id_fk, tag_id_fk, kind CHECK(kind IN ('added','removed')), created_at, PRIMARY KEY(video_id_fk, tag_id_fk))` with cascading foreign keys, `one_off_migrations(name PRIMARY KEY, applied_at)`, and both views. If `video_tags` is empty, records `computed_video_tags` as applied.
- View `video_tag_includes(video_id_fk, tag_id_fk, via_tag_id)`: one row per YouTube tag that gives a video a Tag. `via_tag_id = tag_id_fk` is the own-name rule. Exact uses `yt.name = LOWER(a.pattern)`; prefix `substr(yt.name, 1, length(a.pattern)) = LOWER(a.pattern)`; contains `instr(yt.name, LOWER(a.pattern)) > 0`. The target must have `is_canonical = 1`.
- View `video_tag_computed(video_id_fk, tag_id_fk)`: distinct pairs from includes, `UNION` added edits, `EXCEPT` removed edits.

- [ ] Tests: exact, prefix, contains and capitalized patterns; own-name; `%`/`_` in a pattern are literal; an include whose target is no longer a Tag gives nothing; `added` gives, `removed` hides, and `removed` still hides after a new include is added; an old crawler-only database gains everything; a database with `is_favourite` keeps its favorites through `Datastore` then `init_webapp_tables`; a new database is marked applied, one with `video_tags` rows is not.
- [ ] Run `pytest tests/crawler/test_tag_model.py`: FAIL (no module). Implement. In `init_webapp_tables`, call `ensure_tag_model` after the renames and column additions. Run: PASS.

### Task 2: Read through the view

**Files:** Modify `webapp/db/videos.py` (`_CANONICAL_TAGS_SELECT`, `_VIDEO_TAGS_JOIN`, tag filter, search), `webapp/db/tags.py` (`get_canonical_tags_for_video`, `get_canonical_tags_for_filter`, `get_canonical_tags_for_filter_grouped`, `get_canonical_tags`), `webapp/db/groups.py` (`get_ungrouped_canonicals`). Test `tests/webapp/test_db.py`.

- [ ] Tests, on a video whose only link is a YouTube tag that `cooking` includes: the card's `tags` is `cooking`; filter `cooking` finds it; search finds it by the Tag and by the YouTube tag; its count and filter-list entries appear; after a `removed` edit all of these drop it except search by YouTube tag. Order and paging of the video list are unchanged.
- [ ] Run: FAIL. Implement. `get_tags_for_video`, `get_unclassified_tags`, `get_related_unclassified_tags` and `get_video_titles_for_tag` stay on `video_tags`: they are about YouTube tags. Run the full suite: PASS.

### Task 3: Write hand edits; stop copying

**Files:** Modify `webapp/db/tags.py`, `webapp/db/aliases.py`, `webapp/db/suggestions.py`, `webapp/db/videos.py`, `webapp/db/__init__.py`, `webapp/routes.py`, `webapp/templates/tags.html`, `crawler/datastore.py`, `tools/tag_categorizer.py`. Tests: `tests/webapp/test_db.py`, `test_routes.py`, `tests/crawler/test_datastore.py`, `tests/scripts/test_seed_demo_db.py`, new `tests/tools/test_tag_categorizer.py`.

**Produces:** `add_video_tag` and `remove_video_tag` keep their signatures. Each first deletes the pair's edit, then records `added` (or `removed`) only if the computed answer still differs from what was asked.

- [ ] Tests: remove an included Tag, then edit and re-add the include: still gone; add a Tag nothing gives: shown, and `video_tags` untouched; Review Focus 1; remove then add leaves no edit; adding, editing and deleting an include changes videos both ways; ingest adds no Tag link; accepting a suggestion creates includes only; `POST /tags/retroactive` is 404 and the button is gone; the categorizer's apply stores lowercase patterns and no links; the demo database still shows its Tags.
- [ ] Run: FAIL. Implement. Delete `apply_aliases`, `retroactive_apply`, `delete_alias_with_cleanup`, `_retroactive_apply_inline`, the retroactive route and button. Rename `add_alias_and_apply`/`edit_alias_and_apply` uses to `add_alias`/`edit_alias`, and drop the `_and_apply` versions. Rewrite tests that asserted copying to assert the computed result; delete those about apply counts. Then `grep -rn 'video_tags\|is_canonical' crawler webapp tools scripts` and rule on every hit. Full suite: PASS.

### Task 4: Merge, and stop deleting shared rows

**Files:** Modify `webapp/db/tags.py`. Test `tests/webapp/test_db.py`.

**Produces:** `merge_tags(conn, source_id, target_id) -> None` (raises `ValueError` for the same Tag, or if either is not a Tag). `delete_tag(conn, tag_id)` now clears `is_canonical` and removes the Tag's includes, edits and group membership; the row and its links stay.

- [ ] Tests: includes move; the source's name becomes the target's include; a third Tag that includes it too keeps it, and if only the third Tag does, merging is refused; edits move, the target's win, and Review Focus 5; group passes only to an ungrouped target; the source's row and YouTube links survive; a failure part-way changes nothing; `delete_tag` keeps YouTube links; `collapse_case_variants` carries hand edits to the winner.
- [ ] Run: FAIL. Implement. PASS.

### Task 5: `--migrate-computed-tags`

**Files:** Create `webapp/db/tag_migration.py`. Modify `webapp/cli.py`. Test `tests/webapp/test_tag_migration.py`, `test_cli.py`.

**Produces:** `migrate_computed_tags(conn, apply: bool) -> MigrationReport` with `copies_deleted`, `overlap_copies_kept`, `unexplained_kept`, `hand_removed`, `duplicate_includes_deleted`. Flags `--migrate-computed-tags` (dry run) and `--apply`.

- [ ] Baseline = (Tag links ∪ `added` edits) − `removed` edits. Apply the spec's three rules, delete same-Tag case duplicates, compare `video_tag_computed` with the baseline, record `computed_video_tags`; all in one transaction, rolled back with an error if they differ.
- [ ] Tests: one video per rule; the overlap exception (A's name included by B, both shown before and after); dry run writes nothing; a forced mismatch rolls back; a second `--apply` exits 1 without changes; `--apply` alone is a usage error. FAIL, implement, PASS.

### Task 6: `--review-tag-overlaps`

**Files:** Modify `webapp/db/tag_migration.py`, `webapp/cli.py`. Tests as Task 5.

- [ ] For each pair: print both Tags, counts and up to 3 titles, then `[m]erge / [k]eep separate / [s]kip / [q]uit`, Enter = merge. Keep deletes the include. Recompute the list after each answer, since a merge can settle others. Clear `is_noise` on Tags and print the count. `--dry-run` lists only. Refuses to run before the switch-over.
- [ ] Tests drive it with scripted input: each answer, quitting half-way keeps earlier answers, a pair settled by an earlier merge is not asked. FAIL, implement, PASS.

### Task 7: Docs, then the real library

- [ ] Update `plan-webapp.md`, `plan-crawler.md`, `CHANGELOG.md`, `TODO.md`, `README.md` (the two flags, and to run the first before ingesting), `docs/feature-sheet.html` if "Apply all" appears. Add a TODO for the two-Tag includes. Scan the diff for real library names.
- [ ] Final review of the branch.
- [ ] With the user's go-ahead: they stop the webapp; the new code goes into the main checkout (the old code would hide converted Tags); verified backup; dry run, expecting 4,855 / 1,401 / 374 / 1 / 325 / 1 and stopping if "removed by hand" isn't 1; show the counts; on their yes, `--apply`; compare every video's Tags with the backup's.
- [ ] The user runs `--review-tag-overlaps` themselves: the answers are theirs.
