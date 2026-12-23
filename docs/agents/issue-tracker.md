# Issue Tracker: TODO.md

This repo tracks work in a single file, `TODO.md` at the repo root. It has no
GitHub Issues and no `.scratch/` folder: an "issue" is one item in `TODO.md`.

## Where items go

`TODO.md` is grouped by area, under `##` headings: High priority, Discovery,
Organization, Metadata / Quality of life, Tech debt. Tech debt also has
`### Medium (next)` and `### Larger lifts`. Put a new item under the heading
that fits best; don't add a heading for a single item.

## Item format

One line per item:

- Open: `- [ ] <short title> — <details>`
- Done: `- ~~<short title>~~ — done YYYY-MM-DD: <what was done>` (or `fixed`
  for a bug). The item is struck through in place, not moved or deleted.

The details carry what an issue body would: what's wrong or wanted, where it
was found (and when), and a fix sketch if one is known. Long is fine; it stays
on one line.

## Creating, updating, closing

- **Create:** add a line under the best-fitting heading. Items have no IDs;
  refer to one by its title text.
- **Update:** edit the item's line in place. Don't add a second line for the
  same work.
- **Close:** strike it through with the date and a one-line summary.
  `CLAUDE.md` already requires checking `TODO.md` after every implementation
  change, to close what it finished and to mention nearby items.
- **No labels, assignees or states** beyond open and done. If an item is
  blocked or needs a decision, say so in its details ("needs a decision: …").

## Rules that apply

- Never put real names from the user's library (channels, videos, tags) in an
  item. Describe it by counts and kinds, as `CLAUDE.md`'s personal-content rule
  requires.
- US English.
- `TODO.md` changes are committed like any other doc change, when the user asks.
