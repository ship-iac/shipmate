"""A gate held by `gate-state` must not be greened by `gate-refresh`.

`gate-state`'s hold verdict lives only in the transient commit status, and `shipmate apply` never
consults the gate -- `scripts/authorize` reads `reviewDecision`. So a partial plan download holds
the gate, the parsed cells apply anyway, and every apply check reads done. Without this guard
`gate-refresh` then greens `shipmate / gate`, and the pull request merges with planned stacks that
were never applied and never would be: the post-merge run applies nothing.

Invariant: the only exit from a hold is a fresh plan run.

The tests run the real `Write the gate` step through `_loader.run_with_gate_gh`, so the step's
dispatch and `scripts/gate-status` both execute.
"""

import functools
import json
import os
import re

import pytest
from _detect_fixtures import dispatched_plan, listed_autoplan
from _loader import (
    ACTIONS,
    action_yaml,
    bash_only,
    gate_line,
    run_step,
    run_with_gate_gh,
    status_argv,
    step_by,
    write_stub,
)

HEAD_SHA = "a" * 40
RUN_URL = "https://example.invalid/acme/demo/actions/runs/999"
DONE = json.dumps(
    {
        "name": "shipmate / apply / dev / a",
        "status": "completed",
        "conclusion": "success",
        "id": 1,
        "app": {"id": 7},
    }
)


_status_argv = functools.partial(status_argv, HEAD_SHA, RUN_URL)


GREEN_ARGV = _status_argv("success", "all applies complete, nothing left to apply")


def _run_step(
    tmp_path,
    *,
    gate="",
    mode="",
    hold_description="",
    end_description="",
    pr_number="",
    **runs,
):
    """The real step; `runs` is `run_with_gate_gh`'s `autoplans`, `dispatched` and `jobs`. Return
    (process, the argv of each status POST)."""
    proc, calls = run_with_gate_gh(
        tmp_path,
        step_by("gate-refresh", name="Write the gate")["run"],
        {
            **os.environ,
            "GH_TOKEN": "x",
            "GITHUB_ACTION_PATH": str(ACTIONS / "gate-refresh"),
            "HEAD_SHA": HEAD_SHA,
            "SHIPMATE_APP_ID": "7",
            "SHIPMATE_APP_SLUG": "shipmate-test",
            "PR_NUMBER": pr_number,
            "MODE": mode,
            "HOLD_DESCRIPTION": hold_description,
            "END_DESCRIPTION": end_description,
            "GITHUB_REPOSITORY": "acme/demo",
            "GITHUB_SERVER_URL": "https://example.invalid",
            "GITHUB_RUN_ID": "999",
            "PYTHON3_SHIM_NO_SLEEP": "1",
        },
        sha=HEAD_SHA,
        checks=DONE + "\n",
        page1=gate,
        **runs,
    )
    return proc, [c for c in calls if c[1].startswith("repos/acme/demo/statuses/")]


#: `settle`'s log line, as `_untimed` leaves it.
_LOOKED = "looked for a live plan run for N s: "


def _untimed(stderr):
    """`stderr` with the seconds of `settle`'s look, which vary, as `N`."""
    return re.sub(r"(?m)^(looked for a live plan run for )[0-9.]+ s:", r"\1N s:", stderr)


@bash_only
def test_refuses_to_green_a_held_gate(tmp_path):
    """The step turns `gate-status`'s hold exit into one `::error::` line and exit 1.
    Mutations: delete the hold check in `gate-status settle` -> the hold is greened; drop the
    step's `rc = 3` branch -> exit 3 and no annotation; `exit 0` in it -> the step passes."""
    proc, posted = _run_step(tmp_path, gate=gate_line("failure", RUN_URL), pr_number="12")
    assert (proc.returncode, proc.stdout, _untimed(proc.stderr)) == (
        1,
        (
            f"::error::shipmate / gate is held for {HEAD_SHA}; its status description on the pull"
            " request names the cause. A hold clears only when a new plan run rewrites the gate:"
            " comment shipmate plan, or push.\n"
        ),
        f"{_LOOKED}none\n",
    )
    assert posted == []


_LIVE = (
    "All applies are done. Plan run 100 was still running. If it ended and this is still pending, "
    "comment shipmate plan"
)
_UNREAD = (
    "All applies are done, but the plan runs of this commit could not be read. Comment "
    "shipmate plan"
)
_DETECTING = json.dumps(
    {
        "total_count": 1,
        "jobs": [
            {
                "id": 1,
                "name": "shipmate / plan / detect",
                "status": "in_progress",
                "conclusion": None,
                "run_attempt": 1,
            }
        ],
    }
)


@bash_only
@pytest.mark.parametrize(
    ("runs", "rc", "stderr", "post"),
    [
        (
            {"dispatched": [dispatched_plan(100, 12)], "jobs": {100: _DETECTING}},
            0,
            f"{_LOOKED}run 100 attempt 1: live\n::notice::{_LIVE}\n",
            _status_argv("pending", _LIVE),
        ),
        (
            {"dispatched": [dispatched_plan(100, 7)], "jobs": {100: _DETECTING}},
            0,
            f"{_LOOKED}none\n",
            GREEN_ARGV,
        ),
        (
            {"autoplans": [listed_autoplan(41, HEAD_SHA)]},
            1,
            (
                f"{_LOOKED}none\n"
                "::error::could not read the automatic plan runs of the commit; the gate of "
                f"{HEAD_SHA} is pending. Comment shipmate plan\n"
            ),
            _status_argv("pending", _UNREAD),
        ),
    ],
    ids=["live-plan", "plan-of-another-pull-request", "unread-run-list"],
)
def test_an_applys_write_looks_for_a_live_plan(tmp_path, runs, rc, stderr, post):
    """Mutations: `refresh "$HEAD_SHA"` for `settle "$HEAD_SHA" "$PR_NUMBER"` -> the live plan and
    the unread list are greened; `"$SHIPMATE_APP_ID"` for `"$PR_NUMBER"` -> the live plan is
    greened; `exit 0` for the last `exit "$rc"` -> the unread list passes."""
    proc, posted = _run_step(tmp_path, pr_number="12", **runs)
    assert (proc.returncode, proc.stdout, _untimed(proc.stderr), posted) == (rc, "", stderr, [post])


@bash_only
@pytest.mark.parametrize("gate", [gate_line("pending", RUN_URL), ""])
def test_a_pending_or_absent_gate_still_greens(tmp_path, gate):
    # The legitimate transition the refusal must not break: gate-state writes `pending` while
    # applies are outstanding, and completing them is what gate-refresh exists to record.
    proc, posted = _run_step(tmp_path, gate=gate, pr_number="12")
    assert proc.returncode == 0, f"stdout={proc.stdout!r} stderr={proc.stderr!r}"
    assert posted == [GREEN_ARGV]


@bash_only
def test_a_hold_description_writes_a_hold(tmp_path):
    """Mutation: swap the `hold` and `settle` branches of the dispatch -> no `failure` POST."""
    proc, posted = _run_step(tmp_path, hold_description="re-plan this pull request")
    assert proc.returncode == 0, f"stdout={proc.stdout!r} stderr={proc.stderr!r}"
    assert posted == [_status_argv("failure", "re-plan this pull request")]


PUBLISH_HOLD = (
    "Plan run 999 holds this while it publishes; "
    "if that run has ended, re-plan (comment shipmate plan or push)"
)


@bash_only
@pytest.mark.parametrize(
    ("gate", "posted_states"),
    [
        (gate_line("pending", RUN_URL, description=PUBLISH_HOLD), ["failure"]),
        (gate_line("pending", RUN_URL, description="waiting"), []),
    ],
    ids=["own-publish-hold", "own-final-pending"],
)
def test_an_end_description_ends_only_this_runs_publish_hold(tmp_path, gate, posted_states):
    """`gate-status end` writes over this run's publish hold and leaves its final gate. Mutations:
    `hold` in place of `end` -> the final `pending` turns `failure`; drop the `end` branch -> the
    step refuses the empty `pr-number`."""
    proc, posted = _run_step(tmp_path, gate=gate, end_description="re-plan this pull request")
    assert proc.returncode == 0, f"stdout={proc.stdout!r} stderr={proc.stderr!r}"
    assert posted == [_status_argv(s, "re-plan this pull request") for s in posted_states]


@bash_only
@pytest.mark.parametrize(
    "other",
    [{"hold_description": "re-plan"}, {"mode": "publishing"}],
    ids=["hold", "mode"],
)
def test_an_end_description_with_another_mode_is_refused(tmp_path, other):
    """Mutation: drop the `end-description` exclusivity check -> the end runs, the step passes."""
    proc, posted = _run_step(
        tmp_path,
        gate=gate_line("pending", RUN_URL, description=PUBLISH_HOLD),
        end_description="re-plan",
        **other,
    )
    assert (proc.returncode, proc.stdout, posted) == (
        1,
        "::error::end-description cannot be set with hold-description or mode\n",
        [],
    )


@bash_only
def test_a_mode_other_than_publishing_is_refused(tmp_path):
    """`Publishing`, an unknown mode, refuses and calls no `gate-status`. Mutation: drop that
    refusal -> a refresh runs."""
    proc, calls = _run_publishing(tmp_path, mode="Publishing")
    assert (proc.returncode, proc.stdout, proc.stderr, calls) == (
        1,
        "::error::mode must be publishing or empty\n",
        "",
        [],
    )


#: A `python3` that records each `gate-status` argv after the script path and answers
#: `refuse-newer` with `$FAKE_NEWER_STDERR` and exit `$FAKE_NEWER_RC`, every other call with 0.
_GATE_STATUS_STUB = """\
printf '%s %s\\n' "${1##*/}" "${*:2}" >> "$CALLS"
if [ "$2" = refuse-newer ]; then
  printf '%s' "$FAKE_NEWER_STDERR" >&2
  exit "$FAKE_NEWER_RC"
fi
"""
NEWER = (
    f"::error::plan run 50 holds the gate of {HEAD_SHA} and is newer than this run (999); this "
    "run stops without writing its final gate.\n"
)

#: Every mode input of the step, as `_run_publishing` keyword names.
_MODE_INPUTS = ("mode", "hold_description", "end_description")


def _run_publishing(tmp_path, *, newer_rc=0, newer_stderr="", **other):
    """The `Write the gate` step under `mode: publishing`, or the `mode` in `other`, and
    `other`'s inputs, with `_GATE_STATUS_STUB` as `python3`;
    return (process, the recorded `gate-status` calls)."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    write_stub(bin_dir, "python3", _GATE_STATUS_STUB)
    calls = tmp_path / "calls"
    calls.touch()
    inputs = {"mode": "publishing", **other}
    env = {
        **os.environ,
        "PATH": f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}",
        "CALLS": str(calls),
        "FAKE_NEWER_RC": str(newer_rc),
        "FAKE_NEWER_STDERR": newer_stderr,
        "GITHUB_ACTION_PATH": str(ACTIONS / "gate-refresh"),
        "HEAD_SHA": HEAD_SHA,
        "PR_NUMBER": "",
        **{k.upper(): inputs.get(k, "") for k in _MODE_INPUTS},
    }
    proc = run_step(tmp_path, step_by("gate-refresh", name="Write the gate")["run"], env)
    return proc, calls.read_text(encoding="utf-8").splitlines()


@bash_only
def test_mode_publishing_writes_the_publish_hold_after_refuse_newer(tmp_path):
    """Mutations: call `publishing` without `refuse-newer` -- one call, red; drop the
    `publishing` branch -- the unknown-mode refusal, red."""
    proc, calls = _run_publishing(tmp_path)
    assert (proc.returncode, proc.stdout, proc.stderr, calls) == (
        0,
        "",
        "",
        [f"gate-status refuse-newer {HEAD_SHA}", f"gate-status publishing {HEAD_SHA}"],
    )


@bash_only
def test_mode_publishing_under_a_newer_runs_hold_writes_nothing_and_passes(tmp_path):
    """A newer plan run holds the gate: its hold stands, and the refusal is a notice. Mutation:
    treat exit 4 as a failure -- exit 4, red."""
    proc, calls = _run_publishing(tmp_path, newer_rc=4, newer_stderr=NEWER)
    assert (proc.returncode, proc.stdout, proc.stderr, calls) == (
        0,
        "",
        NEWER.replace("::error::", "::notice::", 1),
        [f"gate-status refuse-newer {HEAD_SHA}"],
    )


@bash_only
def test_mode_publishing_fails_on_a_failed_newer_run_read(tmp_path):
    """Mutation: drop the non-zero exit check before `publishing` -- the hold is written and the
    step passes."""
    proc, calls = _run_publishing(tmp_path, newer_rc=1, newer_stderr="::error::read failed\n")
    assert (proc.returncode, proc.stdout, proc.stderr, calls) == (
        1,
        "",
        "::error::read failed\n",
        [f"gate-status refuse-newer {HEAD_SHA}"],
    )


@bash_only
@pytest.mark.parametrize(
    ("other", "refusal"),
    [
        ({"hold_description": "re-plan"}, "hold-description cannot be set with mode"),
        (
            {"end_description": "re-plan"},
            "end-description cannot be set with hold-description or mode",
        ),
    ],
    ids=["hold", "end"],
)
def test_mode_publishing_with_another_input_is_refused(tmp_path, other, refusal):
    """Mutation: test the `publishing` branch before the `end-description` branch -- both cases
    write the publish hold."""
    proc, calls = _run_publishing(tmp_path, **other)
    assert (proc.returncode, proc.stdout, calls) == (1, f"::error::{refusal}\n", [])


@bash_only
def test_two_modes_at_once_are_refused(tmp_path):
    """Mutation: drop the two-modes check -> the hold is written and the step passes."""
    proc, posted = _run_step(tmp_path, hold_description="re-plan", mode="publishing")
    assert (proc.returncode, proc.stdout, posted) == (
        1,
        "::error::hold-description cannot be set with mode\n",
        [],
    )


@bash_only
def test_an_applys_write_without_a_pull_request_number_is_refused(tmp_path):
    """Mutation: drop the empty `pr-number` test -> `gate-status settle` runs."""
    proc, calls = _run_publishing(tmp_path, mode="")
    assert (proc.returncode, proc.stdout, proc.stderr, calls) == (
        1,
        (
            "::error::pr-number must be set when mode, hold-description and end-description are "
            "empty\n"
        ),
        "",
        [],
    )


#: The whole `inputs` map, hand-written.
EXPECTED_INPUTS = {
    "head-sha": {
        "description": "PR head SHA carrying the apply checks and the gate.",
        "required": True,
    },
    "app-id": {
        "description": (
            "shipmate App id (repo/org variable); only checks authored by this App count as done."
        ),
        "required": True,
    },
    "private-key": {
        "description": "shipmate App private key (from the shipmate-engine environment secret).",
        "required": True,
    },
    "mode": {
        "description": (
            "`publishing` writes this run's `pending` publish hold unless a newer plan run holds "
            "the gate, and then writes nothing. It may not be set with hold-description or "
            "end-description; any other non-empty value refuses. Empty: hold-description or "
            "end-description selects the write, else an apply's write."
        ),
        "required": False,
        "default": "",
    },
    "pr-number": {
        "description": (
            "The pull request whose `shipmate plan` runs an apply's write looks for. Required for "
            "that write; every other write ignores it."
        ),
        "required": False,
        "default": "",
    },
    "hold-description": {
        "description": (
            "Writes a `failure` gate with this description instead of an apply's write; leads with "
            "the recovery, since the statuses API keeps 140 characters."
        ),
        "required": False,
        "default": "",
    },
    "end-description": {
        "description": (
            "Writes a `failure` gate with this description instead of an apply's write, only when "
            "the newest gate is this run's `pending` publish hold; otherwise writes nothing. May "
            "not be set with any other mode input. Leads with the recovery, as hold-description "
            "does."
        ),
        "required": False,
        "default": "",
    },
}


def test_gate_refresh_declares_these_whole_inputs():
    """Mutations, each run: default `mode` to `publishing`; default `pr-number` to `"7"`; re-add
    `deploy-count`; mark one `required: true`; drop `publishing` from the `mode` description."""
    assert action_yaml("gate-refresh")["inputs"] == EXPECTED_INPUTS
