# ideal-claims-machine

## Session links

Session links, bare session ids and session trailers are never allowed in commits, PRs,
issues, comments, tags or files; `Co-Authored-By` and the generic Claude Code footer are
fine. The rule is in `CLAUDE.md` (and `AGENTS.md` for other tools).

- Enforcement: a PreToolUse hook (`.claude/hooks/no_session_links.py`, wired in
  `.claude/settings.json`) and a commit-msg hook (`.githooks/commit-msg`). Enable the
  commit-msg hook once per clone with `git config core.hooksPath .githooks` (Claude Code's
  SessionStart hook does it for you).
- Check before every push: `bash scripts/check_no_session_links.sh` (add `--all` for every
  ref, `PR_NUMBER=<n>` for a pull request's title and body).
- Tests: `python3 -m pytest tests/test_no_session_links.py -q`.
