"""What the tag page and the card menus show. Reads only; tag_actions.py does the changing."""

import json
import re
import sqlite3

from webapp.db.groups import get_tag_groups
from webapp.db.tag_suggestions import get_suggestions_by_id
from webapp.db.tags import get_unclassified_tags

VIEWS = ("included", "could", "excluded")
_COULD_LIMIT = 60
_SEARCH_LIMIT = 500

_VIDEO_COUNT = "(SELECT COUNT(*) FROM video_tags vt WHERE vt.tag_id_fk = y.id)"
_SORTED_NAMES = "SELECT LOWER(pattern) FROM tag_aliases"
_BEST_FIRST = "ORDER BY v.is_hidden, v.yt_view_count DESC, v.id"


def _dicts(rows: sqlite3.Cursor) -> list[dict]:
    keys = [c[0] for c in rows.description]
    return [dict(zip(keys, r, strict=True)) for r in rows]


def get_tag_name(conn: sqlite3.Connection, tag_id: int) -> str | None:
    """None if there is no such Tag."""
    row = conn.execute("SELECT name FROM tags WHERE id = ? AND is_canonical = 1", (tag_id,)).fetchone()
    return row[0] if row else None


def get_sidebar(conn: sqlite3.Connection) -> dict:
    counts = dict(map(tuple, conn.execute(
        "SELECT tag_id_fk, COUNT(*) FROM video_tag_computed GROUP BY tag_id_fk")))
    tags = {i: {"id": i, "name": name, "videos": counts.get(i, 0)} for i, name in conn.execute(
        "SELECT id, name FROM tags WHERE is_canonical = 1 ORDER BY name")}
    groups = [{"id": g["id"], "name": g["name"],
               # popped, so a Tag shows once even if it is in two groups
               "tags": [tags.pop(m["id"]) for m in g["members"] if m["id"] in tags]}
              for g in get_tag_groups(conn)]
    return {
        "unsorted": get_unclassified_tags(conn, max_tags=0)[1],
        "ignored": conn.execute(
            "SELECT COUNT(*) FROM tags WHERE is_noise = 1 AND is_canonical = 0").fetchone()[0],
        "groups": groups,
        "ungrouped": list(tags.values()),
    }


def get_unsorted(conn: sqlite3.Connection) -> list[dict]:
    """`asked` is whether the AI has been asked about it, even if it had nothing to suggest."""
    suggestions = get_suggestions_by_id(conn)
    asked = dict(map(tuple, conn.execute(
        "SELECT t.name, t.id FROM tag_suggestions s JOIN tags t ON t.id = s.youtube_tag_id_fk")))
    return [{"name": t["name"], "videos": t["video_count"], "asked": t["name"] in asked,
             "suggestion": suggestions.get(asked.get(t["name"], -1))}
            for t in get_unclassified_tags(conn, max_tags=-1)[0]]


def get_videos(conn: sqlite3.Connection, tag_id: int | None = None, name: str | None = None) -> list[dict]:
    """Every video with this Tag, or with this YouTube tag if `name` is given. With tag_id,
    each also says whether it shows the Tag, which of the Tag's YouTube tags it has, and the hand edit
    ("added", "removed" or None)."""
    params: tuple
    if name is None:
        chosen, params = "SELECT video_id_fk FROM video_tag_computed WHERE tag_id_fk = ?", (tag_id,)
        shown = None  # all of them
    else:
        chosen = "SELECT vt.video_id_fk FROM video_tags vt JOIN tags y ON y.id = vt.tag_id_fk WHERE y.name = ?"
        params = (name.strip().lower(),)
        shown = {r[0] for r in conn.execute(
            "SELECT video_id_fk FROM video_tag_computed WHERE tag_id_fk = ?", (tag_id,))}
    rows = _dicts(conn.execute(
        f"SELECT v.id, v.video_id, v.title, v.thumbnail_url FROM videos v WHERE v.id IN ({chosen}) {_BEST_FIRST}", params))
    if tag_id is not None:
        via: dict[int, list[str]] = {}
        for video, youtube_tag in conn.execute(
                "SELECT DISTINCT i.video_id_fk, y.name FROM video_tag_includes i JOIN tags y ON y.id = i.via_tag_id "
                "WHERE i.tag_id_fk = ? ORDER BY y.name", (tag_id,)):
            via.setdefault(video, []).append(youtube_tag)
        edits = dict(map(tuple, conn.execute(
            "SELECT video_id_fk, kind FROM video_tag_edits WHERE tag_id_fk = ?", (tag_id,))))
        for r in rows:
            r.update(shown=shown is None or r["id"] in shown, via=via.get(r["id"], []), edit=edits.get(r["id"]))
    for r in rows:
        del r["id"]
    return rows


def get_tag(conn: sqlite3.Connection, tag_id: int) -> dict | None:
    name = get_tag_name(conn, tag_id)
    if name is None:
        return None
    shown = "SELECT video_id_fk FROM video_tag_computed WHERE tag_id_fk = ?"
    group = conn.execute(
        "SELECT m.group_id FROM tag_group_members m JOIN tag_groups g ON g.id = m.group_id "
        "WHERE m.canonical_tag_id = ? ORDER BY g.sort_order, g.name", (tag_id,)).fetchone()
    included = get_tag_list(conn, tag_id, "included")
    return {
        "id": tag_id,
        "name": name,
        "videos": conn.execute(f"SELECT COUNT(*) FROM ({shown})", (tag_id,)).fetchone()[0],
        "group_id": group[0] if group else None,
        "edits": _dicts(conn.execute(
            "SELECT v.video_id, v.title, e.kind FROM video_tag_edits e JOIN videos v ON v.id = e.video_id_fk "
            "WHERE e.tag_id_fk = ? ORDER BY e.kind, v.title", (tag_id,))),
        "counts": {
            "included": sum(not r["own"] for r in included),
            "could": len(get_tag_list(conn, tag_id, "could")),
            "excluded": len(get_tag_list(conn, tag_id, "excluded")),
            "shared": sum(bool(r["also_in"]) for r in included),
        },
    }


def _included_by(conn: sqlite3.Connection, names: list[str], except_tag: int | None) -> dict[str, list[str]]:
    result: dict[str, list[str]] = {}
    for name, tag in conn.execute(
            "SELECT DISTINCT LOWER(a.pattern), t.name FROM tag_aliases a JOIN tags t ON t.id = a.canonical_tag_id "
            "WHERE a.match_type = 'exact' AND t.id IS NOT ? "
            "AND LOWER(a.pattern) IN (SELECT value FROM json_each(?)) ORDER BY 2", (except_tag, json.dumps(names))):
        result.setdefault(name, []).append(tag)
    return result


def _words(tag_name: str) -> set[str]:
    """Its words, without a plural "s", so that "banjos" finds "banjo tabs" too."""
    return {w[:-1] if len(w) > 4 and w.endswith("s") and not w.endswith("ss") else w
            for w in re.findall(r"\w+", tag_name)}


def _shares_a_word(tag_words: set[str], name: str) -> bool:
    # Inside longer words too ("guitar" in "guitarist"), but only words long enough not to
    # turn up by chance.
    return bool(tag_words & set(re.findall(r"\w+", name))) or any(len(w) > 3 and w in name for w in tag_words)


def get_tag_list(conn: sqlite3.Connection, tag_id: int, view: str, search: str = "") -> list[dict]:
    """The YouTube tags in one of a Tag's VIEWS, most videos first."""
    own_name = get_tag_name(conn, tag_id)
    if own_name is None:
        return []
    search = search.strip().lower()
    if view == "included":
        rows = _dicts(conn.execute(f"""
            SELECT p.name, COALESCE({_VIDEO_COUNT}, 0) AS videos, p.own FROM (
                SELECT DISTINCT LOWER(pattern) AS name, 0 AS own FROM tag_aliases
                 WHERE canonical_tag_id = :tag AND match_type = 'exact' AND LOWER(pattern) != :own_name
                 UNION ALL SELECT :own_name, 1) p
              LEFT JOIN tags y ON y.name = p.name
             WHERE instr(p.name, :search) > 0 ORDER BY p.own DESC, videos DESC, p.name
        """, {"tag": tag_id, "own_name": own_name, "search": search}))
        for r in rows:
            r["own"] = bool(r["own"])
    elif view == "excluded":
        rows = _dicts(conn.execute(f"""
            SELECT y.name, {_VIDEO_COUNT} AS videos FROM tag_exclusions e JOIN tags y ON y.id = e.youtube_tag_id_fk
             WHERE e.tag_id_fk = ? AND instr(y.name, ?) > 0 ORDER BY videos DESC, y.name
        """, (tag_id, search)))
    elif search:
        rows = _dicts(conn.execute(f"""
            SELECT y.name, {_VIDEO_COUNT} AS videos, y.is_noise AS ignored, y.is_canonical AS is_tag,
                   EXISTS (SELECT 1 FROM tag_exclusions e
                            WHERE e.tag_id_fk = :tag AND e.youtube_tag_id_fk = y.id) AS excluded
              FROM tags y
             WHERE instr(y.name, :search) > 0 AND y.id != :tag AND y.name NOT IN (
                   SELECT LOWER(pattern) FROM tag_aliases WHERE canonical_tag_id = :tag AND match_type = 'exact')
             ORDER BY y.name != :search, videos DESC, y.name LIMIT {_SEARCH_LIMIT}
        """, {"tag": tag_id, "search": search}))
        for r in rows:
            r.update({k: bool(r[k]) for k in ("ignored", "is_tag", "excluded")})
    else:
        rows = _dicts(conn.execute(f"""
            SELECT y.name, {_VIDEO_COUNT} AS videos FROM (
                SELECT vt.tag_id_fk, COUNT(*) AS shared FROM video_tags vt
                 WHERE vt.video_id_fk IN (SELECT video_id_fk FROM video_tag_computed WHERE tag_id_fk = :tag)
                 GROUP BY vt.tag_id_fk) s
              JOIN tags y ON y.id = s.tag_id_fk
             WHERE y.is_canonical = 0 AND y.is_noise = 0 AND y.name NOT IN ({_SORTED_NAMES})
               AND y.id NOT IN (SELECT youtube_tag_id_fk FROM tag_exclusions WHERE tag_id_fk = :tag)
             ORDER BY s.shared DESC, y.name
        """, {"tag": tag_id}))
        words = _words(own_name)
        if not rows:  # an empty Tag has no videos to learn from, so go by its name alone
            rows = _dicts(conn.execute(f"""
                SELECT y.name, COUNT(*) AS videos FROM tags y JOIN video_tags vt ON vt.tag_id_fk = y.id
                 WHERE y.is_canonical = 0 AND y.is_noise = 0 AND y.name NOT IN ({_SORTED_NAMES})
                   AND y.id NOT IN (SELECT youtube_tag_id_fk FROM tag_exclusions WHERE tag_id_fk = ?)
                 GROUP BY y.id ORDER BY videos DESC, y.name""", (tag_id,)))
            rows = [r for r in rows if _shares_a_word(words, r["name"])]
        rows.sort(key=lambda r: not _shares_a_word(words, r["name"]))  # stable
        rows = rows[:_COULD_LIMIT]
    also = _included_by(conn, [r["name"] for r in rows], tag_id)
    return [{**r, "also_in": also.get(r["name"], [])} for r in rows]


def _effect(conn: sqlite3.Connection, youtube_tag_id: int, tag_id: int, included: bool) -> int:
    """How many videos would lose the Tag by excluding this YouTube tag, or gain it by including it."""
    has_it = "SELECT video_id_fk FROM video_tags WHERE tag_id_fk = :yt"
    shown = "SELECT video_id_fk FROM video_tag_computed WHERE tag_id_fk = :tag"
    edited = "SELECT video_id_fk FROM video_tag_edits WHERE tag_id_fk = :tag"
    other = "SELECT video_id_fk FROM video_tag_includes WHERE tag_id_fk = :tag AND via_tag_id != :yt"
    # Every hand edit settles the matter by itself, whichever way it goes.
    unaffected = f"{edited} UNION {other if included else shown}"
    return conn.execute(f"SELECT COUNT(*) FROM ({has_it} EXCEPT SELECT * FROM ({unaffected}))",
                        {"yt": youtube_tag_id, "tag": tag_id}).fetchone()[0]


def get_youtube_tag(conn: sqlite3.Connection, name: str, tag_id: int | None = None) -> dict | None:
    """One YouTube tag. With tag_id, also whether that Tag includes it and what changing that does."""
    name = name.strip().lower()
    included_by = _dicts(conn.execute(
        "SELECT DISTINCT t.id, t.name FROM tag_aliases a JOIN tags t ON t.id = a.canonical_tag_id "
        "WHERE a.match_type = 'exact' AND LOWER(a.pattern) = ? ORDER BY t.name", (name,)))
    row = conn.execute("SELECT id, is_noise, is_canonical FROM tags WHERE name = ?", (name,)).fetchone()
    if row is None and not included_by:
        return None
    # An include may name something on no video, which then has no row.
    yt_id, ignored, is_tag = row if row else (-1, 0, 0)
    has_it = "SELECT video_id_fk FROM video_tags WHERE tag_id_fk = ?"
    included = tag_id is not None and (tag_id == yt_id or tag_id in [t["id"] for t in included_by])
    excluded_from = {r[0] for r in conn.execute(
        "SELECT tag_id_fk FROM tag_exclusions WHERE youtube_tag_id_fk = ?", (yt_id,))}
    return {
        "name": name,
        "videos": conn.execute(f"SELECT COUNT(*) FROM ({has_it})", (yt_id,)).fetchone()[0],
        "ignored": bool(ignored),
        "is_tag": bool(is_tag),
        "included_by": included_by,
        "related": [r[0] for r in conn.execute(
            f"SELECT t.name FROM video_tags vt JOIN tags t ON t.id = vt.tag_id_fk WHERE vt.video_id_fk IN ({has_it}) "
            "AND t.id != ? GROUP BY t.id ORDER BY COUNT(*) DESC, t.name LIMIT 8", (yt_id, yt_id))],
        "common_tags": [t for t in _dicts(conn.execute(
            f"SELECT t.id, t.name, COUNT(*) AS videos FROM video_tag_computed c JOIN tags t ON t.id = c.tag_id_fk "
            f"WHERE c.video_id_fk IN ({has_it}) GROUP BY t.id ORDER BY videos DESC, t.name", (yt_id,)))
            if t["id"] not in excluded_from][:3],
        "included": included,
        "excluded": tag_id in excluded_from,
        "effect": None if tag_id is None or tag_id == yt_id else _effect(conn, yt_id, tag_id, included),
    }


def get_ignored(conn: sqlite3.Connection, search: str = "") -> list[dict]:
    return _dicts(conn.execute(
        f"SELECT y.name, {_VIDEO_COUNT} AS videos FROM tags y WHERE y.is_noise = 1 AND y.is_canonical = 0 "
        "AND instr(y.name, ?) > 0 ORDER BY videos DESC, y.name", (search.strip().lower(),)))


def get_tag_reasons(conn: sqlite3.Connection, video_id: str) -> dict | None:
    """Why a video shows each of its Tags, and which the user removed that would come back."""
    video = conn.execute("SELECT id FROM videos WHERE video_id = ?", (video_id,)).fetchone()
    if video is None:
        return None
    via: dict[int, list[str]] = {}
    for tag_id, name in conn.execute(
            "SELECT DISTINCT i.tag_id_fk, y.name FROM video_tag_includes i JOIN tags y ON y.id = i.via_tag_id "
            "WHERE i.video_id_fk = ? ORDER BY y.name", (video[0],)):
        via.setdefault(tag_id, []).append(name)
    edits = {r[0]: r[1] for r in conn.execute(
        "SELECT tag_id_fk, kind FROM video_tag_edits WHERE video_id_fk = ?", (video[0],))}
    shown = conn.execute("SELECT t.id, t.name FROM video_tag_computed c JOIN tags t ON t.id = c.tag_id_fk "
                         "WHERE c.video_id_fk = ? ORDER BY t.name", (video[0],)).fetchall()
    removed = [i for i, kind in edits.items() if kind == "removed" and i in via]
    return {
        "shown": [{"id": i, "name": n, "via": via.get(i, []), "by_hand": edits.get(i) == "added"} for i, n in shown],
        "removed": [t for t in _dicts(conn.execute("SELECT id, name FROM tags WHERE is_canonical = 1 ORDER BY name"))
                    if t["id"] in removed],
    }
