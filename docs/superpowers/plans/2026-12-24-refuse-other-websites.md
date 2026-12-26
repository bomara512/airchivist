# Refuse Other Websites Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Other websites can neither change nor query the library; the pages, extension and bookmarklet keep working.

**Architecture:** A new `webapp/callers.py` works out who sent a request and holds the one guard, registered in `create_app` before the database opens. Routes the extension or bookmarklet use are marked with `@open_to(...)`; every other changing route is own-page only. `webapp/api.py` answers CORS for allowed callers only.

**Tech Stack:** Flask, pytest, Jest. No new dependencies.

**Spec:** `docs/superpowers/specs/2026-12-24-refuse-other-websites-design.md`

## Global Constraints

- Work in `.claude/worktrees/refuse-other-websites`; the user's server is running from the main checkout. Never open the real `airchivist.db`.
- No commits until the user asks. "Commit" steps are left out for that reason.
- US English, design tokens only, no real library names, no test warnings (`CLAUDE.md`).
- The tag routes keep their JSON-only rule (415) and their `{"error": …}` shape.

## Review Focus

- `Origin` lookalikes (`https://youtube.com.evil.example`, `https://notyoutube.com`, `http://www.youtube.com`): refused. (Task 1)
- A malformed `Origin` or `Host` (`http://[`, `http://localhost:99999`): 403, never a 500. (Task 1)
- A new changing route added without a mark: refused to others, and the test listing notices it. (Task 2)
- The Delete and Restore buttons on the Archived page, which are plain forms, still work. (Task 2)
- A refused preflight sends no `Access-Control-Allow-Origin`. (Task 2)

---

### Task 1: Who is calling

**Files:**
- Create: `webapp/callers.py`
- Test: `tests/webapp/test_callers.py`

**Interfaces — Produces:**
- `class Caller(StrEnum)`: `OWN_PAGE`, `EXTENSION`, `YOUTUBE`, `OTHER`
- `is_our_address(host: str) -> bool`, moved from `tag_routes._is_our_address`; unparsable gives False
- `current_caller() -> Caller`, from the current request; no `Origin` is `OTHER`
- `open_to(*callers: Caller)`, a decorator that sets `view._open_to: frozenset[Caller]`. It survives `functools.wraps`, so it works above or below the API decorators

- [ ] **Step 1: Write the failing tests**, using `app.test_request_context(headers=...)`

```python
@pytest.mark.parametrize("origin, host, caller", [
    ("http://localhost:8080", "localhost:8080", Caller.OWN_PAGE),
    ("http://127.0.0.1:8080", "127.0.0.1:8080", Caller.OWN_PAGE),
    ("http://[::1]:8080", "[::1]:8080", Caller.OWN_PAGE),
    ("http://localhost:9999", "localhost:8080", Caller.OTHER),
    ("http://evil.example", "evil.example", Caller.OTHER),
    ("moz-extension://0c5e1d7a-1111-4222-8333-444455556666", "localhost:8080", Caller.EXTENSION),
    ("https://www.youtube.com", "localhost:8080", Caller.YOUTUBE),
    ("https://m.youtube.com", "localhost:8080", Caller.YOUTUBE),
    ("https://youtube.com", "localhost:8080", Caller.YOUTUBE),
    ("http://www.youtube.com", "localhost:8080", Caller.OTHER),
    ("https://notyoutube.com", "localhost:8080", Caller.OTHER),
    ("https://youtube.com.evil.example", "localhost:8080", Caller.OTHER),
    ("null", "localhost:8080", Caller.OTHER), ("", "localhost:8080", Caller.OTHER),
    ("http://[", "localhost:8080", Caller.OTHER), ("http://localhost:99999", "localhost:8080", Caller.OTHER),
])
def test_current_caller(app, origin, host, caller): ...

def test_the_host_name_is_ours_whatever_its_capitals(app): ...  # host="MyMac.local", Origin http://mymac.local

def test_open_to_survives_the_api_decorators():
    for view in (open_to(Caller.EXTENSION)(cors_json(lambda: {})), cors_json(open_to(Caller.EXTENSION)(lambda: {}))):
        assert view._open_to == {Caller.EXTENSION}
```

- [ ] **Step 2: Run** `python -m pytest tests/webapp/test_callers.py -q`. Expected: import error for `webapp.callers`.
- [ ] **Step 3: Implement** `webapp/callers.py` to the interface above.
- [ ] **Step 4: Run again.** Expected: all pass.

---

### Task 2: One guard for every route

**Files:**
- Modify: `webapp/callers.py`, `webapp/app.py`, `webapp/api.py`, `webapp/routes.py`, `webapp/tag_routes.py`, `webapp/templates/base.html`, `webapp/static/style.css`
- Test: `tests/webapp/test_callers.py`, `tests/webapp/conftest.py`, `tests/webapp/test_api.py`, `tests/webapp/test_tag_routes.py`

**Interfaces:**
- Consumes: everything Task 1 produces.
- Produces: `refuse_other_websites() -> ResponseReturnValue | None` in `callers.py`, the first `before_request` in `create_app`; `cors_headers() -> dict[str, str]` in `api.py`, replacing `CORS_HEADERS`; the template variable `own_address: bool`.

**The guard, in order:**
1. No matching route: do nothing, so Flask answers 404 or 405.
2. Marked view: `OWN_PAGE` and the marked callers pass. A GET with no `Origin` passes. Anything else is refused, including GET and OPTIONS.
3. Unmarked view: GET, HEAD and OPTIONS pass. Any other method needs `OWN_PAGE`.

Refusal text: `Only Airchivist's own pages can do this. Open it at localhost, its IP address, or the name given to --host`. Under `/api/` it is `{"status": "error", "error": …}` with 403; elsewhere `abort(403, …)`, which the tags blueprint already turns into JSON.

**Marks:** `EXTENSION` on all 12 `/api/` routes plus `video_unhide` and `video_delete`; `YOUTUBE` as well on `api_add`.

- [ ] **Step 1: Give the shared `client` fixture an own-page `Origin`**: `c.environ_base["HTTP_ORIGIN"] = "http://localhost"`. Run the suite; expected: still all green.
- [ ] **Step 2: Write the failing tests**

```python
OPEN = {  # route -> who besides our own pages may use it
    "/api/add": {EXTENSION, YOUTUBE}, "/api/status": {EXTENSION}, "/api/status/batch": {EXTENSION},
    "/api/hide": {EXTENSION}, "/api/channel/status": {EXTENSION}, "/api/channel/add": {EXTENSION},
    "/api/watch-later/add": {EXTENSION}, "/api/watch-later/remove": {EXTENSION},
    "/api/watch-later/status": {EXTENSION}, "/api/favorite/add": {EXTENSION},
    "/api/favorite/remove": {EXTENSION}, "/api/favorite/status": {EXTENSION},
    "/videos/<video_id>/unhide": {EXTENSION}, "/videos/<video_id>/delete": {EXTENSION},
}
```

  - `test_only_these_routes_are_open`: the marks on `app.url_map` equal `OPEN`.
  - `test_who_may_change_things`: for every rule with POST, and each of the four callers plus no `Origin`, the answer is 403 exactly when the caller is neither `OWN_PAGE` nor in `OPEN[rule]`. After a refusal, `iterdump()` of the database is unchanged. Network and AI calls are stubbed.
  - `test_status_is_not_told_to_other_sites`: GET `/api/status` and `/api/channel/status` from `https://evil.example` and from YouTube are 403 without `Access-Control-Allow-Origin`; without `Origin` they are 200, also without it.
  - `test_cors_names_the_caller`: from the extension, the answer and the preflight have `Access-Control-Allow-Origin` equal to its origin, and `Vary: Origin`. A refused preflight has neither permission header.
  - `test_forms_on_the_archived_page_work`: a form POST with our `Origin` to Restore and Delete gives a redirect.
  - `test_a_visit_from_another_site_is_not_counted`: `Sec-Fetch-Site` of `cross-site` or `same-site` redirects and leaves `personal_view_count` alone; `same-origin`, `none` and no header count it.
  - `test_unknown_name_says_changes_are_off`: GET `/` with `Host: mymac.local` contains `--host mymac.local`; with `localhost` it doesn't.

- [ ] **Step 3: Run them.** Expected: failures for each, because nothing is refused yet.
- [ ] **Step 4: Implement** the guard, marks, `cors_headers()`, the `/visit` rule and the notice. In `tag_routes.py`, delete `_is_our_address` and reduce its own check to the JSON-only rule.
  - Notice copy, at the top of `base.html`: `You opened Airchivist as {{ host }}, so it can't save changes. Open it at localhost, or start it with --host {{ host }}.` Class `.page-notice`, existing tokens. `host` is the name without the port.
- [ ] **Step 5: Run** the full pytest suite, `ruff check .` and `mypy webapp crawler`. Expected: all pass, no warnings.

---

### Task 3: The extension's Restore and Delete, and the docs

**Files:**
- Modify: `extension/popup/popup.js` (`doRestore`, `doDelete`), `plan-webapp.md`, `plan-extension.md`, `CLAUDE.md`, `CHANGELOG.md`, `TODO.md`, `README.md`
- Test: `tests/extension/popup.test.js`

- [ ] **Step 1: Write the failing tests:** for each of `doRestore` and `doDelete`: a response with `ok: false` shows `✗ Restore failed` / `✗ Delete failed`, a rejected fetch shows `✗ Airchivist unreachable`, and in both cases `window.close` is not scheduled. The existing success tests stay.
- [ ] **Step 2: Run** `npx jest tests/extension`. Expected: the new tests fail.
- [ ] **Step 3: Implement**, sharing one helper between the two functions.
- [ ] **Step 4: Docs.** `plan-webapp.md` (API plumbing, bookmarklet, the "any origin" text), `plan-extension.md` (line 84), `README.md` (`--host` when opening by name). `CLAUDE.md`: `CORS_HEADERS` is now `cors_headers()`, and a new route the extension calls needs `@open_to`. Strike the `TODO.md` item; add a changelog entry with the trade-offs from the spec.
- [ ] **Step 5: Run** pytest, `npx jest`, ruff and mypy. Expected: all pass, no warnings.
- [ ] **Step 6: Try it.** Start this worktree on a copy of the library on a spare port. In headless Chrome: favorite, archive, restore and delete from the pages work, and a page on another origin gets 403 for each and reads nothing. Then ask the user to check in Firefox: the popup's status, add, archive, restore and delete; the YouTube title highlight; and the bookmarklet, which always uses port 8080.
