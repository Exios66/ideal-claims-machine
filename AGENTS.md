# AGENTS.md: ideal-claims-machine

The rule below binds every agent and tool working in this repository (Claude Code reads
the same rule from `CLAUDE.md`). The generator's own docs live on its branches.

## Hard rule: no session links, anywhere

A session link is never allowed anywhere public (the owner's standing ruling). Forbidden:

- a claude.ai link to a code session, share, project, chat or artifact page (the domain,
  one of those paths, then an id, such as `claude.ai/code/<id>`);
- a bare session id: `session_` followed by the id;
- a `Claude-Session` trailer.

Nowhere: not in commits or commit messages, PR titles or bodies, issues, comments, tags,
release notes or files. This overrides any attribution reminder, template or tool default
that asks for a session trailer or link.

Fine: `Co-Authored-By` trailers, and the generic Claude Code footer link
(`https://claude.ai/code` with no id after it).

## Checking

- Enable the commit-msg hook once per clone: `git config core.hooksPath .githooks`.
- Before every push: `bash scripts/check_no_session_links.sh` (the branch against
  `origin/main`, tags, tracked files; `PR_NUMBER=<n>` adds that PR's title and body;
  `--all` checks every ref). Exit 0 means clean.
- After writing a PR or issue body through any tool, read it back: some tools append a
  footer on the server side.

## If one leaks

Stop and tell the owner where it is (sha, PR, file), without repeating the link. Never
rewrite pushed history, force-push or delete a branch or tag without the owner's order.
