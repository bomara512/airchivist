# Airchivist

A personal archive of YouTube videos and channels, organized with tags chosen by the user.

## Videos

**Saved**:
When the user first kept a video or Channel: the date of its original bookmark, if there was one.
_Avoid_: Added, found

**Opened**:
A video the user has gone to on YouTube from Airchivist. Airchivist can't know whether it was watched.
_Avoid_: Watched, viewed

**Rediscover**:
The videos Airchivist currently puts forward for another look.
_Avoid_: Suggestions, Explore (that is for Channels)

**Watch Later**:
The user's own ordered queue of videos to watch, separate from YouTube's list of the same name.

## Channels

**Channel**:
A YouTube channel the user chose to keep by bookmarking it. Saving one of its videos does not make it one.
_Avoid_: Tracked channel, creator

**Favorite**:
A Channel, or a video, the user has marked to find again easily. A favorite Channel is never in Explore.
_Avoid_: Starred

**Explore**:
The Channels Airchivist currently puts forward for another look.
_Avoid_: Suggestions, Rediscover (that is for videos)

**Archived**:
Put away by the user: out of every list but kept, and restorable. Archiving a Channel does not archive its videos.
_Avoid_: Hidden, dismissed, not interested

## Tagging

**Tag**:
A label the user chose to organize videos, shown on video cards and offered in the filter.
_Avoid_: Canonical tag, canonical

**YouTube tag**:
A tag YouTube attached to a video (the creator's tags plus its category). It is never shown on a card; it only decides which Tags a video gets.
_Avoid_: Raw tag, yt-tag, unclassified tag

**Includes**:
A Tag's rule that every video with a certain YouTube tag has that Tag. A Tag "includes" each YouTube tag it covers, and always the one with its own name.
_Avoid_: Alias, alias rule, pattern

**Ignored**:
A YouTube tag the user has marked as meaning nothing, so it is never offered for sorting.
_Avoid_: Noise

**Excluded**:
A YouTube tag the user has said one particular Tag must not include, so it is never offered for that Tag again. Other Tags may still include it.
_Avoid_: Rejected

**Tag group**:
A named bucket of Tags that organizes the filter. A Tag is in at most one Tag group.
_Avoid_: Category

**Unsorted**:
The YouTube tags on two or more videos that no Tag includes and that aren't Ignored: the queue the user sorts.
_Avoid_: Unclassified, pool

**Hand edit**:
A Tag the user added to, or removed from, one particular video, overriding what its includes say.
_Avoid_: Manual tag, override

**Merge**:
Folding one Tag into another: its includes and hand edits move to the other Tag, and it ceases to exist.

## Relationships

- A **Tag** includes many **YouTube tags**; a **YouTube tag** is included by at most one **Tag**, or is **Ignored**.
- **Tags** are flat: a **Tag** is never included by another **Tag**.
- A video's **Tags** are the Tags that include any of its **YouTube tags**, plus those **hand edits** added, minus those **hand edits** removed.
- A **Tag** that is also **Ignored** is a contradiction; the Tag wins.
