"""What each action on the tag page does. The page itself decides none of this.

Every action on YouTube tags works the same way: read the state of the ones it touches,
work out the state they should have, write it. That makes many as easy as one, and undo is
writing the earlier state back.
"""

import copy
import json
import sqlite3
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field

from webapp.db.errors import TagActionError, TagNameTaken
from webapp.db.tags import merge_in_transaction, third_tag_with_name

# {name: {"includes": [[tag id, stored pattern], ...], "ignored": bool, "excluded_from": [tag id]}}
# The pattern is kept as stored: some have capitals, and two Tags can only include the same
# YouTube tag as two different capitalizations of it.
State = dict[str, dict]
# What the page showed: {name: {"in": [Tag names], "ignored": bool, or left out if not shown}}
Seen = dict[str, dict]


@dataclass(frozen=True)
class ActionResult:
    names: list[str]     # the YouTube tags that changed
    tag_id: int | None   # the Tag given or moved, if any
    undo: dict = field(repr=False)  # JSON-safe; pass to undo_action
    changed: int = 0     # videos, for actions on videos


@contextmanager
def _writing(conn: sqlite3.Connection) -> Iterator[None]:
    """One transaction that owns the write lock from the first read, so another browser tab
    can't change something between our looking and our writing."""
    if not conn.in_transaction:
        conn.execute("BEGIN IMMEDIATE")
    with conn:
        yield


def clean_name(name: str) -> str:
    return name.strip().lower()


def require_tag(conn: sqlite3.Connection, tag_id: int) -> str:
    """The Tag's name."""
    row = conn.execute("SELECT name FROM tags WHERE id = ? AND is_canonical = 1", (tag_id,)).fetchone()
    if row is None:
        raise TagActionError("That Tag no longer exists")
    return row[0]


def _read_state(conn: sqlite3.Connection, names: list[str]) -> State:
    listed = json.dumps(names)
    state: State = {}
    for name, ignored in conn.execute(
            "SELECT name, is_noise FROM tags WHERE name IN (SELECT value FROM json_each(?))", (listed,)):
        state[name] = {"includes": [], "ignored": bool(ignored), "excluded_from": []}
    unknown = [n for n in names if n not in state]
    if unknown:
        raise TagActionError(f"No YouTube tag is called “{unknown[0]}”")
    for name, tag_id, pattern in conn.execute(
            "SELECT LOWER(pattern), canonical_tag_id, pattern FROM tag_aliases WHERE match_type = 'exact' "
            "AND LOWER(pattern) IN (SELECT value FROM json_each(?)) ORDER BY 2, 3", (listed,)):
        state[name]["includes"].append([tag_id, pattern])
    for name, tag_id in conn.execute(
            "SELECT t.name, e.tag_id_fk FROM tag_exclusions e JOIN tags t ON t.id = e.youtube_tag_id_fk "
            "WHERE t.name IN (SELECT value FROM json_each(?)) ORDER BY 2", (listed,)):
        state[name]["excluded_from"].append(tag_id)
    return state


def _write_state(conn: sqlite3.Connection, state: State) -> None:
    listed = json.dumps(list(state))
    conn.execute("DELETE FROM tag_aliases WHERE match_type = 'exact' "
                 "AND LOWER(pattern) IN (SELECT value FROM json_each(?))", (listed,))
    conn.execute("DELETE FROM tag_exclusions WHERE youtube_tag_id_fk IN "
                 "(SELECT id FROM tags WHERE name IN (SELECT value FROM json_each(?)))", (listed,))
    conn.executemany("UPDATE tags SET is_noise = ? WHERE name = ?",
                     [(s["ignored"], name) for name, s in state.items()])
    conn.executemany("INSERT INTO tag_aliases (canonical_tag_id, pattern, match_type) VALUES (?, ?, 'exact')",
                     [i for s in state.values() for i in s["includes"]])
    conn.executemany("INSERT INTO tag_exclusions (tag_id_fk, youtube_tag_id_fk) "
                     "SELECT ?, id FROM tags WHERE name = ?",
                     [(tag_id, name) for name, s in state.items() for tag_id in s["excluded_from"]])


def _check_seen(conn: sqlite3.Connection, state: State, seen: Seen) -> None:
    """Refuse if another tab has changed one of these since the page showed it."""
    tag_names = dict(conn.execute("SELECT id, name FROM tags WHERE is_canonical = 1").fetchall())
    for name, shown in seen.items():
        now = state.get(clean_name(name))
        if now is None:
            continue
        tags_now = {tag_names.get(i[0]) for i in now["includes"]}
        if tags_now != set(shown["in"]) or shown.get("ignored", now["ignored"]) != now["ignored"]:
            raise TagActionError(f"“{name}” has changed since this page showed it. Look again.")


def _start(conn: sqlite3.Connection, names: list[str], seen: Seen | None = None) -> tuple[State, State]:
    """(before, a copy to change)"""
    names = list(dict.fromkeys(clean_name(n) for n in names))
    if not names:
        raise TagActionError("Nothing is selected")
    # An include's YouTube tag may be on no video, and then its name has no row yet.
    conn.execute("INSERT OR IGNORE INTO tags (name) SELECT DISTINCT LOWER(pattern) FROM tag_aliases "
                 "WHERE match_type = 'exact' AND LOWER(pattern) IN (SELECT value FROM json_each(?))",
                 (json.dumps(names),))
    before = _read_state(conn, names)
    before = {n: before[n] for n in names}  # in the order asked for
    _check_seen(conn, before, seen or {})
    return before, copy.deepcopy(before)


def _finish(conn: sqlite3.Connection, before: State, after: State, tag_id: int | None = None,
            **extra: dict) -> ActionResult:
    changed = [n for n in before if before[n] != after[n]]
    after = {n: after[n] for n in changed}
    _write_state(conn, after)
    undo = {"before": {n: before[n] for n in changed}, "after": after, **extra}
    return ActionResult(changed, tag_id, undo)


def _refuse_tags(conn: sqlite3.Connection, names: list[str], instead: str) -> None:
    row = conn.execute("SELECT name FROM tags WHERE is_canonical = 1 "
                       "AND name IN (SELECT value FROM json_each(?))", (json.dumps(names),)).fetchone()
    if row:
        raise TagActionError(f"“{row[0]}” is a Tag. {instead}")


def _give(after: State, tag_id: int) -> None:
    for name, s in after.items():
        s["includes"] = [[tag_id, name]]
        s["ignored"] = False
        s["excluded_from"] = [t for t in s["excluded_from"] if t != tag_id]


def include(conn: sqlite3.Connection, tag_id: int, names: list[str], seen: Seen | None = None) -> ActionResult:
    """This Tag includes these YouTube tags, and no other Tag does."""
    with _writing(conn):
        own = require_tag(conn, tag_id)
        before, after = _start(conn, names, seen)
        before.pop(own, None)  # always included
        after.pop(own, None)
        _refuse_tags(conn, list(after), "Merge it instead.")
        _give(after, tag_id)
        return _finish(conn, before, after, tag_id)


def exclude(conn: sqlite3.Connection, tag_id: int, names: list[str], seen: Seen | None = None) -> ActionResult:
    """This Tag stops including them and is never offered them again. Other Tags keep theirs."""
    with _writing(conn):
        own = require_tag(conn, tag_id)
        before, after = _start(conn, names, seen)
        if own in after:
            raise TagActionError(f"“{own}” is the Tag's own name, so it is always included")
        for s in after.values():
            s["includes"] = [i for i in s["includes"] if i[0] != tag_id]
            s["excluded_from"] = sorted({*s["excluded_from"], tag_id})
        return _finish(conn, before, after, tag_id)


def ignore(conn: sqlite3.Connection, names: list[str], seen: Seen | None = None) -> ActionResult:
    with _writing(conn):
        before, after = _start(conn, names, seen)
        _refuse_tags(conn, list(after), "Delete the Tag first.")
        for s in after.values():
            s["includes"], s["ignored"] = [], True
        return _finish(conn, before, after)


def unignore(conn: sqlite3.Connection, names: list[str], seen: Seen | None = None) -> ActionResult:
    with _writing(conn):
        before, after = _start(conn, names, seen)
        for s in after.values():
            s["ignored"] = False
        return _finish(conn, before, after)


def _edits_of(conn: sqlite3.Connection, tag_id: int, video_ids: list[str]) -> dict[str, str | None]:
    """{video id: the user's edit of this Tag on it, or None}"""
    found = {r[0]: r[1] for r in conn.execute(
        "SELECT v.video_id, e.kind FROM videos v LEFT JOIN video_tag_edits e "
        "ON e.video_id_fk = v.id AND e.tag_id_fk = ? WHERE v.video_id IN (SELECT value FROM json_each(?))",
        (tag_id, json.dumps(video_ids)))}
    if len(found) < len(set(video_ids)):
        raise TagActionError("One of those videos is no longer in the library")
    return found


def _set_edits(conn: sqlite3.Connection, tag_id: int, edits: dict[str, str | None]) -> None:
    conn.executemany("DELETE FROM video_tag_edits WHERE tag_id_fk = ? "
                     "AND video_id_fk = (SELECT id FROM videos WHERE video_id = ?)", [(tag_id, v) for v in edits])
    conn.executemany("INSERT INTO video_tag_edits (video_id_fk, tag_id_fk, kind) "
                     "SELECT id, ?, ? FROM videos WHERE video_id = ?",
                     [(tag_id, kind, v) for v, kind in edits.items() if kind])


def _edit_videos(conn: sqlite3.Connection, tag_id: int, video_ids: list[str],
                 edit: Callable[[str | None, bool], str | None]) -> ActionResult:
    """edit(the user's edit now, whether an include covers the video) -> their edit after."""
    with _writing(conn):
        require_tag(conn, tag_id)
        if not video_ids:
            raise TagActionError("Nothing is selected")
        before = _edits_of(conn, tag_id, video_ids)
        covered = {r[0] for r in conn.execute(
            "SELECT v.video_id FROM video_tag_includes i JOIN videos v ON v.id = i.video_id_fk "
            "WHERE i.tag_id_fk = ?", (tag_id,))}
        after = {v: edit(kind, v in covered) for v, kind in before.items()}
        changed = [v for v in before if before[v] != after[v]]
        after = {v: after[v] for v in changed}
        _set_edits(conn, tag_id, after)
        undo = {"tag": tag_id, "edits_before": {v: before[v] for v in changed}, "edits_after": after}
        return ActionResult([], tag_id, undo, len(changed))


def remove_from_videos(conn: sqlite3.Connection, tag_id: int, video_ids: list[str]) -> ActionResult:
    """Take the Tag off these videos by hand; what it includes stays the same. An earlier
    removal is kept even where nothing overrules it now: an include may come back."""
    return _edit_videos(conn, tag_id, video_ids,
                        lambda kind, covered: "removed" if covered or kind == "removed" else None)


def put_back_on_videos(conn: sqlite3.Connection, tag_id: int, video_ids: list[str]) -> ActionResult:
    """Reverse removals, so that each of these videos has the Tag again."""
    return _edit_videos(conn, tag_id, video_ids,
                        lambda kind, covered: kind if kind != "removed" else None if covered else "added")


def forget_edits(conn: sqlite3.Connection, tag_id: int, video_ids: list[str]) -> ActionResult:
    """Let what the Tag includes decide for these videos again."""
    return _edit_videos(conn, tag_id, video_ids, lambda kind, covered: None)


def _groups_of(conn: sqlite3.Connection, tag_id: int) -> list[int]:
    return [r[0] for r in conn.execute(
        "SELECT group_id FROM tag_group_members WHERE canonical_tag_id = ? ORDER BY 1", (tag_id,))]


def _set_groups(conn: sqlite3.Connection, tag_id: int, group_ids: list[int]) -> None:
    for group_id in group_ids:
        if conn.execute("SELECT 1 FROM tag_groups WHERE id = ?", (group_id,)).fetchone() is None:
            raise TagActionError("That group no longer exists")
    conn.execute("DELETE FROM tag_group_members WHERE canonical_tag_id = ?", (tag_id,))
    conn.executemany("INSERT INTO tag_group_members (group_id, canonical_tag_id) VALUES (?, ?)",
                     [(group_id, tag_id) for group_id in group_ids])


def move_tags(conn: sqlite3.Connection, groups: dict[int, int | None]) -> ActionResult:
    """{Tag id: its new group's id, or None for no group}"""
    moves = []
    with _writing(conn):
        for tag_id, group_id in groups.items():
            require_tag(conn, tag_id)
            before = _groups_of(conn, tag_id)
            after = [] if group_id is None else [group_id]
            _set_groups(conn, tag_id, after)
            moves.append({"tag": tag_id, "before": before, "after": after})
    return ActionResult([], None, {"moves": moves})


def move_tag(conn: sqlite3.Connection, tag_id: int, group_id: int | None) -> ActionResult:
    return move_tags(conn, {tag_id: group_id})


def create_tag_row(conn: sqlite3.Connection, name: str, group_id: int | None) -> tuple[int, bool]:
    """(Tag id, whether its row is new). Without a transaction, for callers with more to do.
    The caller must take the name from any Tag that includes it."""
    name = clean_name(name)
    if not name:
        raise TagActionError("A Tag needs a name")
    if "," in name:  # cards join a video's Tags with commas
        raise TagActionError("A Tag's name can't have a comma in it")
    row = conn.execute("SELECT id, is_canonical FROM tags WHERE name = ?", (name,)).fetchone()
    if row and row[1]:
        raise TagNameTaken(name, row[0])
    if row:
        tag_id = row[0]
        conn.execute("UPDATE tags SET is_canonical = 1 WHERE id = ?", (tag_id,))
    else:
        tag_id = conn.execute("INSERT INTO tags (name, is_canonical) VALUES (?, 1)", (name,)).lastrowid
    if group_id is not None:
        _set_groups(conn, tag_id, [group_id])
    # Suggestions to create it now suggest it, so that they follow a rename or a merge. They
    # keep new_name in case creating it is undone.
    conn.execute("UPDATE tag_suggestions SET kind = 'tag', tag_id_fk = ? WHERE kind = 'new' AND new_name = ?",
                 (tag_id, name))
    return tag_id, row is None


def free_own_name(after: State, name: str) -> None:
    """A new Tag's name can't also be included by another Tag, or be Ignored."""
    after[name]["includes"], after[name]["ignored"] = [], False


def include_in_new_tag(conn: sqlite3.Connection, new_name: str, names: list[str],
                       group_id: int | None, seen: Seen | None = None) -> ActionResult:
    with _writing(conn):
        own = clean_name(new_name)
        if not names:
            raise TagActionError("Nothing is selected")
        _refuse_tags(conn, [clean_name(n) for n in names if clean_name(n) != own], "Merge it instead.")
        tag_id, inserted = create_tag_row(conn, own, group_id)
        before, after = _start(conn, [*names, own], seen)
        _give(after, tag_id)
        free_own_name(after, own)
        created = {"tag": tag_id, "inserted": inserted, "groups": _groups_of(conn, tag_id)}
        result = _finish(conn, before, after, tag_id, created=created)
        return ActionResult([n for n in before if n in result.names or n == own and own in names],
                            tag_id, result.undo)


def new_tag(conn: sqlite3.Connection, name: str, group_id: int | None) -> int:
    with _writing(conn):
        tag_id, _ = create_tag_row(conn, name, group_id)
        before, after = _start(conn, [name])
        free_own_name(after, clean_name(name))
        _finish(conn, before, after)
        return tag_id


def rename_tag(conn: sqlite3.Connection, tag_id: int, new_name: str, take_name: bool = False) -> int:
    """The renamed Tag's id, which is a different one.

    A Tag's row is also the YouTube tag of that name, so the row can't be renamed. Instead
    the new name becomes a Tag and the old one is merged into it, leaving the old name as an
    include.
    """
    with _writing(conn):
        name = clean_name(new_name)
        if require_tag(conn, tag_id) == name:
            return tag_id
        new_id, _ = create_tag_row(conn, name, None)
        before, after = _start(conn, [name])
        free_own_name(after, name)
        _finish(conn, before, after)
        # Moved here, not by the merge: that drops a hand-removal wherever the target
        # already shows, but these are the user's edits to this very Tag.
        conn.execute("UPDATE video_tag_edits SET tag_id_fk = ? WHERE tag_id_fk = ?", (new_id, tag_id))
        merge_in_transaction(conn, tag_id, new_id, take_name)
        return new_id


def preview_new_tag(conn: sqlite3.Connection, name: str) -> dict:
    """What making a Tag of this name would do: how many videos have it as a YouTube tag, and
    which Tag includes it now."""
    name = clean_name(name)
    row = conn.execute("SELECT id, is_canonical FROM tags WHERE name = ?", (name,)).fetchone()
    if row and row[1]:
        return {"videos": 0, "taken_from": None, "existing_tag_id": row[0]}
    owner = conn.execute(
        "SELECT t.name FROM tag_aliases a JOIN tags t ON t.id = a.canonical_tag_id "
        "WHERE a.match_type = 'exact' AND LOWER(a.pattern) = ? ORDER BY t.name", (name,)).fetchone()
    videos = conn.execute("SELECT COUNT(*) FROM video_tags WHERE tag_id_fk = ?",
                          (row[0] if row else None,)).fetchone()[0]
    return {"videos": videos, "taken_from": owner[0] if owner else None, "existing_tag_id": None}


def _tags_by_video(conn: sqlite3.Connection) -> set[tuple[int, int]]:
    return {(r[0], r[1]) for r in conn.execute("SELECT video_id_fk, tag_id_fk FROM video_tag_computed")}


def preview_merge(conn: sqlite3.Connection, source_id: int, target_id: int) -> dict:
    """How many videos' Tags would change, found by merging and taking it back. third_tag is
    the Tag that must give up the source's name first, if any."""
    require_tag(conn, source_id)
    require_tag(conn, target_id)
    third = third_tag_with_name(conn, source_id, target_id)
    conn.execute("BEGIN IMMEDIATE")
    try:
        before = _tags_by_video(conn)
        merge_in_transaction(conn, source_id, target_id, take_name=True)
        changed = {video for video, _ in before ^ _tags_by_video(conn)}
    finally:
        conn.rollback()
    return {"videos": len(changed), "third_tag": third}


def _uncreate_tag(conn: sqlite3.Connection, created: dict, names: set[str]) -> None:
    """Undo creating a Tag, unless anything has been done with it since."""
    tag_id = created["tag"]
    require_tag(conn, tag_id)
    others = {r[0] for r in conn.execute(
        "SELECT LOWER(pattern) FROM tag_aliases WHERE canonical_tag_id = ?", (tag_id,))}
    used = conn.execute(
        "SELECT EXISTS (SELECT 1 FROM video_tag_edits WHERE tag_id_fk = :t) "
        "OR EXISTS (SELECT 1 FROM tag_exclusions WHERE tag_id_fk = :t)", {"t": tag_id}).fetchone()[0]
    if others - names or used or _groups_of(conn, tag_id) != created["groups"]:
        raise _ChangedSince
    conn.execute("DELETE FROM tag_group_members WHERE canonical_tag_id = ?", (tag_id,))
    conn.execute("UPDATE tag_suggestions SET kind = 'new', tag_id_fk = NULL WHERE tag_id_fk = ? "
                 "AND new_name = (SELECT name FROM tags WHERE id = ?)", (tag_id, tag_id))
    conn.execute("DELETE FROM tag_suggestions WHERE tag_id_fk = ?", (tag_id,))
    conn.execute("UPDATE tags SET is_canonical = 0 WHERE id = ?", (tag_id,))


class _ChangedSince(Exception):
    pass


def undo_action(conn: sqlite3.Connection, undo: dict) -> None:
    """Put back what an action changed; all of it, or nothing if any of it changed since."""
    try:
        with _writing(conn):
            _undo(conn, undo)
    except (_ChangedSince, TagActionError) as exc:
        raise TagActionError("Can't undo that: it has changed since") from exc
    except (KeyError, IndexError, TypeError, AttributeError, sqlite3.Error) as exc:
        raise TagActionError("Can't undo that") from exc


def _undo(conn: sqlite3.Connection, undo: dict) -> None:
    if "moves" in undo:
        for move in undo["moves"]:
            require_tag(conn, move["tag"])
            if _groups_of(conn, move["tag"]) != move["after"]:
                raise _ChangedSince
            _set_groups(conn, move["tag"], move["before"])
        return
    if "edits_after" in undo:
        tag_id, edits = undo["tag"], undo["edits_after"]
        require_tag(conn, tag_id)
        if _edits_of(conn, tag_id, list(edits)) != edits:
            raise _ChangedSince
        _set_edits(conn, tag_id, undo["edits_before"])
        return
    before, after, created = undo["before"], undo["after"], undo.get("created")
    if _read_state(conn, list(after)) != after:
        raise _ChangedSince
    if created:
        _uncreate_tag(conn, created, set(after))
    for s in before.values():
        for tag_id in [i[0] for i in s["includes"]] + s["excluded_from"]:
            require_tag(conn, tag_id)
    _write_state(conn, before)
    if created and created["inserted"]:
        # Its row was made for it. If YouTube has used the name since, it stays as that.
        conn.execute("DELETE FROM tags WHERE id = ? AND id NOT IN (SELECT tag_id_fk FROM video_tags)",
                     (created["tag"],))
