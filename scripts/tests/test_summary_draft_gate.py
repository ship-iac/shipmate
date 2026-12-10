"""A draft autoplan's gate is written only over a head that carries none; a `pending` gate is
refreshed in the same step.

gate-state decides a draft autoplan `pending` with comment mode `draft`. `gate-refresh` treats
`failure` and a plan run's publish hold as holds and greens any other `pending` once every apply
check is done, so a draft status written over a held head -- a re-run of an old draft run, or a
draft reopened at the same head -- would turn the hold into something `gate-refresh` can green.
`Create/refresh gate` therefore reads the head's gate first with `gate-status newest`, and writes
the draft status only when that read succeeds and finds none. Every mode then runs
`gate-status refuse-newer` before its write.

A non-draft `pending` write is followed by `gate-status refresh`, unless this run published a
queued apply check: an apply's refresh serialized before this write would otherwise leave applied
cells behind a `pending` nobody upgrades. The refresh only upgrades a fail-closed write, so its
failure, a hold included, warns and the step passes.

The upsert step leaves the plan comment as it is on a draft run and makes no comment API call;
its one call reads the head.

Both steps run for real: `Create/refresh gate` through `_loader.run_with_gate_gh`, the upsert step
through `run_with_gh_recorder`.
"""

import json
import os

import pytest
from _loader import (
    ACTIONS,
    API_VERSION_ARGS,
    bash_only,
    fail_script,
    gate_line,
    run_step,
    run_with_gate_gh,
    run_with_gh_recorder,
    step_by,
    write_python3_shim,
)

HEAD_SHA = "a" * 40
RUN_URL = "https://example.invalid/acme/demo/actions/runs/999"
#: The statuses read as `gate-status` names it, and `READ_ARGV` as `gh` receives it.
_READ = [
    "api",
    "--paginate",
    f"repos/acme/demo/commits/{HEAD_SHA}/statuses?per_page=100",
    "--jq",
    ".[] | {context, state, description, target_url, id, creator: .creator.id}",
]
READ_ARGV = [*_READ, *API_VERSION_ARGS]
#: `gate-status`'s App bot user lookup, once per process before its first statuses read.
USER_ARGV = ["api", "users/shipmate-test%5Bbot%5D", *API_VERSION_ARGS]
_CHECKS = [
    "api",
    f"repos/acme/demo/commits/{HEAD_SHA}/check-runs?filter=all&app_id=7&per_page=100&page=1",
]
CHECKS_ARGV = [*_CHECKS, *API_VERSION_ARGS]
DONE = json.dumps(
    {
        "name": "shipmate / apply / dev / a",
        "status": "completed",
        "conclusion": "success",
        "id": 1,
        "app": {"id": 7},
    }
)


def _write_argv(state, description):
    return [
        "api",
        f"repos/acme/demo/statuses/{HEAD_SHA}",
        "-f",
        f"state={state}",
        "-f",
        "context=shipmate / gate",
        "-f",
        f"description={description}",
        "-f",
        f"target_url={RUN_URL}",
        *API_VERSION_ARGS,
    ]


_DRAFT_NOT_WRITTEN = (
    f"::warning::could not read the gate status of {HEAD_SHA}; the draft gate status was not "
    "written\n"
)

#: A no-changes body, as `pending-checks` writes it: completed, so the refresh still runs.
NO_CHANGES_BODY = json.dumps(
    {"name": "shipmate / apply / dev / b", "status": "completed", "conclusion": "neutral"}
)


def _run_gate(
    tmp_path,
    mode,
    head_state,
    *,
    state="pending",
    read_fails=False,
    checks_rc=0,
    checks_stderr="",
    bodies=NO_CHANGES_BODY + "\n",
    user_rc=0,
    user_stderr="",
    run_url=RUN_URL,
):
    if bodies is not None:
        (tmp_path / "bodies.jsonl").write_text(bodies, encoding="utf-8")
    env = {
        **os.environ,
        "GH_TOKEN": "x",
        "GITHUB_ACTION_PATH": str(ACTIONS / "summary"),
        "HEAD_SHA": HEAD_SHA,
        "STATE": state,
        "DESCRIPTION": "the reason",
        "MODE": mode,
        "BEHIND": "0",
        "PLAN_RESULT": "skipped",
        "SHIPMATE_APP_ID": "7",
        "SHIPMATE_APP_SLUG": "shipmate-test",
        "GITHUB_REPOSITORY": "acme/demo",
        "GITHUB_SERVER_URL": "https://example.invalid",
        "GITHUB_RUN_ID": "999",
        "FAKE_CHECKS_STDERR": checks_stderr,
    }
    return run_with_gate_gh(
        tmp_path,
        step_by("summary", name="Create/refresh gate")["run"],
        env,
        sha=HEAD_SHA,
        checks=DONE + "\n",
        checks_rc=checks_rc,
        page1=gate_line(head_state, run_url) if head_state else "",
        statuses_rc=1 if read_fails else 0,
        user_rc=user_rc,
        user_stderr=user_stderr,
    )


@bash_only
@pytest.mark.parametrize("head_state", ["failure", "pending", "success"])
def test_a_draft_run_keeps_an_existing_gate(tmp_path, head_state):
    """Mutation: delete the read -> the draft status overwrites the `failure` hold."""
    proc, calls = _run_gate(tmp_path, "draft", head_state)
    assert proc.returncode == 0, f"stdout={proc.stdout!r} stderr={proc.stderr!r}"
    assert calls == [USER_ARGV, READ_ARGV]
    assert proc.stdout == (
        f"{HEAD_SHA} keeps its {head_state} gate status; the draft gate status was not written\n"
    )


@bash_only
def test_a_draft_read_that_recovered_logs_its_retry_notice(tmp_path):
    """A `newest` that succeeds after a retry keeps its notice in the step log. Mutation: drop the
    `cat newest.err >&2` after a successful read -> stderr is empty."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    write_python3_shim(bin_dir)
    notice = "::notice::command failed (1): gh api x%0Agh: Bad Gateway (HTTP 502)"
    fail_script(bin_dir, "gate-status", 0, notice, subcommand="newest", stdout="failure 5")
    env = {
        **os.environ,
        "PATH": f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}",
        "GITHUB_ACTION_PATH": str(ACTIONS / "summary"),
        "HEAD_SHA": HEAD_SHA,
        "STATE": "pending",
        "DESCRIPTION": "the reason",
        "MODE": "draft",
        "PLAN_RESULT": "skipped",
    }
    proc = run_step(tmp_path, step_by("summary", name="Create/refresh gate")["run"], env)
    assert (proc.returncode, proc.stdout, proc.stderr) == (
        0,
        f"{HEAD_SHA} keeps its failure gate status; the draft gate status was not written\n",
        f"{notice}\n",
    )


@bash_only
def test_a_draft_run_writes_the_gate_on_a_head_with_none_and_does_not_refresh(tmp_path):
    """Mutations: invert the emptiness test (`-n` -> `-z`) -> no write; drop
    `[ "$MODE" != "draft" ]` from the refresh condition -> a check-runs listing follows."""
    proc, calls = _run_gate(tmp_path, "draft", "")
    assert proc.returncode == 0, f"stdout={proc.stdout!r} stderr={proc.stderr!r}"
    # The `newest` read, then the `refuse-newer` read before the write.
    assert calls == [
        USER_ARGV,
        READ_ARGV,
        USER_ARGV,
        READ_ARGV,
        _write_argv("pending", "the reason"),
    ]


@bash_only
def test_a_held_run_writes_its_failure_gate_without_a_read_or_a_refresh(tmp_path):
    """A `failure` state is never refreshed, and only a draft reads the head's gate first.
    Mutations: run the held-read for `held` too (`[ "$MODE" = "draft" ] || [ "$MODE" = "held" ]`)
    -- a second statuses read; refresh every state but `draft` (drop `[ "$STATE" = "pending" ]`)
    -- a check-runs listing follows."""
    proc, calls = _run_gate(tmp_path, "held", "", state="failure")
    assert proc.returncode == 0, f"stdout={proc.stdout!r} stderr={proc.stderr!r}"
    assert calls == [USER_ARGV, READ_ARGV, _write_argv("failure", "the reason")]


@bash_only
def test_a_failed_read_writes_nothing_and_warns(tmp_path):
    """Mutations: drop the `if !` around the read -> `set -e` fails the step; print the read's
    stderr unswapped (`cat newest.err >&2`) -> an `::error::` line."""
    proc, calls = _run_gate(tmp_path, "draft", "", read_fails=True)
    assert proc.returncode == 0, f"stdout={proc.stdout!r} stderr={proc.stderr!r}"
    assert calls == [USER_ARGV, READ_ARGV]
    assert (proc.stdout, proc.stderr) == (
        _DRAFT_NOT_WRITTEN,
        f"::warning::command failed (1): gh {' '.join(_READ)}\n",
    )


@bash_only
def test_a_failed_bot_user_lookup_writes_nothing_and_warns(tmp_path):
    """Mutation: print the read's stderr unswapped (`cat newest.err >&2`) -> the lookup's
    `::error::` line."""
    proc, calls = _run_gate(
        tmp_path, "draft", "", user_rc=1, user_stderr="gh: Not Found (HTTP 404)"
    )
    assert proc.returncode == 0, f"stdout={proc.stdout!r} stderr={proc.stderr!r}"
    assert calls == [USER_ARGV]
    # `run_annotated` escapes `%` in the workflow command.
    warning = (
        "::warning::could not read the shipmate App's bot user shipmate-test[bot]: command failed "
        "(1): gh api users/shipmate-test%255Bbot%255D | gh: Not Found (HTTP 404)\n"
    )
    assert (proc.stdout, proc.stderr) == (_DRAFT_NOT_WRITTEN, warning)


@bash_only
def test_a_post_run_writes_over_this_runs_own_hold(tmp_path):
    """A post run reads only for a newer run's hold; this run's own (999) is no refusal.
    Mutation: key the `newest` read on `post` instead of `draft` -> it keeps the hold, no write."""
    proc, calls = _run_gate(tmp_path, "post", "failure", state="success")
    assert proc.returncode == 0, f"stdout={proc.stdout!r} stderr={proc.stderr!r}"
    assert calls == [USER_ARGV, READ_ARGV, _write_argv("success", "the reason")]


@bash_only
def test_a_pending_post_run_refreshes_the_gate_it_wrote(tmp_path):
    """No queued body was published (a no-changes body is completed), so the refresh runs.
    A greened gate prints nothing. Mutations: remove the refresh call -> only the pending POST;
    match any `"status"` in the skip grep -> no refresh; `elif [ "$rc" != 0 ]` -> `else` -> the
    pending warning."""
    proc, calls = _run_gate(tmp_path, "post", "pending")
    assert proc.returncode == 0, f"stdout={proc.stdout!r} stderr={proc.stderr!r}"
    assert calls == [
        USER_ARGV,
        READ_ARGV,
        _write_argv("pending", "the reason"),
        CHECKS_ARGV,
        USER_ARGV,
        READ_ARGV,
        _write_argv("success", "all applies complete, nothing left to apply"),
    ]
    assert (proc.stdout, proc.stderr) == ("", "")


@bash_only
def test_no_bodies_file_skips_the_refresh(tmp_path):
    """Without the publish step's `bodies.jsonl` nothing shows this run published no queued check,
    so the gate stays `pending`. Mutation: drop `[ -f bodies.jsonl ]` -> grep fails on the missing
    file, its negation passes, and the refresh greens the gate."""
    proc, calls = _run_gate(tmp_path, "post", "pending", bodies=None)
    assert proc.returncode == 0, f"stdout={proc.stdout!r} stderr={proc.stderr!r}"
    assert calls == [USER_ARGV, READ_ARGV, _write_argv("pending", "the reason")]


@bash_only
def test_a_failed_refresh_warns_and_keeps_the_pending_gate(tmp_path):
    """The listing's `::error::` reaches the log as a warning: the step passes, so the failure is
    a warning only. Mutations: drop `|| rc=$?` -> `set -e` ends the step with exit 1; drop the
    `sed` -> an `::error::` line."""
    proc, calls = _run_gate(tmp_path, "post", "pending", checks_rc=1)
    assert proc.returncode == 0, f"stdout={proc.stdout!r} stderr={proc.stderr!r}"
    assert calls == [
        USER_ARGV,
        READ_ARGV,
        _write_argv("pending", "the reason"),
        CHECKS_ARGV,
    ]
    assert (proc.stdout, proc.stderr) == (
        (
            f"::warning::command failed (1): gh {' '.join(_CHECKS)}\n"
            f"::warning::the check-run listing on {HEAD_SHA} is incomplete\n"
            f"::warning::could not refresh the gate of {HEAD_SHA}; it stays pending until an "
            "apply refreshes it\n"
        ),
        "",
    )


@bash_only
def test_a_failed_refresh_logs_each_line_of_gh_stderr(tmp_path):
    """The counted listing folds gh's multi-line error onto one escaped warning line, and the step
    swaps the listing's `::error::` for `::warning::`, so no line of gh's stderr starts a command
    of its own.

    Mutation: strip the prefix (`sed 's/^::error:://'`) -> the error is no warning. A 403,
    because a transient error retries with real sleeps that a subprocess cannot patch."""
    stderr = "HTTP 403: forbidden\n::warning::injected\nretry 100%0A later"
    proc, _ = _run_gate(tmp_path, "post", "pending", checks_rc=1, checks_stderr=stderr)
    assert proc.returncode == 0, f"stdout={proc.stdout!r} stderr={proc.stderr!r}"
    escaped = (
        f"::warning::command failed (1): gh {' '.join(_CHECKS)}"
        " | HTTP 403: forbidden | ::warning::injected | retry 100%250A later\n"
        f"::warning::the check-run listing on {HEAD_SHA} is incomplete"
    )
    step_warning = (
        f"::warning::could not refresh the gate of {HEAD_SHA}; it stays pending until an "
        "apply refreshes it"
    )
    assert (proc.stdout, proc.stderr) == (f"{escaped}\n{step_warning}\n", "")


@bash_only
def test_a_held_refresh_warns_without_an_error_annotation(tmp_path):
    """`gate-status refresh` over an older run's hold (998, as its `gate-hold` writes outside the
    gate group, after this run's `pending`) exits 3 with unannotated text, and the step warns
    that the gate stays held. Mutations: drop `|| rc=$?` -> `set -e` ends the step with exit 3;
    print the pending text for exit 3 -> red; drop the `sed` and prefix the hold text with
    `::error::` in `gate-status` -> an `::error::` line."""
    proc, calls = _run_gate(
        tmp_path, "post", "failure", run_url="https://example.invalid/acme/demo/actions/runs/998"
    )
    assert proc.returncode == 0, f"stdout={proc.stdout!r} stderr={proc.stderr!r}"
    assert calls == [
        USER_ARGV,
        READ_ARGV,
        _write_argv("pending", "the reason"),
        CHECKS_ARGV,
        USER_ARGV,
        *[READ_ARGV] * 4,
    ]
    assert (proc.stdout, proc.stderr) == (
        (
            f"shipmate / gate is held for {HEAD_SHA}; its status description on the pull request "
            "names the cause. A hold clears only when a new plan run rewrites the gate: comment "
            "shipmate plan, or push.\n"
            f"::warning::could not refresh the gate of {HEAD_SHA}; it is held until a new plan "
            "run rewrites it\n"
        ),
        "",
    )


def _run_upsert(tmp_path, mode):
    (tmp_path / "comment.md").write_text("<!-- shipmate:summary -->\n", encoding="utf-8")
    return run_with_gh_recorder(
        tmp_path,
        step_by("summary", name="Write the plan comment")["run"],
        {
            **os.environ,
            "GH_TOKEN": "x",
            "PR": "7",
            "HEAD_SHA": HEAD_SHA,
            "BASE_REF": "main",
            "MODE": mode,
            "DOCTOR_WARNED": "false",
            "UNMANAGED": "false",
            "ON_DEMAND": "false",
            "GITHUB_OUTPUT": str(tmp_path / "github_output"),
            "GITHUB_REPOSITORY": "acme/demo",
            "GITHUB_ACTION_PATH": str(ACTIONS / "summary"),
        },
        head=HEAD_SHA,
    )


@bash_only
def test_a_draft_run_makes_no_comment_call(tmp_path):
    """Its one call is the head read. Mutation: delete the upsert step's `draft` branch -> the
    stub records the listing call."""
    proc, made = _run_upsert(tmp_path, "draft")
    assert proc.returncode == 0, f"stdout={proc.stdout!r} stderr={proc.stderr!r}"
    assert made == [["api", "repos/acme/demo/pulls/7", *API_VERSION_ARGS]]
    assert "::warning::" not in proc.stdout


@bash_only
def test_the_upsert_stub_records_a_post_run(tmp_path):
    """Control for the draft case: the same stub sees a `post` run's listing and create calls, so
    a record of the head read alone means the step made no comment call rather than that the stub
    was never reached."""
    proc, made = _run_upsert(tmp_path, "post")
    assert proc.returncode == 0, f"stdout={proc.stdout!r} stderr={proc.stderr!r}"
    assert made == [
        [
            "api",
            "--paginate",
            "--jq",
            (
                '.[] | select(.user.type == "Bot") | '
                '{id, node_id, login: .user.login, head: ((.body // "")[0:64])}'
            ),
            "repos/acme/demo/issues/7/comments?per_page=100",
            *API_VERSION_ARGS,
        ],
        ["api", "repos/acme/demo/pulls/7", *API_VERSION_ARGS],
        ["api", "repos/acme/demo/issues/7/comments", "-F", "body=@comment.md", *API_VERSION_ARGS],
    ]
