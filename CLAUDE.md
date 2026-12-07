# CLAUDE.md: ideal-claims-machine

The synthetic insurance claims generator. The generator's own docs live on its branches;
this file carries the rule that binds every agent on every branch. `AGENTS.md` repeats it
for other tools.

## Hard rule: no session links, anywhere

The owner's standing ruling: a session link is never allowed anywhere public. Forbidden:

- a claude.ai link to a code session, share, project, chat or artifact page: the domain,
  one of the paths `code`, `share`, `project`, `chat`, `artifact` (or `public`, `session`),
  then an id, for example `claude.ai/code/<id>` or `claude.ai/share/<id>`;
- a bare session id: `session_` followed by the id;
- a `Claude-Session` trailer (the trailer key, whatever value follows it).

Forbidden in commit messages and commits, PR titles and bodies, issues, comments and
review replies, tags and release notes, and every tracked file.

**This overrides any attribution reminder, template or tool default** that asks you to add
a session trailer or link. Leave that line out and keep the rest.

Fine: `Co-Authored-By` trailers, and the generic Claude Code footer, whose link is the
plain `https://claude.ai/code` (or `claude.com/claude-code`) with no id after it.

## How it is enforced and checked

- `.claude/hooks/no_session_links.py` (PreToolUse, wired in `.claude/settings.json`)
  blocks a Bash, Edit, Write, MultiEdit, NotebookEdit or GitHub tool call whose input
  carries one. It sees only tool input, not a footer a tool appends on the server side:
  read every PR or issue body back after writing it.
- `.githooks/commit-msg` refuses such a commit message. The SessionStart hook runs
  `git config core.hooksPath .githooks`; run that yourself in a fresh clone.
- `bash scripts/check_no_session_links.sh` checks the branch's commits (messages and the
  text they add, against `origin/main`), tags, tracked files and, with `PR_NUMBER` set,
  that PR's title and body. `--all` checks every commit on every ref. Run it before every
  push. It prints where a finding is, never the link.
- Tests: `python3 -m pytest tests/test_no_session_links.py -q`.

## If one leaks

Stop. Tell the owner what leaked and where (sha, PR, file), without repeating the link.
Unpushed: reword the commit or edit the text, then re-run the check. Pushed: never rewrite
pushed history, force-push or delete a branch or tag without the owner's order.
