# Filtering by every tag, and Rediscover's picks

Status: approved 2026-12-30.

## Tags behind "+N"

A card shows a video's first Tag, which filters the library. The others were listed only in the Edit tags panel, as plain text.

- Each Tag's name in the panel links to the library filtered by it, as the one on the card does. Removed ones stay text.
- Rejected: showing the rest on the card when "+N" is clicked. It takes as many clicks and makes the row of cards jump.

Closest existing: the Tag on the card. Same: address and effect. Different: it looks like a link in a list, not a pill.

## Rediscover

It picked 20 at random from every available video, including ones saved or opened the day before.

- It picks at random from videos neither saved nor opened for 6 months and not in Watch Later.
- With fewer than 20 of those, the rest come at random from the 40 others left alone longest. Random, so that "get new ones
  now" brings different ones in a small library too. (The 40 were chosen while building.)
- The current picks stay until they expire or are replaced.
- Rejected: strictly the longest forgotten, which would show the same 20 again and again; and taking turns as Explore does,
  which needs a new column, while repeats are already rare among thousands of videos.
