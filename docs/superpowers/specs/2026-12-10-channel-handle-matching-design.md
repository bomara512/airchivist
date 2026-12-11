# Match bookmarked channels by their @handle

## Intent

A bookmarked channel should light up in the extension (on its own page and under the
title of its videos) whatever address YouTube uses for it. Today the lookup compares
exact URLs against the channel's `channel/UC…` URL and the URL it was bookmarked under.
YouTube links to channels by `@handle` almost everywhere, so a channel bookmarked under
any other form never lights up on a video page. In the user's library that is 457 of
890 bookmarked channels, found by the 2026-12-10 code review of the video-page
highlight. The case that surfaced it: a channel bookmarked from its bare legacy address
(`youtube.com/<name>`), whose video pages link to its `/@handle`.

## Goals

- Every bookmarked channel is found by its `channel/UC…` URL, the URL it was bookmarked
  under, and its `@handle` URL, the last ignoring case and percent-encoding
  (as built: both sides normalized by `normalize_handle`, see below).
- Every existing bookmarked channel gets its handle through a one-off, manually run backfill.
- Every new bookmark records the handle when it is made.
- Fold in the review's other Important findings and the cheap Minor ones (below).

## Non-goals

- ~~Recording handles from video fetches~~ Reversed 2026-12-10 after the second review;
  see "Revision: keeping handles current" below.
- Highlighting non-bookmarked channels (unchanged decision).
- Fixing "Add channel on an already-bookmarked channel overwrites source_url and makes a
  second Firefox bookmark" (review Minor #5). With handle matching this rarely shows; it
  becomes a TODO.
- Sidebar channel names (existing TODO).

## Anti-goals

- A non-bookmarked channel lighting up because of a handle match.
- Any network call during a lookup.

## Approaches

- **A. Fill handles from channel fetches, plus a one-off backfill (picked 2026-12-10).**
  About 890 channel fetches, run by hand. Estimated at ~3.5 s each (50 minutes); the
  real run took about 11 s each (2 h 50 min).
- B. Fill as you go only, no backfill. Rejected: ~485 bookmarked channels with no saved
  videos would never get a handle.
- C. Resolve unknown handles through yt-dlp at lookup time. Rejected: 2–4 s network call
  on page loads.

## Design

**Data**
- New nullable `channels.handle` column (e.g. `@oldstylename`, as yt-dlp reports it).
  It is added in both schema setups: `webapp/db/schema.py` (CREATE + the ADD COLUMN
  migration list) and `crawler/datastore.py` (CREATE + an equivalent ADD COLUMN
  migration in `Datastore.__init__`, which has none today, so a crawler run against an
  older database does not fail).
- `ChannelMetadata.handle: str | None`. `fetch_channel_metadata` sets it from yt-dlp's
  `uploader_id` when that starts with `@`, else `None`.
- Both `upsert_channel` implementations write `handle` with
  `COALESCE(excluded.handle, channels.handle)`, the same rule as `source_url`.

**Lookup (one rule, both layers)**
- In `crawler/models.py`, replace the bare SQL constant with a helper used by
  `webapp/db/channels.get_bookmarked_channel` and `Datastore.has_full_bookmarked_channel`:
  `bookmarked_channel_match(url) -> tuple[str, tuple]`, which returns the SQL condition
  and its parameters. The condition is:
  `source_url IS NOT NULL AND (channel_url = ? OR source_url = ? OR handle = ?)`, with the
  handle stored and passed in `normalize_handle` form (percent-decoded, case-folded in
  Python). As first designed this used `COLLATE NOCASE`, which only folds ASCII; the
  post-backfill check of every bookmark found a non-ASCII handle it missed.
- The parameters are the canonical form of `url` (twice), plus its `@handle` if the
  address is a handle address, else `NULL`, which never matches.

**Canonical URLs**
- `canonical_channel_url(url) -> str | None` in `crawler/models.py` returns
  `https://www.youtube.com/<YT_CHANNEL_RE group 1>`, dropping `/videos`, `/featured` and
  query strings. It is the Python twin of the extension's `channelUrlFrom`.
- It is used for `source_url` on every write (`/api/channel/add`, ingest of channel
  bookmarks) and on the lookup input.
- A one-off cleanup canonicalizes the ~72 existing `source_url` values with suffixes,
  after a verified backup.

**Backfill**
- New crawler flag `--backfill-handles`. It fetches every bookmarked channel whose
  `handle IS NULL` (`Datastore.get_bookmarked_channel_ids_without_handle()`) with
  `fetch_channel_metadata` and upserts the result, which never clears `source_url`.
- It honors `--delay` and `--limit`. It prints the same `[backfill-handles i/N]` progress
  lines as `--backfill-channels`, and logs a failed fetch without storing it.
- The README documents it.

**Review fixes folded in**
- Empty channel ID: both `upsert_channel` implementations refuse a `ChannelMetadata`
  with an empty `channel_id`, which replaces the single guard in `cli.py` and also
  covers `--backfill-channels`. The existing junk row is deleted in the one-off cleanup.
- Late owner-link updates: `checkCurrentVideoChannel` watches the owner link's `href`
  (a `MutationObserver` on that attribute, replaced on each run). When it changes, the
  check runs again, so a stale green is cleared and a newly linked bookmarked channel
  lights up.
- Exclusion list: add `account_*`-style pages, `channel_switcher`, `watch_videos` and
  `create_channel`.
- Host anchor: `YT_CHANNEL_RE` starts with `^https?://(?:(?:www|m)\.)?youtube\.com/`, so
  a non-YouTube URL that merely contains `youtube.com/` is rejected. The JS copies stay
  identical (drift test).
- Tests open SQLite connections with `with closing(...)`, including the two new route
  tests.

## Left to the builder

- Exact test names. Where the migration helper lives inside `Datastore`.
- Whether `--backfill-handles` shares a loop helper with `--backfill-channels`.

## Known limitation

As first written: "A channel that changes its handle after the backfill keeps the old one
until it is fetched again… That is a missing signal, not a false positive." Both halves
were wrong. Nothing fetched it again, and the old bookmark address kept matching, so a
channel that claimed the released handle could light up. See the revision below.

## Revision: keeping handles current (2026-12-10, after the second code review)

The second review found that nothing re-fetched a channel once its handle was filled.
Five of the user's `@` bookmarks already pointed at a handle the channel had since
renamed. Worse, the old address kept matching through `source_url`, so a channel that
later claimed the released handle would light up without being bookmarked. The user
picked option A:

- **Refresh keeps handles current.** `fetch_metadata` records the video's channel handle
  (`VideoMetadata.channel_handle`, from `uploader_id`). `Datastore.refresh_video` writes it
  to the channel's existing row, and ingest's channel stub stores it too. No extra fetches.
- **`backfill-handles --all`** re-fetches every bookmarked channel, not only those with no
  handle, for bookmarked channels the user has no saved videos from. Run occasionally, by hand.
- **No false positives from old handles.** For an `@` address, `source_url` only counts
  while the row has no stored handle:
  `source_url IS NOT NULL AND (channel_url = ? OR handle = ? OR (source_url = ? AND (handle IS NULL OR ? IS NULL)))`.
  The stored handle, kept current by refresh, decides.

Rejected: B (only `--all`, so everything goes stale between manual runs), and C (match on
the channel ID read from the watch page: most robust, but a much larger change that
depends on YouTube's page structure).
