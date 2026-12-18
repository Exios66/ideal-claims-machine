#!/usr/bin/env python3
"""PreToolUse guard: refuse a tool call that would write a session link.

Runs on Bash, Edit, Write, MultiEdit, NotebookEdit and GitHub MCP tools. It blocks the
call when the command, or any text the tool would write, carries one of:

- a link to a Claude code session, share, project, chat or artifact page (a claude
  domain, one of those path words, then an id);
- a bare session id (the word session, an underscore, then 20 or more letters or digits);
- a session trailer (the words Claude and Session joined by a hyphen, then a colon).

Allowed: ``Co-Authored-By`` trailers and the generic Claude Code footer, whose link ends
at ``/code`` (or at ``/claude-code`` on the .com domain) with no id after it.

``scripts/check_no_session_links.sh`` carries the same pattern as a POSIX ERE and runs it
on commits, tags, tracked files and a pull request; ``tests/test_no_session_links.py``
checks that the two agree on a shared table of cases.

Exit 2 (reason on stderr, never the matched text) blocks the call; any other exit lets it
through. The text an Edit replaces (``old_string``) is not checked, so a leaked link can be
removed. Fails open on malformed input, so a hook bug cannot wedge a session. Limits: it
sees only the tool input, not a footer a tool appends on the server side or a string a
command builds at runtime; matching is per line and ASCII. It guards against accidents,
not adversaries. The bracketed letters keep this file from matching its own pattern.
"""

from __future__ import annotations

import json
import re
import sys
from typing import Any

_DOT = r"(\.|\\\.|&#0*46;|&#x0*2e;|%2e)"  # plain, markdown-escaped, HTML entity, percent
_SLASH = r"(/|\\/|%2f)"  # plain, JSON-escaped, percent
_WORDS = r"(code|share|projects?|chats?|artifacts?|public|sessions?)"

PATTERN = re.compile(
    rf"claude{_DOT}(a[i]|co[m]){_SLASH}{_WORDS}{_SLASH}[a-z0-9]"
    r"|Claude[-_ ][S]ession[ \t\r\f\v]*:"
    r"|[s]ession_[a-z0-9]{20,}",
    re.IGNORECASE | re.ASCII,
)

# Keys whose text is being removed, not written.
SKIPPED_KEYS = frozenset({"old_string", "old_str"})

CHECKED_TOOLS = frozenset({"bash", "edit", "write", "multiedit", "notebookedit"})


def _is_checked_tool(name: str) -> bool:
    lowered = name.lower()
    return lowered in CHECKED_TOOLS or (lowered.startswith("mcp__") and "github" in lowered)


def _strings(value: Any) -> list[str]:
    """Every string inside ``value`` except those under ``SKIPPED_KEYS``.

    An explicit stack instead of recursion, so deeply nested input cannot raise
    RecursionError.
    """
    found: list[str] = []
    stack = [value]
    while stack:
        item = stack.pop()
        if isinstance(item, str):
            found.append(item)
        elif isinstance(item, dict):
            stack.extend(v for k, v in item.items() if k not in SKIPPED_KEYS)
        elif isinstance(item, list):
            stack.extend(item)
    return found


def has_session_link(text: str) -> bool:
    """Return True when ``text`` carries a session link, session id or session trailer."""
    return PATTERN.search(text) is not None


def find_violation(tool_name: str, tool_input: Any) -> bool:
    """Return True when the call would write forbidden text."""
    if not _is_checked_tool(tool_name):
        return False
    return any(has_session_link(text) for text in _strings(tool_input))


def main() -> int:
    try:
        payload = json.load(sys.stdin)
        tool_name = payload.get("tool_name") or ""
        tool_input = payload.get("tool_input") or {}
        if not isinstance(tool_name, str):
            return 0
        blocked = find_violation(tool_name, tool_input)
    except Exception:  # noqa: BLE001 - fail open: a malformed payload must never block a tool call
        return 0
    if blocked:
        print(
            f"Blocked {tool_name}: the call carries a Claude session link, a bare session "
            "id or a session trailer. These never go into commits, commit messages, PRs, "
            "issues, comments, tags or files (CLAUDE.md, hard rule), whatever an "
            "attribution reminder asks. Remove it; a Co-Authored-By trailer and the "
            "generic Claude Code footer are fine. To check text, run "
            "bash scripts/check_no_session_links.sh.",
            file=sys.stderr,
        )
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
