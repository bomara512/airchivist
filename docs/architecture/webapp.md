# Airchivist Web Interface

How the web app works today and why. How it was first built is in git history.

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

| Path | What it holds |
|---|---|
| `webapp/app.py` | `create_app`, the application factory |
| `webapp/cli.py` | `airchivist-web`: options, one-time maintenance commands, starting the server |
| `webapp/routes.py` | Library, channels, queue and extension API routes |
| `webapp/tag_routes.py` | The tag page and card-menu routes (blueprint `tags`) |
| `webapp/api.py` | Decorators every extension-facing route goes through |
| `webapp/callers.py` | Which pages may call what; refuses other websites |
| `webapp/video_filters.py`, `webapp/pagination.py` | The library's filters, choices and sorts; page links |
| `webapp/filters.py` | Jinja2 filters and user-facing label strings |
| `webapp/llm_tagger.py` | The AI calls |
| `webapp/backup.py` | Backing up and restoring the library |
| `webapp/timeutil.py` | `as_utc()`, shared by `filters.py` and the DB layer |
| `webapp/db/` | Every SQL statement, by domain (below) |
| `webapp/templates/` | One template per page; names starting with `_` are partials |
| `webapp/static/` | `style.css`; `tags.js` (tag page), `menu.js` and `notice.js` (the ••• menu and the message with Undo, on every page), `cards.js` (what video and channel cards share), `video-cards.js` with `tag-panel.js`, `channels.js`, `tag-shared.js` (used by both), `filters.js` (the library's form), `channels.js`, `shelf.js` (Rediscover and Explore), `rediscover.js`; `htmx.min.js`, vendored so nothing loads from a CDN |

---

## Database Layer

`webapp/db/` is a package with domain-focused submodules. Each module contains pure functions — no class, no ORM — that accept a `sqlite3.Connection`. The connection is injected via Flask's `g` object, opened in `before_request` and closed in `teardown_appcontext`. Core submodules:

| File | Responsibility |
|---|---|
| `__init__.py` | Re-exports public API from all submodules |
| `connection.py` | What a connection needs before use: search and sorting functions |
| `videos.py` | Video CRUD, filtering, pagination, menu counts |
| `tags.py` | Tags and YouTube tags: create, delete, merge, hand edits, lookups |
| `tag_actions.py` | Every change the tag page makes, each with its undo |
| `tag_page.py` | What the tag page and card menus read |
| `tag_suggestions.py` | The AI's stored answers |
| `errors.py` | `TagActionError`, whose message is shown to the user |
| `groups.py` | Tag group CRUD and membership |
| `aliases.py` | Includes (`tag_aliases` rows): add, find |
| `tag_migration.py` | One-off conversion to computed Tags and the overlap review; run only by the CLI |
| `channels.py` | Channel lookup, listing and changes |
| `channel_explore.py` | Which channels Explore shows |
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

### Notes on particular functions

Signatures are in the code; these are the points it doesn't make obvious.

- `delete_tag` stops a row being a Tag and never deletes it, because the same row is also a YouTube tag.
- `add_video_tag` and `remove_video_tag` record hand edits. `link_youtube_tag` records a YouTube tag.
- `video_changes.py` holds what the user does to a video. `change_video(conn, id, change)` makes one change in
  one transaction and returns what it altered; `put_back` restores exactly that, which is how Undo works.
  Lists may have changed in between: a place past the end goes last, a video already back isn't added twice,
  and a newer Rediscover set is left alone. The extension's routes use the same code, so archiving takes a
  video out of Watch Later and Rediscover wherever it is done.
- Watch Later is always saved whole, so its positions are 1 to n whatever was stored before.
- "Not opened" means `personal_view_count = 0` everywhere. Until 2026-12-29 a video could also be marked
  watched by hand, in `is_watched`. That column is left in place but nothing reads it.
- `init_webapp_tables` renames old columns (`is_favourite`, `is_starred`, both now `is_favorite`) before adding
  missing ones, so that a renamed column counts as present. It checks for the old column rather than
  trying the rename and ignoring errors, which could hide a real failure and lose every favorite.
- `collapse_case_variants` runs only through `--normalize-tags`, never at startup.
- `FetchStatus` and `MatchType` are StrEnums in `crawler/models.py`.

`get_all_videos`, `count_videos` and `count_choices` all take a `VideoListFilters` (`webapp/video_filters.py`), and
`_conditions` turns it into one SQL condition per filter. Two are always there:

- Archived videos are never listed. The Archived page has its own query, without an availability condition, because an
  archived video should stay visible there even if it can no longer be watched.
- Availability is "can be watched" unless another is chosen, which *replaces* it. Added to it, the two would never both
  be true, and the filter would quietly find nothing. "Unavailable, any reason" also covers a video whose status was
  never written: `NULL != 'ok'` isn't true in SQL, so it would otherwise be in neither list.

**`count_choices`** says how many videos each choice in the filter panel would leave. It goes once over what the search
finds, asking of each video which filters it passes and which choices fit it, because searching is the slow part. A
video that fails exactly one filter still counts among that filter's own choices. The main test compares every count
with `count_videos` after making that choice.

**Sorts** are `SORTS`, each a label and its SQL. Every order ends with the newest row first, so equal videos always fall
the same way. Missing dates and titles come last in both directions. Titles and channel names compare without regard to
capitals in any alphabet, through the `words` collation in `webapp/db/connection.py`; SQLite's own knows only English.

The `search` filter matches against three sources, all using word-prefix regex (`\bterm`, case-insensitive):
1. `v.title`
2. `v.description`
3. The video's YouTube tags (`video_tags`) and its Tags (`video_tag_computed`)

So searching a tag name surfaces every video carrying that tag even if the word appears in no title or description. A fourth source — per-tag keywords, via a `tag_keywords` table — was removed on 2026-09-25: the table's only UI had been deleted, so nothing could write a row and the join could never match. Matching is word-prefix — "prik" will not match "pa**prik**a" (mid-word) but will match "prikling". This requires a Python `regexp` function registered on each SQLite connection by `prepare_connection` in `webapp/db/connection.py`, which the app and the tests both use.

`record_visit` adds 1 to `personal_view_count`, dates `date_last_viewed` and takes the video out of Rediscover.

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
| `handle` | Its `@handle`, normalized (see `docs/architecture/crawler.md`) |
| `date_added` | When the user found it (`YYYY-MM-DD`): the bookmark's own date on import, else the day it was added |
| `is_favorite` | As for videos. Never in Explore. Called `is_starred` for a day; renamed at startup |
| `is_hidden`, `date_hidden` | Archived, as for videos |
| `date_last_opened` | Last opened from Airchivist |
| `explore_since`, `date_last_explored` | When it joined the current set, and when it last left them |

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
Explore included. Search and two buttons, "Favorites" and "Has saved videos", narrow the list; while any is on, Explore is
collapsed, as Rediscover is, and a click on its name opens it. The buttons' `aria-pressed` is the only record of
them being on, and `channels.js` adds them to the request.

- `get_channels_page(conn, *, sort_by, sort_dir, search=None, has_videos=False, favorites_only=False, archived=False, offset=0, page_size=100)`
  and `count_channels` share `_channel_filters`. `video_count` counts what the library would list
  (not archived, fetched `ok`), so the number matches the list its link opens. The link filters by
  `videos_channel_name`, a name found on the saved videos. The library's channel filter matches videos
  with that name plus all others from the same channel, because a renamed channel has both names on its
  videos until a refresh reaches them. Two channels sharing one name still share that list.
- **Load more pages by offset**, the number of cards already in the list, not by page number.
  Archiving takes cards out, and page 2 would then skip as many channels. So does unfavoriting in the Favorites list.
- A name or picture links to `GET /channels/<id>/visit`, which records the date and redirects to YouTube.
- `_channel_card.html` is every channel's card, laid out and behaving like a video's (see "Video cards"): the same
  ••• menu, messages and Undo. `place` is `list`, `favorites`, `explore` or `archived`. It says when the channel was
  saved, then its saved videos and subscribers, then two lines of description. A channel has no wide picture, so the
  round one sits on a blurred copy of itself. Stored picture addresses ask for the original size, often several
  hundred KB; `card_picture` asks for 300 px.
- After a change, `channels.js` asks for only what is above the list (`?part=top`: the count and `#channel-top`), so
  the list keeps its loaded pages and scroll position. It is one request in turn with the others. If the keyboard was
  on an Explore card, it stays there, or goes to the card now in that place.
- Unlike a video on Rediscover, a favorited channel leaves Explore, which is for channels the user hasn't dealt with.
- `POST /channels/<id>/put-back` undoes "Not now" and a restore: `{"was": …}` holds the dates to set again, so the
  channel returns to its place in Explore, or keeps the day it was archived. Undoing an archive or a favorite is
  the opposite request.

**Archived** is two pages, `/hidden` and `/channels/archived`, joined by `_archived_tabs.html`. Each card has Restore,
and "Delete permanently" in its menu, which asks first and can't be undone.

HTML responses send `Vary: HX-Request`, because htmx fetches fragments from pages' own addresses and Back
could otherwise show a bare fragment from the browser's cache.

**Explore** (`webapp/db/channel_explore.py`) puts 20 channels forward and waits.
- 20 because Rediscover shows that many. It was six until 2026-12-28, chosen for a first design in which every
  card was on the page at once; on a shelf, more take no more room.
- It is a shelf like Rediscover (see "Shelves"). Its cards' menu adds "Not now, show another".
  `POST /channels/<id>/explore/remove` sends the channel to the back of the queue and returns its dates for Undo. Put
  back with its old date, it takes its old place, and the newcomer leaves without counting as shown.
- `reloadTop` replaces the shelf, and restarts it as it was: open or closed, at the same card.
- Channel pictures carry `referrerpolicy="no-referrer"`: Google answers 429 when asked by a localhost page.
- Favoriting or archiving one brings the next; an opened one stays, marked, until the next full page
  load (an htmx request is not a visit). Refresh replaces them all.
- Next comes the channel gone longest without being shown or opened, never-seen ones first, and among
  equals those without saved videos, then at random. So all get a turn before any repeats.
- It writes only when something changes (with too few channels to fill the shelf, nothing does), in a `BEGIN IMMEDIATE` transaction: two pages loading at once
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

## Tags

### How It Works

1. **Tag definitions**: A tag has a name (e.g., "guitar tutorials") and a list of YouTube tags it includes. Tags are stored in the `tags` table shared with the crawler.

2. **Matching by name**: the library's search matches a term against `tags.name` (alongside title and description) with a word-prefix regex, so a tag's name makes every video carrying it findable. Two earlier attempts at a richer keyword layer are both gone: a standalone `keyword_matcher` module that *grouped* videos by keyword (deleted 2026-09-24, no callers, superseded by includes + LLM suggestions), and a `tag_keywords` table that fed *search* (deleted 2026-09-25 — its editing UI had been removed, leaving no way to write a row, so the search join could never match). Includes now carry the "several spellings mean one tag" job those were reaching for.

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
- **Tags on one video**: Edit tags in a card's menu; see "Video cards" below.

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

`webapp/app.py` exports `create_app(db_path, host="localhost")`. It runs `init_webapp_tables`, opens one
connection per request in `g.db` (foreign keys on, `regexp` registered) and closes it at the end.
`refuse_other_websites` is registered before the connection is opened. Context processors give every
template the header's counts, the Watch Later IDs and the Tag names.


`sqlite3.Row` as the row factory lets templates access columns by name without converting to dicts.

---

## Routes

Routes are defined in `webapp/routes.py` (blueprint `bp`, below) and `webapp/tag_routes.py` (blueprint `tags`, listed under "Tag page"). The latter answers everything about Tags, including a video card's Edit tags panel.

| Method | Path | Description |
|---|---|---|
| GET | `/` | Main view: card grid with filter controls; returns `_video_container.html` partial when `HX-Request` header is present |
| GET | `/visit/<video_id>` | Record a view, redirect to YouTube URL |
| POST | `/videos/<id>/change` | `{"change": …}`, a `VideoChange`: favorite, queue, archive, take off Rediscover, or the opposite. Returns `{"was": …}`, `{}` inside if it was already so |
| POST | `/videos/<id>/put-back` | `{"was": …}` as `change` returned it; 204 |
| POST | `/videos/<id>/unhide` | Restore an archived video, for the extension (204); the pages use `change` |
| POST | `/videos/<id>/delete` | Hard delete; `video_tags` rows cascade; answers as `unhide` does |
| GET | `/hidden` | Archived videos |
| POST | `/rediscover-shelf/refresh` | A new Rediscover shelf |
| GET | `/install` | The bookmarklet |
| POST | `/api/add` | CORS. `{url}` → fetches and saves a video |
| POST | `/api/status/batch` | CORS. `{ids}`, at most 50 → `{id: exists\|hidden\|not_found}` |
| POST | `/api/favorite/{add,remove,status}` | CORS. `{url}`; `status` → `{is_favorite: bool}` |
| GET | `/channels…`, `/api/channel/…` | See "Channels" |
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

**A Tag's own actions** (Rename, Merge into…, Move to group…, Delete Tag) are in the ••• menu beside its name. Renaming, merging and deleting can't be undone, so each asks in a dialog that says what will change. Undo here is the page's own rather than `say`'s, because the U key shares it.

**In the browser**: rows leave the list at once and the server's real state replaces the lists afterwards. Writes are sent one at a time in order, and nothing is reloaded while one is waiting, so fast repeated keys can't act on a row twice or bring back a stale list. 80 rows are drawn at first; Select all covers all of them. Everything done by dragging also has a button. Wording: a Tag *includes* YouTube tags, a video *has* a Tag, and a YouTube tag is *added to* or *moved between* Tags. Nothing "gives" a Tag; the user found that word unclear. Single keys do nothing while typing, with a dialog open, or when held down. Tags on the left are links, because Firefox may drag a button only by its text.

### Edit tags

`tag-panel.js` opens from a video card's menu or its "+N". It lists the video's Tags, each a link to the library filtered by it, with why it is there, those removed by hand with Put back (the same request as adding, so it returns even where no include covers the video now), and a box to add one. `/videos/<id>/tags/add` answers 409 for an unknown name unless told to create it, so a typo can't make a Tag. Each change returns the card's new pills, put into every copy of that card on the page.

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

### Page frame, colors and type

`base.html` gives every page a left menu, one `<h1>` (the `heading` block, which the page title reuses) and a skip link. Below 800 pixels the menu sits on top. The Tags page hides its `<h1>` visually, because its columns carry their own headings, which are `<h2>`.

- **Counts in the menu** come from `get_counts` (the Tags page sets its own from the data it holds): each is what its page lists, so a favorite that can't be watched isn't counted. After a change, `refreshCounts()` in `page.js` asks `GET /counts` for them. A failure there is silent, since the next page load corrects it.
- **Colors** are tokens in `:root`, each written once as `light-dark(light, dark)`. The theme select sets `data-theme` on `<html>`, which only changes `color-scheme`. "System" removes it. A small script in `<head>` applies the stored choice before anything is drawn, so a dark page doesn't flash white.
- **Blue** (`--accent`) is for selections, links and the main button; **red** (`--danger`) only for deleting. `--panel` is behind Rediscover and Explore.
- `tests/webapp/test_style.py` fails on text with contrast under 4.5 to 1 in either theme, on a literal color, font size or weight outside `:root`, and on an unused or missing token. A deliberate literal ends in `/* fixed: <reason> */`: badges on pictures, and characters used as icons.
- **Deleting** asks first in a native `<dialog>`, which keeps the keyboard inside, closes on Escape and returns focus by itself.

### Tag Pill Consistency

`.tag-pill`, on video cards, is the only pill: `--accent-soft`, `--accent`, `--font-size-sm`. The tag page lists rows instead of pills, because each needs a checkbox, a count and an action.

### Video cards

`_video_card.html` is every video's card. `place` says where it is: `list`, `favorites`, `rediscover`, `watch_later` or `archived`. It shows the picture, title, channel, one line of facts, the first Tag and "+N" for the rest.

- **Browsing shows no actions.** The user found icons on or beside the pictures too busy, and didn't need to see what is a favorite while browsing. Everything is in the ••• menu, shown when the card is pointed at or focused, and always on a touch screen. A right-click opens the same menu.
- **The line of facts** is `card_stats` in `webapp/filters.py`: when the video was saved and whether it was opened, unless the place or the sort makes something else matter ("Queued 3 days ago", "1.2M views").
- **Every change can be undone** for 6 seconds, longer while the message is pointed at. Changes are sent one at a time, in order. Favorites and Watch Later are marked before the answer comes, so a quick second click asks for the opposite; a failure sets them back.
- **A card leaves** only a list it no longer belongs to. `takeOut` in `cards.js`, shared with channels, removes it, moves the keyboard to the next card, and returns how to put it back. If the list was replaced meanwhile, Undo asks for it again. Favoriting removes nothing: until 2026-12-29 it also marked the video watched and took it out of Rediscover or Watch Later.
- The channel's name shows its videos in the library. Its YouTube page is in the menu.
- The picture repeats the title's link, so the keyboard and screen readers skip it.
- **Every query that feeds a card must select `is_favorite` and `fetch_status`.** A missing column is silently false in a template, so the menu or the badge would be wrong with no error.

**Availability badge** (`.status-badge`): rendered in the thumbnail's bottom-left corner whenever the card's *own* `video.fetch_status` is set and is not `'ok'` — a property of the row, not of the active filter, so a dead video is recognizable wherever it appears (filtered to alone, mixed into a grouped or sorted view, on the Archived page, in the Watch Later queue, or on the Rediscover shelf) and not only when `?fetch_status=` is set. **Every query that feeds a card must select `fetch_status`.** The guard is a truthiness check, so a query that omits the column hands Jinja an `Undefined`, which is falsy, and the badge silently does not render — no error anywhere. `get_watch_later_queue` and `get_current_rediscover_shelf` select explicit column lists and both omitted it until 2026-09-26, which meant the two surfaces that say "watch this next" were the two that never showed the badge; the shelf persists 7 days, so the app would actively recommend a video a refresh had already found dead. `get_hidden_videos` and `_build_where`'s queries select `v.*` and were unaffected. Four labels: `deleted` → "Deleted", `private` → "Private", `pending` → "Not checked yet", anything else → "Unavailable" (the `else` branch deliberately catches `error` *and* any future status the crawler adds, so a new value degrades to a generic badge rather than no badge). `pending` gets its own branch because it means *nobody has looked yet* — rendering it as "Unavailable" claimed something the app does not know, and was indistinguishable from a real fetch failure. The status is also emitted as a modifier class (`.status-badge--deleted`) so each gets its own color. Bottom-left is the one free thumbnail corner: `.duration-overlay` is bottom right and `.queue-position-badge` top left, so the three never overlap; the badge is `pointer-events: none` so it cannot swallow a click meant for the thumbnail link beneath it.

The four background/foreground pairs are **literal hex values, not design tokens**, and a comment in `style.css` says so. This is the explicit exception in `CLAUDE.md`'s design-token rule for "a status badge's own background+foreground pair": a "Deleted" badge has to read as a warning in *both* the dark and light themes, so its colors must be intentionally theme-invariant — routing them through `:root` variables with per-theme overrides would let them flip and defeat the point. Font size and weight still use `var(--font-size-xs)` / `var(--font-weight-semibold)` like every other overlay.

### Main View (`index.html`)

**Search, filters and sort** are one form. A change is sent at once, 300 ms after the last key when typing, and there is no
Apply button. Each choice in the panel shows how many videos it would leave; one that would leave none can't be chosen,
unless it already is. The address leaves out whatever isn't in use, so it can be bookmarked and shared.

- Closest existing part: the Channels page's form. Different: the panel, because the library has more filters than fit
  in a row, and labels for the ones that are on, because a closed panel would hide them.
- **An answer replaces the list and three small parts beside it** (`_filter_line.html`): the count, the labels and
  `#filter-state`, which holds the counts for `filters.js`. The form itself stays, so the control in use keeps the
  keyboard. The count's element also stays, or screen readers wouldn't read out the new number.
- `filters.js` never sets the controls from an answer, only when the page loads: you may have typed more since asking.
- **Back reloads the page** (`historyCacheSize: 0` in `base.html`). htmx's saved copy of a page brings its controls back
  as they were first drawn, not as they were left, and would show a list the filters don't describe. The cost is that
  videos added with "Load more" have to be loaded again.
- "Clear all" also clears the search, and keeps the sort, the grouping and Favorites. It is a link, so it works in a new
  tab.
- "8 of 40 videos" compares with everything of the same availability: 12 deleted videos aren't "12 of 40" watchable ones.
- Archiving or undoing asks for the small parts again (`?part=filters`), so the count stays right.
- A sort or a filter choice that doesn't exist is a 400. Addresses from before 2026-12-29 (`sort_by`, `watch_status`)
  open the library with those parts ignored.

**Favorites** is the same page at `/?favorites=1`, without Rediscover. Following a tag or channel from it opens the library.

**Grouping**: The Group select offers None, Channel and Tag. Both grouped modes use Prev/Next pagination (not Load more).

- **By channel**: `get_all_videos` puts the channel's name first in the ORDER BY so all same-channel videos are adjacent. The route partitions the page of videos by `channel_name` in Python. Each video belongs to exactly one channel, so groups are clean.
- **By tag**: groups are built in Python from the `tags` field on each video (already limited to canonical tags). A video with multiple canonical tags appears in each relevant section. Groups are sorted alphabetically; videos with no canonical tags appear last in an "Untagged" section. SQL ORDER BY is not modified for tag grouping since one video can belong to many groups.

Both modes produce a list of `{"tag": {"name": label}, "videos": [...]}` dicts consumed by the same `_video_container.html` partial. Pagination is applied at the video level before grouping, so a group may span pages if the library is large. Both live in `group_videos(videos, group)` in `webapp/video_filters.py`, not in the route.

**What Rediscover picks** (`_pick_rediscover`): 20 at random from the videos neither saved nor opened for six months and not in
Watch Later. With too few, the rest come at random from the 40 others left alone longest, so "get new ones now" brings some
in a small library too. Strictly the longest first was rejected, because it would show the same 20 again and again. Taking
turns, as Explore does, was too: it needs a column, and repeats are rare among thousands of videos. A missing date counts as long ago.

**Rediscover shelf copy**: `shelf_expires_label(expires_at)` in `webapp/filters.py` is the
"New picks in …" value. `get_current_rediscover_shelf` returns data only.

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

**Shelves**: Rediscover and Explore share a frame (`_shelf.html`) and a script (`shelf.js`). `rediscover.js` and
`channels.js` say when each changes.

- The arrows slide a full set over one second, round and round. The last set is a full one, so with 11 cards and 4
  showing it goes 1–4, 5–8, 8–11. With reduced motion set on the computer, it changes without sliding.
- Every card is on the page once. Going round, the next set is moved past the end for the slide and back afterwards.
  Copies of the end cards, used until 2026-12-29, had to be told apart everywhere. With fewer cards than two full sets
  there is nothing to spare, so it slides back to the start instead.
- A quick second click finishes the first slide and moves on. Cards out of view are `inert`, so the keyboard and screen
  readers skip them.
- It shows as many cards as the video grid below has columns, and its panel reaches past the page's column by its own
  padding, so the two line up. The numbers in `shelf.js` and `.card-grid` must match.
- The heading opens and closes it, remembered in the browser for each shelf. Filtering or searching closes it until
  cleared; opening it meanwhile is a look, and isn't remembered. Sorting and grouping don't close it.
- New picks come as a whole panel, because the days left change too.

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

- **Flat view**: "Load more" adds the next videos and a new button (`_load_more.html`). It sends the ids of the videos already on the page, in a header because there can be thousands. A page number or a count would skip some: archiving takes a card out of the list, and a video opened from "Not opened" stays on the page but no longer belongs to the list.
- **Grouped view**: standard Prev/Next links that swap the entire `#video-container`.

**Filter state**: `webapp/video_filters.py` owns the filters, their choices (`CHOICES`, each with its label and SQL) and
the sorts. The panel, the labels, the counts and the queries are all made from these, so a new choice is one line.

- The paginated routes (`/`, `/hidden`, `/channels/archived`) share `webapp/pagination.py`:
  `requested_page(args)` coerces a junk `?page=` to 1, and
  `pagination_context(endpoint, requested_page=, total=, page_size=)` returns the
  `page`/`total_pages`/`total`/`prev_url`/`next_url` template variables in one dict.
  It strips `page` and `append` from the current query args before building each URL,
  so `append=1` never accumulates. Each route had its own copy of this block until
  2026-09-25, and `/hidden`'s copy stripped only `page` — its Prev/Next links carried
  `append=1` and fetched a bare fragment.
- `/channels/archived` clamps the page before querying; `/` (grouped) and `/hidden` query with the raw page
  and clamp only for display, so an out-of-range page there renders an empty list labeled page 1.
  `/channels` has no pages: see "The Channels page".
- Filter changes still reset to page 1 (page is not a form field).

### Watch Later order

A card can be dragged from anywhere on it, picture included, with the browser's own drag and drop. Move to top, Move up and Move down in its menu do the same by keyboard. The list reorders while dragging by comparing positions rather than where the pointer is on a card, which works in a grid as well as a column. The new position is sent on dropping; if that fails the card goes back.

### Template partials

| File | Purpose |
|---|---|
| `base.html` | Shared layout, nav (includes video/channel count; shows an "Archived" link when anything is) |
| `_shelf.html`, `_rediscover.html` | A shelf's frame; Rediscover in it |
| `index.html` | The library and Favorites: search, filter panel, Rediscover, and the list |
| `_video_container.html` | The list, flat or grouped; what a filter change replaces |
| `_filter_line.html` | The count, the labels of what's on, and `#filter-state` |
| `_video_card.html` | Every video's card; see "Video cards" |
| `hidden.html` | Archived videos: Restore and Delete permanently |
| `channels.html`, `channels-archived.html` | The Channels page and its archive; `_channel_card.html` is every channel's card |
| `tags.html` | Shell of the tag page; `tags.js` draws it |
| `watch-later.html`, `install.html` | The queue; the bookmarklet |

### Accessibility and Usability Notes

- A video's picture has empty `alt` text, because the title beside it says the same.
- No external fonts or icon libraries. No network dependencies for local use.
- Broken thumbnails fall back to a CSS placeholder `div`.

---

## CLI / Startup Interface

The crawler's commands are in `docs/architecture/crawler.md`.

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
  --backup [FOLDER]  Save a dated, checked copy and exit (default: `backups`, beside the library)
  --restore FILE  Replace the library with a backup and exit; asks first and keeps the old one
  -h, --help    Show this message and exit

Exit codes:
  0   Clean shutdown
  1   Database file not found, or a backup or restore that couldn't be done
  2   Options that don't go together
```

Example invocations:

```bash
python -m webapp.cli --db ~/airchivist.db
python -m webapp.cli --db ~/airchivist.db --port 8080 --debug
```

### Backup and restore

`webapp/backup.py`. Both directions use SQLite's backup API, never a file copy:

- A copied file would miss changes still in the `-wal` file. A library swapped for another file could be
  read together with the old one's `-wal`.
- Restoring is one write transaction on the existing file, so an open web app sees the old library or the
  restored one, never a mix. That is why it needn't be stopped.
- Python's `backup()` waits for a busy database forever, so the progress callback gives up after 10 seconds.
- A copy is switched out of WAL mode, which makes it a single file, and gets a full `integrity_check`. One that
  fails is deleted.
- Restoring checks the backup, asks, saves the current library as `…-before-restore.db`, and then runs
  `init_webapp_tables`, because an older backup may lack newer tables. A current library too damaged to copy is
  moved to `…-damaged.db` instead.
- Nothing prunes old backups: deleting the user's only good copy would be worse than using the space.

### Demo Data

`scripts/seed_demo_db.py` builds a standalone demo database (`--output <path>`, `--force` to
overwrite) from a hardcoded list of 44 real, public YouTube videos — real titles,
thumbnails, and view counts, no network calls, no crawler/yt-dlp dependency — plus a fully
fabricated personal-engagement layer on top (favorites, watch-later ordering, tag groups and
assignments, watch history/view counts). None of the engagement data reflects anyone's real
activity; it exists purely so the seeded database exercises every feature (rediscover shelf,
tag groups, watch-later reorder) out of the box.

Sample Tags include YouTube tags, as real ones do, so the tag page has something to show.

`scripts/update_readme.py` photographs this library with Playwright and rebuilds the README's Features section from
`docs/showcase.toml`. It seeds Python's random numbers so Rediscover picks the same videos each run, and saves nothing
unless every page and image loaded. It isn't run on GitHub, because a person should look at the pictures first.

With `--review FOLDER` it instead saves every page in both themes at two widths, and `check_page` lists text under 4.5 to 1
contrast, controls without a name, targets under 24 pixels, and sideways scrolling. It fails if it finds any, except sideways
scrolling at phone width. Links within a sentence are exempt from the size rule. A `data-hit` attribute marks an area whose
clicks a script passes on to the control inside it, so the whole area counts as the target.

`demo.sh` at the project root wraps this into a one-command path: seed `demo.db` if it
doesn't already exist, then run `airchivist-web --db demo.db --port 8080` (re-running it after
the first seed skips straight to starting the server). `demo.db` is explicitly gitignored
(`.gitignore`), so it's never committed — only `scripts/seed_demo_db.py` is.

---

## Tests

- `tests/webapp/conftest.py` holds no schema of its own. It builds the base tables from
  `crawler.datastore._SCHEMA` and calls `init_webapp_tables`, so tests and the app can't disagree.
- `client` is a browser on one of Airchivist's own pages: it sends a localhost `Origin`.
- What every `/api/` route owes the extension (preflight, CORS headers, 400 for a wrong address, 404 for
  an unknown video or channel) is tested once, over the live list of routes, in
  `test_api.py::TestEveryApiRoute`. A new route is covered without writing anything.
- `tests/conftest.py` fails any Python test that looks up a host name.

---

## Error Handling Strategy

| Scenario | Handling |
|---|---|
| DB file not found at startup | `sys.exit(1)` with message to stderr |
| A sort or filter choice that doesn't exist | 400 |
| Unknown video or channel | 404, before anything is written |
| Page number that isn't a number, or is absurdly large | Treated as 1, or an empty list; never a 500 |
| Tag action that can't be done | `TagActionError`; 409 with a message for the user |
| AI unavailable or its answer unusable | `LLMError`; 502 with fixed wording |
| Video with no thumbnail | A placeholder |
| Nothing to list | A sentence saying why, with "Clear all" when filters are the reason |
