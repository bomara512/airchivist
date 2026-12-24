# Computed video Tags (tag redesign, stage 1)

Stage 1 of the tag-management redesign agreed on 2026-12-23. It changes how a video's
Tags are stored and worked out, and converts the user's library to match, without
changing what any video shows. Stage 2 (the new tag page and card menus) is designed
separately, after the user prototypes visual designs. Vocabulary is `GLOSSARY.md`'s:
Tag, YouTube tag, includes, Ignored, Unsorted, Tag group, hand edit, merge. The
decision this implements is `docs/adr/0001-compute-video-tags.md`.

## Intent

A video's Tags are stored copies today: link rows in `video_tags`, inserted when an
include matched, with no record of why. So a Tag removed by hand comes back on the next
"Apply all", editing an include leaves stale links, and the tag page cannot explain any
Tag it shows. Stage 1 replaces the copies with a computed answer, so the stage 2 page
has a model that can always explain itself and never undoes the user's edits.

## Goals

- A video's Tags = the Tags that include any of its YouTube tags, plus its hand-added
  Tags, minus its hand-removed Tags. Hand edits always win, whenever an include was
  added or changed.
- One way to read that answer, used by everything that shows, filters, counts or
  searches a video's Tags.
- Changing, adding or deleting an include changes every affected video at once, in
  both directions. There is no "apply" step.
- The card's remove and add actions record hand edits, so they stick.
- Merge as a data-layer operation (stage 2's UI and this stage's cleanup both use it).
- The switch-over changes no video's visible Tags.
- The one-off cleanup: the 33 pairs where one Tag's name is included by another (first
  counted as 27), and the 4 tags that are both a Tag and Ignored.

## Non-goals

- Any new tag page, Sort tab, search, detail view or card-menu wording: stage 2.
- Rename, delete-with-confirmation, moving includes between Tags as UI: stage 2 (the
  data operations they need, apart from merge, already exist or are trivial).
- Case-folding fixes for non-ASCII tag names (its own TODO).
- Tags in more than one group; Tags that include Tags; a saved "snooze".

## Anti-goals

- Any video's Tags changing at the switch-over without the user having seen the counts.
- A hand edit that some later include change silently overrides.
- A second place that works out a video's Tags its own way.

## Data model (as built)

- `video_tags` holds **YouTube tags only** after the switch-over: the link from a video
  to each YouTube tag it carries.
- **A Tag and a YouTube tag of the same name share one row in `tags`.** After the
  switch-over a `video_tags` link to that row always means "YouTube tagged it that".
  Before it, the same link could also be a copy made by an include, or a hand add, and
  nothing records which (see Switch-over).
- **Own-name rule (approved 2026-12-23):** a Tag always includes the
  YouTube tag of its own name, without a `tag_aliases` row. Today's behavior is the
  same, because a link to the shared row shows on the card.
- **New** `video_tag_edits(video_id_fk, tag_id_fk, kind, created_at)`, primary key
  `(video_id_fk, tag_id_fk)`, `kind` is `'added'` or `'removed'` (CHECK). `tag_id_fk`
  references a Tag. A pair has at most one edit; recording the opposite kind replaces it,
  and undoing deletes it. Foreign keys cascade on video or tag delete.
- **New** a SQLite view, `video_tag_computed(video_id_fk, tag_id_fk)`, the one
  definition of a video's Tags:
  ```sql
  SELECT vt.video_id_fk, a.canonical_tag_id
    FROM video_tags vt JOIN tags yt ON yt.id = vt.tag_id_fk
    JOIN tag_aliases a ON a.match_type = 'exact' AND yt.name = LOWER(a.pattern)
  UNION SELECT vt.video_id_fk, t.id                       -- own-name rule
    FROM video_tags vt JOIN tags t ON t.id = vt.tag_id_fk WHERE t.is_canonical = 1
  UNION SELECT ... prefix and contains rules, via LIKE
  UNION SELECT video_id_fk, tag_id_fk FROM video_tag_edits WHERE kind = 'added'
  EXCEPT SELECT video_id_fk, tag_id_fk FROM video_tag_edits WHERE kind = 'removed'
  ```
  `tag_aliases` is unchanged; its rows are the includes. 688 patterns were saved with
  capitals (by the categorizer tool), so the view lowercases the pattern, as today's
  matching does. None of them has a non-ASCII capital, which `LOWER()` would miss.
- Created in both `webapp/db/schema.py` and `crawler/datastore.py`'s schema, like every
  table the crawler can meet before the webapp has migrated.

## Every reader and writer, and what it becomes

| Where | Today | After |
|---|---|---|
| `webapp/db/videos.py` card and list queries (`_CANONICAL_TAGS_SELECT` / `_VIDEO_TAGS_JOIN`) | canonical links in `video_tags` | join the view |
| `webapp/db/videos.py` tag filter | `video_tags` by name | the view |
| `webapp/db/videos.py` search | matches any tag name in `video_tags` | matches YouTube tags (via `video_tags`) **and** Tags (via the view), as today's results do |
| `webapp/db/videos.py` add-video path, `crawler/datastore.py` ingest | link YouTube tags, then `apply_aliases` copies Tags | link YouTube tags only; `apply_aliases` is deleted |
| `webapp/db/tags.py` Tag video counts, filter lists, `get_canonical_tags_for_video`, related tags | `video_tags` | the view (related tags keep reading YouTube tags from `video_tags`) |
| `webapp/db/groups.py` counts | `video_tags` | the view |
| `add_video_tag` / `remove_video_tag` (card actions, demo seed) | insert / delete a link | record a hand edit (`added` / `removed`); removing a hand-added Tag deletes the edit |
| `webapp/db/aliases.py` `retroactive_apply`, `*_and_apply`, `delete_alias_with_cleanup` | copy or clean up links | deleted; adding, editing and deleting an include is just the `tag_aliases` write |
| `webapp/db/suggestions.py` confirm paths | add includes and copy links | add includes only |
| `POST /tags/retroactive` and the "Apply all" button | full re-apply | removed (route, template button, tests) |
| `collapse_case_variants` (webapp CLI) | merges tag rows and their links | also merges hand edits; leaves YouTube-tag links as now |
| `tools/tag_categorizer.py` apply step | writes Tags, includes, noise and copies links | writes Tags, includes and Ignored only; its inline re-apply is deleted |
| `scripts/seed_demo_db.py` | `create_canonical_tag` + `add_video_tag` | Tags become hand edits; its YouTube tags use the new `link_youtube_tag`; the demo still shows its Tags |

Anything not in this table that reads `video_tags` for Tags is a bug; the plan greps for
`video_tags` and `is_canonical` across `crawler/`, `webapp/`, `tools/` and `scripts/` and
rules on each hit.

A trial of exactly these rules on a copy of the library (2026-12-23) left every video's
Tags unchanged. Computing every video's Tags took about 130 ms.

## YouTube tags included by two Tags

The capitals above let one YouTube tag be included twice: 311 are harmless duplicates for
the same Tag, and 181 name two different Tags, against the glossary's "at most one".
Stage 1 deletes the duplicates, stops the categorizer creating more, and leaves the 181
applying both Tags as they do today. Merging the overlapping pairs could settle 56. The
rest are for stage 2, where the page can show the videos behind each choice.

## Merge (data layer)

`merge_tags(conn, source_id, target_id)`, in one transaction:

- move the source's includes to the target, and add the source's own name as an include
  of the target, so videos YouTube tagged with that name get the target. A third Tag that
  also includes that name keeps it; if only the third Tag does, the merge is refused
  (added after review: replacing it silently took the third Tag off 8 real videos);
- drop includes the two Tags had in common, differing only in case;
- move its hand edits (where the target already has an edit for the same video, the
  target's wins, and a `removed` edit is dropped if the video already showed the target,
  so a merge never hides a Tag);
- give the target the source's group only if the target has none;
- stop the source being a Tag by clearing `is_canonical`. **Never delete its `tags`
  row**: the row is also the YouTube tag of that name, and deleting it would cascade
  away every video's link to it.

Merging a Tag into itself is refused. Stage 2's "delete Tag" must follow the same rule;
today's `delete_tag` deletes the row.

## Switch-over (one-off, CLI)

`airchivist-web --db FILE --migrate-computed-tags` (a flag, like `--normalize-tags`), run once by hand after a verified
backup. Counts are from the user's library on 2026-12-23.

1. **Tag link that another include explains:** a copy. Delete it (4,855); the include
   still gives the Tag. **Exception:** keep it (1,401) when the Tag's own name is included
   by another Tag. Such a copy is what earns the video that other Tag today, so deleting
   it would remove Tags the video shows. (A trial without this exception lost 226.)
2. **Tag link nothing else explains (374):** a YouTube tag of the Tag's own name, a
   hand add, or a leftover of an old include. Keep the link and read it as
   the YouTube tag, so the own-name rule gives the Tag. This replaces the earlier plan to
   record these as hand-added, which would label most of them "added by you" wrongly.
3. **An include gives the Tag but there is no link (1):** record a hand edit
   `removed`, so the video still doesn't show it.
4. **Housekeeping:** delete same-Tag duplicate includes (325) and includes whose Tag no
   longer exists (1: the only prefix rule, which has given nothing for a long time).

The default is a dry run, which does the work, prints the counts and rolls back.
`--apply` does all of it in one transaction, then checks that every video's computed Tags equal its stored Tags from
before, and rolls back if any differ.

It must run only once: afterwards, a link to a Tag's row is a real YouTube tag, and step
1 would delete it. `--apply` records in the database that it ran, in the same
transaction, and refuses to run again.

It must also run before any video is added, or any Tag or include changed, with the new
code: Tags those give have no stored links, so step 3 would mark them all hand-removed.
The dry run lists what it would mark.

What this loses: in step 1, a video that YouTube also tagged with the Tag's own name
loses that fact. It matters only if the user later removes the include that explains the
Tag. Re-fetching every video would recover it, at about 3 seconds each; the user chose
to skip that (2026-12-23).

## One-off cleanup (CLI, after the switch-over)

`airchivist-web --db FILE --review-tag-overlaps`:

- For each Tag whose name another Tag includes, show both Tags, their video counts and a
  few titles, and ask: **merge** (default: merge the first into the one that includes it)
  or **keep separate** (delete that include). Interactive, one at a time, like
  `tools/tag_categorizer.py review`; `--dry-run` lists them only.
- Clears `is_noise` on every tag that is also a Tag (4 today), and reports the count.
- Prints names to the terminal only. Nothing it prints goes into a file in the repo.

## Constraints

- Back up `airchivist.db` with SQLite's backup API and verify it before either CLI
  command runs on it (project rule).
- Never point `create_app` or `Datastore` at the real database in tests or checks.
- Tests use invented tag names only.
- Stage 1 removes "Apply all" from today's page and otherwise leaves the page as is.

## Left to the builder

- Exact SQL for the prefix and contains branches of the view (one prefix rule exists).
- Whether the view is a `CREATE VIEW` or a shared SQL fragment, provided there is one
  definition, used everywhere.
- Indexes needed for the view's joins (`tags.name` is already unique; `tag_aliases`
  has `UNIQUE(pattern, match_type)`).
- CLI wording and layout.

## Known limitations

- A hand edit for a Tag on a video records only the outcome, not when the include it
  overrides was made. If the user later wants a hand-removed Tag back because of a new
  include, they undo the hand edit (stage 2 UI).
