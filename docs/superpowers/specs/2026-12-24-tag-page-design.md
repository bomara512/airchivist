# The tag page and card menus (tag redesign, stage 2)

Replaces the `/tags` page and the tag menus on video cards. Stage 1
(`2026-12-23-computed-video-tags-design.md`) made a video's Tags computed and hand edits
stick; this gives the user a page that works that way. Vocabulary is `GLOSSARY.md`'s.

Decisions come from the 2026-12-23 design interview and a clickable prototype on
2026-12-23/24. The user chose variant B, "Inbox", over three tabs (A) and a tag wall (C),
which **replaces the Sort / Tags / Groups tabs agreed earlier**. The prototype is on branch
`prototype/tag-page` (`scripts/prototype_tag_page.py`); it shows the intended layout and
behavior, and is not code to copy.

## Intent

The user finds today's page unintuitive: it mixes three jobs, shows every rule of every
Tag at once, uses words they don't (canonical, alias, noise), and never shows why a video
has a Tag. The new page has one screen for sorting new YouTube tags and shaping Tags.

## Goals

- Sort the Unsorted queue quickly: one click or key for the obvious ones, the videos on
  hand for the rest.
- Decide what goes into a Tag: see what it includes, add to it, take from it, move
  between Tags, one or many at a time.
- An exclusion is remembered, so the user never turns down the same thing twice.
- See the effect before acting: which videos, and how many lose or gain a Tag.
- On a card, see why a Tag is there, and never create a Tag by a typo.

## Non-goals

- Tagging many videos by hand at once (its own TODO). Bulk here means YouTube tags.
- Reordering groups; Tags in more than one group; Tags that include Tags; a saved snooze.
- Prefix or contains rules in the UI. The library has only exact ones; the schema keeps
  the others.
- Changes to how a video's Tags are computed.

## Anti-goals

- Any action whose effect on videos is a surprise.
- Losing the user's place: acting on one row must not reset scroll, search or selection.
- Anything that works only by dragging.

## The page: three columns

**Left: where to look.** Unsorted and Ignored with counts, then every group with its Tags
and video counts, then Ungrouped. New Tag and New group at the bottom. A group's menu has
Rename and Delete (its Tags become Ungrouped). Ungrouped has the AI "Suggest groups"
button, today's auto-assign.

**Middle: a list of YouTube tags.** What it lists depends on the left column. Every row
has a checkbox, the name, its number of videos, and its main action.

**Right: the detail** of the open row, or of the Tag when no row is open.

`/tags` opens on Unsorted, or on the first Tag when nothing is unsorted. The open Tag and
view are in the URL, so reload, Back and links work. Below about 900 px wide the columns
stack: left, middle, right.

### Unsorted

- Rows show the suggested Tag as a one-click button: "✓ guitar", or "✓ new: banjo" when
  the AI proposes a Tag that doesn't exist, or "Ignore" when it proposes that.
- The detail shows the YouTube tag's videos, the suggestion, up to two other Tags common
  on the same videos, a Tag picker (type to filter; a name that doesn't exist is offered
  as "Create new Tag"), Ignore, Skip, and other YouTube tags often on the same videos.
- Skip moves it to the end for this visit; nothing is saved.
- Keys: Enter accept, 2 and 3 the other Tags, I ignore, S skip, U undo, / picker,
  Escape clear or go back. None fire while typing in a field or with a dialog open.
- After any action the next row opens.

### A Tag

The middle column has three views, each with a search box:

- **Included:** its YouTube tags, most videos first. Main action:
  Exclude. The Tag's own name is listed first as "always included", without a checkbox
  or Exclude. A YouTube tag another Tag also includes says "also in *other*"; when a Tag
  has any, a filter shows just those, which is how the 137 left from stage 1 get settled.
- **Could include:** YouTube tags no Tag includes, not Ignored and not excluded here, that
  appear on this Tag's videos: ones sharing a word with the Tag first, then by shared
  videos, up to 60. Main action: Include; also Exclude, meaning "don't offer it here". Its search
  finds any YouTube tag and shows where it is now ("in *other*", "Ignored").
- **Excluded:** what the user has excluded from this Tag. Main action: Include.

Opening a YouTube tag shows its videos and the effect: "Excluding it takes *guitar* off
12 videos", or that nothing changes because they all get the Tag another way; "Including
it gives *guitar* to 5 more videos". Actions: Include or Exclude, Move to…, Ignore.

The Tag's own detail shows its video count, group (a menu), sample videos, hand edits
(each with Undo my edit), and Rename, Merge into…, Delete.

### Several at once

- Checkboxes, shift-click for a range, "Select all N" for everything the current search
  matches, including rows not yet drawn. Leaving the view clears the selection.
- With a selection, a bar shows the count and: Include or Exclude, Move to… (Unsorted:
  Add to Tag…), Ignore, Clear.
- Dragging a selected row drags the whole selection; dragging any other row drags just it.
  - Onto a Tag: that Tag now includes them, and no other does.
  - Onto a group heading: a dialog creates a new Tag in that group that includes them.
- Dragging a Tag onto a group, or onto a Tag in it, moves the Tag to that group.
- Every drag has a button that does the same.

### Ignored

Search, and Un-ignore, which returns a YouTube tag to Unsorted if it is on two or more
videos.

## What each action does

| Action | Effect |
|---|---|
| Include / Add to Tag / Move | The YouTube tag is included by that Tag only: other Tags' includes of it are removed, as are its Ignored mark and its exclusion from that Tag. |
| Exclude | Removes this Tag's include, if any, and remembers the exclusion. Other Tags' includes stay. |
| Ignore | Removes every include of it and marks it Ignored. |
| New Tag | If the name is a YouTube tag on some videos, the dialog says they will get this Tag too, and how many. If another Tag includes that name, it is taken from it, and the dialog says so. |
| Rename | Creates the new name as a Tag and merges the old one into it, so the old name stays as an include. Changing the row's name instead would rename the YouTube tag of that name on every video. If the new name is already a Tag, it offers to merge. |
| Merge | `merge_tags`. The dialog states how many videos change. Exclusions move too; an include of the target wins over a moved exclusion. When a third Tag includes the source's name, merging says so and offers to move it first. |
| Delete Tag | Its YouTube tags become Unsorted (or drop out of sight if on one video). The dialog states how many videos lose the Tag. Its exclusions go. |

Including, adding, moving, excluding, ignoring, un-ignoring, group changes and creating a
Tag from a selection can be undone, one step back, whole batch at once, restoring
includes, Ignored marks, exclusions and any Tag created. Rename, merge and delete can't
be undone, so they ask first. An Undo that no longer applies says so and changes nothing.

## AI suggestions

- One suggestion per YouTube tag, stored: a Tag, a new Tag's name, Ignore, or "none".
  Storing "none" is what stops it being asked again.
- Nothing is sent to the AI, or spent, without a click. (Changed 2026-12-24 at the user's
  request; asking automatically on opening Unsorted was the earlier design.)
- "Suggest Tags" on Unsorted sends the YouTube tags that have no stored suggestion, in one
  request, without blocking the page. Rows fill in when it returns. When only rows that got
  "none" are left, the button reads "Suggest again" and asks afresh for those.
- What is sent: Tag names, the YouTube tag names being asked about, and video counts.
- Suggestions for a pair the user has excluded are never shown. A suggestion for a Tag
  that was renamed or merged follows it; one for a deleted Tag is dropped.
- With no API key, or when the request fails, a short note says so and everything else
  works: rows have no one-click button, and the detail offers the Tags common on the same
  videos. Those are never presented as the AI's suggestion.

## Video cards (every page that shows cards)

- A pill's right-click menu first says why the Tag is there: "Has YouTube tag *x*" (and
  "and 2 more"), or "Added by you". Then Remove from video, and Open tag.
- For a video with hand-removed Tags, the card's menu lists them with "Put back".
- Add tag… filters existing Tags as you type. A name that doesn't exist needs the separate
  "Create new Tag" row, with the same warning as New Tag. The server also refuses an
  unknown name unless told to create it.

## Data

- **New** `tag_exclusions(tag_id_fk, youtube_tag_id_fk, created_at)`, primary key on the
  pair, cascading. It replaces `llm_suggestion_rejections`, which stored names, so
  renaming a Tag lost them. The 9 rows naming a current Tag are carried over; the 11 about
  Ignore and the 2 about unknown names are dropped.
- **New** `tag_suggestions(youtube_tag_id_fk PRIMARY KEY, kind, tag_id_fk, new_name,
  created_at)`, replacing `llm_suggestions`, whose one cached row is dropped.
- **One-off fix:** 102 YouTube tags are Ignored and also included. Their Ignored mark is
  cleared, because they do give videos Tags today, so no video changes.
- These run once at startup, recorded in `one_off_migrations`, in one transaction. No
  video's Tags change. The user's library is backed up first.
- Database rule that a YouTube tag has only one include: once the 137 are settled, not now.

## How it is built

- The page is drawn in the browser by `webapp/static/tags.js`, because selection,
  dragging, keys and undo are browser state. It loads the left column and Unsorted with the
  page, and each Tag's lists, a YouTube tag's videos and searches when needed: the
  library's 27,000 YouTube tags are not sent up front.
- Page endpoints live under `/tags/…` in their own module with a Flask blueprint. They
  return plain JSON, without the CORS headers `webapp/api.py` adds for the extension.
- Every write, including the AI requests, is refused unless it comes from Airchivist's own
  page, so another website open in the browser can't change Tags or spend the API key.
- One write endpoint takes an action and a list of YouTube tags, runs in one transaction,
  and returns what changed and how to undo it. Bulk is the normal case, not a loop.
- Every rule in "What each action does" lives in the database layer, so the browser never
  decides one.
- Old `/tags` routes, `tags.html`, `_tag_related.html`, their styles and database
  functions that nothing uses any more are deleted in the same change.
- Styles use existing tokens. Selected and current rows must be distinguishable without
  color alone.

## Tests

- Database layer: every row of the action table, for one and for many; undo restores
  exactly what was there; the startup fixes change no video's Tags.
- Routes: each endpoint, an unknown Tag or YouTube tag, an empty list, and no CORS header.
- `tags.js` in Jest: selection and ranges, select-all beyond drawn rows, the drag payload,
  keys ignored while typing, the next row opening, undo after a batch.
- On a copy of the real library: opening `/tags` and the largest Tag (1,579 includes)
  each under half a second.

## Left to the builder

- Exact wording within the rules above, endpoint names, the undo format, how many rows are
  drawn at a time, and how the work is split into plans. A natural split is the database
  layer, the page, then the cards.

## Added after trying it (2026-12-24)

The user couldn't tell why excluding a YouTube tag changed 1 video while 12 were shown, or how to take a Tag off some videos and keep the YouTube tag included. So the detail lists every video, says why each has the Tag, lets several be ticked and taken out (or put back) as hand edits with undo, and names the other YouTube tags that keep it on. Rows say "15 videos", not "15".

Excluding everything from a Tag showed three more gaps. An empty Tag now explains itself and is offered YouTube tags sharing a word from the whole library. Excluding says what went back to Unsorted and offers to ignore it, with one Undo for both. Ignoring something another Tag includes asks first.

The user didn't find "gives" clear. The page now says a Tag includes a YouTube tag, a video has a Tag, and a YouTube tag was added to a Tag or moved between two. The effect lines read "If you exclude it, 1 video will no longer have *guitar*".

A second review led to these: Put back always puts the Tag back, stored as added by hand where nothing includes it any more; removing twice never loses the first removal; "Undo my edit" can itself be undone; and the reasons on screen count videos kept by another YouTube tag separately from those added by hand.
