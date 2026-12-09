"""A gate held by `gate-state` must not be greened by `gate-refresh`.

`gate-state`'s hold verdict lives only in the transient commit status, and `shipmate apply` never
consults the gate -- `scripts/authorize` reads `reviewDecision`. So a partial plan download holds
the gate, the parsed cells apply anyway, and every apply check reads done. Without this guard
`gate-refresh` then greens `shipmate / gate`, and the pull request merges with planned stacks that
were never applied and never would be: `deploy-detect`'s work queue is the pending apply checks,
and stacks whose summaries were never read have no check at all.

Invariant: the only exit from a hold is a fresh plan run.

The tests run the real `Write the gate` step through `_loader.run_with_gate_gh`, so the step's
dispatch and `scripts/gate-status` both execute.
"""

import json
import os

import pytest
from _loader import ACTIONS, action_yaml, bash_only, gate_line, run_with_gate_gh, step_by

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


def _status_argv(state, description):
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
    ]


GREEN_ARGV = _status_argv("success", "all applies complete, nothing left to apply")


def _run_step(
    tmp_path,
    *,
    gate="",
    mode="",
    detect_result="",
    waves_result="",
    deploy_expected="",
    deploy_count="",
    hold_description="",
    end_description="",
):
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
            "MODE": mode,
            "DETECT_RESULT": detect_result,
            "WAVES_RESULT": waves_result,
            "DEPLOY_EXPECTED": deploy_expected,
            "DEPLOY_COUNT": deploy_count,
            "HOLD_DESCRIPTION": hold_description,
            "END_DESCRIPTION": end_description,
            "GITHUB_REPOSITORY": "acme/demo",
            "GITHUB_SERVER_URL": "https://example.invalid",
            "GITHUB_RUN_ID": "999",
        },
        sha=HEAD_SHA,
        checks=DONE + "\n",
        page1=gate,
    )
    return proc, [c for c in calls if c[1].startswith("repos/acme/demo/statuses/")]


@bash_only
def test_refuses_to_green_a_held_gate(tmp_path):
    """The step turns `gate-status`'s hold exit into one `::error::` line and exit 1.
    Mutations: delete the hold check in `gate-status refresh` -> the hold is greened; drop the
    step's `rc = 3` branch -> exit 3 and no annotation."""
    proc, posted = _run_step(tmp_path, gate=gate_line("failure", RUN_URL))
    assert (proc.returncode, proc.stdout, proc.stderr) == (
        1,
        (
            f"::error::shipmate / gate is held for {HEAD_SHA}; its status description on the pull"
            " request names the cause. A hold clears only when a new plan run rewrites the gate:"
            " comment shipmate plan, or push.\n"
        ),
        "",
    )
    assert posted == []


@bash_only
@pytest.mark.parametrize("gate", [gate_line("pending", RUN_URL), ""])
def test_a_pending_or_absent_gate_still_greens(tmp_path, gate):
    # The legitimate transition the refusal must not break: gate-state writes `pending` while
    # applies are outstanding, and completing them is what gate-refresh exists to record.
    proc, posted = _run_step(tmp_path, gate=gate)
    assert proc.returncode == 0, f"stdout={proc.stdout!r} stderr={proc.stderr!r}"
    assert posted == [GREEN_ARGV]


@bash_only
def test_a_hold_description_writes_a_hold(tmp_path):
    """Mutation: swap the `hold` and `refresh` branches of the dispatch -> a green POST."""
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
    `hold` in place of `end` -> the final `pending` turns `failure`; drop the `end` branch -> a
    refresh greens."""
    proc, posted = _run_step(tmp_path, gate=gate, end_description="re-plan this pull request")
    assert proc.returncode == 0, f"stdout={proc.stdout!r} stderr={proc.stderr!r}"
    assert posted == [_status_argv(s, "re-plan this pull request") for s in posted_states]


@bash_only
@pytest.mark.parametrize(
    "other",
    [
        {"hold_description": "re-plan"},
        {"mode": "deploy"},
        {"detect_result": "success"},
        {"waves_result": "success"},
        {"deploy_expected": "[1]"},
        {"deploy_count": "1"},
    ],
    ids=["hold", "mode", "detect", "waves", "expected", "count"],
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
        (
            "::error::end-description cannot be set with hold-description, mode, detect-result, "
            "waves-result, deploy-expected or deploy-count\n"
        ),
        [],
    )


#: Every deploy input, for a bound id the listing shows done.
_DEPLOY = {
    "mode": "deploy",
    "detect_result": "success",
    "waves_result": "success",
    "deploy_expected": "[1]",
    "deploy_count": "1",
}


@bash_only
def test_mode_deploy_writes_the_verdict_over_the_bound_checks(tmp_path):
    """Mutation: drop `"$DEPLOY_COUNT"` from the `deploy` call -> the usage refusal, no POST."""
    proc, posted = _run_step(tmp_path, **_DEPLOY)
    assert proc.returncode == 0, f"stdout={proc.stdout!r} stderr={proc.stderr!r}"
    assert posted == [
        _status_argv("success", "all env-levels applied (deploy env-level applies completed)")
    ]


@bash_only
@pytest.mark.parametrize(
    ("missing", "description"),
    [
        (("detect_result",), "deploy gate got no detect result; see the run"),
        (("waves_result",), "deploy gate got no waves result; see the run"),
        (("detect_result", "waves_result"), "deploy gate got no detect result; see the run"),
        (
            ("deploy_expected",),
            "deploy gate got no readable apply check ids from detect; see the run",
        ),
        (("deploy_count",), "deploy gate got no readable apply check ids from detect; see the run"),
        (
            ("detect_result", "waves_result", "deploy_expected", "deploy_count"),
            "deploy gate got no detect result; see the run",
        ),
    ],
    ids=["detect", "waves", "detect-and-waves", "expected", "count", "all"],
)
def test_mode_deploy_with_a_missing_input_writes_failure(tmp_path, missing, description):
    """`mode: deploy` selects the verdict, never `refresh`, whatever input is empty. Mutation:
    select the verdict on non-empty deploy inputs instead of `MODE` -> `all` refuses as an
    unknown mode."""
    proc, posted = _run_step(tmp_path, **(_DEPLOY | dict.fromkeys(missing, "")))
    assert proc.returncode == 0, f"stdout={proc.stdout!r} stderr={proc.stderr!r}"
    assert posted == [_status_argv("failure", description)]


@bash_only
@pytest.mark.parametrize(
    "given", ["detect_result", "waves_result", "deploy_expected", "deploy_count"]
)
def test_a_deploy_input_without_mode_deploy_is_refused(tmp_path, given):
    """Mutation: drop that refusal -> a refresh greens the head."""
    proc, posted = _run_step(tmp_path, **{given: _DEPLOY[given]})
    assert (proc.returncode, proc.stdout, posted) == (
        1,
        (
            "::error::detect-result, waves-result, deploy-expected and deploy-count are read only "
            "with mode: deploy\n"
        ),
        [],
    )


@bash_only
def test_a_mode_other_than_deploy_is_refused(tmp_path):
    """Mutation: drop that refusal -> a refresh greens the head."""
    proc, posted = _run_step(tmp_path, mode="Deploy")
    assert (proc.returncode, proc.stdout, posted) == (
        1,
        "::error::mode must be deploy or empty\n",
        [],
    )


@bash_only
@pytest.mark.parametrize(
    "other", ["mode", "detect_result", "waves_result", "deploy_expected", "deploy_count"]
)
def test_two_modes_at_once_are_refused(tmp_path, other):
    """Mutations: drop the two-modes check, or test only `-n "$MODE"` in it -> the hold is written
    and the step passes."""
    proc, posted = _run_step(tmp_path, hold_description="re-plan", **{other: _DEPLOY[other]})
    assert proc.returncode == 1
    assert proc.stdout == (
        "::error::hold-description cannot be set with mode, detect-result, waves-result, "
        "deploy-expected or deploy-count\n"
    )
    assert posted == []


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
            "`deploy` writes a deploy run's post-merge verdict instead of a refresh, and may not "
            "be set with hold-description or end-description; any other non-empty value refuses. "
            "Empty: hold-description or end-description selects the write, else a refresh."
        ),
        "required": False,
        "default": "",
    },
    "detect-result": {
        "description": (
            "Read only with `mode: deploy`: the deploy run's `detect` job result. A value other "
            "than `success`, empty included, writes `failure`: detect stopped, so nothing applied."
        ),
        "required": False,
        "default": "",
    },
    "waves-result": {
        "description": (
            "Read only with `mode: deploy`: the deploy run's `waves` job result. A value that is "
            "not a job result, `failure` or `cancelled` writes `failure`, and so does `skipped` "
            "with apply checks bound."
        ),
        "required": False,
        "default": "",
    },
    "deploy-expected": {
        "description": (
            "Read only with `mode: deploy`: the JSON list of apply check ids detect bound. The "
            "verdict is `success` only when each is completed `success` or `neutral` on the head; "
            "an unreadable list or listing writes `failure`."
        ),
        "required": False,
        "default": "",
    },
    "deploy-count": {
        "description": (
            "Read only with `mode: deploy`: the number of ids in deploy-expected, in decimal; any "
            "other value writes `failure`."
        ),
        "required": False,
        "default": "",
    },
    "hold-description": {
        "description": (
            "Writes a `failure` gate with this description instead of a refresh; leads with the "
            "recovery, since the statuses API keeps 140 characters."
        ),
        "required": False,
        "default": "",
    },
    "end-description": {
        "description": (
            "Writes a `failure` gate with this description instead of a refresh, only when the "
            "newest gate is this run's `pending` publish hold; otherwise writes nothing. May not "
            "be set with any other mode input. Leads with the recovery, as hold-description does."
        ),
        "required": False,
        "default": "",
    },
}


def test_gate_refresh_declares_these_whole_inputs():
    """Mutations, each run: default `mode` to `deploy`; keep `deploy-results`; drop
    `waves-result`, `deploy-expected` or `deploy-count`; mark one `required: true`."""
    assert action_yaml("gate-refresh")["inputs"] == EXPECTED_INPUTS
