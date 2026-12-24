from __future__ import annotations

import os
from typing import Any

DEFAULT_MODEL = "claude-haiku-4-5-20251001"
MAX_NAMES = 500  # YouTube tags to ask about in one request
_TIMEOUT = 180.0  # seconds; the library's own default is ten minutes
_SUGGEST_MAX_TOKENS = 8192
_GROUP_ASSIGN_MAX_TOKENS = 1024

# Sentinel `canonical` value marking a suggestion group as noise rather than a
# real category. Stored in the suggestions table and recognized on apply.
NOISE_CANONICAL = "_noise"


class LLMError(RuntimeError):
    """Base for every failure of an LLM-backed feature.

    Deliberately not an OSError: the previous code raised EnvironmentError, which
    is an alias of OSError, so any upstream `except OSError` would have caught a
    missing API key as if it were a file or socket failure.
    """


class LLMUnavailableError(LLMError):
    """The anthropic package is missing, or no API key is configured."""


class LLMRequestError(LLMError):
    """The API call itself failed — timeout, rate limit, 5xx, or a rejected key.

    This is the *recurring* failure, unlike the two setup failures above, so it
    gets its own class and its own user-facing copy: telling someone to check
    whether `anthropic` is installed when the real problem is a 429 sends them to
    debug the wrong thing.
    """


class LLMResponseError(LLMError):
    """The model replied, but not in the shape we require."""


def _client():
    """The Anthropic client, or LLMUnavailableError explaining what's missing."""
    try:
        import anthropic
    except ImportError as exc:
        raise LLMUnavailableError(
            "The 'anthropic' package is required for LLM tag suggestions. "
            "Install it with: pip install anthropic"
        ) from exc
    api_key = os.environ.get("ANTHROPIC_API_KEY")
    if not api_key:
        raise LLMUnavailableError("ANTHROPIC_API_KEY environment variable is not set")
    return anthropic.Anthropic(api_key=api_key, timeout=_TIMEOUT, max_retries=1)


def _call_tool(*, system: str, tool: dict, user_message: str, model: str, max_tokens: int) -> dict[str, Any]:
    """Force one tool call and return its input, or raise LLMResponseError."""
    try:
        response = _client().messages.create(
            model=model,
            max_tokens=max_tokens,
            system=system,
            tools=[tool],
            tool_choice={"type": "tool", "name": tool["name"]},
            messages=[{"role": "user", "content": user_message}],
        )
    except LLMError:
        raise  # _client()'s own "not installed" / "no key" failures pass through
    except Exception as exc:
        # Broad on purpose: `anthropic` is an optional dependency, so we cannot name
        # its exception types here without importing it at module scope. Everything
        # the SDK raises (APIConnectionError, APITimeoutError, RateLimitError,
        # APIStatusError, AuthenticationError) subclasses its own APIError, which is
        # a plain Exception — so before this existed, a timeout propagated past the
        # routes' `except LLMError` and became a bare 500 page.
        raise LLMRequestError(f"The Anthropic API call failed: {exc}") from exc
    tool_use = next((b for b in response.content if b.type == "tool_use"), None)
    if tool_use is None:
        raise LLMResponseError(f"LLM did not call the {tool['name']} tool")
    if response.stop_reason == "max_tokens":
        raise LLMResponseError("The answer was cut short")
    return tool_use.input


_SYSTEM_PROMPT = """You are organizing tags from a personal YouTube video library into canonical categories.

Rules:
1. Map unclassified tags to EXISTING canonical tags whenever possible — strongly prefer existing over creating new ones
2. Only include a tag in assignments if you are reasonably confident it belongs there
3. Mark as noise: hashtags, year numbers, video quality descriptors (HD, 4K), generic words (video, watch), creator names, collab tags
4. Leave tags in unassigned if they don't fit any existing canonical and aren't worth a new category on their own
5. Call the categorize_tags tool with your complete analysis"""

_TOOL = {
    "name": "categorize_tags",
    "description": "Submit the complete categorization of unclassified tags.",
    "input_schema": {
        "type": "object",
        "properties": {
            "assignments": {
                "type": "array",
                "description": "Tags mapped to canonical categories",
                "items": {
                    "type": "object",
                    "properties": {
                        "canonical": {
                            "type": "string",
                            "description": "Canonical tag name — prefer existing ones listed above",
                        },
                        "members": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": "Unclassified tag names that belong to this canonical",
                        },
                        "confidence": {
                            "type": "string",
                            "enum": ["high", "medium", "low"],
                        },
                    },
                    "required": ["canonical", "members", "confidence"],
                },
            },
            "noise": {
                "type": "array",
                "items": {"type": "string"},
                "description": "Tags that are noise/spam and should not be canonicalized",
            },
            "unassigned": {
                "type": "array",
                "items": {"type": "string"},
                "description": "Tags that couldn't be confidently categorized",
            },
        },
        "required": ["assignments", "noise", "unassigned"],
    },
}


def is_available() -> bool:
    """True if the anthropic package is installed and ANTHROPIC_API_KEY is set."""
    try:
        import anthropic  # noqa: F401
    except ImportError:
        return False
    return bool(os.environ.get("ANTHROPIC_API_KEY"))


def _strings(value: Any) -> list[str]:
    return [v.strip().lower() for v in value if isinstance(v, str)] if isinstance(value, list) else []


def suggest_for(names: list[str], tags: list[dict], model: str = DEFAULT_MODEL) -> list[dict]:
    """Ask where each of these YouTube tags belongs. Raises an LLMError.

    `tags` are the user's Tags, {"name", "videos"}. Returns, for each name it had an answer
    for, {"name", "kind": "tag"|"new"|"ignore", "tag", "new_name"}.
    """
    lines = ["Existing canonical tags:"] if tags else ["No canonical tags yet."]
    lines += [f"  {t['name']} ({t['videos']} videos)" for t in tags]
    lines += ["", f"Unclassified tags to categorize ({len(names)}):"]
    lines += [f'  "{name}"' for name in names]
    reply = _call_tool(system=_SYSTEM_PROMPT, tool=_TOOL, user_message="\n".join(lines),
                       model=model, max_tokens=_SUGGEST_MAX_TOKENS)

    existing = {t["name"] for t in tags}
    unanswered = set(names)
    rows: list[dict] = []

    def answer(members: Any, kind: str, tag: str | None = None, new_name: str | None = None) -> None:
        for name in _strings(members):
            if name in unanswered:  # the first answer counts, and only for names we asked about
                unanswered.remove(name)
                rows.append({"name": name, "kind": kind, "tag": tag, "new_name": new_name})

    assignments = reply.get("assignments")
    for item in assignments if isinstance(assignments, list) else []:
        target = next(iter(_strings([item.get("canonical")])), "") if isinstance(item, dict) else ""
        if target in existing:
            answer(item.get("members"), "tag", tag=target)
        elif target:
            answer(item.get("members"), "new", new_name=target)
    answer(reply.get("noise"), "ignore")
    return rows


_GROUP_ASSIGN_SYSTEM = """\
You are assigning canonical YouTube library tags to organizational display groups.

Rules:
1. Use ONLY the exact group names provided — do not invent new group names.
2. Only assign a canonical if it clearly fits the group's theme.
3. Leave in "ungrouped" if no group fits well or the fit is ambiguous.
4. Call the assign_to_groups tool with your complete analysis.\
"""

_GROUP_ASSIGN_TOOL = {
    "name": "assign_to_groups",
    "description": "Submit group assignments for the provided canonical tags.",
    "input_schema": {
        "type": "object",
        "properties": {
            "assignments": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "canonical": {
                            "type": "string",
                            "description": "Exact canonical tag name from the list",
                        },
                        "group": {
                            "type": "string",
                            "description": "Exact group name from the provided list",
                        },
                    },
                    "required": ["canonical", "group"],
                },
            },
            "ungrouped": {
                "type": "array",
                "items": {"type": "string"},
                "description": "Canonical tag names that don't fit any group",
            },
        },
        "required": ["assignments", "ungrouped"],
    },
}


def _build_group_assign_message(
    ungrouped_canonicals: list[dict],
    groups: list[dict],
) -> str:
    lines = ["Groups (with current members for context):"]
    for g in groups:
        member_names = ", ".join(m["name"] for m in g.get("members", []))
        lines.append(f"  {g['name']}" + (f" — e.g. {member_names}" if member_names else ""))
    lines.append("")
    lines.append(f"Canonical tags to assign ({len(ungrouped_canonicals)}):")
    for t in ungrouped_canonicals:
        alias_str = ", ".join(t["aliases"][:5]) if t.get("aliases") else ""
        count = t.get("video_count", 0)
        line = f"  \"{t['name']}\" ({count} video{'s' if count != 1 else ''})"
        if alias_str:
            line += f" — aliases: {alias_str}"
        lines.append(line)
    return "\n".join(lines)


def suggest_group_assignments(
    ungrouped_canonicals: list[dict],
    groups: list[dict],
    model: str = DEFAULT_MODEL,
) -> list[dict]:
    """
    Ask the LLM to assign ungrouped canonical tags to existing groups.

    Returns a list of {"canonical_id": int, "canonical_name": str,
                        "group_id": int, "group_name": str}.
    Raises an LLMError as in suggest_for.
    """
    tool_input = _call_tool(
        system=_GROUP_ASSIGN_SYSTEM,
        tool=_GROUP_ASSIGN_TOOL,
        user_message=_build_group_assign_message(ungrouped_canonicals, groups),
        model=model,
        max_tokens=_GROUP_ASSIGN_MAX_TOKENS,
    )

    canonical_by_name = {t["name"]: t for t in ungrouped_canonicals}
    group_by_name = {g["name"]: g for g in groups}

    result = []
    assignments = tool_input.get("assignments")
    for item in assignments if isinstance(assignments, list) else []:
        if not isinstance(item, dict):
            continue
        canonical_name = str(item.get("canonical", "")).strip()
        group_name = str(item.get("group", "")).strip()
        canonical = canonical_by_name.get(canonical_name)
        group = group_by_name.get(group_name)
        if canonical and group:
            result.append({
                "canonical_id": canonical["id"],
                "canonical_name": canonical_name,
                "group_id": group["id"],
                "group_name": group_name,
            })
    return result
