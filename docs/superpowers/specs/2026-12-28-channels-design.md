# Channels you choose to keep

Status: approved 2026-12-28.

## Why

A channel is something the user chooses to keep, usually because it might be interesting later.
Two kinds came out of the conversation:

- **Channels they know well.** A small set, revisited on purpose. These must be quick to find.
- **Channels to explore.** Hundreds saved since 2019 and mostly never revisited. These must be
  brought back to the user, a few at a time.

Today the Channels page serves neither. It lists 1,940 channels, of which only 903 were
bookmarked; the rest were added because one of their videos was saved. 491 of the bookmarked
ones have no saved videos, so clicking them opens an empty list.

## Goals

- The Channels page lists only channels the user bookmarked.
- Channels they know can be starred, and are always at the top.
- Explore offers six channels at a time and waits until they are dealt with.
- A channel can be archived, restored and, once archived, deleted.
- Clicking a channel opens it on YouTube.

## Not included

- Tags on channels, and Explore on the main page (both decided against for now).
- Watched, Watch Later and duration: they don't fit a channel.
- Refreshing channel details from YouTube: goes on the TODO list.
- Remembering deleted channels so an import skips them. Archiving already does that.

## Approaches considered for Explore

- **A. Six that wait (chosen).** Nothing disappears before it is looked at, which suits a page
  visited now and then.
- **B. A new set each week**, like Rediscover. Most sets would go unseen between visits.
- **C. One at a time.** Fastest for clearing a pile, but a chore.

## The Channels page

```
Channels (915)                    [Search] [Sort] [Archived]

EXPLORE                                             Refresh
┌───────────────┐ ┌───────────────┐
│ ◯ Name        │ │ ◯ Name        │   … six in all
│ 41K subs      │ │ 8K subs       │
│ What it's     │ │ What it's     │
│ about…        │ │ about…        │
│ Found in 2021 │ │ Opened        │
│ [Open]  ★     │ │ [Open]  ★     │
│ Archive       │ │ Archive       │
└───────────────┘ └───────────────┘

★ STARRED
◯ Name   77 saved videos     ◯ Name   55 saved videos

EVERYTHING ELSE
…
```

- A channel's name and picture open it on YouTube in a new tab and record the date.
- "77 saved videos" opens those videos in Airchivist; it is absent when there are none. The
  number leaves out archived videos, so it matches the list it opens. (It counts them today.)
- Every card has ★ and Archive.
- Starred and Everything else follow the chosen sort. A section with nothing in it is not shown.
- Searching, or ticking "Has saved videos", hides Explore and shows one list of results.
- The heading, and the channel count at the top of every page, count bookmarked channels that
  aren't archived. (The count at the top currently counts the channels of saved videos.)

### Explore

Changed 2026-12-28 after the user tried it: Explore looks and works like the Rediscover shelf (collapsible,
scrolling, icons over the picture), and gains ✕ "not now", which sends a channel to the back of the queue.
Everything below still holds.

| Action | Result |
|---|---|
| Open | Opens on YouTube. The card stays, marked "Opened", until the page is next loaded or refreshed |
| ★ | Moves to Starred; the next channel takes its place at once |
| Archive | Moves to Archived; the next channel takes its place at once |
| Refresh | Replaces all six |

★ and Archive can be undone; Undo puts the channel back in Explore.

**Which channels come next:** the ones the user has gone longest without seeing, where "seeing"
means it was in Explore or was opened from Airchivist. Never-seen channels come first; among
those, channels with no saved videos come first, in random order. So every channel gets a turn
before any repeats. Starred and archived channels are never offered.

The same six stay across visits and restarts. With fewer than six left, Explore shows what there
is; with none, it is not shown.

## Archive and delete

These match how videos work.

- **Archive** takes a channel off the Channels page, search, counts and Explore. It is listed
  under Archived, with Restore and Delete permanently.
- **Its videos are not touched**, by archiving or by deleting. Filtering by the channel's name
  still works.
- Importing bookmarks, or saving another of its videos, leaves an archived channel archived.
- A star survives archiving, so Restore puts the channel back as it was.
- **Delete** is offered only for an archived channel, after a confirmation:

  > **Delete this channel permanently?** Its saved videos stay in your library. If it's still in
  > your Firefox bookmarks, importing them again will bring it back.

## The extension

- An archived channel's name is red instead of green, on its own page and under a video's title.
- In the popup, an archived channel offers Restore and Delete permanently.
- In the popup, a saved channel offers ★ and Archive, so the user can decide while looking at it.
- "Add channel" on an archived channel says it is archived and offers Restore. It does not
  create a second Firefox bookmark.
- Firefox bookmarks are never removed by these actions.

## Where channels come from

- Saving or importing a video no longer adds its channel. If the channel is already bookmarked,
  its name and handle are still updated, because highlighting relies on the handle.
- `--backfill-channels` covers bookmarked channels only. Otherwise it would add back every
  channel removed below.
- Importing a channel bookmark records the bookmark's own date as the date it was found.

## Changes to the stored data

New on `channels`: whether it is starred, whether and when it was archived, when it was last
opened, when Explore last showed it, and when it joined the current six. The columns are added at
startup and change nothing already stored.

"Bookmarked" stays what it is now: the channel has a stored bookmark address. Every list and
count checks it, so the page is right even in a library that hasn't been cleaned up.

### One-time cleanup of the real library

A one-off script, not a command that ships, run after the change is merged. It is tried on a copy
first, and the real library is backed up before it runs.

1. The 12 unbookmarked channels with six or more saved videos (the user kept all of them) are
   marked as bookmarked, using their YouTube address.
2. The other unbookmarked channels are removed. No video changes.
3. Real dates are restored from the bookmarks file: 846 of the 903 have one there. A date is only
   ever moved earlier.

## Left to the builder

Column names, route names, and how Undo is shown. Constraints:

- Extension routes go through `webapp/api.py`, marked with `@open_to(Caller.EXTENSION)`; opening
  a channel uses the same guard as opening a video, so other websites can't record visits.
- Stored times are read through `as_utc()`.
- The demo library gets starred, archived and never-opened channels.
- Tests cover each Explore rule, archived channels surviving an import, videos being unchanged by
  archive and delete, and video saves no longer adding channels.

## Calls made while writing this, not discussed beforehand

- ★ and Archive in the popup for a saved channel.
- Searching or filtering hides Explore.
- The saved-video count leaves out archived videos, and the count at the top of every page
  changes meaning.
- A star survives archiving.
