# A new look: calmer pages, clearer filters, easier to use

Status: approved 2026-12-29.

Clickable prototype: branch `prototype/looks`, folder `prototypes/looks` (its README says how to open it).

## Why

The app works well but doesn't look polished, and the filters are hard to read. The review of 2026-12-29 found:

- Red marks buttons, badges and selections alike, so nothing stands out.
- The menu doesn't show which page you are on, and each page starts differently.
- A card's "6yr · 7mo · 7mo" has to be decoded, and up to four buttons sit on top of its picture.
- Ten filter controls look the same, have no labels, and mix filtering with sorting and grouping. The number on the
  Filters button only updates when the page reloads.
- Some gray text is too faint (3.0 to 1 in dark mode, 2.4 to 1 in light; 4.5 to 1 is the usual minimum), many
  controls have no name for a screen reader, and many are too small to click easily.

## Goals

- Every page shares one calm look, in light and dark.
- Browsing shows only what helps you choose a video. Every action is one menu away, in words.
- You can always see what is filtered, and undo it in one click.
- Everything can be used by keyboard and read by a screen reader.

## Not included

- **Phone layout.** Phase two. Narrow windows only need to stay usable: the left menu moves to the top and wraps.
- **Rethinking the Tags page.** It gets the new look now. The user finds it needs work but doesn't yet know what.
- The extension's popup and its colors on YouTube.
- Selecting several videos at once. It was prototyped, and could be added later.
- Making Rediscover favor forgotten videos. That is a separate fix, in `TODO.md`.

## Approaches

Three looks were built with the sample library.

- **A. Calm (chosen).** Left menu, grid, filters in a panel. Easiest to scan as a library grows, but the least
  distinctive.
- **B. Catalog.** A list by month with filters always open. Its counts beside each filter were taken into A.
- **C. Screening room.** Large pictures and one featured video. The user disliked it.

For actions on a video, six placements were tried: buttons on the picture, a boxed row, plain icons, icons beside
the channel, title or stats, words on hover, and a ••• menu. The menu won: nothing shows while browsing.

## The design

### Every page

- **Left menu:** Library, Favorites, Watch Later, Channels, Tags, Archived, each but Library with a count. The
  current page is highlighted. At the bottom: the bookmarklet page and the light, dark or system switch.
- **Each page starts the same way:** its name as a large title, then search, then a line with the count, and sorting
  at the right.
- **Color:** blue for selections, links and the main button. Red is only for deleting. All of it through the design
  tokens in `style.css`.
- **Messages:** each change shows a short message, such as "Added to favorites", with **Undo** for six seconds.
  Deleting permanently has no Undo and still asks first.

### Video card

```
[ picture                 20:03 ]
Title, up to two lines        •••     ••• appears when you point at the card or reach it by keyboard
Channel
Saved 7 months ago · Opened 3 times
[first-tag] [+2]
```

- **••• menu:** Add to favorites, Add to Watch Later, then Edit tags, Archive. When one is on, it reads "Remove
  from…" and its icon is filled and blue. Rediscover adds "Remove from Rediscover".
- **"+2"** opens the rest of the video's tags, so every card stays the same height.
- **"Opened", not "watched".** Airchivist only knows what was opened from it. The "Mark as watched" button goes:
  it had been used on 4 of 3,052 videos.
- "Saved" means the date it was added, for videos and channels alike.
- A deleted, private or unavailable video keeps its badge on the picture.

### Library and Favorites

Favorites is the library showing only favorites, with the same search, filters and sorting.

- **Filters** open in a panel under the search box, each with a label: Tag, Channel, Length, Opened, Saved,
  Availability. Each choice shows how many videos it would leave.
- **What's on stays visible** as removable labels, with "Clear all". The button shows how many are on, always up to date.
- **Sort** is one list in words ("Newest saved", "Title, A to Z"), replacing a field plus "Desc". **Group** sits beside it.

### Rediscover and Explore

- A tinted, rounded panel, lined up with the grid below.
- A carousel: arrows slide a full set over one second, looping at the ends. "5–8 of 20" shows the place. With reduced
  motion set on the computer, it changes without sliding.
- The heading collapses it, and the browser remembers. Searching or filtering collapses it until cleared.
- Rediscover says "New picks in 6 days, or get new ones now".

### Channels

The same card: name, "Saved 2 years ago", saved videos and subscribers, and two lines of description. Its ••• menu
has Add to favorites and Archive, and on Explore "Not now, show another". "Favorites" and "Has saved videos" are
buttons beside the count.

### Watch Later

The same cards in queue order, with the position on the picture and "Queued 3 days ago" in the stats line. Dragging
still reorders. The menu adds "Move to top", "Move up" and "Move down", so reordering works by keyboard. Unlike the
prototype, it has no search, filters or sorting, because they would hide or fight the order you set.

### Archived

One page with two tabs, Videos and Channels. Each card has a Restore button, and "Delete permanently" in its menu.

### Tags

The same three columns and every current feature: drag and drop, selecting several, search in the list, AI
suggestions and keyboard shortcuts. Rename, merge, move and delete go in one ••• menu.

### Accessibility

- Text contrast of at least 4.5 to 1, in both themes.
- A visible label or a name for every control, and a target of at least 24 by 24 pixels.
- A "Skip to videos" link, one main heading per page, and the current page marked for screen readers.
- Menus work with Tab, arrow keys and Escape, and return you to where you were. Messages are read out.
- Nothing is shown by color alone, and nothing is available only by pointing.

## Closest existing part

| New | Closest existing | What changes |
|---|---|---|
| ••• menu | The right-click menu on a video | Gets a visible button and all the actions. Right-click opens the same menu |
| Edit tags, "+2" | "Add tag…" and the menu on a tag | One small panel to add, remove and put back |
| Carousel | `shelf.js`, shared by both shelves | Slides a set, not one. Still shared |
| Favorites page | The library's Favorites filter | Becomes a page. Same address: `/?favorites=1` |
| Archived tabs | The two Archived pages | Same addresses, joined by tabs |

## Calls made while writing this

Small things the prototype didn't settle. Say if any is wrong.

1. Clicking a channel's name on a video shows your videos from it. Opening it on YouTube moves to the ••• menu.
2. YouTube views and the publish date leave the card. When you sort by one, the stats line shows it.
3. "Saved" keeps today's four choices: last 7, 30 and 90 days, and last year.
4. "Unwatched first" becomes a sort choice, "Not opened first", with the newest saved first within it.
5. "Not opened yet" follows the number of times opened, so the 4 videos marked watched by hand will count as not
   opened. The old mark stays in the database, unused.
6. Undo for "Remove from Rediscover", "Not now" and "Remove from Watch Later" puts the item back where it was.
   This needs new server code. The other Undos use what exists.

## Decided by the user

**Favoriting only favorites.** Since June, favoriting from Rediscover or Watch Later also marked the video watched,
counted it as opened, and removed it from that list. That stops: the card would say "Opened once" about a video
never opened, and "Add to favorites" would quietly do two things.

## Building it

One step at a time, each checked by the user in the real app before the next:

1. Colors, type, left menu and page starts, on every page.
2. Video card, ••• menu, messages with Undo, Favorites and Watch Later.
3. Filters, sorting and grouping.
4. Rediscover and Explore panels.
5. Channels, Archived and the bookmarklet page.
6. Tags in the new look.
7. A full accessibility pass, the README pictures and the feature sheet.

Between steps the app works, but pages not yet reached will look half old and half new. The steps therefore build up
on one branch, and reach `master` when the user is happy with the whole.

`scripts/update_readme.py --review` will also report faint text, unnamed controls and sideways scrolling, so these
don't creep back.
