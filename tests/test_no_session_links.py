"""Tests for the session-link guard: the PreToolUse hook, the commit-msg hook and the
full check script, and that the hook's Python pattern and the script's ERE agree.

Every forbidden string is built from parts at runtime, so this file never matches the
pattern itself (the check script scans tracked files, this one included).
"""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path
from types import ModuleType

import pytest

ROOT = Path(__file__).resolve().parent.parent
HOOK = ROOT / ".claude" / "hooks" / "no_session_links.py"
SCRIPT = ROOT / "scripts" / "check_no_session_links.sh"
COMMIT_MSG = ROOT / ".githooks" / "commit-msg"

# Parts. Joined at runtime only.
DOMAIN = "claude" + "." + "ai"
DOMAIN_COM = "claude" + "." + "com"
SID = "sess" + "ion_" + "01AbCdEfGhIjKlMnOpQrStUv"
UUID = "0a1b2c3d-4e5f-6789-abcd-ef0123456789"
TRAILER = "Claude" + "-" + "Session" + ":"

# (id, text, forbidden). The shared table: hook, script and commit-msg hook all read it.
CASES: list[tuple[str, str, bool]] = [
    ("code-session-link", f"https://{DOMAIN}/code/{SID}", True),
    ("code-link-other-id", f"see https://{DOMAIN}/code/abc123", True),
    ("share-link", f"https://{DOMAIN}/share/{UUID}", True),
    ("project-link", f"https://{DOMAIN}/project/{UUID}", True),
    ("projects-link", f"https://{DOMAIN}/projects/{UUID}", True),
    ("chat-link", f"https://{DOMAIN}/chat/{UUID}", True),
    ("artifact-link", f"https://{DOMAIN}/artifacts/{UUID}", True),
    ("public-artifact-link", f"https://{DOMAIN}/public/artifacts/{UUID}", True),
    ("link-no-scheme-uppercase", f"{DOMAIN.upper()}/CODE/{SID.upper()}", True),
    ("link-markdown-escaped-dot", "claude" + "\\." + "ai" + f"/share/{UUID}", True),
    ("link-percent-encoded", "claude" + "%2e" + "ai" + "%2f" + "chat" + "%2f" + UUID, True),
    ("link-json-escaped-slash", DOMAIN + "\\/code\\/" + SID, True),
    ("link-dot-com-session", f"https://{DOMAIN_COM}/code/{SID}", True),
    ("bare-session-id", f"ran in {SID} yesterday", True),
    ("trailer", f"{TRAILER} https://{DOMAIN}/code/{SID}", True),
    ("trailer-no-value", TRAILER, True),
    ("trailer-lowercase-space", TRAILER.lower().replace(":", " :"), True),
    ("generic-footer-link", f"https://{DOMAIN}/code", False),
    ("generic-footer-link-slash", f"https://{DOMAIN}/code/", False),
    ("generic-footer-markdown", f"Generated with [Claude Code](https://{DOMAIN}/code)", False),
    ("generic-footer-dot-com", f"Generated with [Claude Code](https://{DOMAIN_COM}/claude-code)", False),
    ("co-authored-by", "Co-Authored-By: Claude <noreply@anthropic.com>", False),
    ("short-session-word", "session_id = load_session_state()", False),
    ("plain-prose", "Claude sessions are not linked here.", False),
    ("homepage", f"https://{DOMAIN}", False),
]
FORBIDDEN = [c for c in CASES if c[2]]
ALLOWED = [c for c in CASES if not c[2]]


def _ids(cases: list[tuple[str, str, bool]]) -> list[str]:
    return [c[0] for c in cases]


def _load_hook() -> ModuleType:
    spec = importlib.util.spec_from_file_location("no_session_links_hook", HOOK)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _run_hook(payload: object) -> subprocess.CompletedProcess[str]:
    data = payload if isinstance(payload, str) else json.dumps(payload)
    return subprocess.run(
        [sys.executable, str(HOOK)], input=data, capture_output=True, text=True, check=False
    )


def _script_flags(text: str) -> bool:
    """True when the check script's ERE finds ``text`` (its --stdin mode)."""
    proc = subprocess.run(
        ["bash", str(SCRIPT), "--stdin"], input=text, capture_output=True, text=True, check=False
    )
    assert proc.returncode in (0, 1), proc.stderr
    return proc.returncode == 1


def _git_env(tmp_path: Path) -> dict[str, str]:
    """A hermetic git environment: no system or user config, a fixed identity, no signing."""
    gitconfig = tmp_path / "gitconfig"
    gitconfig.write_text(
        "[user]\n\tname = Test\n\temail = test@example.invalid\n"
        "[commit]\n\tgpgsign = false\n[tag]\n\tgpgsign = false\n"
        "[init]\n\tdefaultBranch = main\n"
    )
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=str(gitconfig))
    return env


def _git(repo: Path, env: dict[str, str], *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-C", str(repo), *args], env=env, capture_output=True, text=True, check=False
    )


@pytest.fixture
def repo(tmp_path: Path) -> tuple[Path, dict[str, str]]:
    """A temporary repository with one clean base commit, marked as `base`."""
    env = _git_env(tmp_path)
    path = tmp_path / "repo"
    path.mkdir()
    assert _git(path, env, "init", "-q").returncode == 0
    (path / "README.md").write_text("clean\n")
    _git(path, env, "add", ".")
    assert _git(path, env, "commit", "-q", "-m", "base").returncode == 0
    _git(path, env, "branch", "base")
    env["BASE_REF"] = "base"
    return path, env


def _check(repo_path: Path, env: dict[str, str], *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["bash", str(SCRIPT), *args],
        cwd=repo_path,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


# --- The PreToolUse hook -------------------------------------------------------------


@pytest.mark.parametrize(("case_id", "text", "forbidden"), FORBIDDEN, ids=_ids(FORBIDDEN))
def test_hook_blocks_each_forbidden_form_without_echoing_it(
    case_id: str, text: str, forbidden: bool
) -> None:
    """Exit 2 on every forbidden form, and the reason never repeats the matched text."""
    proc = _run_hook({"tool_name": "Bash", "tool_input": {"command": f"git commit -m '{text}'"}})
    assert proc.returncode == 2
    assert text not in proc.stderr and text not in proc.stdout
    assert "Blocked Bash" in proc.stderr


@pytest.mark.parametrize(("case_id", "text", "forbidden"), ALLOWED, ids=_ids(ALLOWED))
def test_hook_allows_generic_footer_and_co_authored_by(
    case_id: str, text: str, forbidden: bool
) -> None:
    """The generic footer, Co-Authored-By and ordinary text pass."""
    proc = _run_hook({"tool_name": "Write", "tool_input": {"file_path": "x", "content": text}})
    assert proc.returncode == 0, proc.stderr


@pytest.mark.parametrize(
    "tool_name",
    ["Bash", "Edit", "Write", "MultiEdit", "NotebookEdit", "mcp__github__create_pull_request"],
)
def test_hook_checks_every_writing_tool(tool_name: str) -> None:
    """Each tool in the matcher is checked, including text nested in lists (MultiEdit)."""
    link = f"https://{DOMAIN}/share/{UUID}"
    payload = {"tool_name": tool_name, "tool_input": {"edits": [{"new_string": link}]}}
    assert _run_hook(payload).returncode == 2


def test_hook_ignores_edit_old_string_so_a_leak_can_be_removed() -> None:
    """An Edit that removes a link (it is only in old_string) is allowed."""
    payload = {
        "tool_name": "Edit",
        "tool_input": {"file_path": "x", "old_string": f"{TRAILER} {SID}", "new_string": ""},
    }
    assert _run_hook(payload).returncode == 0


def test_hook_ignores_read_only_tools() -> None:
    """A tool outside the matcher (Read) is never blocked."""
    assert _run_hook({"tool_name": "Read", "tool_input": {"file_path": SID}}).returncode == 0


@pytest.mark.parametrize("payload", ["not json", "[]", '{"tool_name": 5}', ""])
def test_hook_fails_open_on_malformed_input(payload: str) -> None:
    """Malformed input never blocks a call (a hook bug must not wedge a session)."""
    assert _run_hook(payload).returncode == 0


# --- The commit-msg hook -------------------------------------------------------------


def _commit(repo_path: Path, env: dict[str, str], message: str) -> subprocess.CompletedProcess[str]:
    return _git(
        repo_path,
        env,
        "-c",
        f"core.hooksPath={COMMIT_MSG.parent}",
        "commit",
        "-q",
        "--allow-empty",
        "-m",
        f"subject line\n\n{message}",
    )


@pytest.mark.parametrize(("case_id", "text", "forbidden"), CASES, ids=_ids(CASES))
def test_commit_msg_hook_refuses_forbidden_and_allows_the_rest(
    repo: tuple[Path, dict[str, str]], case_id: str, text: str, forbidden: bool
) -> None:
    """A real `git commit` through .githooks/commit-msg is refused exactly on the forbidden forms."""
    path, env = repo
    proc = _commit(path, env, text)
    if forbidden:
        assert proc.returncode != 0
        assert "commit refused" in proc.stderr
        assert text not in proc.stderr
    else:
        assert proc.returncode == 0, proc.stderr


# --- The full check script -----------------------------------------------------------


def test_script_passes_a_clean_repository(repo: tuple[Path, dict[str, str]]) -> None:
    """No finding: exit 0, and every section reports ok."""
    path, env = repo
    proc = _check(path, env)
    assert proc.returncode == 0, proc.stderr
    assert "commit message(s) clean" in proc.stdout
    assert "tag(s) clean" in proc.stdout
    assert "tracked file(s) clean" in proc.stdout


def test_script_finds_a_planted_commit_message_and_names_only_the_sha(
    repo: tuple[Path, dict[str, str]],
) -> None:
    """A trailer in a branch commit's message fails, naming the sha and not the link."""
    path, env = repo
    (path / "a.txt").write_text("a\n")
    _git(path, env, "add", "a.txt")
    link = f"https://{DOMAIN}/code/{SID}"
    _git(path, env, "commit", "-q", "-m", f"work\n\n{TRAILER} {link}")
    sha = _git(path, env, "rev-parse", "--short", "HEAD").stdout.strip()
    proc = _check(path, env)
    assert proc.returncode == 1
    assert "commit message(s)" in proc.stderr and sha in proc.stderr
    assert link not in proc.stdout + proc.stderr and SID not in proc.stdout + proc.stderr


def test_script_finds_a_link_added_then_removed_by_commits(
    repo: tuple[Path, dict[str, str]],
) -> None:
    """Text a commit adds is checked even when a later commit removes it (history keeps it)."""
    path, env = repo
    (path / "notes.md").write_text(f"see https://{DOMAIN}/chat/{UUID}\n")
    _git(path, env, "add", "notes.md")
    _git(path, env, "commit", "-q", "-m", "add notes")
    (path / "notes.md").write_text("clean\n")
    _git(path, env, "commit", "-q", "-am", "clean notes")
    proc = _check(path, env)
    assert proc.returncode == 1
    assert "add a session link" in proc.stderr


def test_script_finds_a_planted_tracked_file(repo: tuple[Path, dict[str, str]]) -> None:
    """A bare session id in a tracked file fails, naming the file only."""
    path, env = repo
    (path / "docs").mkdir()
    (path / "docs" / "leak.md").write_text(f"ran in {SID}\n")
    _git(path, env, "add", "docs/leak.md")  # tracked, not committed: the working tree is scanned
    env = dict(env, BASE_REF="HEAD")
    proc = _check(path, env)
    assert proc.returncode == 1
    assert "docs/leak.md" in proc.stderr
    assert SID not in proc.stdout + proc.stderr


def test_script_finds_a_planted_annotated_tag(repo: tuple[Path, dict[str, str]]) -> None:
    """An annotated tag whose message carries a link fails, naming the tag."""
    path, env = repo
    _git(path, env, "tag", "-a", "v0.0.1", "-m", f"release https://{DOMAIN}/share/{UUID}")
    proc = _check(path, env)
    assert proc.returncode == 1
    assert "v0.0.1" in proc.stderr


def test_script_all_finds_a_commit_on_another_branch(repo: tuple[Path, dict[str, str]]) -> None:
    """--all checks every ref: a leak on a branch HEAD does not reach is found."""
    path, env = repo
    _git(path, env, "switch", "-q", "-c", "side")
    _git(path, env, "commit", "-q", "--allow-empty", "-m", f"side\n\n{TRAILER} x")
    _git(path, env, "switch", "-q", "main")
    assert _check(path, env).returncode == 0
    assert _check(path, env, "--all").returncode == 1


def test_script_refuses_a_missing_base_ref(repo: tuple[Path, dict[str, str]]) -> None:
    """A base ref that does not exist is an error, never a silent clean pass."""
    path, env = repo
    proc = _check(path, dict(env, BASE_REF="no-such-ref"))
    assert proc.returncode == 1
    assert "not found" in proc.stderr


@pytest.mark.parametrize(
    ("body", "expected"), [("clean body", 0), (f"see {SID}", 1)], ids=["clean", "bare-session-id"]
)
def test_script_checks_the_pull_request_title_and_body(
    repo: tuple[Path, dict[str, str]], tmp_path: Path, body: str, expected: int
) -> None:
    """With PR_NUMBER set, the PR text from gh is scanned (a fake gh stands in for GitHub)."""
    path, env = repo
    bindir = tmp_path / "bin"
    bindir.mkdir()
    (tmp_path / "pr.txt").write_text(f"a title\n{body}\n")
    fake = bindir / "gh"
    # The fake answers only the REST route (GraphQL is refused in cloud sessions).
    fake.write_text(
        '#!/bin/sh\n[ "$1" = api ] && [ "$2" = repos/o/r/pulls/7 ] || exit 9\n'
        f"cat '{tmp_path / 'pr.txt'}'\n"
    )
    fake.chmod(0o755)
    env = dict(env, PATH=f"{bindir}{os.pathsep}{env['PATH']}", PR_NUMBER="7", GITHUB_REPOSITORY="o/r")
    proc = _check(path, env)
    assert proc.returncode == expected, proc.stderr
    assert SID not in proc.stdout + proc.stderr


def test_script_fails_when_the_pull_request_cannot_be_read(
    repo: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    """A PR that was asked for but cannot be read is an error, not a clean pass."""
    path, env = repo
    bindir = tmp_path / "bin"
    bindir.mkdir()
    fake = bindir / "gh"
    fake.write_text("#!/bin/sh\nexit 1\n")
    fake.chmod(0o755)
    env = dict(env, PATH=f"{bindir}{os.pathsep}{env['PATH']}", PR_NUMBER="7")
    proc = _check(path, env)
    assert proc.returncode == 1
    assert "cannot read PR #7" in proc.stderr


# --- Agreement -----------------------------------------------------------------------


@pytest.mark.parametrize(("case_id", "text", "forbidden"), CASES, ids=_ids(CASES))
def test_hook_and_script_patterns_agree(case_id: str, text: str, forbidden: bool) -> None:
    """The hook's Python pattern and the script's ERE give the table's verdict on each case."""
    hook = _load_hook()
    assert hook.has_session_link(text) is forbidden
    assert _script_flags(text) is forbidden


def test_guard_files_do_not_match_their_own_pattern() -> None:
    """The guard's own sources and docs stay clean, so the tracked-file scan can cover them."""
    hook = _load_hook()
    for path in (HOOK, SCRIPT, COMMIT_MSG, Path(__file__), ROOT / "CLAUDE.md", ROOT / "AGENTS.md"):
        if path.exists():
            assert not hook.has_session_link(path.read_text()), path.name


# --- SessionStart --------------------------------------------------------------------


def _session_start_command() -> str:
    settings = json.loads((Path(__file__).resolve().parents[1] / ".claude" / "settings.json").read_text())
    return settings["hooks"]["SessionStart"][0]["hooks"][0]["command"]


def test_session_start_turns_on_the_commit_msg_hook(tmp_path: Path) -> None:
    """The SessionStart command points core.hooksPath at .githooks in the project."""
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    env = dict(os.environ, CLAUDE_PROJECT_DIR=str(tmp_path))
    proc = subprocess.run(["bash", "-c", _session_start_command()], env=env, capture_output=True, text=True, check=False)
    assert proc.returncode == 0
    got = subprocess.run(
        ["git", "-C", str(tmp_path), "config", "core.hooksPath"], capture_output=True, text=True, check=False
    ).stdout.strip()
    assert got == ".githooks"


def test_session_start_warns_when_it_cannot_turn_on_the_hook(tmp_path: Path) -> None:
    """Regression (PR #18 review): a failed setup must say the guard is off, not pass silently."""
    env = dict(os.environ, CLAUDE_PROJECT_DIR=str(tmp_path / "missing"))
    proc = subprocess.run(["bash", "-c", _session_start_command()], env=env, capture_output=True, text=True, check=False)
    assert proc.returncode == 0
    assert "guard is OFF" in proc.stdout
