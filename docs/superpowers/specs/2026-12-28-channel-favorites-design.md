# Favorite channels work like favorite videos

Status: approved 2026-12-28.

**Why.** The Channels page has a Starred section. Videos have favorites: the same idea, with another
name and another layout. The user wants one way of doing it.

**Closest existing part:** favorites on the videos page.

Same as there:
- ★ over the picture, always visible once on. One word, "Favorite", in messages, tooltips, the popup and the glossary.
- Favoriting doesn't move the card. Clicking ★ again takes it back, so there is no message.
- Explore collapses while searching or filtering, as Rediscover does, and its name opens it.
- ★ is the same button as a video's, solid and gray until it is on.
- A "Favorites" checkbox shows only favorites. A card unfavorited while it is ticked stays until the list next loads.

Different, and why:
- The checkbox sits beside "Has saved videos" rather than in a Filters panel: the page has only two filters.
- Favorites stay out of Explore, though Rediscover includes favorite videos. Explore is for forgotten
  channels, and favorites are known well. Favoriting on the Explore shelf brings the next one and offers
  Undo, because that card does leave.

**The page.** The Starred section goes. "Everything else" becomes "All channels" and lists every channel
that isn't archived, favorites included, in the chosen order.

**Underneath.** `channels.is_starred` is renamed `is_favorite` when the library is next opened, keeping
its values, and `/api/channel/star/*` becomes `/api/channel/favorite/*`, matching videos. The old names
go; the extension and the web app are updated together.

**Approaches.** A favorites filter only (chosen); keeping a favorites section as well (more to scroll past,
unlike videos); sorting favorites first (a hidden rule that fights the chosen order).
