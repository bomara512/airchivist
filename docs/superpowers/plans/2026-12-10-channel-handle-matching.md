# Channel Handle Matching Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Find a bookmarked channel by its `@handle` (ignoring case) as well as its `channel/UC…` and bookmarked URLs, backfill handles for existing bookmarks, and fold in the 2026-12-10 review fixes.

**Architecture:** A nullable `channels.handle` column, filled from `fetch_channel_metadata`'s `uploader_id`. One lookup rule in `crawler/models.py` (`bookmarked_channel_match(url)`) is used by both the webapp and the crawler. Source URLs are canonicalized on write by `canonical_channel_url(url)`. A new `--backfill-handles` crawler flag fills existing rows.

**Tech Stack:** Python 3 / SQLite / Flask / yt-dlp; Firefox MV2 extension (plain JS), Jest + jsdom; pytest.

**Spec:** `docs/superpowers/specs/2026-12-10-channel-handle-matching-design.md`

## Global Constraints

- Bookmarked only: a row matches only when `source_url IS NOT NULL`.
- No network call during a lookup.
- Handle comparison ignores case (`COLLATE NOCASE`); stored as yt-dlp reports it (e.g. `@oldstylename`).
- `YT_CHANNEL_RE`'s JS copies stay byte-identical to the Python pattern (`TestYtChannelReCopiesInSync`).
- Never write to `airchivist.db` except in Task 6, after a verified backup; tests use temp databases.
- US English; `with`/`closing` for every SQLite connection in tests.

## Review Focus

1. A non-bookmarked channel whose handle matches must still be `not_found`.
2. Mixed-case handle in the URL (`/@OldStyleName`) against a lowercase stored handle (`@oldstylename`) must match.
3. A lookup URL with a suffix (`/@x/videos`, `?si=…`) must behave like the bare canonical URL.
4. An older database without the `handle` column opened by the crawler `Datastore` (not only the webapp) must migrate, not crash.
5. A failed fetch in `--backfill-channels` or `--backfill-handles` must not write an empty-ID row or stop the run.

---

### Task 1: Address helpers in `crawler/models.py` (+ JS copies)

**Files:** Modify `crawler/models.py`, `extension/content/content.js`, `extension/popup/popup.js` (regenerated literal). Test `tests/crawler/test_models.py`.

**Interfaces — Produces:**
- `YT_CHANNEL_RE` now anchored: `^https?://(?:(?:www|m)\.)?youtube\.com/(…same alternatives…)`; `_YT_RESERVED_PATHS` gains `account_[A-Za-z_]*`, `channel_switcher`, `watch_videos`, `create_channel`.
- `canonical_channel_url(url: str) -> str | None` → `"https://www.youtube.com/" + group(1)`, or `None` if no match.
- `bookmarked_channel_match(url: str) -> tuple[str, tuple]` → `("source_url IS NOT NULL AND (channel_url = ? OR source_url = ? OR handle = ? COLLATE NOCASE)", (canon, canon, handle_or_None))`, where `canon = canonical_channel_url(url) or url` and `handle_or_None` is `group(1)` when it starts with `@`. Replaces `BOOKMARKED_CHANNEL_MATCH`.
- `ChannelMetadata.handle: str | None = None`.

- [ ] Tests: anchor rejects `https://notyoutube.com/foo`, `https://x.com/?u=https://www.youtube.com/foo`, `https://music.youtube.com/OldStyleName`; accepts `https://m.youtube.com/@x`, `http://www.youtube.com/@x`; rejects `/account_notifications`, `/account_privacy`, `/channel_switcher`, `/watch_videos?video_ids=a`, `/create_channel`; `canonical_channel_url` on `/@x/videos?si=1` → `https://www.youtube.com/@x`, on `/OldStyleName` → same, on a non-channel URL → `None`; `bookmarked_channel_match('https://www.youtube.com/@OldStyleName')[1] == (canon, canon, '@OldStyleName')`, and for `/channel/UC…` the third param is `None`. Run; FAIL.
- [ ] Implement; regenerate the JS literals from the Python pattern; `pytest tests/crawler/test_models.py` and `npm test` PASS.

### Task 2: Schema, writes and lookups in both layers

**Files:** Modify `webapp/db/schema.py`, `webapp/db/channels.py`, `crawler/datastore.py`, `webapp/routes.py`, `crawler/cli.py`. Test `tests/webapp/test_db.py`, `tests/crawler/test_datastore.py`, `tests/webapp/test_routes.py`, `tests/crawler/test_cli.py`.

**Interfaces — Consumes:** Task 1 helpers. **Produces:** `channels.handle TEXT`; `upsert_channel(...) -> bool` (both layers; `False` and no write when `meta.channel_id` is empty; writes `handle = COALESCE(excluded.handle, channels.handle)`); `get_bookmarked_channel` and `has_full_bookmarked_channel` built on `bookmarked_channel_match`.

- [ ] Tests:
  - **Datastore:** an older database (a `channels` table without `handle`) opened by `Datastore` gains the column.
  - **Both layers:**
    - `upsert_channel` with `channel_id=""` returns `False` and writes no row.
    - A re-upsert with `handle=None` keeps the stored handle.
  - **Lookup (`get_bookmarked_channel`):**
    - A bookmarked channel with handle `@oldstylename` is found by `https://www.youtube.com/@OldStyleName` and by `https://www.youtube.com/@OldStyleName/videos`.
    - A non-bookmarked row with the same handle is not found.
  - **Routes:**
    - `/api/channel/add` with `https://www.youtube.com/@x/videos?si=1` stores `source_url == 'https://www.youtube.com/@x'`.
    - `/api/channel/status` by `@handle` returns `exists` for a channel added under a `channel/UC…` URL whose fetch reported that handle.
  - **Ingest:** a channel bookmark stores a canonical `source_url`.
  - **Backfill:** `--backfill-channels` with a failing fetch writes no `''` row.
  - **Test hygiene:** the two existing new-style route tests use `with closing(...)`.

  Run; FAIL.
- [ ] Implement. Remove the now-redundant empty-ID guard from `cli.py` (the data layer owns it). `pytest -q` PASS, no warnings.

### Task 3: Record handles, and `--backfill-handles`

**Files:** Modify `crawler/metadata_fetcher.py`, `crawler/datastore.py`, `crawler/cli.py`, `README.md`. Test `tests/crawler/test_metadata_fetcher.py`, `tests/crawler/test_datastore.py`, `tests/crawler/test_cli.py`.

**Interfaces — Produces:** `fetch_channel_metadata` sets `handle` from `info["uploader_id"]` when it starts with `@`; `Datastore.get_bookmarked_channel_ids_without_handle() -> list[str]`; CLI flag `--backfill-handles` (ingest parser).

- [ ] Tests:
  - **Fetcher:** maps `uploader_id='@oldstylename'` → `handle`. A non-`@` or missing `uploader_id` gives `None`.
  - **Datastore query:** returns only rows with `source_url` set, `handle` NULL, and a non-empty id.
  - **CLI:** `--backfill-handles` fetches each such channel via `https://www.youtube.com/channel/<id>`, stores the handle, keeps `source_url`, honors `--limit`, prints `[backfill-handles i/N]`, and continues past a failed fetch.
  - **Ordering:** it runs without `-i` (like refresh it needs only `-o`/the DB). If the ingest parser requires `-i`, the test pins how it runs: as `refresh`-style `--db` on the ingest path, or alongside ingest. Decided at implementation; record a ruling.

  Run; FAIL.
- [ ] Implement; README section. `pytest -q` PASS.

### Task 4: Re-check when YouTube swaps the owner link late

**Files:** Modify `extension/content/content.js`. Test `tests/extension/content.test.js`.

- [ ] Tests:
  - After a green result for `@a`, setting the link's `href` to `@b` triggers a second `fetchChannelStatus` for `@b`. If that returns `not_found`, the color is cleared.
  - A second `checkCurrentVideoChannel()` call disconnects the previous observer, so there's exactly one re-check per href change.

  Run; FAIL.
- [ ] Implement with a module-level `MutationObserver` on the link (`attributes: true, attributeFilter: ['href']`). `npm test` PASS, no "did not exit".

### Task 5: Docs

- [ ] `plan-webapp.md`, `plan-crawler.md`, `plan-extension.md`: handle matching, canonical source URLs, `--backfill-handles`, data-layer empty-ID rule, late-link re-check; rewrite the "Known limitation" passages with the real scale and the handle-change limitation.
- [ ] `CHANGELOG.md` entry (pros/cons), and correct the earlier 2026-12-10 entry's false "Ingest also no longer stores a failed channel fetch" claim in place on this unmerged branch.
- [ ] `TODO.md`: Minor #5 as an open item; the re-run-ingest item stays.
- [ ] `docs/feature-sheet.html` if wording changes.

### Task 6: Run against the real library (after Tasks 1–5 pass)

- [ ] Verified backup of `airchivist.db` (backup API, integrity check, row counts).
- [ ] One-off: canonicalize existing `source_url` values; delete the `channel_id = ''` row. Report counts.
- [ ] Run `airchivist-crawler --backfill-handles -o airchivist.db >> scratchpad log` in the background. When done, report how many handles were filled and how many failed.
- [ ] Verify on a copy with `test_client()`: `/api/channel/status?url=https://www.youtube.com/@OldStyleName` → `exists`. And for all bookmarked channels with a handle, a lookup by `@handle` → `exists`.
