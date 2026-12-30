# Airchivist TODO

## High priority

- ~~Back up the library with one command~~ — `airchivist-web --backup` and `--restore`, 2026-12-28

- ~~Watch Later queue — ordered list of videos to watch next, browse on dedicated page, add from main list or rediscover shelf~~
- ~~"Watched" toggle — mark a video as fully watched without clicking through to YouTube~~ — removed 2026-12-29: a video is opened or it isn't
- ~~"Unwatched only" filter (is_watched = 0)~~
- ~~Sort by unwatched first~~
- ~~Date range filter (e.g. added in the last 30 days)~~
- ~~Duration filter (short < 5 min, medium, long > 20 min)~~
- ~~Auto-schedule the crawler (launchd / cron)~~ — decided against on 2026-12-09: the refresh is a manual command (see `docs/architecture/crawler.md`, "Running it: manual only, by decision")
- ~~Way to refresh YouTube metadata (e.g. view count) for existing videos~~

## Discovery

- [ ] Surface old content — random video button (related to rediscover shelf)
- [ ] "More like this" button on video cards
- ~~Rediscover shelf — least recently viewed videos, 20 random from pool, sticky for 7 days, manually refreshable~~
- [ ] "Continue watching" section — videos started but not finished (requires progress tracking)
- ~~Minimize the Rediscover panel when the main list is filtered~~
- [ ] Per-channel Rediscover shelf — when filtered to a single channel (e.g. arrived via the channels listing), surface that channel's own rediscover pool instead of just collapsing the shelf. *(Future, brainstorm-only: a per-channel Rediscover shelf mirroring the global rediscover feature — not scoped yet.)*
- [ ] Rediscover doesn't favor forgotten videos — `generate_rediscover_shelf` sorts never-opened, then longest-unopened, videos first, but then picks 20 at random from the whole list, so the order has no effect. The README's "Twenty videos you haven't watched in a while" (`docs/showcase.toml`) is untrue until this is fixed
- [ ] Rediscover shelf expiry label reads one day low — `shelf_expires_label` truncates instead of rounding, so a shelf generated with 7 days to run shows "6 days" for its whole first day. Cosmetic; fixing it is a user-visible change so it was left alone during the 2026-09-25 refactor and pinned by `test_truncates_rather_than_rounding` in `tests/webapp/test_filters.py`.

## Organization

- [ ] Look into the tags on video cards — the tag that shows filters the library when clicked, but the ones behind "+2" only open the panel for editing tags, so there is no way to filter by them. *(Asked 2026-12-29)*
- ~~Unify video card UI and functionality — single `_video_card.html` used across main list, rediscover shelf, and watch-later page~~
- ~~Drag-to-reorder watch-later queue (DB function `reorder_watch_later` exists; needs a JS drag library wired up)~~
- ~~Extension: toggle watch-later membership at any time (not just on initial add) — button should add if absent, remove if already queued~~
- ~~Extension: mark a video as favorite (★) at capture time — so a standout video can be starred the moment it's added to Airchivist, not just later from the web UI~~
- ~~Extension: toggle favorite status on a video already in Airchivist (not just at capture time) — mirrors how the watch-later toggle grew from add-time-only to anytime~~
- [ ] Rediscover shelf countdown timer — currently shows static "expires in X days" at page load; could refresh periodically
- [ ] Notes field per video — freeform text to add while watching
- [ ] Playlists / collections — group videos manually beyond tags
- [ ] Bulk tag assignment — select multiple videos and tag them at once
- ~~Manually add a tag to a single existing video — direct affordance (e.g. from the main list/card), for videos that arrived with thin/noise-only metadata and never got a canonical tag~~
- ~~Archive button — hide videos from main view without deleting them (Hide does this)~~
- ~~Tag distillation — consolidate many similar tags into a single canonical concept for cleaner search and grouping~~
- ~~Decide the fate of tag keywords — resolved 2026-09-25 by removing it: the table was structurally unfillable (0 rows in both real databases, its only writer callerless since its UI was deleted), so the three accessors, the dead search join, `delete_tag`'s no-op cleanup and the table itself are gone, with a guarded one-time `DROP TABLE` for existing databases~~
- ~~Show ungrouped canonical tags on the /tags page — canonical tags not assigned to any tag group are currently invisible unless you use Auto-assign~~ (done 2026-12-24: they are listed under Ungrouped)
- ~~Creator pages support: bookmark, browse, favorite, archive and explore YouTube channels~~ (done 2026-12-28)
- [ ] Refresh channel details from YouTube (name, subscribers, description, picture) — the regular refresh covers videos only, so a channel keeps the details it had when it was added
- ~~Favorite channels work like favorite videos, with a filter instead of a Starred section~~ (done 2026-12-28)
- [ ] Tags on channels — left out on purpose on 2026-12-28; favorites, Explore and archiving may be enough

## Metadata / Quality of life

- [ ] Find duplicates — detect and surface videos that appear more than once in the library
- ~~Detect and flag dead videos (deleted/private) with a badge rather than silently hiding them~~
- ~~Rating system for videos — favorite toggle (★) on video cards with filter~~
- [ ] Import from YouTube Watch Later playlist or a public playlist URL
- ~~Fix font consistency — audit typography across pages/components and unify to a single consistent font system~~
- ~~Dark/light mode toggle — theme switcher for the web UI, ideally following OS preference by default~~

---

## Tech debt

Items identified in the 2026-06-07 architectural review. Completed items are struck through.

### Done
- ~~Fix test schema drift — conftest hardcoded schema diverged from real schema~~
- ~~Coverage config only measured crawler (92% false) — now measures all packages (55% true)~~
- ~~`collapse_case_variants` ran on every startup — moved to `--normalize-tags` CLI flag~~
- ~~Magic string literals for `fetch_status` and `match_type` — replaced with `FetchStatus` / `MatchType` StrEnums~~
- ~~Break `crawler` → `webapp` dependency: `crawler/datastore.py` imports `apply_aliases` from `webapp/db.py` — the crawler should not depend on the web layer; move shared alias logic to a neutral location~~
- ~~Split `webapp/db.py` (1000+ lines, 6 domains) into focused submodules: `db/videos.py`, `db/tags.py`, `db/aliases.py`, `db/suggestions.py`~~
- ~~Unify CORS handling — `api_add` uses a local dict, `api_status`/`api_hide` use a module-level constant, with a subtle method-list divergence between them~~
- ~~Move multi-step route transactions into the DB layer — e.g. `tag_suggest_confirm` does 4 distinct DB operations inline in the route handler with no single transaction wrapping them~~
- ~~Manual tag assignment to existing canonical tags — assigning an unclassified tag without a Smart Suggest now correctly creates aliases~~

### Medium (next)

- ~~Add JS test framework (Jest) for the browser extension — done 2026-09-25: `background.js` and `content.js` made requireable with the same `typeof module` guard `popup.js` used, then covered; `popup.js`'s remaining seven public functions covered too. 26 → 123 tests, ~97% of lines in `extension/`. The only uncovered lines are the three extension-runtime branches `require` cannot reach.~~
- ~~Decide `--api-key`'s fate~~ — removed 2026-12-28, with the two unused packages it was for; everything goes through `yt-dlp`
- ~~Run the tests on GitHub at each push~~ — `.github/workflows/tests.yml`, 2026-12-28
- ~~Update Jest 29 → 30~~ — 2026-12-29
- [ ] Update Jest again when it stops using old `glob` and `minimatch` — `npm audit` still reports them, as moderate. They only ever read this project's own test files
- [ ] Test `tools/tag_categorizer.py` (about a quarter covered: `stats`, `noise`, `suggest` and `review` are not), or retire it now that the tag page does most of the same work
- ~~Ask twice before the popup deletes a video for good, as it does for a channel~~
- [ ] Compare tag names in Python, not with SQLite's `LOWER()`, in the tag queries (see the case-folding rule in `CLAUDE.md`). Nothing in the library is affected today
- ~~Retake `demo-screenshots/`~~ — `python scripts/update_readme.py` does it, 2026-12-29
- [ ] Pick up genuinely new upstream tags on a refresh — deliberately out of scope of the 2026-09-26 fix that stopped `refresh_video` re-applying yt-tags (it was silently restoring tag links the user had removed). Since 2026-12-23 hand edits always win, so removed Tags would stay removed; what is left to decide is whether new YouTube tags should change a video's Tags at all. As first written: doing this properly needs a way to distinguish "YouTube added a tag since ingest" from "the user removed this tag on purpose", which is a new piece of state, not a flag
- [ ] Highlight bookmarked channels' names on the sidebar's related-video cards, as the channel name under the title is on a video page (done 2026-12-10). Two open questions: (1) whether current sidebar cards carry a channel link or only show the name as text; matching on the name alone risks coloring the wrong channel when two share a name, and misses channels that renamed. (2) It needs a batch channel-status endpoint, like `/api/status/batch` for videos, rather than one request per card
- ~~Re-run ingest to import the channel bookmarks that use a bare legacy address~~ — done 2026-12-10: 5 newly bookmarked; 6 were already bookmarked under another address (which exposed the overwrite fixed below); 1 had been bookmarked from the popup
- ~~"Add channel" on an already-bookmarked channel replaced its stored address and made a second Firefox bookmark~~ — fixed 2026-12-23: the first bookmark address is kept (both `upsert_channel`s), `/api/channel/add` answers "exists" when the fetched channel ID is already bookmarked, and the popup creates the Firefox bookmark only after "added", which also ends stray bookmarks for pages mistaken for channels
- ~~Tag redesign stage 2: the new tag page and card menus~~ (done 2026-12-24; spec `docs/superpowers/specs/2026-12-24-tag-page-design.md`)
- [ ] Give the database a unique include per YouTube tag, once the 137 that two Tags include are settled with the tag page's "In two Tags" filter
- ~~Refuse requests from other websites on the library and queue pages too~~ (done 2026-12-24; spec `docs/superpowers/specs/2026-12-24-refuse-other-websites-design.md`)
- ~~A YouTube tag saved with a non-English capital letter could not be sorted on the tag page~~ (done 2026-12-27: `--normalize-tags` now lowercases names in Python)
- [ ] Clean up dead channel bookmarks — importing the remaining channel bookmarks on 2026-12-23 found 27 whose address no longer works: 24 return HTTP 404 (21 `@handle`s, 3 `c/` names; consistent on retry, so likely renamed handles or deleted channels) and 3 `channel/UC…` channels YouTube reports as terminated, nonexistent or unavailable. Nothing was stored for them, but every full ingest of the export retries all 27. To do: decide per bookmark whether to look for the channel's new handle or drop it; delete the dropped ones in Firefox; refresh or prune the project's bookmarks export so ingest stops retrying them. Regenerate the list with an ingest of the export's unmatched channel bookmarks and read its `WARNING ... error` lines (names deliberately not recorded here)
- [ ] Store more than one bookmark address per channel — only one `source_url` is kept (the first, since 2026-12-23), so a bookmarked channel visited at another legacy address (`/user/x` when stored as `/c/y`, say) never lights up, and the popup keeps offering "Add channel", answering "Already saved" each time. It also costs one wasted yt-dlp fetch per ingest for a second Firefox bookmark of the same channel. Found by the 2026-12-23 code review. Likely an addresses table keyed by channel_id, consulted by `bookmarked_channel_match`; `@handle` and `channel/UC…` addresses are already covered without it
- [ ] Legacy channel addresses (`c/name`, `user/name`, a bare name) are compared case-sensitively against the stored bookmark address, though YouTube treats them case-insensitively, so visiting one in a different capitalization doesn't light up. Found by the second 2026-12-10 code review. Fix by normalizing the name part of non-`UC` addresses on write and lookup (in Python, see the CLAUDE.md case-folding rule), plus a one-off update of stored `source_url`s
- [ ] Keep the bookmark's title as a fallback for videos that never fetched — a video that is already gone from YouTube when it is first added gets no title, channel or thumbnail, so the app can only show it by ID. On 2026-12-09 one-off scripts filled all 97 empty titles in the library from the browser's bookmarks export, writing only where `title` was NULL, so the existing library needs no backfill. What remains is stopping it recurring: ingest already parses that title (`Bookmark.title`) but never saves it. Needs a rule for when it is used (only while the video has no YouTube title, never overwriting one)
- [ ] Add a linter for extension JS — `ruff` and `mypy` cover only Python, so nothing checks `extension/*.js` (this is how a stray unused variable or a dropped `f`-prefix-equivalent typo would get through). ESLint with a flat config, wired into `npm test` and pre-commit alongside the existing hooks
- ~~Code quality remediation — all 14 tasks done (ruff + mypy + pre-commit gates; two dead modules deleted; `webapp/api.py` decorators for all 12 API routes; zero raw SQL in `routes.py`; uniform 404 contract; shared pagination helper with the `append=1` leak fixed; `VideoListFilters` + `group_videos`; `db/videos.py` fragments deduped; shelf copy in `filters.py`; LLM error hierarchy with no exception text in URLs; PEP 604 typing; `initToggle` in the extension popup). `routes.py` 885→595 lines, 585→654 backend tests, 24→26 extension tests. Fresh-context review found three 500s (Anthropic API failures, a tz-naive shelf expiry, and an overflowing `?page=`) and two incomplete sweeps; all fixed. Spec: `docs/superpowers/specs/2026-09-24-code-quality-audit.md`. Plan: `docs/superpowers/plans/2026-09-24-code-quality-remediation.md`~~

### Larger lifts

- [ ] Proper migrations table — replace the ALTER TABLE wrapped in try/except with a tracked migration history. Pairs with unifying the two persistence layers (`crawler.Datastore` vs `webapp/db/*`), deliberately deferred out of the 2026-09-24 code-quality plan — see that spec's "Out of scope" section for the full knot
- [ ] Background processing for blocking operations — `fetch_metadata` (yt-dlp, ~2–5s) and LLM calls (~3–10s) both block a Flask worker thread synchronously

- [ ] Phone support, the second phase of the new look (first phase done 2026-12-29). Pages already fit a phone without scrolling sideways; still to do: a menu that takes less room, dragging and right-click replaced for touch, and reaching Airchivist from the phone at all, since it answers only on the computer it runs on (see `plan-production.md`)
- [ ] Rethink the Tags page — it got the new look's colors, menu and messages on 2026-12-29, but kept its three columns and way of working. The user finds it needs work but doesn't yet know what
- [ ] Work in every browser, not just Firefox (asked for 2026-12-29). Checked that day:
  - **Extension: most of the work.** It is a Manifest V2 add-on using `browser.*` and `browser_action`; Chrome, Edge and Brave need Manifest V3, a service worker and `chrome.*`, and don't take an SVG icon. Safari also needs an Xcode wrapper and has no bookmarks API, so "add a browser bookmark" would have to be optional there.
  - **Web app: one line.** `webapp/callers.py` accepts only `moz-extension://` addresses, so any other browser's extension is refused.
  - **Import: probably little.** The HTML export is the format every browser writes, but only Firefox's has been tried. The JSON reader is for Firefox's backup only. The README and `--help` say "Firefox bookmarks".
  - **Pages:** not checked outside Firefox and Chromium.

### Lowest priority

- [ ] Decide whether the extension should recognize Shorts and embed video addresses — the three copies of the video-ID pattern differ: `crawler/models.py` accepts `watch?v=`, `youtu.be/`, `/embed/` and `/shorts/`; `popup.js` only `v=` and `youtu.be/`; `content.js` only `?v=`/`&v=`. So the popup says "Not a YouTube video" on a Shorts page the server would accept. Found 2026-12-10 while syncing the channel pattern. Making them match changes behavior, so it needs a decision; once made, give it the same drift test as `YT_CHANNEL_RE`
- [ ] Rethink the bookmarklet link and the theme choice at the bottom of the left menu
