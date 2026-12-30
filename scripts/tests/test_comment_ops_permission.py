"""Run comment-ops' repository-permission read over what the API can answer.

One read serves the five gated routes, `plan`, `doctor`, `apply`, `unlock` and `evict`, and
feeds the `access` step, where `scripts/authorize --permission` decides it. Bash in the action
writes it rather than an importable script. The read must fail closed: a failed call or an
unexpected shape writes an empty value, which authorize refuses as unreadable.
"""

import os
import re
import shlex
import time

import pytest
from _loader import action_steps, bash_only, run_lines, run_step, step_by, write_stub

_END = 'echo "permission=$perm" >> "$GITHUB_OUTPUT"'
_PIPE = re.compile(r"(?<!\|)\|(?!\|)")

#: The permission call, whole and hand-written. It runs on the step's `GH_TOKEN`, the
#: workflow token, so no App token scope enters the authorization path.
_CALL = (
    'if ! perm=$(gh api "repos/$GITHUB_REPOSITORY/collaborators/$USER/permission"'
    " --jq '.permission' -H 'X-GitHub-Api-Version: 2026-03-10'); then"
)


def _permission_block():
    """The API read through the line that writes `permission`."""
    steps = [s for s in action_steps("comment-ops") if "perm=$(" in (s.get("run") or "")]
    assert len(steps) == 1, f"expected one step reading the permission, got {len(steps)}"
    lines = steps[0]["run"].replace("\r\n", "\n").replace("\r", "\n").splitlines()
    starts = [i for i, ln in enumerate(lines) if "perm=$(" in ln]
    assert len(starts) == 1, f"expected one permission read, got {len(starts)}"
    ends = [i for i in range(starts[0], len(lines)) if lines[i].strip() == _END]
    # A slice that missed the write would assert nothing.
    assert ends, "the permission read is not followed by the line writing `permission`"
    return "\n".join(lines[starts[0] : ends[0] + 1])


def test_the_permission_call_runs_on_the_workflow_token():
    """Mutation: prefix the call with `GH_TOKEN="$APP_TOKEN"`."""
    assert _permission_block().splitlines()[0].strip() == _CALL


#: The `gh` program read into the page cache beside the call, which then does not wait for each
#: piece of it from a cold disk.
_LOAD = '{ cat "$(command -v gh)"; } > /dev/null 2>&1 &'


def test_the_step_starts_loading_gh_before_its_first_call():
    """Mutations: delete the line; move it below the call; drop its `&`."""
    (step,) = [s for s in action_steps("comment-ops") if s.get("id") == "permission"]
    assert run_lines(step)[:3] == ["set -euo pipefail", _LOAD, _CALL]


@bash_only
@pytest.mark.parametrize(
    ("action", "step", "rc"),
    [("comment-ops", "permission", 0), ("apply-pr-read", "rd", 1)],
)
def test_a_slow_gh_lookup_holds_neither_the_steps_log_nor_its_end(tmp_path, action, step, rc):
    """Bash expands `$(command -v gh)` before it applies `cat`'s own redirections, so only a
    redirected group keeps the lookup off the step's pipes. `rd` refuses the stub's answer.
    Mutation: remove the braces (the step's output closes after 10 s and holds `lookup`)."""
    write_stub(tmp_path, "gh", "echo admin")
    env = {
        "PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}",
        "GITHUB_OUTPUT": str(tmp_path / "gh_output"),
        "GITHUB_REPOSITORY": "o/r",
        "USER": "someone",
        "OWNER": "o",
        "PR_NUMBER": "7",
        "REF": "x",
    }
    slow = "command() { echo lookup >&2; sleep 10; }\n"
    start = time.monotonic()
    r = run_step(tmp_path, slow + step_by(action, id=step)["run"], env)
    waited = time.monotonic() - start > 5
    assert (r.returncode, waited, r.stderr) == (rc, False, "")


def test_permission_read_is_not_a_pipeline():
    """`gh | grep -q` lets grep exit first, so gh takes SIGPIPE and pipefail's 141 reads as a
    failed call, refusing an authorized commenter."""
    code = "\n".join(
        ln for ln in _permission_block().splitlines() if not ln.strip().startswith("#")
    )
    assert "grep" not in code and not _PIPE.search(code), f"permission read pipes:\n{code}"


_TWO_LINES = "printf 'admin\\nx\\n'"
_NOT_A_USER = shlex.quote(
    '{"message":"someone is not a user",'
    '"documentation_url":"https://docs.github.com/rest","status":"404"}'
)


def _write(tmp_path, *, emit, rc):
    """What the block writes to GITHUB_OUTPUT with `gh` stubbed to emit this and exit rc."""
    out = tmp_path / "gh_output"
    out.write_text("", encoding="utf-8", newline="\n")
    harness = (
        "set -euo pipefail\n"
        f"gh() {{ {emit} ; return {rc} ; }}\n"
        "GITHUB_REPOSITORY=o/r USER=someone\n"
    ) + _permission_block()
    r = run_step(tmp_path, harness, {"GITHUB_OUTPUT": str(out), "PATH": "/usr/bin:/bin"})
    assert r.returncode == 0, f"step died: {r.stdout!r} {r.stderr!r}"
    return out.read_text(encoding="utf-8").strip()


@bash_only
def test_the_two_line_stub_really_emits_two_lines(tmp_path):
    """The two-line row proves nothing if its stub prints one line holding a backslash."""
    r = run_step(tmp_path, _TWO_LINES + "\n", {"PATH": "/usr/bin:/bin"})
    assert r.stdout.splitlines() == ["admin", "x"]


@bash_only
@pytest.mark.parametrize(
    ("emit", "rc", "expected"),
    [
        ("printf '%s\\n' admin", 0, "permission=admin"),
        ("printf '%s\\n' read", 0, "permission=read"),
        ("printf '%s\\n' none", 0, "permission=none"),
        # A login that is no user: an empty value, which `access` refuses as unreadable.
        (f"printf '%s\\n' {_NOT_A_USER}", 1, "permission="),
        # A clean value with a failed exit is still a failed read.
        ("printf '%s\\n' admin", 1, "permission="),
        ("printf ''", 0, "permission="),
        (_TWO_LINES, 0, "permission="),
        # Readable and unexpected: written as read, refused by authorize.
        ("printf '%s\\n' null", 0, "permission=null"),
    ],
    ids=["admin", "read", "none", "not-a-user", "admin-failed-exit", "empty", "two-lines", "null"],
)
def test_permission_write(tmp_path, emit, rc, expected):
    """Mutations: `|| true` in place of the `if !` (admin-failed-exit writes `admin`); drop the
    charset check, or replace it with a line-based `grep -qxE '[a-z]+'` (two-lines writes a
    two-line value)."""
    assert _write(tmp_path, emit=emit, rc=rc) == expected
