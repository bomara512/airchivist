"""The AI's answer for each YouTube tag, kept so it is never asked the same thing twice."""

import sqlite3

from webapp.db.tags import get_unclassified_tags

# Resolved when read, not when saved: a "new" name may have become a Tag since, and the
# user may have excluded the suggested Tag.
_ANSWERS = """
    SELECT s.youtube_tag_id_fk AS youtube_tag_id,
           CASE WHEN s.kind = 'new' AND t.id IS NOT NULL THEN 'tag' ELSE s.kind END AS kind,
           t.id AS tag_id, COALESCE(t.name, s.new_name) AS name
      FROM tag_suggestions s
      LEFT JOIN tags t ON t.is_canonical = 1
           AND CASE s.kind WHEN 'tag' THEN t.id = s.tag_id_fk ELSE t.name = s.new_name END
     WHERE s.kind != 'none'
       AND NOT (s.kind = 'tag' AND t.id IS NULL)
       AND NOT EXISTS (SELECT 1 FROM tag_exclusions e
                        WHERE e.tag_id_fk = t.id AND e.youtube_tag_id_fk = s.youtube_tag_id_fk)"""


def get_suggestions_by_id(conn: sqlite3.Connection) -> dict[int, dict]:
    """{YouTube tag id: {"kind": "tag"|"new"|"ignore", "tag_id", "name"}}"""
    return {r[0]: {"kind": r[1], "tag_id": r[2], "name": r[3]} for r in conn.execute(_ANSWERS)}


def names_to_ask(conn: sqlite3.Connection, retry_none: bool = False) -> list[str]:
    """Unsorted YouTube tags the AI hasn't been asked about, most videos first. With
    retry_none, also those whose answer was nothing, or a Tag the user has since excluded."""
    unsorted, _ = get_unclassified_tags(conn, max_tags=-1)
    done = "SELECT youtube_tag_id_fk FROM tag_suggestions"
    if retry_none:
        done = f"SELECT youtube_tag_id FROM ({_ANSWERS})"
    answered = {r[0] for r in conn.execute(f"SELECT name FROM tags WHERE id IN ({done})")}
    return [t["name"] for t in unsorted if t["name"] not in answered]


def save_suggestions(conn: sqlite3.Connection, asked: list[str], suggestions: list[dict]) -> None:
    """Store an answer for every name in `asked`; no usable answer is stored as "none"."""
    tags = {r[0]: r[1] for r in conn.execute("SELECT name, id FROM tags WHERE is_canonical = 1")}
    answers = {s["name"].strip().lower(): s for s in suggestions}
    rows: list[tuple[str, int | None, str | None, str]] = []
    for name in asked:
        answer = answers.get(name, {})
        kind = answer.get("kind")
        wanted = (answer.get("tag") if kind == "tag" else answer.get("new_name")) or ""
        wanted = wanted.strip().lower()
        if kind in ("tag", "new") and wanted in tags:
            rows.append(("tag", tags[wanted], None, name))
        elif kind == "new" and wanted and "," not in wanted:  # a Tag's name can't have one
            rows.append(("new", None, wanted, name))
        else:
            rows.append(("ignore" if kind == "ignore" else "none", None, None, name))
    with conn:
        conn.executemany(
            "INSERT OR REPLACE INTO tag_suggestions (youtube_tag_id_fk, kind, tag_id_fk, new_name) "
            "SELECT id, ?, ?, ? FROM tags WHERE name = ?", rows)
