# Airchivist Web Interface — Implementation Plan

## Overview

The web interface is a locally-run Flask application that reads from the SQLite datastore produced by the crawler. It presents YouTube bookmarks in a browseable, sortable, filterable, and groupable interface. The app is primarily read-heavy, with two categories of writes: tag management and visit tracking (incrementing personal view count and recording the last viewed date when the user clicks a link).

---

## Technology Choices

| Concern | Choice | Rationale |
|---|---|---|
| Language | Python 3.12+ | Required |
| Web framework | Flask 3.x | Lightweight, excellent Jinja2 integration, trivial to run locally |
| Database access | `sqlite3` (stdlib) | Same file the crawler writes; no ORM needed |
| Frontend interactivity | HTMX | Server-driven partial page updates without a JS framework; no build step |
| HTML templating | Jinja2 (bundled with Flask) | Industry standard for Flask |
| CSS | Plain CSS with CSS custom properties | No build step; responsive grid/flex layout |
| CLI argument | `argparse` (stdlib) | Consistent with the crawler |
| Testing | `pytest` + Flask test client | Flask provides `app.test_client()` for request-level testing without a real server |
| Test coverage | `pytest-cov` | Consistent with the crawler |

---

## File Structure

```
airchivist/
├── webapp/
│   ├── __init__.py
│   ├── app.py                  # Flask application factory
│   ├── cli.py                  # Entry point: parses --db arg, calls create_app()
│   ├── db/                     # SQLite query and write functions, split by domain
│   ├── routes.py               # Library, channels, queue and extension API routes
│   ├── tag_routes.py           # The tag page and card-menu routes (blueprint `tags`)
│   ├── filters.py              # Jinja2 template filters + user-facing label strings
│   ├── timeutil.py             # as_utc() — shared by filters.py and db/videos.py
│   └── templates/
│       ├── base.html           # Shared layout, nav, HTMX script tag
│       ├── index.html          # Main bookmarks table/card view
│       ├── _video_row.html     # Partial: single table row (HTMX swap)
│       ├── _video_grid.html    # Partial: card grid view (HTMX swap)
│       ├── tags.html           # Shell of the tag page; tags.js draws it
│       └── error.html          # Error page (DB not found, etc.)
│   └── static/
│       ├── style.css
│       ├── tags.js             # The tag page
│       ├── card-menus.js       # Right-click menus on video cards
│       ├── tag-shared.js       # Escaping, requests and the Tag picker, used by both
│       └── htmx.min.js         # Vendored (no CDN dependency for local use)
├── tests/
│   └── webapp/
│       ├── __init__.py
│       ├── conftest.py          # Fixtures: test Flask app, seeded in-memory SQLite DB
│       ├── test_db.py
│       ├── test_routes.py
│       └── test_filters.py
```

---

## Database Layer

`webapp/db/` is a package with domain-focused submodules. Each module contains pure functions — no class, no ORM — that accept a `sqlite3.Connection`. The connection is injected via Flask's `g` object, opened in `before_request` and closed in `teardown_appcontext`. Core submodules:

| File | Responsibility |
|---|---|
| `__init__.py` | Re-exports public API from all submodules |
| `videos.py` | Video CRUD, filtering, pagination, stats |
| `tags.py` | Tags and YouTube tags: create, delete, merge, hand edits, lookups |
| `tag_actions.py` | Every change the tag page makes, each with its undo |
| `tag_page.py` | What the tag page and card menus read |
| `tag_suggestions.py` | The AI's stored answers |
| `errors.py` | `TagActionError`, whose message is shown to the user |
| `groups.py` | Tag group CRUD and membership |
| `aliases.py` | Includes (`tag_aliases` rows): add, find |
| `tag_migration.py` | One-off conversion to computed Tags and the overlap review; run only by the CLI |
| `channels.py` | Channel CRUD and lookup |
| `schema.py` | `init_webapp_tables` (creates/migrates all tables) |

No route issues SQL directly: `webapp/routes.py` and `webapp/tag_routes.py` contain zero `g.db.execute(...)`
calls, so every statement in the webapp lives in one of the submodules above.
This is an invariant worth keeping.

Three module-private helpers in `webapp/db/videos.py` carry what its queries
repeat: `_video_pk(conn, video_id)` resolves a YouTube ID to the `videos.id`
surrogate key (five call sites had their own copy), `_to_video_dicts(rows)`
converts rows to dicts and normalizes a NULL `tags` column to `""` (four copies,
two of which used subtly different spellings of the same check), and
`_TAGS_SELECT` / `_TAGS_JOIN` hold the canonical-tags
`GROUP_CONCAT` + double `LEFT JOIN` that four list queries spell out. The `""`
normalization matters because templates call `.split(",")` on `tags`.

### Functions in `db.py`

```python
# Read functions
def get_all_videos(conn, sort_by='date_added', sort_dir='desc',
                   channel=None, tag=None, search=None,
                   page=1, page_size=None, unwatched_first=False) -> list[dict]

def count_videos(conn, channel=None, tag=None, search=None) -> int

def get_video_by_id(conn, video_id: str) -> dict | None

def get_video_channel_names(conn) -> list[str]       # distinct non-null channel_name values from videos, alphabetized (for filter dropdown)


def get_channel(conn, channel_id: str) -> dict | None # single channel by channel_id

def get_tag_names(conn) -> list[str]           # every Tag, for the card menu's picker

def get_all_tags(conn) -> list[dict]           # id, name, video_count

def get_tags_for_video(conn, video_id: str) -> list[str]

def get_stats(conn) -> dict                    # total_videos, total_channels, fetch_errors, hidden_count

# Write functions
def record_visit(conn, video_id: str) -> None  # increments personal_view_count, sets date_last_viewed, sets is_watched = 1
def set_watched(conn, video_id: str, value: bool) -> None  # sets is_watched only; never touches personal_view_count

def create_tag(conn, name: str) -> int

def delete_tag(conn, tag_id: int) -> None           # stops it being a Tag; never deletes the row, which is also a YouTube tag

def merge_tags(conn, source_id: int, target_id: int) -> None   # target takes over includes, name, hand edits

def add_video_tag(conn, video_id: str, tag_id: int) -> None      # hand edit; ValueError if not a Tag

def link_youtube_tag(conn, video_id: str, name: str) -> None      # record a YouTube tag

def remove_video_tag(conn, video_id: str, tag_id: int) -> None   # hand edit

def hide_video(conn, video_id: str) -> None
def unhide_video(conn, video_id: str) -> None
def delete_video(conn, video_id: str) -> None        # hard delete; video_tags cascade
def get_hidden_videos(conn, sort_by, sort_dir, page, page_size) -> list[dict]
def count_hidden_videos(conn) -> int

def init_webapp_tables(db_path: str) -> None   # creates webapp extension tables if missing; applies column migrations
                                                # `videos.is_watched` (BOOLEAN NOT NULL DEFAULT 0) is added via a dedicated
                                                # guarded ALTER (not the generic migration loop) because it also needs a
                                                # one-time backfill: rows with personal_view_count > 0 are set to 1 the
                                                # first time the ALTER succeeds. On later startups the ALTER raises
                                                # OperationalError and the whole block (including the backfill UPDATE) is
                                                # skipped, so a video the user manually un-marks stays unwatched across
                                                # restarts. `is_watched` is now the source of truth for "unwatched" —
                                                # `_build_where(unwatched_only=True)`, `record_visit`, and
                                                # `generate_rediscover_shelf`'s pool split all key off it rather than
                                                # `personal_view_count`, and `set_watched` toggles it independently of
                                                # the view-count history. Exposed via `POST /videos/<id>/watched`
                                                # (toggles current value, returns `{"is_watched": bool}`) and the
                                                # `.watched-btn` (&#10003;) card overlay button, mirroring the
                                                # favorite star in shape/wiring.
                                                # `videos.is_favourite` was renamed to `is_favorite` (US spelling) via a
                                                # guarded `ALTER TABLE ... RENAME COLUMN`, which runs BEFORE the generic
                                                # migration loop below — a pre-existing database still has the old
                                                # column and must be renamed first, so the generic loop's `is_favorite`
                                                # ADD COLUMN entry correctly no-ops afterward; a brand-new database has
                                                # neither column yet, so the rename fails harmlessly and the ADD COLUMN
                                                # entry creates it fresh instead.
def collapse_case_variants(conn) -> tuple[int, int]  # one-time admin: lowercases names in Python, merging duplicates;
                                                # returns (merged, renamed); NOT called at startup

# Constants (enums)
# crawler/models.py: FetchStatus(StrEnum) — PENDING, OK, ERROR, PRIVATE, DELETED
# webapp/db.py:      MatchType(StrEnum)   — EXACT, PREFIX, CONTAINS
```

`get_all_videos` and `count_videos` share a `_build_where` helper that composes the `WHERE` clause and params list from the filter arguments; its parameters are keyword-only so the two call sites cannot drift positionally. `is_hidden = 0` is always applied as a base condition — hidden videos are never shown in the main index regardless of status. The status condition is different: by default it's `v.fetch_status = 'ok'` (only watchable videos show), but this is itself just one entry in the `fetch_status` filter below, not a separate hardcoded clause — see that section for why. `get_hidden_videos` deliberately does *not* use `_build_where` and applies no `fetch_status` filter: a video you archived should stay visible on the Archived page even if its metadata fetch failed, so the two cannot be merged. `get_all_videos` appends `LIMIT ? OFFSET ?` when `page_size` is not `None`. The `sort_by` column name is validated against `ALLOWED_SORT_COLUMNS` before string interpolation (column names cannot be parameterized in SQLite). `sort_dir` is validated against `{'asc', 'desc'}`.

`_build_where` also accepts four quick-filter params, alongside the existing `favorites_only`:

- `unwatched_only: bool` — adds `v.is_watched = 0`.
- `duration: str | None` — one of `"short"`, `"medium"`, `"long"`, looked up in the `_DURATION_BUCKETS` allow-list (`short` < 5 min, `medium` 5–20 min, `long` >= 20 min, all on `v.duration_seconds`). A video with a NULL `duration_seconds` matches none of the three buckets — accepted, since guessing a bucket for missing data would be more misleading than omitting it.
- `added_within: int | None` — one of `7`, `30`, `90`, `365` (days), validated against the `_ADDED_WITHIN_DAYS` frozenset, then applied as `v.date_added >= date('now', '-N days')`.
- `fetch_status: str | None` — one of `"ok"`, `"dead"`, `"deleted"`, `"private"`, `"error"`, looked up in the `_FETCH_STATUS_CLAUSES` allow-list. `"dead"` is `COALESCE(v.fetch_status, '') != 'ok'` — "show me everything the refresh (see `plan-crawler.md`) found is no longer watchable" — and the three concrete statuses narrow further. The `COALESCE` is load-bearing, not defensive: SQL three-valued logic evaluates `NULL != 'ok'` to `NULL` rather than true, so a row whose `fetch_status` was never written was excluded from `"dead"` *and* from the default `"ok"` view — unreachable from the main list by any filter at all (fixed 2026-09-26). **This clause replaces the base status condition rather than appending to it.** The default "only watchable videos" view is itself expressed as `_FETCH_STATUS_CLAUSES["ok"]`, so if a passed-in `fetch_status` clause were *appended* to a hardcoded `v.fetch_status = 'ok'` base clause, the two would conjoin into e.g. `fetch_status = 'ok' AND fetch_status = 'deleted'`, which no row can ever satisfy — the filter would silently return zero rows instead of erroring, and every test that only checks "the right rows came back" for the *other* filters would still pass, hiding the bug. `_build_where` picks exactly one status clause (the requested one, or `"ok"` if none was requested) and uses that alone.

Both allow-lists — plus `_FETCH_STATUS_CLAUSES` — live next to `_build_where` in `webapp/db/videos.py`. As with `sort_by`, an unrecognized `duration`, `added_within`, or `fetch_status` raises `ValueError` rather than being interpolated — the `index` route's `try/except ValueError: abort(400)` (see below) turns that into an HTTP 400, e.g. `/?duration=epic`. `fetch_status` reaches the `index` route via `VideoListFilters.fetch_status` (see the toolbar section below) and a `<select name="fetch_status">`; cards whose own `fetch_status` is not `ok` also carry an availability badge (see "Availability badge" below), so a "dead" video is recognizable when mixed into a grouped or sorted view, not just when filtered to alone.

`unwatched_first: bool` (on `get_all_videos` only, not `_build_where`) is not a filter — it doesn't exclude any videos. It's an ORDER BY modifier: when set, `v.is_watched ASC` is prepended to the ORDER BY, ahead of whichever `sort_by`/`sort_dir` is active, so all unwatched videos surface before watched ones while the chosen sort still governs order within each group. Same composition pattern as `group == "channel"` prepending `channel_name ASC` (see Grouping below) — both stack as ORDER BY prefixes rather than replacing the base sort.

The `search` filter matches against three sources, all using word-prefix regex (`\bterm`, case-insensitive):
1. `v.title`
2. `v.description`
3. The video's YouTube tags (`video_tags`) and its Tags (`video_tag_computed`)

So searching a tag name surfaces every video carrying that tag even if the word appears in no title or description. A fourth source — per-tag keywords, via a `tag_keywords` table — was removed on 2026-09-25: the table's only UI had been deleted, so nothing could write a row and the join could never match. Matching is word-prefix — "prik" will not match "pa**prik**a" (mid-word) but will match "prikling". This requires a Python `regexp` function registered on each SQLite connection via `conn.create_function("regexp", 2, _regexp)` in `app.py`'s `before_request` and in the test fixture's `_make_db`.

```python
ALLOWED_SORT_COLUMNS = frozenset({
    'title', 'channel_name', 'yt_view_count', 'personal_view_count',
    'date_added', 'date_last_viewed', 'date_published'
})
```

`record_visit` is a single atomic SQL statement:

```sql
UPDATE videos
SET personal_view_count = personal_view_count + 1,
    date_last_viewed = ?
WHERE video_id = ?
```

---

## Channels

A **channel** is one the user chose to keep by bookmarking it (`source_url IS NOT NULL`), usually
because it might be interesting later. Saving a video does not add its channel (since 2026-12-28;
before, that had filled the page with about a thousand channels nobody had chosen). Every list and
count checks `source_url`, so a library that still has such rows shows none of them.
Design: `docs/superpowers/specs/2026-12-28-channels-design.md`.

The DDL is in `webapp/db/schema.py`. Columns beyond the fetched details:

| Column | Meaning |
|---|---|
| `source_url` | The address it was bookmarked under; set means bookmarked |
| `handle` | Its `@handle`, normalized (see `plan-crawler.md`) |
| `date_added` | When the user found it (`YYYY-MM-DD`): the bookmark's own date on import, else the day it was added |
| `is_favorite` | As for videos. Never in Explore. Called `is_starred` for a day; renamed at startup |
| `is_hidden`, `date_hidden` | Archived, as for videos |
| `date_last_opened` | Last opened from Airchivist |
| `explore_since`, `date_last_explored` | When it joined the current six, and when it last left them |

Archiving or deleting a channel never changes a video, and archiving keeps it a favorite. A channel can
be deleted only once archived. An import leaves an archived channel archived, but adds a deleted one
again if it is still in the bookmarks: remembering deletions was left out because archiving does that.

### No Foreign Key from Videos

`videos.channel_id TEXT` joins to `channels` via string comparison, not a SQL FK constraint. This avoids migration complexity and allows the two tables to evolve independently, but means the DB cannot enforce referential integrity.

### Channel CRUD Functions (in `webapp/db/channels.py`)

- `get_channel(conn, channel_id: str) -> dict | None` — single channel lookup
- `upsert_channel(conn, meta: ChannelMetadata, source_url: str | None = None) -> bool` — inserts or updates a channel row by `channel_id` (`ON CONFLICT` upsert), commits internally, returns `True`. `handle` is written with `COALESCE(excluded.handle, channels.handle)`, so a re-fetch that reports none never wipes one. `source_url` (the canonical URL a bookmark used) is written with `COALESCE(channels.source_url, excluded.source_url)`: the first bookmark address is kept, so a later bookmark of the same channel under another form (or a re-fetch with none) never replaces an address that still works. Changed 2026-12-23; before, a later address replaced it. Returns `False` and writes nothing when `meta.channel_id` is empty (a failed fetch), so a junk row keyed on `""` can never be created; the crawler's `Datastore.upsert_channel` has the same rule.
- `update_channel_from_video` — keeps a bookmarked channel's name and handle current when a video of it is saved, as the crawler does on import.
- `get_bookmarked_channel(conn, url: str) -> dict | None` — the channel `url` names, if the user bookmarked it: `source_url IS NOT NULL`, and the canonical form of `url` equals `channel_url` or `source_url`, or, for an `@handle` address, the handle equals `channels.handle`, both in `normalize_handle`'s form (percent-decoded and case-folded in Python; SQLite's `NOCASE` only folds ASCII) (`bookmarked_channel_match` in `crawler/models.py`, shared with the crawler's ingest skip so the two layers agree). A channel that is in the library only because one of its videos was saved has a `channel_url` but no `source_url`, so it does not count. Renamed from `get_channel_by_source_url` on 2026-12-10, when the `source_url IS NOT NULL` condition was added: before that, any channel matched by its `channel/UC…` URL, so the extension lit up never-bookmarked channels and `/api/channel/add` refused to bookmark them ("exists").

- `set_channel_favorite`, `archive_channel`, `restore_channel`, `delete_channel` (False unless archived), `record_channel_opened` — one column change each.

### The Channels page

`GET /channels` shows Explore, then every channel that isn't archived, favorites and the ones showing in
Explore included. Search, "Has saved videos" and "Favorites" narrow the list; while any is on, Explore is
collapsed, as Rediscover is, and a click on its name opens it.

- `get_channels_page(conn, *, sort_by, sort_dir, search=None, has_videos=False, favorites_only=False, archived=False, offset=0, page_size=100)`
  and `count_channels` share `_channel_filters`. `video_count` counts what the library would list
  (not archived, fetched `ok`), so the number matches the list its link opens. The link filters by
  `videos_channel_name`, a name found on the saved videos. The library's channel filter matches videos
  with that name plus all others from the same channel, because a renamed channel has both names on its
  videos until a refresh reaches them. Two channels sharing one name still share that list.
- **Load more pages by offset**, the number of cards already in the list, not by page number.
  Archiving takes cards out, and page 2 would then skip as many channels. With the Favorites filter on, it
  counts the cards that still are favorites, since one unfavorited keeps its card until the list reloads.
- A name or picture links to `GET /channels/<id>/visit`, which records the date and redirects to YouTube.
- Every section uses one card, `_channel_card.html`, laid out like a video card: the picture with
  `.thumb-btn` icons over it (★ favorite, the same `.favorite-btn` as a video's, and ⊘ archive). The Archived page has Restore and Delete buttons instead,
  as archived videos do. Channels have no wide picture, so the round one sits on a blurred copy of itself.
  Stored picture addresses ask for the original size, often several hundred KB; `card_picture` asks for 300 px.
- `webapp/static/channels.js` runs the buttons. It sends requests one at a time, then reloads only
  `#channel-top` (`?part=top`), so the list keeps its loaded pages and scroll position. A favorite's card
  stays put, with no message, as a video's does. An archived card is taken out, leaving a placeholder for
  Undo. Favoriting on the Explore shelf also offers Undo, because that card leaves.
- `GET /channels/archived` lists archived channels, with Restore and Delete permanently. The
  confirmation is the shared dialog in `base.html`, opened with `window.confirmDelete({title, text, onConfirm})`.

HTML responses send `Vary: HX-Request`, because htmx fetches fragments from pages' own addresses and Back
could otherwise show a bare fragment from the browser's cache.

**Explore** (`webapp/db/channel_explore.py`) puts six channels forward and waits.
- It is a shelf like Rediscover, on the same `webapp/static/shelf.js` (`startShelf`: carousel and collapsing)
  and `.shelf*` styles. Its cards have a third icon, ✕ not now. ✕ doesn't
  archive, because on Rediscover it only takes a video off the shelf. `POST /channels/<id>/explore/remove`
  sends the channel to the back of the queue; there is no Undo, since nothing is lost.
- `reloadTop` replaces the shelf, and restarts it collapsed or open, and scrolled, as it was.
- Channel pictures carry `referrerpolicy="no-referrer"`: Google answers 429 when asked by a localhost page.
- Favoriting or archiving one brings the next; an opened one stays, marked, until the next full page
  load (an htmx request is not a visit). Refresh replaces all six.
- Next comes the channel gone longest without being shown or opened, never-seen ones first, and among
  equals those without saved videos, then at random. So all get a turn before any repeats.
- It writes only when something changes, in a `BEGIN IMMEDIATE` transaction: two pages loading at once
  otherwise failed with "database is locked".
- Favoriting and archiving leave `explore_since` set. That is what makes Undo bring the channel back to the same
  place, and drop the one that replaced it, which still counts as never shown.
- A new set each week, as Rediscover does, was rejected: most sets would go unseen between visits.

### API Routes: `/api/channel/*`

- `GET /api/channel/status?url=<channelUrl>` — validates `url` against `YT_CHANNEL_RE` (400 `{"status": "error", "error": "Not a YouTube channel URL"}` if it doesn't match), then looks up via `get_bookmarked_channel`. Returns `exists`, or `hidden` for an archived channel, with `channel_name` and `channel_url`; else `{"status": "not_found"}`. `channel_url` is there because the page may be at an address the routes below wouldn't recognize.
- `POST /api/channel/add` with body `{"url": ...}` — same URL validation and existence check as `/status`; if the channel is new, calls `crawler.metadata_fetcher.fetch_channel_metadata(url, delay=0)` and, on success, `upsert_channel(g.db, meta, source_url=canonical_channel_url(url))` (the bookmark URL without `/videos`-style suffixes or query strings; `meta.handle` is stored too), returning `{"status": "added", "channel_name": ...}`. If the fetched `channel_id` was already bookmarked (the existence check missed it because this page's address is a form it was not bookmarked under), it still upserts, refreshing the channel's details and handle while keeping its original `source_url`, and returns `{"status": "exists", ...}` instead. A fetch failure returns `{"status": "error", "error": ...}` with HTTP 200 (not 500), since the failure is expected/user-facing (e.g. private or deleted channel), not a server error.
- An archived channel is never re-added: `add` answers `hidden` and leaves it archived.
- `POST /api/channel/favorite/add`, `favorite/remove`, `favorite/status`, `hide`, `unhide`, `delete`, body `{"url": ...}`: used by both the extension and the Channels page. They use `@channel_api_route`, the twin of `@video_api_route`, which passes the bookmarked channel to the view. `delete` answers 409 unless the channel is archived.
- All go through `webapp/api.py` and are open to the extension.

### Extension Popup: Video / Channel / Neither Branch

`extension/popup/popup.js`'s `run()` now branches three ways on the active tab's URL:

1. **Video** (`YT_ID_RE` matches, e.g. `/watch?v=...`) — existing behavior via `checkStatus` + `renderState` (add/archive/restore/delete), unchanged.
2. **Channel** (`YT_CHANNEL_RE` matches — `/channel/UC…`, `/c/<name>`, `/user/<name>`, `/@<handle>`, or a bare legacy name like `/OldStyleName`, and it's not a video URL) — `channelUrlFrom(match)` normalizes the match to `https://www.youtube.com/<path>`, then the popup calls `/api/channel/status` and renders via `renderChannelState`: "Already saved: `<name>`" with a Favorite checkbox and an Archive button if `exists`, Restore and Delete permanently if `hidden`, an "Add channel to Airchivist" button if `not_found` (wired to `doAddChannel`, which calls `/api/channel/add` first and bookmarks the tab in the Airchivist Firefox folder only when the answer is `added`: `exists` means the channel is already bookmarked in Airchivist under another address, so no second browser bookmark is made and the popup shows "Already saved: <name>", the status check's wording; an error or an unreachable server creates nothing. A browser-bookmark failure after `added` reads as partial. Before 2026-12-23 both ran in parallel via `Promise.allSettled`, which left a second or stray Firefox bookmark in those cases), or an error message otherwise.
3. **Neither** — "Not a YouTube video or channel." (previously "Not a YouTube video.").

**Known limitation — the pre-check matches addresses, not channel IDs**: a bookmarked channel is found by its `channel/UC…` URL, by the URL it was bookmarked under, and by its `@handle` once the handle is stored (new bookmarks store it; `airchivist-crawler backfill-handles` fills in older ones). It is not found by another legacy form (`/c/name`, `/user/name`, a bare name) it was not bookmarked under, or by an `@handle` that is not stored yet or has changed since the last refresh. An old `@` bookmark address also stops matching once a different handle is stored, because the old handle may now belong to another channel. Then the pre-check reports `not_found` for a bookmarked channel. Choosing "Add channel" then changes nothing: the fetch resolves the same `channel_id`, `/api/channel/add` answers "exists", the original `source_url` is kept, no second Firefox bookmark is made, and the popup says "Already saved" (fixed 2026-12-23). But this page's address is still not stored, because only one bookmark address is kept per channel, so the next visit again shows no highlight and offers "Add channel". Storing several addresses per channel is an open TODO item. Separately, the existence check and the upsert in `/api/channel/add` are not one transaction: two adds of the same channel under two different addresses at the same moment could both answer "added". Not handled, since the popup replaces the button with a spinner and a person cannot realistically trigger it.

**Design decision — `/api/channel/add` is deliberately synchronous**: the route blocks on `fetch_channel_metadata` (~2–4s yt-dlp round trip) before responding, so the popup waits. We considered moving the fetch to a background thread to make the popup return instantly, but chose to keep it synchronous so genuine fetch failures (private/deleted channels, malformed URLs) are still reported at click time rather than surfacing silently later. To address perceived responsiveness without giving that up, the popup shows an animated spinner (`working()` helper + `.spinner` CSS) during every outstanding request. Revisit if the wait becomes a bigger pain point than click-time error reporting (relates to the "Background processing for blocking operations" tech-debt item).

---

## Visit Tracking Flow

When the user clicks a video title or thumbnail in the webapp:

1. The link targets `/visit/<video_id>` (not the YouTube URL directly).
2. The Flask route calls `record_visit(g.db, video_id)`, which increments `personal_view_count` and sets `date_last_viewed` to the current UTC time.
3. The route responds with a `302` redirect to the video's YouTube URL.
4. The browser follows the redirect. Because the link uses `target="_blank"`, YouTube opens in a new tab while the Airchivist page remains open.

This is transparent to the user — the click feels like a direct link — while allowing the app to track every view. The crawler never touches `personal_view_count` or `date_last_viewed`, so re-running the crawler does not reset this data.

---

## Keyword Grouping Design

### How It Works

1. **Tag definitions**: A tag has a name (e.g., "guitar tutorials") and a list of YouTube tags it includes. Tags are stored in the `tags` table shared with the crawler.

2. **Matching by name**: `_build_where`'s `search` clause matches a term against `tags.name` (alongside title and description) with a word-prefix regex, so a tag's name makes every video carrying it findable. Two earlier attempts at a richer keyword layer are both gone: a standalone `keyword_matcher` module that *grouped* videos by keyword (deleted 2026-09-24, no callers, superseded by includes + LLM suggestions), and a `tag_keywords` table that fed *search* (deleted 2026-09-25 — its editing UI had been removed, leaving no way to write a row, so the search join could never match). Includes now carry the "several spellings mean one tag" job those were reaching for.

### How a video's Tags are worked out

Vocabulary: `GLOSSARY.md`. Decision: `docs/adr/0001-compute-video-tags.md`. The UI uses these words. The older code and schema still say canonical (Tag), alias (include), noise (Ignored) and raw or unclassified (YouTube tag, Unsorted).

A video's Tags are computed, not stored: the Tags that include any of its YouTube tags, plus those added by hand, minus those removed by hand. `crawler/tag_model.py` holds the one definition, the `video_tag_computed` view. **Read a video's Tags from that view, never from `video_tags`**, which holds YouTube tags only.

- `video_tag_includes` (the view beneath it) has a row for each YouTube tag that puts a Tag on a video. `via_tag_id` names that YouTube tag, so the UI can say why a Tag is there. Filter on `tag_id_fk` or `video_id_fk` directly, not on a joined name, or SQLite works out the whole library first.
- A Tag and the YouTube tag of the same name share one `tags` row, so a Tag always includes its own name. For the same reason, nothing may delete a `tags` row to delete a Tag (`delete_tag`, `merge_tags`).
- `video_tag_edits` holds hand edits. They win over includes whenever either was made. `add_video_tag` / `remove_video_tag` store one only when it overrules the includes, so undoing an edit leaves nothing behind.
- There is no apply step: adding, editing or deleting an include changes every affected video at once. The "Re-apply all rules" button and `/tags/retroactive` were removed 2026-12-23.
- `ensure_tag_model` replaces a view whose stored SQL differs from the code's, so a change to a view reaches existing databases. It runs last in `init_webapp_tables`: SQLite refuses to rename a column while a view names one that doesn't exist yet.
- Cost, on a copy of the user's library (3,046 videos, 5,443 includes): the main page went from about 30 ms to 100 ms, and search from 175 ms to 310 ms. Accepted for a local app. The three match types are separate branches of the view because one OR'd join made it four times slower.
- Some YouTube tags are included by two Tags, because some includes were saved with capitals. Both Tags still apply until the user settles them on the tag page ("In two Tags"). `insert_alias` no longer allows new ones.

### Tag Management UI Flow

- **Sort and define Tags**: the tag page; see "Tag page" below.
- **Grouped views**: the main list's `?group=channel` and `?group=tag` partition the current page in Python (see "Main View" above). Tag grouping keys off each video's canonical tags, not keyword matching; videos with no canonical tag land in an "Untagged" group.
- **Tags on one video**: right-click a card; see "Card menus" below.

### Removed: `tag_keywords`

A `tag_keywords` table held extra search terms per tag. Its editing UI
(`tag_detail.html`) was deleted, which left `set_tag_keywords` with no callers — so
nothing in the app could write a row, the table stayed permanently empty, and the
search join against it could never match. Table and accessors removed 2026-09-25.

`init_webapp_tables` carries a one-time `DROP TABLE` for databases that still have
it, **guarded on the table being empty**: nothing in the app can produce such a
row, so if one exists it predates the removal, and a startup the user did not ask
for is no place to destroy data. A non-empty table is left alone and unread.

---

## Flask Application Factory

`webapp/app.py` exports `create_app(db_path: str) -> Flask`. The factory pattern enables clean test setup.

```python
def create_app(db_path: str) -> Flask:
    app = Flask(__name__)
    app.config['DATABASE'] = db_path

    @app.before_request
    def open_db():
        g.db = sqlite3.connect(app.config['DATABASE'])
        g.db.row_factory = sqlite3.Row

    @app.teardown_appcontext
    def close_db(exc):
        db = g.pop('db', None)
        if db is not None:
            db.close()

    from . import routes
    app.register_blueprint(routes.bp)

    @app.context_processor
    def inject_stats():
        # Makes stats available in all templates (used by base.html header)
        db = g.get("db")
        if db is None:
            return {}
        return {"stats": get_stats(db)}

    from .filters import format_view_count, format_date, format_duration
    app.jinja_env.filters['view_count'] = format_view_count  # compact: 1.5K, 7.65M
    app.jinja_env.filters['date'] = format_date              # compact time-ago: 5d, 2mo, 3yr
    app.jinja_env.filters['duration'] = format_duration

    return app
```

`get_stats` is no longer called in `routes.py` — the context processor handles it globally. The header in `base.html` shows `N videos · N channels` (error count excluded; the channels are the bookmarked, unarchived ones); the toolbar no longer has a summary line.

`sqlite3.Row` as the row factory lets templates access columns by name without converting to dicts.

---

## Routes

Routes are defined in `webapp/routes.py` (blueprint `bp`, below) and `webapp/tag_routes.py` (blueprint `tags`, listed under "Tag page"). The latter answers everything about Tags, including the card menus.

| Method | Path | Description |
|---|---|---|
| GET | `/` | Main view: card grid with filter controls; returns `_video_container.html` partial when `HX-Request` header is present |
| GET | `/visit/<video_id>` | Record a view, redirect to YouTube URL |
| POST | `/videos/<id>/mark-watched` | Calls `record_visit` without redirecting; 404 if video not found; returns 204 |
| POST | `/videos/<id>/watched` | Toggles `videos.is_watched` via `set_watched`; 404 if video not found; returns `{"is_watched": bool}` |
| POST | `/videos/<id>/favorite` | Toggles `videos.is_favorite` via `set_favorite`; 404 if video not found; returns `{"is_favorite": bool}` |
| POST | `/videos/<id>/rediscover-shelf/remove` | Removes from the active shelf only — does not touch `personal_view_count`/`date_last_viewed`; 404 if video not found; returns 204 |
| POST | `/videos/<id>/hide` | Soft-delete: set `is_hidden = 1`; 404 if video not found; returns 204 (used by right-click JS and extension) |
| POST | `/videos/<id>/unhide` | Restore hidden video; 404 if video not found; redirects to `/hidden` |
| POST | `/videos/<id>/delete` | Hard delete; `video_tags` rows cascade; 404 if video not found; redirects to `/hidden` |
| GET | `/hidden` | Hidden videos management page — Restore and Delete permanently per card |
| GET | `/api/status` | CORS. `?url=<yt_url>` → `{status: not_found\|exists\|hidden, video_id, title}` |
| POST | `/api/hide` | CORS. `{url}` → hides by URL → `{status: "hidden", title}` |
| GET | `/watch-later` | Watch Later queue page, ordered by `position` |
| POST | `/api/watch-later/add` | CORS. `{url}` → adds to end of queue |
| POST | `/api/watch-later/remove` | CORS. `{url}` → removes from queue |
| POST | `/api/watch-later/status` | CORS. `{url}` → `{in_queue: bool}` |
| POST | `/videos/<id>/watch-later/reorder` | `{position}` → moves the video to that 1-indexed position via `reorder_watch_later`; 400 if `position` missing/non-int, 404 if not in queue |

**404 contract on video mutation routes**: every `POST /videos/<id>/...` route
aborts with 404 when the ID names no row, and the check runs before any write.
`hide`, `unhide`, and `delete` silently succeeded until 2026-09-25, so a stale
button posting an already-deleted ID looked like it worked. The guard is
repeated inline in each route. The tag routes make the same check.

### Tag Groups

A display-only organizational layer stored in `tag_groups` (id, name, sort_order) and `tag_group_members` (group_id, canonical_tag_id). Groups have no effect on video-tag associations or filtering logic — they control only how the canonical tag `<select>` is rendered on the main page.

`get_canonical_tags_for_filter_grouped(conn)` feeds the index route. It returns `[{name, tags}]` where the last entry has `name=None` for ungrouped canonicals. The index template renders `<optgroup label="…">` for named groups and flat `<option>` elements for the ungrouped tail.

Groups are made, renamed and deleted on the tag page, and a Tag is in one group at most.

### Tag page

Spec: `docs/superpowers/specs/2026-12-24-tag-page-design.md`. One screen, chosen from three clickable prototypes (branch `prototype/tag-page`): where to look on the left (Unsorted, Ignored, Tags by group), a list of YouTube tags in the middle, the detail on the right. `tags.html` is a shell holding the first screen's data; `tags.js` draws everything.

**Reading** (`tag_page.py`): `GET /tags`, `/tags/data`, `/tags/<id>/data`, `/tags/<id>/list?view=included|could|excluded&search=`, `/tags/youtube?name=&tag=`, `/tags/videos?tag=&name=`, `/tags/ignored?search=`, and `/tags/preview?new=` (with `rename=<id>` when renaming) or `?merge=&into=`, which say what an action would do before it is confirmed.

- *Unsorted*: YouTube tags on two or more videos that no Tag includes and that aren't Ignored. One-video tags are left out on purpose: there are tens of thousands, and "Could include" finds those worth having.
- *Could include*: unsorted YouTube tags on the Tag's own videos, those sharing a word with it first. A Tag with none to offer, such as an empty one, gets those sharing a word from the whole library. Its search box looks through every YouTube tag.

**Changing** (`tag_actions.py`): `POST /tags/act` with `{action, names, …}` for include, exclude, ignore, unignore, new and move, on any number of names in one transaction. It returns an `undo` that `POST /tags/undo` applies, refusing if the same things have changed since. The browser holds the last undo; nothing is stored. Rename, merge and delete (`/tags/<id>/rename|merge|delete`) ask first and have no undo. Groups are at `/tags/groups…`.

- Including a YouTube tag takes it from every other Tag; excluding affects only that Tag. An include is kept word for word in the undo, since old ones may have capitals.
- Excluding returns which YouTube tags are now in no Tag and so back in Unsorted; the page offers to ignore those too, and one Undo covers both, unless another browser tab changed one of them in between. Ignoring takes a YouTube tag out of every Tag, so the page asks first when another Tag includes it.
- `tag_exclusions` remembers what the user excluded, so it isn't offered for that Tag again. Including it removes the exclusion.
- Renaming keeps the old name as an include, so no video loses the Tag.
- `seen` says what the page showed for each YouTube tag (which Tags include it, whether it is Ignored). If another tab has changed that, the action is refused rather than overriding it.
- Making a Tag of a name already in use puts it on other videos and may take it from another Tag. The server refuses with `tell` until the request repeats those facts as `told`, so no route or fast keystroke can skip the warning.
- `remove_from_videos` and `put_back_on_videos` record hand edits on many videos at once, from the tick boxes in the detail. What the Tag includes stays the same, so a new video can still get the Tag. An earlier removal is kept even while no include covers the video, and putting a Tag back where none does stores it as added by hand. Each video says which of the Tag's YouTube tags it has, and the effect of excluding one names the others that keep the Tag on.
- Tag names can't contain a comma: cards get their Tags as one comma-separated string.

The tag routes are for Airchivist's own pages only (see "Other websites are refused"), and their POST bodies must be JSON.

**In the browser**: rows leave the list at once and the server's real state replaces the lists afterwards. Writes are sent one at a time in order, and nothing is reloaded while one is waiting, so fast repeated keys can't act on a row twice or bring back a stale list. 80 rows are drawn at first; Select all covers all of them. Everything done by dragging also has a button. Wording: a Tag *includes* YouTube tags, a video *has* a Tag, and a YouTube tag is *added to* or *moved between* Tags. Nothing "gives" a Tag; the user found that word unclear. Single keys do nothing while typing, with a dialog open, or when held down. Tags on the left are links, because Firefox may drag a button only by its text.

### Card menus

`card-menus.js`, from `base.html`, on every page with video cards. Right-clicking a Tag shows why it is there (`GET /videos/<id>/tags`), with Remove and Open Tag. Right-clicking a card offers Add tag, Archive, and Put back for each Tag removed by hand (the same request as adding it, so it returns even where no include covers the video now). `/videos/<id>/tags/add` answers 409 for an unknown name unless told to create it, so a typo can't make a Tag. Each returns the card's new pills, put into every copy of that card on the page.

### AI suggestions

`POST /tags/suggest` asks about up to 500 Unsorted YouTube tags that have no stored answer; `/tags/groups/suggest` puts ungrouped Tags in existing groups. **Both run only when their button is clicked, never on page load**, so nothing is sent or spent without a click. Tag, YouTube tag and group names are sent, and how many videos each Tag is on; titles and links are not. Answers are kept in `tag_suggestions`, one per YouTube tag, including "none", so the same thing isn't asked twice; "Suggest again" re-asks only those with nothing to offer. A stored suggestion is checked when read: an excluded or deleted Tag isn't suggested. Creating a Tag turns every suggestion to create it into a suggestion of that Tag, so it follows a rename or merge. The grouping request runs outside the page's queue of writes, since it can take minutes, and only moves Tags that are still ungrouped when it returns.

`webapp/llm_tagger.py` raises a single error hierarchy: `LLMError` (base),
`LLMUnavailableError` (no `anthropic` package or no `ANTHROPIC_API_KEY`), and
`LLMResponseError` (the model didn't call the tool, or its answer was cut off).
Routes catch `LLMError` and nothing broader, and answer 502 with fixed wording, never
`str(e)`. Anything else propagates as a 500 so it lands in the server log. `LLMError` subclasses `RuntimeError`,
deliberately not `OSError` — the previous code raised `EnvironmentError`, an
`OSError` alias, so an upstream `except OSError` would have caught a missing API
key as if it were a file or socket failure. Both public functions route their API
call through `_client()` + `_call_tool(...)`, which own the client construction,
the forced `tool_choice`, and the "did it actually call the tool" check.

---

## UI Design

### Theme (Dark / Light / System)

`webapp/static/style.css` opens with a `:root` block of CSS custom properties (`--bg`, `--bg-elevated`, `--bg-recessed`, `--border`, `--border-input`, `--text`, `--text-muted`, `--text-subtle`, `--hover-border`, `--pill-bg`, `--pill-text`, `--thumb-placeholder`, `--accent`, `--accent-hover`, `--accent-on-page`, `--card-shadow`) holding the dark-theme values — these are the app's original, unchanged colors. A light palette overrides the same tokens twice: once inside `@media (prefers-color-scheme: light) { :root:not([data-theme="dark"]) { ... } }` (applies only when the OS prefers light AND the user hasn't explicitly forced dark), and once in `:root[data-theme="light"] { ... }` (forces light regardless of OS). No `data-theme` attribute present = "System" — the media query alone decides.

The toggle lives in `base.html`'s header nav as `#theme-toggle-btn` (`.theme-toggle-btn`, an icon-only button styled to match the toolbar's other bordered controls). Its script cycles System → Light → Dark → System on click, storing the explicit choice (`"light"` or `"dark"`) in `localStorage['theme']` or removing that key entirely for "System". The icon (◐ / ☀ / ☾) and `title` tooltip reflect the current *setting*, not necessarily the rendered appearance. A second, separate inline `<script>` sits in `<head>` — before the stylesheet `<link>`, and deliberately *not* `defer`red like the app's other scripts — that reads `localStorage` and sets `data-theme` on `<html>` synchronously before first paint; without it, a user who chose "Light" would see a flash of the dark theme on every full page load, since the preference lives client-side only and the server has no way to know it when rendering the initial HTML.

**Scope of the color-token conversion**: only colors that recur across the whole app (page/card/input backgrounds, the 4-step text-gray hierarchy, borders, tag/pool pills, thumbnail placeholders, and the two reds used for outlines and errors on the page background) were converted to tokens — roughly a dozen distinct values that, because they're reused identically everywhere, end up giving every page (main list, tags admin, channels, watch-later, hidden, modals) a working light theme even though only the main list/header/video-card area was explicitly mocked up and approved before implementing. Deliberately left as literal, theme-invariant colors: the accent red button background/hover (`#cc0000`/`#ee0000` — already has enough contrast on both a near-black and a white background, so no light-mode variant is needed), white text-on-colored-background (`#fff` on red buttons or black thumbnail overlays), the black `rgba(0,0,0,…)` thumbnail/modal overlays (sit on photos or a fixed backdrop, not the page background), and every one-off status/decorative color — the favorite-star gold (`#f5c518`), watched green (`#4caf50`), `nav-hidden` orange, and the card menus' dark popup colors. These are self-contained (each sets its own background *and* foreground together) so they render fine on either theme as-is, but their contrast was not individually re-verified against a light background — a known gap, not an oversight, should any of them read poorly in light mode later.

### Type Scale (Font Size / Weight Tokens)

`:root` also defines a type scale: `--font-size-2xs` (0.7rem), `--font-size-xs` (0.75rem), `--font-size-sm` (0.85rem), `--font-size-base` (1rem), `--font-size-lg` (1.1rem), and `--font-weight-normal`/`--font-weight-semibold`/`--font-weight-bold` (400/600/700). These don't vary between light and dark, so they're defined once in the base `:root` block, not repeated in the theme overrides.

The stylesheet previously had 15 distinct font-size literals used inconsistently for the same visual role — e.g. `.video-channel` at `0.85rem` sat directly above `.video-meta` at `0.8rem` on the same card, and small buttons were variously `0.8rem`/`0.85rem`/`0.9rem` with no discernible pattern across `.reset-btn`/`.secondary-btn`/`.btn-restore`. `--font-size-sm` (0.85rem) absorbs the five near-duplicate values that were all really the same "secondary/meta text" role (`0.8`, `0.82`, `0.85`, `0.875`, `0.9rem` — about 50 of the file's ~80 font-size declarations); `--font-size-xs` absorbs `0.75`/`0.78rem`; `--font-size-base` absorbs `0.95`/`1`/`1.05rem`. The concrete bug this caught: the header nav's own secondary links weren't consistent with each other — "Tags"/"Channels"/"Watch Later" were inline-styled at `0.9rem` while "Archived"/"Install bookmarklet" used their own classes at `0.85rem`. Fixed by giving all five a shared `.nav-link-secondary` class (`webapp/templates/base.html`); `.nav-hidden`/`.nav-install` now only carry their color override.

**Left as literal, not tokenized**: the handful of icon-glyph sizes (`.theme-toggle-btn` and `.shelf-icon-btn` at `1rem`, `.shelf-header h2::before`'s caret at `1.3em`, `.carousel-arrow` at `1.4rem`) — these size a single Unicode character used as a button icon, not reading text, so folding them into the type scale risked visually breaking icon proportions for no consistency benefit (nothing else shares their role).

See "Use design tokens for colors, font sizes, and font weights" in `CLAUDE.md` for the standing rule this establishes going forward.

### Tag Pill Consistency

`.tag-pill`, on video cards, is the only pill: `--pill-bg`, `--pill-text`, `--font-size-xs`. The tag page lists rows instead of pills, because each needs a checkbox, a count and an action.

### Main View (`index.html`)

**Layout**: Responsive card grid. Each card shows thumbnail, title, channel, YT views, date published, and times watched (if > 0). Thumbnail and title both link to `/visit/<video_id>` with `target="_blank" rel="noopener noreferrer"`, opening YouTube in a new tab.

Card layout within `.video-info`:
1. Title (`.video-title`)
2. Channel name (`.video-channel`) — on its own line below the title
3. Metadata row (`.video-meta`) — below the channel: view count · publish date · date added (no labels on either date). Personal view count is shown inline with the YouTube view count as `1,234 [5] views` when > 0, replacing a separate "Watched N×" item.
4. Tag pills (`.video-tags`) — canonical tags only, each linking to `/?tag=<name>` to filter by that tag. Only rendered when the video has at least one canonical tag.

Titles, channel names and header links underline on hover and keep their color. They used to turn red, which could be mistaken for the extension's red "archived" titles on YouTube.

The channel name links to `https://www.youtube.com/channel/<channel_id>` (opens in a new tab); if `channel_id` is absent it renders as plain text. A small funnel icon (`.channel-filter-icon`) sits beside the channel name; clicking it navigates to `/?channel=<name>` (full page load so the channel select in the toolbar reflects the active filter). The icon is dim by default and turns red on hover.

**Thumbnail overlay buttons** (`.thumb-wrap`, hidden until hover except when active): every one is a `.thumb-btn`, also visible on keyboard focus and on touch screens. The top-left corner holds `.favorite-btn` (★, `#f5c518` when active) and, immediately to its right, `.watched-btn` (&#10003;, `#4caf50` when active) — both `position: absolute`, `top: 6px`, at `left: 6px` and `left: 2.6rem` respectively. Top-right corner (`.thumb-actions-right`) holds the context-specific Watch Later / remove buttons. Each button POSTs to its own toggle route and updates every `.favorite-btn`/`.watched-btn` sharing the same `data-video-id` (handles carousel clones on the rediscover shelf) via the shared click-delegation handlers in `base.html`. Favoriting from the rediscover shelf or watch-later list additionally calls `mark-watched` and removes the card from that list — the watched button itself has no such side effect, it only flips the flag in place.

**Duration overlay**: Video duration is displayed as a pill badge in the bottom-right corner of the thumbnail (YouTube-style), using `position: absolute` inside the `position: relative` `.thumb-link`. Only rendered when `duration_seconds` is non-null.

**Availability badge** (`.status-badge`): rendered in the thumbnail's bottom-left corner whenever the card's *own* `video.fetch_status` is set and is not `'ok'` — a property of the row, not of the active filter, so a dead video is recognizable wherever it appears (filtered to alone, mixed into a grouped or sorted view, on the Archived page, in the Watch Later queue, or on the Rediscover shelf) and not only when `?fetch_status=` is set. **Every query that feeds a card must select `fetch_status`.** The guard is a truthiness check, so a query that omits the column hands Jinja an `Undefined`, which is falsy, and the badge silently does not render — no error anywhere. `get_watch_later_queue` and `get_current_rediscover_shelf` select explicit column lists and both omitted it until 2026-09-26, which meant the two surfaces that say "watch this next" were the two that never showed the badge; the shelf persists 7 days, so the app would actively recommend a video a refresh had already found dead. `get_hidden_videos` and `_build_where`'s queries select `v.*` and were unaffected. Four labels: `deleted` → "Deleted", `private` → "Private", `pending` → "Not checked yet", anything else → "Unavailable" (the `else` branch deliberately catches `error` *and* any future status the crawler adds, so a new value degrades to a generic badge rather than no badge). `pending` gets its own branch because it means *nobody has looked yet* — rendering it as "Unavailable" claimed something the app does not know, and was indistinguishable from a real fetch failure. The status is also emitted as a modifier class (`.status-badge--deleted`) so each gets its own color. Bottom-left is the one free thumbnail corner: `.duration-overlay` is `bottom: 4px; right: 4px` and `.queue-position-badge` is `top: 4px; left: 4px`, so the three never overlap; the badge is `pointer-events: none` so it cannot swallow a click meant for the thumbnail link beneath it.

The four background/foreground pairs are **literal hex values, not design tokens**, and a comment in `style.css` says so. This is the explicit exception in `CLAUDE.md`'s design-token rule for "a status badge's own background+foreground pair": a "Deleted" badge has to read as a warning in *both* the dark and light themes, so its colors must be intentionally theme-invariant — routing them through `:root` variables with per-theme overrides would let them flip and defeat the point. Font size and weight still use `var(--font-size-xs)` / `var(--font-weight-semibold)` like every other overlay.

**Filter controls** (above the grid, no Apply button):

All filters live in a single `<form>` wired with HTMX:

```html
<form hx-get="/"
      hx-target="#video-container"
      hx-push-url="true"
      hx-trigger="change from:select, keyup changed delay:300ms from:input[name=search]">
```

- **Search input**: triggers after 300 ms pause in typing (`keyup changed delay:300ms`)
- **Channel / sort-by / sort-dir / group selects**: trigger immediately on `change`
- No Apply button — every change fires automatically
- **Reset link** (`<a href="/">Reset</a>`) outside the form performs a full page navigation to `/`, restoring all controls to their default state

HTMX swaps only `<div id="video-container">`, preserving the toolbar. `hx-push-url="true"` keeps the browser URL in sync so filters are bookmarkable and shareable. `#video-container` is defined inside `_video_container.html` itself (not by `index.html`, which just `{% include %}`s the partial) — this keeps it a sibling of the `#rediscover-filter-state` OOB marker described below rather than an ancestor, which matters because an element can't survive being replaced by its own parent's innerHTML swap.

The route returns `_video_container.html` (partial) when the `HX-Request` header is present, or the full `index.html` on a direct load.

The sort select uses human-readable labels (no underscores): Date Added, Title, YouTube Views, Times Watched, Last Viewed, Date Published. Values sent to the server remain the raw column names understood by `get_all_videos`.

A canonical tag `<select name="tag">` is rendered between the channel dropdown and the sort-by dropdown, but only when at least one canonical tag has at least one associated video. Options are populated from `get_canonical_tags_for_filter`. Selecting a tag filters via the existing `?tag=` query param and `_build_where` logic.

Four quick-filter controls sit alongside the favorites checkbox, all wired into the same auto-submitting HTMX form and the `Filters` badge count (`active_filter_count`, the `VideoListFilters.active_count` property, passed to both `index.html` and `_video_container.html` so the two templates share one definition of "a filter is active" — channel, tag, non-default sort/direction, group, favorites, watch status, duration, added-within, or fetch status; search does not count).

- **Watch status** — a single `<select name="watch_status">` with three options: `""` (default, "Include watched"), `"unwatched"` ("Unwatched only" — a true filter, maps to `unwatched_only` in the route, excludes watched videos via `_build_where`), and `"unwatched_first"` ("Unwatched first" — not a filter, reorders instead of excluding; maps to `unwatched_first`, see `unwatched_first` under `get_all_videos` above). An unrecognized value falls back to `""` (all videos) rather than a 400, matching how an unrecognized `group` value is already handled — `watch_status` never touches `_build_where`'s raw-value validation since it's decomposed into the two booleans at the route level before either DB call. Contributes at most 1 to `active_filter_count` regardless of which non-default option is chosen (`watch_status != ""`).
  - Originally shipped (2026-09-18) as two independent checkboxes ("Unwatched only" + "Unwatched first"), which allowed a confusing 4th state — both checked was a silent no-op, since filtering to unwatched-only videos leaves nothing for the "first" reordering to distinguish. Collapsed into one three-way select on 2026-09-19 to make invalid states unrepresentable.
  - Briefly carried a `data-hint`-driven caption span next to the select explaining the current choice (to offset a plain `<select>` only showing the active label when closed), replaced the same day with self-explanatory option wording alone ("Include watched" contrasts against "Unwatched *only*" and "Unwatched *first*" without needing extra text) after considering and rejecting per-`<option>` `title` tooltips as the fix — those render unreliably across browsers for native `<select>` dropdowns, unlike `title` on ordinary buttons (e.g. the watched-toggle, shelf-refresh button) elsewhere in this app.
- **Duration** — a `<select name="duration">` with "Any duration" plus the three `_DURATION_BUCKETS` options (Short/Medium/Long), mapped straight through to `_build_where`'s `duration` param.
- **Added within** — a `<select name="added_within">` with "Any time" plus the four `_ADDED_WITHIN_DAYS` presets (7/30/90/365 days, labeled "Last 7 days" … "Last year"). The route casts the query string to `int` (falling back to `None` on a bad value) before passing it to `_build_where`.
- **Availability** — a `<select name="fetch_status">` with "Available" (default, empty value) plus `_FETCH_STATUS_CLAUSES`'s four non-`ok` options: "Unavailable (any)" (`dead`), "Deleted", "Private", "Fetch error". Unlike `watch_status`, an unrecognized value here is *not* swallowed — it's passed straight through to `_build_where`, which raises `ValueError` on anything outside `_FETCH_STATUS_CLAUSES`, becoming the route's existing HTTP 400. This is the only quick filter that can widen the result set past the app's normal "only watchable videos" default rather than narrowing it — see the `_build_where` note above on why the clause replaces rather than appends.

All four persist across pagination the same way the existing filters do, since `pagination_context` only strips `page`/`append` from the current query string.

**Grouping**: The group select offers "No grouping" (default), "By channel", and "By tag". Both grouped modes use Prev/Next pagination (not Load more).

- **By channel**: `get_all_videos` prepends `channel_name ASC` to the ORDER BY so all same-channel videos are adjacent. The route partitions the page of videos by `channel_name` in Python. Each video belongs to exactly one channel, so groups are clean.
- **By tag**: groups are built in Python from the `tags` field on each video (already limited to canonical tags). A video with multiple canonical tags appears in each relevant section. Groups are sorted alphabetically; videos with no canonical tags appear last in an "Untagged" section. SQL ORDER BY is not modified for tag grouping since one video can belong to many groups.

Both modes produce a list of `{"tag": {"name": label}, "videos": [...]}` dicts consumed by the same `_video_container.html` partial. Pagination is applied at the video level before grouping, so a group may span pages if the library is large. Both live in `group_videos(videos, group)` in `webapp/video_filters.py`, not in the route.

**Rediscover shelf copy**: the two user-facing strings the shelf renders live in
`webapp/filters.py`, not in the DB layer or the route. `shelf_expires_label(expires_at)`
is the "Refreshes automatically in …" value; `last_viewed_reason(personal_view_count,
date_last_viewed)` is a card's "why am I seeing this" line, exposed to templates via the
one-argument `shelf_reason` Jinja filter (a Jinja filter receives only the piped value,
so the wrapper reads both fields off the row). `get_current_rediscover_shelf` returns data
only — it stopped writing a `reason` string into each row on 2026-09-25.

- **Every** site that reads a stored timestamp goes through `as_utc()` in
  `webapp/timeutil.py`, which treats a missing UTC offset as UTC. Everything in the app
  writes tz-aware UTC, but a row written at the SQL level (`datetime('now')`) is naive, and
  comparing or subtracting naive against aware raises `TypeError`. All three sites sit
  behind a whole-page render, so the failure is a 500 on the index page rather than one bad
  value: the two labels here, and `get_current_rediscover_shelf`'s `expires_at <= now`
  check in `webapp/db/videos.py`. `timeutil.py` is a leaf module precisely so the DB layer
  and the Jinja filters can share it without depending on each other — the first pass fixed
  only the labels and left the DB comparison crashing, which moved the 500 rather than
  removing it (caught in review 2026-09-25).
- `shelf_expires_label` truncates rather than rounding, so a freshly generated 7-day shelf
  reads "6 days" for its whole first day. Preserved deliberately (changing it is a
  user-visible change) and pinned by `test_truncates_rather_than_rounding`; filed in
  `TODO.md`.

**Rediscover shelf collapse/expand**: The shelf (`#rediscover-shelf`) auto-collapses whenever `active_filter_count or current_search` is truthy and auto-expands when both are falsy — clearing filters and search (including via the plain `Reset` link) re-expands it. Note this is a *different* condition than the `Filters N` badge and secondary-panel auto-open, which use `active_filter_count` alone (search excluded — see above); the shelf's own `data-active` expression in `_video_container.html` deliberately widens that to include search, since search narrows the video list just as much as any other filter even though it isn't part of the collapsible panel and shouldn't force that panel open or bump its badge. Since the shelf sits outside `#video-container` and an HTMX filter change only swaps that div, `_video_container.html` carries a hidden OOB sibling, `<div id="rediscover-filter-state" hx-swap-oob="true" data-active="…">`, that rides along on every filter-triggered swap; an inline script in `index.html` reads its `data-active` attribute and toggles `.collapsed` on `#rediscover-shelf`, re-querying the marker by ID on each call rather than caching the element reference (HTMX's OOB swap replaces it outright via `outerHTML`, so a cached reference goes stale after the first swap). The sync runs on page load and on every `htmx:afterSettle`. Clicking the "Rediscover" label still toggles `.collapsed` directly for a temporary peek, but the next filter/sort/search change overrides it back to the filter-driven state — there is no persisted "always collapsed" preference; `localStorage` is not used for this control.

**Other websites are refused**: any website can send a request to a server on localhost, so `refuse_other_websites` in `webapp/callers.py` runs before every request, ahead of opening the database.

- Browsers set `Origin` and pages can't change it. Our own page is an `Origin` matching the `Host`, where the `Host` is localhost, an IP address or the `--host` value (otherwise a site could point its own domain at this machine).
- A route that changes something is own-page only unless marked with `@open_to`, so a new route starts protected. The 12 `/api/` routes, Restore and Delete are open to extensions, and `/api/add` also to YouTube pages, for the bookmarklet. Marked routes refuse everyone else for GET too, so a site can't ask what is in the library.
- Another site can't load anything of ours as an image, script or frame (`Sec-Fetch-Site`), because whether it loads would reveal which videos exist. Links still open. `X-Frame-Options: DENY` stops a hidden frame from catching clicks meant for another site.
- Restore and Delete use `@form_or_extension`: a form gets a redirect, the extension a bare 204 or 404. The extension can't read the page a redirect leads to, so the popup would report a failure after the video was gone.
- Any installed extension is accepted, because Firefox gives each copy of ours a random ID.
- `/visit/<id>` is a link, so it has no `Origin`. When `Sec-Fetch-Site` says another site started it, it redirects without counting the view.
- Opened under a name it doesn't know, every page says that changes are off and how to fix it.
- Not covered: a site that points its own domain at this machine can read pages, though not change them; refusing unknown names completely would stop Airchivist opening by machine name. Browsers send `Sec-Fetch-Site` only to localhost and https, so when Airchivist is opened by network IP another site can still raise view counts and find out whether a video exists.

**API plumbing**: every extension-facing JSON route goes through `webapp/api.py` rather than repeating the pattern inline. `@cors_json` (directly under `@bp.route`) answers the `OPTIONS` preflight with 204, JSON-encodes the view's return value — a plain dict means 200, a `(dict, status)` tuple sets the code — and attaches `cors_headers()`, which name the caller that `refuse_other_websites` let through. `@resolve_video` (under `@cors_json`) parses the request's `url` via `crawler.models.extract_video_id`, loads the row with `get_video_by_id`, returns the shared `{"status": "error", ...}` 400/404 bodies itself, and hands the row to the view as its first argument. `ApiStatus` is a StrEnum holding every `status` value the API returns, so no route spells one as a literal. `@video_api_route` composes the two in the correct order and is what routes actually use; `@resolve_video` raises at import time if applied above `cors_json`. That guard exists because the transposed stack fails *silently*: Flask still returns the `(dict, status)` tuple, but with no CORS headers and with `OPTIONS` falling through to the view, so the test client cannot see it and only the extension breaks (verified empirically 2026-09-25). All 12 API routes go through this module as of 2026-09-25; `routes.py` carries no CORS or preflight code of its own. Five of them use `@cors_json` alone, because `@resolve_video`'s "must already exist" contract does not fit them: `api_add` creates the video, `api_status` returns `not_found` with HTTP 200 rather than a 404, `api_status_batch` takes a list of IDs instead of a URL, and the two channel routes parse channel URLs.

**Bookmarklet / quick-add**: `POST /api/add` accepts `{"url": "<youtube-url>"}` from Airchivist's own pages, an extension or a YouTube page. It extracts the video ID via `crawler.models.extract_video_id`, which wraps the same `YT_ID_RE` regex the crawler uses, checks for an existing `fetch_status='ok'` record, then calls `fetch_metadata(video_id, delay=0)` and persists the result via `add_video` in `webapp/db/videos.py`. Returns `{"status": "added"|"exists"|"hidden"|"error", "title": "..."}`. When the video exists but is hidden, returns `"hidden"` — the extension uses this to show the hidden-state UI without a separate status check. `add_video` uses `ON CONFLICT(video_id) DO UPDATE` but does not overwrite `date_added`, `personal_view_count`, or `date_last_viewed`. `GET /install` renders `install.html`, which shows the bookmarklet as a draggable `<a href="javascript:...">` link. The bookmarklet shows a toast notification on the YouTube page while the fetch runs, then updates it with the result. When the API returns `not_found`, the extension popup renders an "Add to Airchivist" button and two opt-in checkboxes ("Also add to Watch Later" and "Also mark as favorite (★)") instead of firing the add immediately; on button click, `doAdd` is called and, if either checkbox is ticked, parallel follow-up calls to `POST /api/watch-later/add` and/or `POST /api/favorite/add` fire after the main add (via `Promise.allSettled` — both must wait for the main add to succeed first, since they both require the video to already be in the DB, but they run in parallel with each other and neither depends on the other). `POST /api/favorite/add` returns no 409/already-case (unlike watch-later's add) since `is_favorite` is a plain boolean and `set_favorite` just force-sets it — idempotent re-adding always returns `"added"`. `POST /api/favorite/remove` (`{"status": "removed"}`) and `POST /api/favorite/status` (`{"is_favorite": bool}`) exist purely to support the `exists`-state toggle below; unlike watch-later, favoriting has no join table, so `remove`/`status` need no new `webapp/db/videos.py` functions — `remove` calls the same `set_favorite(..., False)` used by `add`, and `status` reads `is_favorite` straight off the `get_video_by_id` row.

Mirror-image behavior for the `exists` state: the popup's `exists` state renders two disabled checkboxes side by side, each enabled independently once its own status fetch resolves — "Add to Watch Later" (`initWatchLaterToggle`, `POST /api/watch-later/status` → `in_queue`) and "Mark as favorite (★)" (`initFavoriteToggle`, `POST /api/favorite/status` → `is_favorite`). Both follow the identical shape: `change` fires `add`/`remove` directly (no separate "apply" step, unlike the add-time checkboxes which are read at click time by `doAdd`), reverts the checkbox and shows an inline error (`#wl-error` / `#fav-error`) on failure, and re-enables regardless of outcome. `initFavoriteToggle`'s success check is narrower than watch-later's (`data.status === 'added'`/`'removed'` only, no `already_in_queue`-style alternate-success value, since the favorite API has none).

**Pagination / Load more**: `PAGE_SIZE = 100`. Flat view uses a "Load more" button; grouped view uses Prev/Next links (appending across channel sections is awkward with HTMX).

- **Flat view**: `_video_container.html` renders an `id="video-grid"` div and an `id="load-more"` div containing the button. The button uses `hx-target="#video-grid"` with `hx-swap="beforeend"` and `?append=1` in its URL. The server returns `_load_more.html`, which is the new cards followed by an OOB `<div id="load-more" hx-swap-oob="true">` that replaces the button (empty when no more pages, new button otherwise).
- **Grouped view**: standard Prev/Next links that swap the entire `#video-container`.
**Filter state**: `webapp/video_filters.py` owns the main list's query-string state.
`VideoListFilters.from_args(request.args)` is a frozen dataclass parsed once per
request; `unwatched_only`/`unwatched_first` are properties derived from
`watch_status` (so the two can never disagree), `active_count` is the `Filters N`
badge, and `db_kwargs()` is the exact argument set both `count_videos` and
`get_all_videos` accept (8 keys as of the `fetch_status` field, up from 7).
`WatchStatus` and `GroupBy` are StrEnums holding the query-string values, so no
route or module spells one of *those* as a literal. `FetchStatusFilter` is the
exception and always was: `_FETCH_STATUS_CLAUSES` in `webapp/db/videos.py`, the
`<select>` in `index.html`, and the badge conditional in `_video_card.html` each
spell the statuses out. Rather than plumb the enum through a SQL-clause table, a
template and a Jinja conditional, it earns its keep as a single invariant —
`tests/webapp/test_video_filters.py` asserts
`set(_FETCH_STATUS_CLAUSES) == {s.value for s in FetchStatusFilter}`, so adding a
status to one without the other fails the suite. That one assertion replaces four
"keep in sync with" comments. `index()`
reads `append` and `page` from `request.args` directly and everything else off the
dataclass; the grouping transform is `group_videos`. This dropped `index()` from
~115 lines to ~45 and made the filter parsing unit-testable without an HTTP
request — the junk-`added_within` and `active_count` cases had no direct tests
before 2026-09-25.

- The paginated routes (`/`, `/hidden`, `/channels/archived`) share `webapp/pagination.py`:
  `requested_page(args)` coerces a junk `?page=` to 1, and
  `pagination_context(endpoint, requested_page=, total=, page_size=)` returns the
  `page`/`total_pages`/`total`/`prev_url`/`next_url` template variables in one dict.
  It strips `page` and `append` from the current query args before building each URL,
  so `append=1` never accumulates. Each route had its own copy of this block until
  2026-09-25, and `/hidden`'s copy stripped only `page` — its Prev/Next links carried
  `append=1` and fetched a bare fragment.
- `/channels/archived` clamps the page before querying; `/` and `/hidden` query with the raw page
  and clamp only for display, so an out-of-range page there renders an empty list labeled page 1.
  `/channels` has no pages: see "The Channels page".
- Filter changes still reset to page 1 (page is not a form field).

### Watch Later Drag-to-Reorder

Cards on `/watch-later` carry `draggable="true"` (set only for `context="watch_later"` in `_video_card.html`). All drag handling is a single delegated listener block in `base.html`, using the native HTML5 drag-and-drop API — no vendored sortable library — consistent with the project's zero-JS-dependency convention.

- `dragstart` is cancelled (`e.preventDefault()`) when the originating target is inside an `<a>` or `<button>`, so clicking the thumbnail link, title, tag pills, or the remove button still works; the rest of the card (meta row, secondary-meta line, whitespace) is the effective drag handle.
- `dragover` reorders the DOM live using **index comparison**, not cursor Y-position-within-target-rect: if the dragged card's current index is before the hovered card's index, it's moved after the hovered card; otherwise moved before it. This is layout-agnostic and works correctly for the CSS grid (`auto-fill` columns) the queue uses — a midpoint-of-target-rect heuristic would only work for single-column lists.
- `dragend` reindexes the `.queue-position-badge` numbers from DOM order and POSTs the final 1-indexed position to `/videos/<id>/watch-later/reorder`, which calls the existing `reorder_watch_later` DB function.
- No optimistic-rollback handling on request failure — same trade-off already accepted elsewhere on this page (e.g. queue-remove).

### Template partials

| File | Purpose |
|---|---|
| `base.html` | Shared layout, nav (includes video/channel count; shows "Hidden (N)" link when hidden_count > 0) |
| `index.html` | Filter toolbar + Rediscover shelf + `{% include %}` of `_video_container.html` + `#video-card-menu` right-click context menu |
| `_video_container.html` | Swapped by HTMX; defines `#video-container` and renders flat grid or grouped sections, plus the `#rediscover-filter-state` OOB marker |
| `_video_card.html` | Single card; carries `data-video-id` for right-click hide |
| `hidden.html` | Hidden videos management page |

### Accessibility and Usability Notes

- Thumbnail `<img>` tags include `alt` text from the video title with `loading="lazy"`.
- No external fonts or icon libraries. No network dependencies for local use.
- Broken thumbnails fall back to a CSS placeholder `div`.

---

## CLI / Startup Interface

File: `crawler/cli.py`

### Main Crawler Command

```
Usage: python -m crawler.cli [OPTIONS]

Options:
  --bookmarks FILE                 Firefox bookmarks JSON file [required]
  --db FILE                        Path to the Airchivist SQLite database [required]
  --delay SECONDS                  Delay between yt-dlp fetches (default: 1)
  --force-refresh                  Re-fetch videos and channels even if already in DB
  --backfill-channels              Fetch the details of bookmarked channels that are missing some
  -h, --help                       Show this message and exit

Exit codes:
  0   Clean shutdown
  1   Bookmarks file not found
  2   Database file not found
```

The crawler now processes bookmarks in two phases:
1. **Video loop**: iterates bookmarks, fetches metadata for YouTube videos, updates the name and handle of a video's channel if it is bookmarked, and never adds one
2. **Channel loop** (new): iterates all unique bookmarks with `youtube_channel_url` property, fetches full channel metadata via `fetch_channel_metadata()`, upserts full channel records (idempotent — skips channels with non-null description unless `--force-refresh` is set)

`--backfill-channels` is separate: it re-fetches bookmarked channels whose description or picture is missing, one yt-dlp call each.

### Web Server Command

File: `webapp/cli.py`

```
Usage: python -m webapp.cli [OPTIONS]

Options:
  --db FILE     Path to the Airchivist SQLite database [required]
  --host HOST   Host to bind to (default: 127.0.0.1)
  --port PORT   Port to listen on (default: 5000)
  --debug       Enable Flask debug mode (auto-reload)
  --normalize-tags  Lowercase tag names, merging ones that differ only in case, and exit (one-time admin)
  --migrate-computed-tags [--apply]  Convert stored Tag links to computed Tags and exit (one-time; dry run without --apply)
  --review-tag-overlaps [--dry-run]  Merge or separate Tags whose name another Tag includes, one by one, and exit
  -h, --help    Show this message and exit

Exit codes:
  0   Clean shutdown
  1   Database file not found
  2   Port already in use
```

Example invocations:

```bash
python -m webapp.cli --db ~/airchivist.db
python -m webapp.cli --db ~/airchivist.db --port 8080 --debug
```

`main()` flow:
1. Parse args.
2. Check `--db` path exists; exit 1 with message if not.
3. Call `init_webapp_tables(db_path)` to create any missing webapp tables and apply column migrations.
4. Call `create_app(db_path)`.
5. Print `Airchivist running at http://<host>:<port>`.
6. Call `app.run(host, port, debug)`.

### Demo Data

`scripts/seed_demo_db.py` builds a standalone demo database (`--output <path>`, `--force` to
overwrite) from a hardcoded list of 44 real, public YouTube videos — real titles,
thumbnails, and view counts, no network calls, no crawler/yt-dlp dependency — plus a fully
fabricated personal-engagement layer on top (favorites, watch-later ordering, tag groups and
assignments, watch history/view counts). None of the engagement data reflects anyone's real
activity; it exists purely so the seeded database exercises every feature (rediscover shelf,
tag groups, watch-later reorder) out of the box.

`demo.sh` at the project root wraps this into a one-command path: seed `demo.db` if it
doesn't already exist, then run `airchivist-web --db demo.db --port 8080` (re-running it after
the first seed skips straight to starting the server). `demo.db` is explicitly gitignored
(`.gitignore`), so it's never committed — only `scripts/seed_demo_db.py` is.

---

## Implementation Phases

### Phase 0: Project Scaffolding

**Goal:** Flask application skeleton with working test client.

Steps:
1. Add `flask` to `requirements.txt`; vendor `htmx.min.js` into `static/`.
2. Create all `__init__.py` files and empty module stubs.
3. Create `base.html` with minimal HTML5 shell loading `htmx.min.js`.
4. Create `conftest.py` with `db_conn` and `client` fixtures (see below).

Verify: `pytest tests/webapp/` collects zero tests and the fixtures do not raise.

---

### Phase 1: Database Layer

**Goal:** Implement and test all `db.py` functions in isolation, including `record_visit`.

#### TDD Step 1.1 — Write failing tests

File: `tests/webapp/test_db.py`

The `db_conn` fixture provides an in-memory `sqlite3.Connection` pre-populated with 5 video rows across 3 channels and 2 tags.

Tests to write:

```
test_get_all_videos_returns_all_rows
test_get_all_videos_sorts_by_date_added_desc_by_default
test_get_all_videos_sort_by_personal_view_count_asc
test_get_all_videos_sort_by_yt_view_count_desc
test_get_all_videos_sort_by_title_asc
test_get_all_videos_filters_by_channel
test_get_all_videos_filters_by_tag
test_get_all_videos_filters_by_search_term_in_title
test_get_all_videos_filters_by_search_term_in_description
test_get_all_videos_invalid_sort_by_raises_value_error
test_get_all_videos_invalid_sort_dir_raises_value_error
test_get_video_by_id_returns_correct_row
test_get_video_by_id_returns_none_for_missing
test_get_all_tags_returns_with_video_count
test_get_stats_returns_correct_totals
test_record_visit_increments_personal_view_count
test_record_visit_updates_date_last_viewed
test_record_visit_called_twice_increments_to_two
test_record_visit_unknown_video_id_does_nothing
test_init_webapp_tables_creates_tag_keywords_table
test_init_webapp_tables_is_idempotent
```

Run `pytest tests/webapp/test_db.py` — fails with `ImportError`.

#### TDD Step 1.2 — Implement

File: `webapp/db.py`

Key decisions:
- `ALLOWED_SORT_COLUMNS` includes `personal_view_count` and `yt_view_count` (not a generic `view_count`).
- `search` filter: `LIKE '%' || ? || '%'` on both `title` and `description` joined with `OR`.
- `get_stats` returns `{'total_videos': N, 'total_channels': N, 'fetch_errors': N, 'pending': N}`.
- `record_visit(conn, video_id)`: single `UPDATE` statement; uses `datetime.utcnow().isoformat()` for `date_last_viewed`.
- `init_webapp_tables(db_path)` opens its own short-lived connection, creates `tag_keywords` with `CREATE TABLE IF NOT EXISTS`.

Run `pytest tests/webapp/test_db.py` — all pass.

---

### Phase 2: Keyword Matcher

**Goal:** Implement and test keyword-based video grouping.

#### TDD Step 2.1 — Write failing tests

File: `tests/webapp/test_keyword_matcher.py`

Tests to write:

```
test_find_matching_tags_returns_matching_tag_names
test_find_matching_tags_case_insensitive
test_find_matching_tags_matches_in_description
test_find_matching_tags_matches_in_title
test_find_matching_tags_returns_empty_for_no_match
test_find_matching_tags_returns_multiple_matching_tags
test_find_matching_tags_word_boundary_no_partial_match   # "guitar" must not match "aguitar"
test_group_videos_by_tags_produces_correct_structure
test_group_videos_by_tags_includes_untagged_group
test_group_videos_by_tags_video_appears_in_multiple_groups
```

Run `pytest tests/webapp/test_keyword_matcher.py` — fails with `ImportError`.

#### TDD Step 2.2 — Implement

File: `webapp/keyword_matcher.py`

```python
import re

def find_matching_tags(video: dict, tags_with_keywords: list[dict]) -> list[str]:
    text = f"{video.get('title', '')} {video.get('description', '')}".lower()
    matched = []
    for tag in tags_with_keywords:
        for kw in tag['keywords']:
            if re.search(r'\b' + re.escape(kw.lower()) + r'\b', text):
                matched.append(tag['name'])
                break
    return matched


def group_videos_by_tags(videos: list[dict],
                         tags_with_keywords: list[dict]) -> dict[str, list[dict]]:
    groups: dict[str, list[dict]] = {t['name']: [] for t in tags_with_keywords}
    groups['Untagged'] = []
    for video in videos:
        matching = find_matching_tags(video, tags_with_keywords)
        if matching:
            for tag_name in matching:
                groups[tag_name].append(video)
        else:
            groups['Untagged'].append(video)
    return groups
```

Run `pytest tests/webapp/test_keyword_matcher.py` — all pass.

---

### Phase 3: Jinja2 Template Filters

**Goal:** Format numbers and dates cleanly without logic in templates.

#### TDD Step 3.1 — Write failing tests

File: `tests/webapp/test_filters.py`

Tests to write:

```
test_format_view_count_thousands_separator
test_format_view_count_millions_suffix          # 1234567 -> "1.2M"
test_format_view_count_none_returns_dash
test_format_date_iso_to_human_readable          # "2024-01-15" -> "Jan 15, 2024"
test_format_date_none_returns_dash
test_format_date_invalid_returns_raw_string
test_format_duration_seconds_to_mm_ss
test_format_duration_hours_to_hh_mm_ss
test_format_duration_none_returns_dash
```

Run `pytest tests/webapp/test_filters.py` — fails with `ImportError`.

#### TDD Step 3.2 — Implement

File: `webapp/filters.py`

```python
from datetime import datetime

def format_view_count(value):
    if value is None:
        return '—'
    if value >= 1_000_000:
        return f'{value / 1_000_000:.1f}M'
    if value >= 1_000:
        return f'{value:,}'
    return str(value)

def format_date(value):
    if value is None:
        return '—'
    try:
        return datetime.strptime(str(value)[:10], '%Y-%m-%d').strftime('%b %d, %Y')
    except ValueError:
        return str(value)

def format_duration(seconds):
    if seconds is None:
        return '—'
    h, rem = divmod(int(seconds), 3600)
    m, s = divmod(rem, 60)
    if h:
        return f'{h}:{m:02d}:{s:02d}'
    return f'{m}:{s:02d}'
```

Run `pytest tests/webapp/test_filters.py` — all pass.

---

### Phase 4: Flask Routes

**Goal:** Implement all HTTP routes including the visit-tracking redirect.

#### TDD Step 4.1 — Write failing tests

File: `tests/webapp/test_routes.py`

Tests to write:

```
test_index_returns_200
test_index_renders_video_rows
test_index_sort_by_personal_view_count_asc
test_index_sort_by_yt_view_count_desc
test_index_sort_by_invalid_column_returns_400
test_index_filter_by_channel
test_index_filter_by_tag
test_index_search_filters_results
test_index_htmx_request_returns_partial_not_full_page
test_visit_redirects_to_youtube_url
test_visit_increments_personal_view_count
test_visit_updates_date_last_viewed
test_visit_second_click_increments_to_two
test_visit_unknown_video_id_returns_404
test_group_channel_returns_200
test_group_channel_groups_videos_correctly
test_group_keywords_returns_200
test_group_keywords_groups_by_tag
test_group_keywords_includes_untagged
test_tags_page_returns_200
test_create_tag_redirects_to_tags_page
test_create_tag_with_keywords_persists
test_delete_tag_removes_tag
test_add_video_tag_creates_association
test_remove_video_tag_removes_association
test_stats_endpoint_returns_json
test_missing_db_returns_500_with_message
```

For the HTMX partial test: send `HX-Request: true` header and assert the response body does NOT contain `<html>`.

For the visit tests: call `GET /visit/<video_id>`, assert 302 with `Location` pointing to the YouTube URL, then query the DB directly to assert `personal_view_count == 1` and `date_last_viewed` is set.

Run `pytest tests/webapp/test_routes.py` — fails.

#### TDD Step 4.2 — Implement

File: `webapp/routes.py`

Key decisions:
- `GET /visit/<video_id>`: looks up the video by ID; returns 404 if not found; calls `record_visit(g.db, video_id)`; returns `redirect(video['url'])` with `code=302`.
- `GET /` and `GET /videos` share query logic. `GET /videos` checks `request.headers.get('HX-Request')` and returns only the table/grid partial.
- Sort validation: `sort_by` not in `ALLOWED_SORT_COLUMNS` → return 400.
- Tag creation: receives `name` and `keywords` form fields; calls `db.create_tag()` and `db.set_tag_keywords()`; redirects to `/tags`.
- Tag deletion uses HTMX `hx-delete` with `hx-confirm` (HTML forms only support GET/POST).

Run `pytest tests/webapp/test_routes.py` — all pass.

---

### Phase 5: HTML Templates

**Goal:** Create all Jinja2 templates. Route tests verify string content; templates are also manually verified in the browser.

#### `base.html`

- Standard HTML5 boilerplate
- `<head>`: charset, viewport, `style.css`, HTMX `<script>`
- `<body>`: top nav linking Home, Group by Channel, Group by Keywords, Manage Tags
- `{% block content %}{% endblock %}`

#### `index.html`

- Extends `base.html`
- Filter bar: search input with HTMX debounce, channel select, tag select, view-toggle buttons
- `<div id="video-container">`: contains `_video_row.html` loop (table) or `_video_grid.html` loop (cards)
- Column headers: `<a href="/?sort_by=personal_view_count&sort_dir=desc">Times Watched ↓</a>` pattern; active sort column highlighted

#### `_video_row.html`

Single `<tr>`. Both the thumbnail and the title link to `/visit/{{ video.video_id }}`:

```html
<td>
  <a href="/visit/{{ video.video_id }}">
    <img src="{{ video.thumbnail_url }}" alt="{{ video.title }}"
         loading="lazy" width="120" onerror="this.style.display='none'">
  </a>
</td>
<td>
  <a href="/visit/{{ video.video_id }}">{{ video.title }}</a>
</td>
<td>{{ video.personal_view_count | view_count }}</td>
<td>{{ video.yt_view_count | view_count }}</td>
<td>{{ video.date_added | date }}</td>
<td>{{ video.date_last_viewed | date }}</td>
```

#### `_video_grid.html`

Responsive grid of `<article class="video-card">`. Thumbnail and title both link to `/visit/{{ video.video_id }}`. Shows times watched, YT views, and date added.

#### `style.css`

CSS custom properties for colors, spacing, font sizes. Key sections:

- `:root` variables
- Reset/base styles
- `.video-table`
- `.video-grid` with `grid-template-columns: repeat(auto-fill, minmax(280px, 1fr))`
- `.video-card`
- `.tag-pill` (colored badge)
- `.sort-active` (underline + arrow on active column header)
- `.htmx-indicator` spinner
- Responsive breakpoint at 768px

---

### Phase 6: CLI Entry Point

**Goal:** Wire the Flask app factory to `argparse` for startup.

#### TDD Step 6.1 — Write failing tests

File: `tests/webapp/test_cli.py`

Tests to write:

```
test_cli_exits_1_when_db_not_found
test_cli_creates_flask_app
test_cli_passes_db_path_to_app_config
```

For the last two: mock `app.run` so the test doesn't start a real server.

Run `pytest tests/webapp/test_cli.py` — fails.

#### TDD Step 6.2 — Implement

File: `webapp/cli.py`

```python
def main():
    parser = argparse.ArgumentParser(description='Airchivist Web Interface')
    parser.add_argument('--db', required=True, type=Path)
    parser.add_argument('--host', default='127.0.0.1')
    parser.add_argument('--port', type=int, default=5000)
    parser.add_argument('--debug', action='store_true')
    parser.add_argument('--normalize-tags', action='store_true',
                        help='Lowercase tag names, merging case duplicates, and exit')
    args = parser.parse_args()

    if not args.db.exists():
        print(f"Error: database not found: {args.db}", file=sys.stderr)
        sys.exit(1)

    if args.normalize_tags:
        merged, renamed = collapse_case_variants(open_conn(str(args.db)))
        print(f"Merged {merged} duplicate tags and lowercased {renamed} names.")
        return

    app = create_app(str(args.db))
    app.run(host=args.host, port=args.port, debug=args.debug)
```

Run `pytest tests/webapp/test_cli.py` — all pass.

---

### Phase 7: Integration and Browser Testing

**Goal:** End-to-end verification against a real database generated by the crawler.

Steps:
1. Run the crawler against a small sample bookmarks file to produce a populated `test.db`.
2. Start the web app: `python -m webapp.cli --db test.db --debug`.

Manual verification checklist:
- [ ] All videos appear on the main page with "Times Watched" starting at 0
- [ ] Clicking a thumbnail redirects to YouTube and increments Times Watched to 1
- [ ] Clicking the title redirects to YouTube and increments Times Watched to 2
- [ ] Date Last Viewed updates to current date after each click
- [ ] Sort by Times Watched asc and desc works correctly
- [ ] Sort by YT Views asc and desc works correctly
- [ ] Search filters update the list without full page reload (HTMX)
- [ ] Channel dropdown filters correctly
- [ ] Group by Channel shows correct accordion groupings
- [ ] Create a tag with keywords "guitar, tutorial, lesson"
- [ ] Group by Keywords shows matching videos under the tag
- [ ] Videos with no matching tag appear in "Untagged"
- [ ] Manually tag a video; association is persisted in the database
- [ ] Delete a tag; it disappears from video associations
- [ ] Thumbnails load lazily; broken thumbnails hide gracefully
- [ ] Re-running the crawler does not reset Times Watched or Date Last Viewed

---

## `conftest.py` Design

The snippet below shows the *shape* of the fixture, not its current text: the real
`tests/webapp/conftest.py` no longer carries a schema literal at all. It builds the
base tables from `crawler.datastore._SCHEMA` and then calls `init_webapp_tables`,
so the fixture and production can never disagree about the schema. It also exposes
an `app` fixture that `client` is built from, so a test needing a request context
does not construct its own app.

```python
import pytest
import sqlite3
from webapp.app import create_app

SCHEMA_SQL = """
    CREATE TABLE videos (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        video_id TEXT NOT NULL UNIQUE,
        url TEXT NOT NULL,
        title TEXT,
        description TEXT,
        channel_name TEXT,
        channel_id TEXT,
        yt_view_count INTEGER,
        personal_view_count INTEGER NOT NULL DEFAULT 0,
        duration_seconds INTEGER,
        thumbnail_url TEXT,
        date_added TEXT,
        date_last_viewed TEXT,
        date_published TEXT,
        fetch_status TEXT DEFAULT 'pending',
        fetch_error TEXT,
        last_fetched_at TEXT
    );
    CREATE TABLE tags (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL UNIQUE
    );
    CREATE TABLE video_tags (
        video_id_fk INTEGER NOT NULL REFERENCES videos(id) ON DELETE CASCADE,
        tag_id_fk   INTEGER NOT NULL REFERENCES tags(id)   ON DELETE CASCADE,
        PRIMARY KEY (video_id_fk, tag_id_fk)
    );
"""

SEED_SQL = """
    INSERT INTO videos (video_id, url, title, channel_name, yt_view_count,
                        personal_view_count, date_added, fetch_status)
    VALUES
        ('aaaaaaaaaa1', 'https://youtube.com/watch?v=aaaaaaaaaa1', 'Guitar Lesson 1',
         'GuitarChannel', 100000, 0, '2024-01-01', 'ok'),
        ('aaaaaaaaaa2', 'https://youtube.com/watch?v=aaaaaaaaaa2', 'Thai Food Recipe',
         'ThaiCooking', 200000, 3, '2024-02-01', 'ok'),
        ('aaaaaaaaaa3', 'https://youtube.com/watch?v=aaaaaaaaaa3', 'Advanced Chords',
         'GuitarChannel', 50000, 1, '2024-03-01', 'ok'),
        ('aaaaaaaaaa4', 'https://youtube.com/watch?v=aaaaaaaaaa4', 'Pad Thai Tutorial',
         'ThaiCooking', 300000, 0, '2024-04-01', 'ok'),
        ('aaaaaaaaaa5', 'https://youtube.com/watch?v=aaaaaaaaaa5', 'Random Video',
         'OtherChannel', 10000, 0, '2024-05-01', 'error');
"""

@pytest.fixture
def db_conn():
    conn = sqlite3.connect(':memory:')
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA_SQL + SEED_SQL)
    yield conn
    conn.close()

@pytest.fixture
def client(tmp_path):
    db_path = tmp_path / 'test.db'
    conn = sqlite3.connect(str(db_path))
    conn.executescript(SCHEMA_SQL + SEED_SQL)
    conn.close()
    app = create_app(str(db_path))
    app.config['TESTING'] = True
    with app.test_client() as c:
        yield c
```

---

## Error Handling Strategy

| Scenario | Handling |
|---|---|
| DB file not found at startup | `sys.exit(1)` with message to stderr |
| DB file deleted while running | `sqlite3.OperationalError` caught; 500 response with `error.html` |
| Invalid sort column in query param | `ValueError` from `db.get_all_videos`; route returns 400 |
| Invalid sort direction | Same as above |
| `/visit/<video_id>` for unknown ID | `get_video_by_id` returns `None`; route returns 404 |
| Video with no thumbnail | `onerror="this.style.display='none'"` on `<img>`; CSS placeholder via `background-color` |
| Empty database | Index renders zero-row table with "No bookmarks found. Run the crawler first." |
| Duplicate tag name on creation | `sqlite3.IntegrityError`; route returns 409 with HTMX-swappable error message |
| Port already in use | `OSError` from `app.run()` propagates; Python prints OS error; non-zero exit |
