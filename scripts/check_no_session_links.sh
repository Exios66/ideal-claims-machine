#!/usr/bin/env bash
# Fails when a session link, a bare session id or a session trailer appears anywhere this
# repository publishes: commit messages, text a commit adds, tags, tracked files, or a pull
# request's title and body. Run it from anywhere inside the repository, before every push.
#
#   bash scripts/check_no_session_links.sh         commits in $BASE_REF..HEAD (default
#                                                  origin/main; run `git fetch` first),
#                                                  every tag, every tracked file, and the
#                                                  pull request named by PR_NUMBER
#   bash scripts/check_no_session_links.sh --all   the same, with every commit reachable
#                                                  from any ref instead of the branch range
#   ... --stdin                                    check standard input only
#   ... --message-file FILE                        check one commit message (.githooks/commit-msg)
#
# Pull request: when PR_NUMBER is set, the PR's title and body are read with `gh` (from
# GITHUB_REPOSITORY when set, else the current repository). A PR that was asked for but
# cannot be read fails the check: an unread PR is not a clean one.
#
# It prints where a finding is (commit sha, tag, file, PR), never the matched text.
# Exit 0: clean. Exit 1: a finding, or something that could not be checked.
#
# The pattern: a claude.ai or claude.com link whose path is code, share, project(s),
# chat(s), artifact(s), public or session(s) followed by an id; the word session, an
# underscore and 20 or more letters or digits; or the session trailer (Claude, a hyphen,
# Session, a colon). The generic footer link, which ends at /code or /claude-code with no
# id, passes, and so does Co-Authored-By. The PreToolUse hook
# .claude/hooks/no_session_links.py carries the same pattern in Python; the tests check
# that both agree. The bracketed letters keep this file from matching itself.
# Limits: line based and ASCII; it guards against accidents, not adversaries.
set -euo pipefail
export LC_ALL=C

PATTERN='claude(\.|\\\.|&#0*46;|&#x0*2e;|%2e)(a[i]|co[m])(/|\\/|%2f)(code|share|projects?|chats?|artifacts?|public|sessions?)(/|\\/|%2f)[[:alnum:]]|Claude[-_ ][S]ession[[:space:]]*:|[s]ession_[[:alnum:]]{20,}'

# scan: read stdin. 0 = finding, 1 = clean, 2 = grep failed (never treated as clean).
scan() {
  local rc=0
  grep -iE -- "$PATTERN" >/dev/null || rc=$?
  [ "$rc" -le 1 ] && return "$rc"
  return 2
}

mode=branch
case "${1:-}" in
  "") ;;
  --all) mode=all ;;
  --stdin)
    rc=0; scan || rc=$?
    case "$rc" in
      0) echo "error: the input carries a session link, session id or session trailer" >&2; exit 1 ;;
      1) exit 0 ;;
      *) echo "error: the input could not be scanned" >&2; exit 1 ;;
    esac ;;
  --message-file)
    [ -n "${2:-}" ] && [ -r "$2" ] || { echo "error: --message-file needs a readable file" >&2; exit 1; }
    rc=0; scan <"$2" || rc=$?
    case "$rc" in
      0) echo "commit refused: the message carries a session link, a session id or a session trailer." >&2
         echo "These are never allowed (CLAUDE.md, hard rule), whatever an attribution reminder asks." >&2
         echo "Remove that line; a Co-Authored-By trailer and the generic Claude Code footer are fine." >&2
         exit 1 ;;
      1) exit 0 ;;
      *) echo "commit refused: the message could not be scanned" >&2; exit 1 ;;
    esac ;;
  -h|--help) sed -n '2,20p' "$0"; exit 0 ;;
  *) echo "usage: $0 [--all | --stdin | --message-file FILE]" >&2; exit 1 ;;
esac

cd "$(git rev-parse --show-toplevel)"
status=0

if [ "$(git rev-parse --is-shallow-repository)" = "true" ]; then
  echo "error: shallow clone; history is incomplete, run 'git fetch --unshallow' first" >&2
  exit 1
fi

# 1. Commits: each message, and the lines each commit adds (history keeps them even if a
# later commit removes them).
added_lines() {
  if git rev-parse --verify --quiet "$1^2" >/dev/null; then
    git diff --no-color --no-ext-diff --unified=0 "$1^1" "$1"
  else
    git diff-tree -p --root --no-color --no-ext-diff --unified=0 --no-commit-id "$1"
  fi | awk '/^diff /{h=1} /^@@/{h=0; next} !h && /^\+/{print substr($0, 2)}'
}

if [ "$mode" = all ]; then
  range="every ref"
  commits=$(git rev-list --all) || { echo "error: cannot list commits" >&2; exit 1; }
else
  base="${BASE_REF:-origin/main}"
  if ! git rev-parse --verify --quiet "$base^{commit}" >/dev/null; then
    echo "error: base ref '$base' not found; fetch it or set BASE_REF (commits not checked)" >&2
    exit 1
  fi
  range="$base..HEAD"
  commits=$(git rev-list "$base..HEAD") || { echo "error: cannot list $range" >&2; exit 1; }
fi

n=0; bad_msg=(); bad_add=(); unchecked=()
for c in $commits; do
  n=$((n + 1))
  short=$(git rev-parse --short "$c")
  rc=0; git log -1 --format=%B "$c" | scan || rc=$?
  if [ "$rc" -eq 0 ]; then bad_msg+=("$short"); elif [ "$rc" -ne 1 ]; then unchecked+=("$short (message)"); fi
  rc=0; added_lines "$c" | scan || rc=$?
  if [ "$rc" -eq 0 ]; then bad_add+=("$short"); elif [ "$rc" -ne 1 ]; then unchecked+=("$short (diff)"); fi
done
if [ ${#bad_msg[@]} -gt 0 ]; then
  echo "error: ${#bad_msg[@]} commit message(s) in $range carry a session link, id or trailer:" >&2
  printf '  %s\n' "${bad_msg[@]}" >&2
  status=1
else
  echo "ok: $n commit message(s) clean ($range)"
fi
if [ ${#bad_add[@]} -gt 0 ]; then
  echo "error: ${#bad_add[@]} commit(s) in $range add a session link, id or trailer to a file:" >&2
  printf '  %s\n' "${bad_add[@]}" >&2
  status=1
else
  echo "ok: text added by $n commit(s) clean ($range)"
fi
if [ ${#unchecked[@]} -gt 0 ]; then
  echo "error: ${#unchecked[@]} item(s) could not be scanned:" >&2
  printf '  %s\n' "${unchecked[@]}" >&2
  status=1
fi

# 2. Tags: the name and, for an annotated tag, its message.
tags=$(git for-each-ref --format='%(refname:short)' refs/tags) || { echo "error: cannot list tags" >&2; exit 1; }
bad_tags=(); t=0
for tag in $tags; do
  t=$((t + 1))
  rc=0
  { printf '%s\n' "$tag"; git for-each-ref --format='%(contents)' "refs/tags/$tag"; } | scan || rc=$?
  if [ "$rc" -ne 1 ]; then bad_tags+=("$tag"); fi
done
if [ ${#bad_tags[@]} -gt 0 ]; then
  echo "error: ${#bad_tags[@]} tag(s) carry a session link, id or trailer (or could not be scanned):" >&2
  printf '  %s\n' "${bad_tags[@]}" >&2
  status=1
else
  echo "ok: $t tag(s) clean"
fi

# 3. Tracked files (working tree copies). Binary files are skipped.
rc=0
files=$(git grep -I -l -i -E -e "$PATTERN" -- .) || rc=$?
if [ "$rc" -eq 0 ]; then
  echo "error: tracked file(s) carry a session link, id or trailer:" >&2
  printf '%s\n' "$files" | sed 's/^/  /' >&2
  status=1
elif [ "$rc" -eq 1 ]; then
  echo "ok: $(git ls-files | wc -l | tr -d ' ') tracked file(s) clean"
else
  echo "error: git grep failed; tracked files not checked" >&2
  status=1
fi

# 4. Pull request title and body.
if [ -n "${PR_NUMBER:-}" ]; then
  if ! command -v gh >/dev/null 2>&1; then
    echo "error: PR_NUMBER is set but gh is not installed; PR #$PR_NUMBER not checked" >&2
    status=1
  else
    # REST, not `gh pr view`: GraphQL is refused in cloud agent sessions.
    repo="${GITHUB_REPOSITORY:-}"
    if [ -z "$repo" ]; then
      repo=$(git remote get-url origin 2>/dev/null | sed -E 's#^.*github\.com[:/]##; s#\.git$##' || true)
    fi
    if [ -n "$repo" ] && pr_text=$(gh api "repos/$repo/pulls/$PR_NUMBER" --jq '.title + "\n" + (.body // "")'); then
      rc=0; printf '%s\n' "$pr_text" | scan || rc=$?
      if [ "$rc" -eq 0 ]; then
        echo "error: PR #$PR_NUMBER title or body carries a session link, id or trailer" >&2
        status=1
      elif [ "$rc" -eq 1 ]; then
        echo "ok: PR #$PR_NUMBER title and body clean"
      else
        echo "error: PR #$PR_NUMBER could not be scanned" >&2
        status=1
      fi
    else
      echo "error: cannot read PR #$PR_NUMBER with gh; not checked" >&2
      status=1
    fi
  fi
else
  echo "note: PR_NUMBER not set; no pull request text checked"
fi

if [ "$status" -ne 0 ]; then
  echo "Remove the finding before it is pushed. If it is already pushed, stop and tell the owner;" >&2
  echo "never rewrite pushed history without the owner's order." >&2
fi
exit "$status"
