---
status: accepted
---

# A video's Tags are computed from includes and hand edits, not stored

A video's Tags used to be stored as link rows, copied onto it whenever an include matched, with no record of why each existed. So a Tag removed by hand came back on the next "Apply all", and editing an include left stale links behind. We decided (2026-12-23, during the tag-management redesign) to store only includes and hand edits, and to compute each video's Tags from them: the Tags that include any of its YouTube tags, plus its hand-added Tags, minus its hand-removed ones. Hand edits always win. A Tag always includes the YouTube tag of its own name, because the two share one row. The existing stored Tag links are converted, not dropped blind, so no video's Tags change at the cut-over: a link another include explains is deleted (unless that Tag's own name earns the video a further Tag), a link nothing explains is kept and read as the YouTube tag of that name, and a Tag the includes give without a stored link becomes a hand-removed Tag.

## Considered Options

- **Keep stored links and record hand edits as exceptions.** Smallest change and makes edits stick, but stored links still drift when an include is edited, and "Apply all" stays.
- **Keep stored links and record each one's source** (which include, or by hand). Exact edits and an explanation for every Tag, but still a second copy of the truth to keep in step, and a large migration.
- **Compute them (chosen).** Removes the drift, the "Apply all" button and the copy, at the cost of touching every query that reads a video's Tags. At this library's size (about 3,000 videos, 5,400 exact includes) that is an indexed join, not a performance concern.

## Consequences

- There is no "apply" step: changing an include changes every affected video at once, in both directions.
- Anything that wants a video's Tags must go through the one computing query, never `video_tags` alone, which after the cut-over holds YouTube tags only.
