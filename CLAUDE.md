# Airchivist — Claude Code Instructions

## Reference docs are edited in place; records are not

- **Reference docs** say how the app works today: `docs/architecture/webapp.md`, `crawler.md` and
  `extension.md`. When one is wrong about today, fix it in place. (Until 2026-12-28 they were
  `plan-webapp.md` and so on, in the project root; older records use those names.)
- **Records** say what was decided at the time: dated specs and plans in `docs/superpowers/`, decisions
  in `docs/adr/`, and past `CHANGELOG.md` entries. Don't rewrite them when things change. Write a new
  one, and at most add a "replaced by" line to the old one. Removing personal content is the exception.

Feature design and implementation work goes in dated records, through the superpowers
brainstorming → spec → plan flow (see "Invoke superpowers skills before implementing" below).
`plan-production.md` is a plan for something not built yet.

## Always update the architecture docs

Whenever you make an implementation change, update the matching file in
`docs/architecture/` in the same response — without being asked.

- Describe what exists and why. Don't list tests to write, build steps, or copies of code and
  signatures: about 1,000 lines of those, for modules long deleted, were removed on 2026-12-28.
- Reflect current behavior, not just the delta. Edit or remove outdated
  content rather than appending corrections.
- Document explicit decisions *not* to implement something when the reasoning
  is non-obvious (e.g. scroll behavior on filter changes vs. pagination).
- Implementation details (specific HTML attributes, CSS values) don't need to
  be recorded unless they represent a non-obvious design choice.

## Check TODO.md after every implementation change

After making a code change, read `TODO.md` and:

1. **Mark completed items** — if the change implements or closes something on the list, strike it through.
2. **Suggest related items** — if the change touches an area where nearby TODO items could be tackled with little extra effort, mention them briefly at the end of the response. Don't implement them unbidden; just surface them.

## Harden the value, not the crash site

When you fix a value read from the database — coercing a timestamp, normalizing a
NULL, replacing a magic sentinel with a constant — grep for **every** site that
reads that column or literal, including `tools/` and `scripts/`, and fix or
explicitly rule on each one in the same response. Put the shared coercion in a
leaf module both layers can import, never in whichever layer happened to crash.

- Fixing the presentation layer while the DB layer keeps the same hazard *moves*
  the crash, it does not remove it — and it leaves the living docs asserting a
  guarantee that isn't true.
- This happened twice in one change on 2026-09-25, both caught in review. A
  timestamp-coercion helper was added to `webapp/filters.py` so two labels stopped
  raising `TypeError` on a tz-naive value — but `get_current_rediscover_shelf`
  compared the same kind of stored timestamp against an aware `now` two files away,
  so the index page still returned 500, for the same reason, from the same trigger
  (a row written with SQLite's `datetime('now')`). It is now `as_utc()` in
  `webapp/timeutil.py`, used by both. Separately, a `"_noise"` sentinel was
  replaced with a named constant in `webapp/` while `tools/tag_categorizer.py` kept
  writing the bare string into the same JSON those functions consume.
- The tell: you are about to write a fix in a file whose name does not match the
  layer that owns the data. Before you do, `grep -rn` for the column name or the
  literal across the whole repo — not just the package you are editing.

## When a miss is identified, sweep and codify it

Whenever a bug, inconsistency, or anti-pattern is found — whether by the user
or during a review — before closing it out:

1. **Sweep the entire codebase** for other instances of the same miss and fix
   them all in the same response.
2. **Add an instruction to this file** so the pattern is prevented going
   forward, not just patched this once.

Do not fix the one instance and move on. The miss is evidence that the pattern
exists elsewhere and that there is no rule preventing recurrence.

## Remove debug logging before finishing

Any `console.log`, `print`, or other debug statement added during investigation
must be removed before the response ends — without being asked.

- Search for `console.log('[VT]`, `print(`, `logger.debug` etc. before committing.
- Exception: logging that is part of the intended production behavior (e.g. a
  startup message or an explicit error handler) may stay.

## Never use `rowid` with `sqlite3.Row` — use the named primary key

When updating a row fetched with `sqlite3.Row`, always select and reference
the table's named `id` column (or whichever `INTEGER PRIMARY KEY` column
exists), never `rowid`. The `rowid` pseudo-column is not accessible by name
via `sqlite3.Row` key lookup and raises `IndexError` at runtime.

```python
# Wrong
row = conn.execute("SELECT rowid, ... FROM t ...").fetchone()
conn.execute("UPDATE t ... WHERE rowid = ?", (row["rowid"],))

# Right
row = conn.execute("SELECT id, ... FROM t ...").fetchone()
conn.execute("UPDATE t ... WHERE id = ?", (row["id"],))
```

## Always open `Datastore`/`sqlite3` connections with `with` in tests

Every test that constructs `crawler.datastore.Datastore(...)` or calls
`sqlite3.connect(...)` must use it as a context manager (`with Datastore(...)
as ds:`) or otherwise guarantee `.close()` runs — never `ds = Datastore(...)`
left to the garbage collector.

- An unclosed connection doesn't fail the test — it leaks and surfaces later
  as a `ResourceWarning: unclosed database` attributed to whatever unrelated
  test happens to be running when Python's GC finalizes it, which is
  confusing to debug. This bit `tests/crawler/test_datastore.py`'s
  `TestHasFullChannelRecord` on 2026-08-31: 5 tests skipped the `with`
  pattern used by every other test in the file, producing 5 warnings
  attributed to an unrelated crawler integration test.
- Run `python -m pytest -q` and confirm the warnings summary is empty before
  finishing any response that adds a new `Datastore`/`sqlite3.connect` call
  in tests.

## Name CSS classes for their purpose, not their first use

When a CSS class is introduced for one page and then reused on another,
rename it to reflect the shared purpose before the second use lands.

- A class named after a specific feature (`.watch-later-header`, `.shelf-card`)
  is a signal that the abstraction hasn't been named yet — not that it belongs
  to that feature.
- If you find yourself writing `class="watch-later-X"` on a non-watch-later
  page, stop and rename it to something generic (e.g. `.page-header`) in the
  same response.
- The same rule applies to JS handlers, template partials, and route names.

## Start a new page or section from its closest existing one

Before designing any UI, find the part of the app that does the most similar job and open it.
Channels, videos and tags are the same kind of thing to the user: something they save, browse,
star, archive and rediscover. A new part looks and behaves like its counterpart, on the same
shared code, unless there is a reason not to.

- Write in the design: "Closest existing: X. Same: … Different, and why: …", covering layout,
  where the actions sit, collapsing and scrolling, empty and archived states, and the wording.
  Ask the user about the differences, not about the resemblance.
- Reuse the existing button, card or style itself; don't draw a similar one. (The channels' ★ was drawn
  separately, and came out hollow where the videos' is solid.)
- Show the user a picture or a clickable demo beside the existing part before building. A text
  sketch hides exactly this kind of mismatch.
- On 2026-12-28 the channels design compared Explore with the Rediscover shelf, but only on how
  often it refreshes. It was built as plain cards with buttons while Rediscover was a collapsible
  carousel with icons over the pictures. The user had to point it out, and then point out that the
  channel list should match the video list too.

## Use design tokens for colors, font sizes, and font weights — never new literals

`webapp/static/style.css` defines the full color and type-scale system as CSS
custom properties in `:root` (`--bg`, `--text`, `--font-size-sm`,
`--font-weight-semibold`, etc.). Every new style declaration must reuse one of
these tokens — never introduce a new hex color, `rem`/`px` font-size, or raw
font-weight number.

- This came up twice on 2026-09-20/21: the app shipped with 169 hardcoded hex
  colors and zero CSS variables (found while adding a dark/light theme
  toggle), and separately with 15 near-duplicate font-size values used
  interchangeably for the same role — e.g. `.video-channel` at `0.85rem` right
  next to `.video-meta` at `0.8rem` on the same card, and the header nav's own
  secondary links (Tags/Channels/Watch Later vs. Archived/Install bookmarklet)
  rendering at two different sizes for no reason. Both were the same failure
  mode: nobody could see the drift by eye (the differences are sub-pixel at
  normal zoom), so it accumulated silently over many separate edits.
- If a genuinely new color or size is needed, add a new token to `:root`
  (colors as `light-dark(light, dark)`) rather than writing a literal
  value inline — a reviewer should never see a bare `#` hex or a bare
  `rem`/`px` font-size/weight number in a new rule.
- Exception: colors and sizes that are self-contained and intentionally
  theme-invariant (a status badge's own background+foreground pair, an
  icon-glyph size like a caret or dismiss-button character) may stay literal
  — but end the line with `/* fixed: <reason> */`. `tests/webapp/test_style.py`
  fails on any other literal, and on text that is too faint to read.

## Remove old approaches when replacing them

When pivoting an implementation (different algorithm, different UI pattern,
different data structure), delete the old code in the same response.

- Do not leave unused functions, dead CSS, orphaned constants, or commented-out
  blocks alongside the new approach.
- If the old code might be needed for reference, that belongs in git history,
  not in the working tree.

## Route all API responses through `webapp/api.py`

Every route in `webapp/routes.py` that returns a JSON response to the extension
must go through the decorators in `webapp/api.py` — never a locally-defined
headers dict, and never a hand-rolled OPTIONS branch.

- `@video_api_route` is the default for any route that requires the video to
  already exist: it parses the request's `url`, loads the row, returns the
  shared 400/404 bodies, answers the OPTIONS preflight, JSON-encodes the result
  and attaches `cors_headers()`. The view takes the row as its first argument and
  returns a plain dict for 200, or a `(dict, status)` tuple otherwise.
- Put `@open_to(Caller.EXTENSION)` under `@bp.route` on any route the extension calls,
  and add it to `OPEN` in `tests/webapp/test_callers.py`. Without it the route answers only
  Airchivist's own pages (`webapp/callers.py`), so the extension gets a 403.
- `@cors_json` alone is for routes that must *not* 404 on an unknown video.
- Do not hand-stack `@cors_json` + `@resolve_video`. Transposed, Flask still
  returns the tuple — but with no CORS headers, and OPTIONS falls through to the
  view — so `pytest` passes and the extension dies with an opaque CORS error in
  the browser. `resolve_video` now raises at import time if applied above
  `cors_json`, and `video_api_route` exists so there is no order to get wrong.
- Never write a new API status literal: add a member to `ApiStatus` in
  `webapp/api.py` instead.
- These replaced ~190 lines of per-route copy-paste across 2026-09-24/25: all 12
  API routes now go through `webapp/api.py`, and `routes.py` went 885 → 699
  lines with `resp.headers.update(...)` 38 → 0 and hand-written OPTIONS branches
  12 → 0. Five routes use `@cors_json` alone because `@resolve_video`'s
  "must already exist" contract does not fit them: `api_add` creates the video,
  `api_status` returns `not_found` with HTTP 200 rather than 404,
  `api_status_batch` takes IDs not a URL, and the two channel routes parse
  channel URLs. If you find a route building its own response dict and headers,
  it is a regression, not a leftover.

## Always write tests alongside new server code

Whenever you add or change a public function in `webapp/db/` or a route in
`webapp/routes.py`, write or update tests for it in the same response — without
being asked.

- New DB function → test in `tests/webapp/test_db.py`
- New route → test in `tests/webapp/test_routes.py`
- Tests must cover the happy path and at least one error/edge case. Don't repeat an API
  route's preflight, CORS headers, 400 or 404: `test_api.py::TestEveryApiRoute` checks those
  for every `/api/` route, including new ones.
- Check what the code did, not only that it answered. On 2026-12-28 a review found
  `test_increments_view_count` asserting only that a page loaded, and "mark watched" could
  stop recording visits with every test passing. The tell: break the line under test, and if
  nothing fails, the test isn't testing it.
- Fake both yt-dlp fetches (`fetch_metadata` and `fetch_channel_metadata`). Nine crawler tests
  faked only the first and contacted YouTube on every run until 2026-12-28.
  `tests/conftest.py` now fails any test that looks up a host name; don't work around it.
- Run `python -m pytest -q` at the end and confirm all tests pass before
  finishing the response.

## Test-run warnings are blocking, not optional cleanup

Any warning printed by `python -m pytest -q` or `npm test` (a warnings
summary entry, a deprecation notice, console output flagged during a Jest
run, etc.) must be resolved in the same response — not deferred, not noted
as a "nice to have" for later. A task is not complete while the test run
still prints a warning, even if every test passes.

- Find the root cause the same way as a failing test (see
  `superpowers:systematic-debugging` for anything non-obvious) — don't just
  suppress the warning with a filter unless the warning is a false positive
  from the tool itself, and say so explicitly if that's the call.
- This came up 2026-08-31: 5 `ResourceWarning`s from leaked `Datastore`
  connections in `test_datastore.py` sat in the test output across several
  responses before being tracked down — a clean `pytest -q` run (0 warnings)
  is now part of what "tests pass" means for this project, not a separate,
  skippable step.
- Re-run the full suite after the fix and confirm the warnings summary is
  empty before finishing.

## Keep README setup/test instructions runnable from a clean checkout

`pip install -e .` only pulls runtime deps from `pyproject.toml`, and
`npm test` needs `npm install` first — neither installs pytest, pytest-cov,
pytest-mock, or Jest. This bit a fresh checkout on 2026-08-31: the README's
"Running tests" section ran straight to `python -m pytest -q` / `npm test`
with no install step, so a truly clean clone failed with "No module named
pytest" — the person catching it happened to have pytest on their machine
some other way, and every prior editor of the README did too.

- Whenever you add or change what `README.md` tells someone to run
  (setup, demo, tests, ingest, etc.), verify it in a clean environment —
  a fresh venv and/or `rm -rf node_modules` — not just in your existing
  dev environment, which already has stray tooling installed.
- `.github/workflows/tests.yml` runs the README's test and lint commands from a clean checkout on every
  push. When one of those commands changes, change it there too, and keep logic out of that file.
- If a command depends on a file the Setup section doesn't install
  (`requirements-dev.txt`, `package.json` devDependencies, an optional
  extras group), the README step for that command must say so explicitly.

## Back every cross-language copy with a drift test

When a value has to exist in both Python and the extension's JavaScript (a URL
pattern, a status string, a list of names), make one copy the source of truth and add
a test that fails when another copy differs. A "keep in sync" comment is not enough.

- On 2026-12-10, `YT_CHANNEL_RE` existed in `crawler/models.py`, `popup.js` and
  `content.js`, held together only by comments, one of which named the Python constant
  wrong. A bare legacy channel address (`youtube.com/OldStyleName`) was missing from all
  three. `tests/crawler/test_models.py::TestYtChannelReCopiesInSync` now compares the JS
  literals to the Python pattern.
- `YT_ID_RE` still has three copies that differ on purpose today; see TODO.md. Give it
  the same test once the copies are made to agree.
- Generate a JS copy from the Python one rather than retyping it, so the first version
  already passes the test.

## Check what the code does before stating a behavior rule as fact

Before telling the user that a feature follows a rule ("bookmarked channels only",
"never overwrites", "same as the channel page"), read the query or function that
enforces it. Don't infer it from a column's name or from what the docs say.

- On 2026-12-10, the video-page channel highlight was designed and documented as
  "bookmarked channels only", reusing the channel page's lookup. That lookup matched
  any channel by its `channel/UC…` URL, bookmarked or not, so the rule was false on
  both pages. It was caught the same day while tracing an unrelated bug, after the
  spec, `docs/architecture/extension.md` and the changelog had all asserted it.

## Don't run a side effect in parallel with the call that decides whether it should happen

If one step's answer decides whether another should happen at all (create a Firefox
bookmark only if the server added the item; write only if a lookup missed), run them in
order. Running both through `Promise.allSettled` and reporting a "partial" result leaves
an orphan whenever the deciding step says no.

- On 2026-12-23 the popup's "Add channel" created the Firefox bookmark in parallel with
  `/api/channel/add`, so an already-bookmarked channel got a second bookmark and a page
  mistaken for a channel got a stray one. It now waits for "added".
- The video Add button (`doAdd`) still runs both in parallel, deliberately: a video that
  Airchivist can't fetch is still worth a browser bookmark. Decide this per action, and
  say which it is in a comment.

## Fold case in Python, not SQLite

SQLite's `COLLATE NOCASE` and `LOWER()` only fold ASCII letters. To compare text
case-insensitively, store it already normalized (`str.casefold()`, plus
`urllib.parse.unquote` for anything that came from a URL) and compare it with plain `=`,
normalizing the input the same way.

- On 2026-12-10 the channel-handle lookup used `COLLATE NOCASE`. A check of every
  bookmark after the backfill found a handle with a non-ASCII letter that only matched in
  one capitalization. In a browser it would not have matched at all, because `link.href`
  percent-encodes it. It is now `normalize_handle` in `crawler/models.py`.
- The tag subsystem still compares with `LOWER()` in about 20 queries; see TODO.md.
- Before relying on a case-insensitive comparison, test it with a non-ASCII capital
  letter, not just `Abc` vs `abc`.

## Match third-party error text against real samples, and normalize it first

When code classifies an external tool's error message (yt-dlp especially),
build the match from the messages actually stored in the database, not from
memory, and strip formatting before matching or storing.

- On 2026-12-03, `_classify_error` matched only "Video unavailable". yt-dlp had
  moved on to "This video is unavailable" and "This video is not available", so
  10 gone videos were filed as generic `error`. The same values had terminal color
  codes stored in them, because yt-dlp colors its output only in a terminal.
- Before changing a classifier, run `SELECT fetch_status, fetch_error ... GROUP BY`
  against a backup copy to see the real wordings, and add a test case for each.
- Match on the stable fragment ("video ... unavailable / not available"), and add
  an explicit negative test for any near-miss that must not match (e.g. a geo-block).

## Check for cross-list conflicts when editing `scripts/seed_demo_db.py`

The hardcoded ID lists (`FAVORITE_VIDEO_IDS`, `WATCH_LATER_VIDEO_IDS`,
`HIDDEN_VIDEO_IDS`, `WATCHED_VIDEO_IDS`) aren't independent: `hide_video()`
deletes the video from `watch_later` as real production behavior (hidden
videos shouldn't stay queued). Adding an ID to `HIDDEN_VIDEO_IDS` that's
already in `WATCH_LATER_VIDEO_IDS` silently drops it from the watch-later
demo state — this happened on 2026-08-24 and broke
`tests/scripts/test_seed_demo_db.py`'s watch-later and hidden-count
assertions until caught here on 2026-08-31.

- Before adding an ID to one of these lists, check it isn't already in a
  list whose seeding function has a side effect on another list (mainly:
  don't hide anything that's meant to stay in watch-later).
- Run `python -m pytest tests/scripts/test_seed_demo_db.py -q` after
  editing any of these lists, in the same response.

## Keep the README's pictures current

When a change alters a page shown in the README (`docs/showcase.toml` lists them), run
`python scripts/update_readme.py` in the same response and look at each picture before finishing.

- No test catches an outdated picture. The hand-made ones went from August to 2026-12-29 without anyone
  noticing until the user did.
- Edit the words in `docs/showcase.toml`, never in the README. It is a short showcase, so a new feature usually
  belongs in the feature sheet instead.
- A new page goes in `REVIEW_PAGES` in the script; a test fails until it does.
- After changing how a page looks, also run it with `--review FOLDER`. It fails on faint text, controls without a
  name and targets under 24 pixels, in both themes, which are hard to see by eye.

## Keep the feature sheet current

`docs/feature-sheet.html` is a plain-language, functionality-focused
summary of everything Airchivist does — for a non-technical read of the
product, not an implementation reference.

- Whenever a change ships a new user-facing feature, update the relevant
  section of `docs/feature-sheet.html` in the same response — move the item
  out of "On the roadmap" into its feature area, or add a new bullet/section
  if it doesn't fit an existing one.
- Whenever a change removes or fundamentally alters user-facing behavior,
  edit or remove the corresponding line rather than leaving it stale.
- Keep the stat line (`N areas cataloged · N features shipped · N queued`)
  accurate to the actual counts after your edit.
- Describe what the feature *does*, not how it's implemented — no route
  names, file paths, or code identifiers, matching the rest of the page.
- This is a local HTML file, not a published Artifact — edit it in place
  with the Edit tool like any other file; it doesn't need re-publishing.

## Check for a running dev server before editing Python

`airchivist-web --debug` restarts whenever a file changes, and starting up runs the schema
setup on whichever database it was given. Editing Python in the main checkout while the
user has it open on the real library runs half-finished code against that library.

- On 2026-12-23 this added new tables and an early version of a view to the real database
  before the change was even finished. No data changed, by luck of what was being edited.
- Run `ps -axo command | grep -E 'webapp.cli|airchivist-web'` first. If a server is
  running, or the work touches the schema, use a git worktree under `.claude/worktrees/`.

## Don't put real personal-library content in commit messages or docs

This repo's git history once revealed personal information through routine
work (tag-distillation session logs, categorization commit messages) —
none of it was in the app's data files, all of it was in the *prose
describing the work*. Discovered 2026-08-17; full history rewritten to
fix it.

- When a commit, `CHANGELOG.md` entry, or design doc needs a concrete
  example (a tag name, a category, a merge decision), use a generic or
  invented example — never the actual real tag/category/artist name from
  whatever real data was being worked on at the time, even if it feels
  like harmless technical detail in the moment.
- This is easy to miss because each individual mention feels
  inconsequential ("just a tag name") — the risk is cumulative: many small
  real mentions across a project's history compose into a detailed real
  personal profile.
- This covers test fixtures, code comments and design docs as much as commit
  messages. On 2026-12-10 a channel-matching fix used a real channel from the
  library (the one the user reported) and a real handle found while debugging as
  examples in 15 files: tests, `crawler/models.py` comments, plans, the changelog
  and this file. A subagent review caught it before commit. The tell: an example
  you copied out of a `sqlite3` query or a bookmarks export rather than made up.
  Invent a substitute before writing it down, and before committing, grep the
  changed files for the real names you looked at while debugging.
- **When fixing a leak like this, never describe the fix by re-stating the
  leaked content** — a commit message like "redacted references to X" is
  just a new leak of X. Describe the mechanism instead ("redacted
  personal-content examples from N changelog entries"), never the specific
  content that was removed.

## Write US English, not British English

This project uses American spelling throughout — code identifiers, UI
copy, comments, and docs. Write "favorite," "color," "behavior,"
"organize," "catalog," "gray," etc., never their British equivalents
("favourite," "colour," "behaviour," "organise," "catalogue," "grey").

- This applies to everything: DB columns, function/route names, CSS
  classes, template strings, JS, and prose in `CLAUDE.md`, `TODO.md`,
  `docs/architecture/`, and `docs/feature-sheet.html`.
- Exception: `CHANGELOG.md` and everything under `docs/superpowers/`
  (specs and plans) are historical records. A past entry that used
  British spelling when it was written stays as-is — do not "fix" old
  entries. Only new entries going forward need to follow this rule.
- Exception: don't touch spec-mandated identifiers that happen to
  contain a double-L or similar pattern that looks British but isn't
  (e.g. `aria-labelledby` is the correct HTML/ARIA attribute name in
  every dialect — never "fix" it).

## Keep test-lifecycle state in shared hooks, not inline

Fake timers, global stubs, and polyfills a test depends on must be set up
and torn down in a shared `beforeEach`/`afterEach` (or a shared setup file),
never inline inside a single test body.

- Inline setup/teardown (e.g. `jest.useFakeTimers()` at the top of a test,
  `jest.useRealTimers()` at the bottom) is skipped if an assertion in
  between throws, leaking that state into every later test in the file.
- This bit the extension's Jest suite: one test's inline
  `jest.useFakeTimers()`/`jest.useRealTimers()` pair, combined with a
  `setImmediate` polyfill scoped to that same test file instead of the
  shared setup file, caused leaked real timers and a "Jest did not exit"
  warning on every `npm test` run.
- When adding a helper that depends on environment specifics (e.g. a
  polyfill), put it next to the function that needs it — in the shared
  setup file, not next to its first caller — so the next test file to use
  that function doesn't have to rediscover and duplicate the fix.

## Always update the changelog

Whenever you make an implementation change, append an entry to `CHANGELOG.md`
in the same response — without being asked.

- Use today's date. Include time only if multiple entries fall on the same day
  and the order matters.
- For each entry: what changed, and at least one implication (pro or con).
- Be honest about trade-offs — note downsides even when the decision was correct.

## Invoke superpowers skills before implementing

Before writing any implementation code in this project, invoke the relevant
`superpowers` skill via the Skill tool — do not go straight from the request
to editing files.

- New feature, component, or behavior change → `superpowers:brainstorming`
  first to pin down scope/design, then `superpowers:test-driven-development`
  while implementing (failing test before the code that makes it pass).
- Bug, test failure, or unexpected behavior → `superpowers:systematic-debugging`
  before proposing a fix.
- Multi-step task that needs a written plan → `superpowers:writing-plans`, then
  `superpowers:executing-plans` or `superpowers:subagent-driven-development`.
- Wrapping up a branch → `superpowers:requesting-code-review` before declaring
  done.
- Only skip this when the user explicitly asks for a quick/direct change
  (e.g. "just do X, skip the process") or the task is too small to have a
  failing-test step (pure docs/config/changelog edits).

## Agent skills

### Issue tracker

Issues are the items in `TODO.md` at the repo root, not GitHub Issues. See `docs/agents/issue-tracker.md`.

### Domain docs

Single-context: one `GLOSSARY.md` and `docs/adr/` at the repo root, created when first needed. See `docs/agents/domain.md`.
