"""`apply-run.yml`'s `lock` job acquires every cell the run applies, before the first stage, once
`review` and `detect` read the same decision, then verifies the first env-level's environments
and snapshots lane 0's first level as a refusal-only pre-flight. It flips no check and outputs no
snapshot: every lane's first stage releases itself.

Threat model: accidental regression in the job's wiring. A dropped `cells` input leaves the
cells applying unlocked; a dropped `environment` leaves the mint with no App key; an
`always()` `if:` acquires after `detect` failed; a compare that goes case-insensitive, accepts
an empty decision or moves after `lock-acquire` locks on a decision that changed. A pre-flight
after the snapshot, or one reading another level than the first, refuses on the wrong checks. A
release restored to `lock` flips checks before `waves` loads, so a load failure strands them
`in_progress` with no job left to return them. A widened token reaches more than the three actions
need. The job is compared whole against a hand-written constant and the compare step executed;
`DOWNSTREAM_NEEDS` in `test_apply_dispatch_actor_guard.py` pins that `lock` needs `review` and
`detect`, `waves` needs `lock`, and `summary` needs exactly `review`, `detect`, `lock` and
`waves`; `test_matrix_max_parallel_guard.py` pins the `waves` call's whole `with`.
"""

import os

import pytest
from _loader import ENGINE_ENVIRONMENT, action_yaml, bash_only, run_step, workflow_jobs

_MATCH_RUN = (
    "set -euo pipefail\n"
    'if [[ -z "$REVIEW" || -z "$DETECT" || "$REVIEW" != "$DETECT" ]]; then\n'
    "  msg=\"the review decision changed while this run started (review read '$REVIEW', "
    "detect read '$DETECT'); comment \\`shipmate apply\\` on the pull request again\"\n"
    '  echo "refusal=$msg" >> "$GITHUB_OUTPUT"\n'
    '  echo "::error::$msg"\n'
    "  exit 1\n"
    "fi\n"
)

#: Lane 0's first level, the raw string detect wrote, hand-written.
FIRST_WAVES = "${{ fromJSON(needs.detect.outputs.levels)[0] }}"
NOT_EMPTY = "${{ needs.detect.outputs.empty != 'true' }}"
APP_KEY = {
    "app-id": "${{ vars.SHIPMATE_APP_ID }}",
    "private-key": "${{ secrets.SHIPMATE_APP_PRIVATE_KEY }}",
}

LOCK_JOB = {
    "needs": ["review", "detect"],
    "if": "${{ !failure() && !cancelled() && needs.review.outputs.admitted == 'true' }}",
    "runs-on": "${{ inputs.runs_on }}",
    "environment": ENGINE_ENVIRONMENT,
    "permissions": {"actions": "read", "checks": "read"},
    "outputs": {
        "refusal": (
            "${{ steps.match.outputs.refusal || steps.l.outputs.refusal || "
            "steps.verify.outputs.refusal || steps.snap.outputs.refusal }}"
        ),
        "refused_by_rule": "${{ steps.l.outputs.refused_by_rule }}",
    },
    "steps": [
        {
            "id": "match",
            "shell": "bash",
            "env": {
                "REVIEW": "${{ needs.review.outputs.decision }}",
                "DETECT": "${{ needs.detect.outputs.decision }}",
            },
            "run": _MATCH_RUN,
        },
        {
            "id": "l",
            "uses": "$/actions/lock-acquire",
            "with": {
                "cells": "${{ needs.detect.outputs.cells }}",
                "pr-number": "${{ inputs.pr_number }}",
                **APP_KEY,
            },
        },
        {
            "id": "verify",
            "if": NOT_EMPTY,
            "uses": "$/actions/verify-environments",
            "with": {"bindings": "${{ needs.detect.outputs.bindings }}"},
        },
        {
            "id": "snap",
            "if": NOT_EMPTY,
            "uses": "$/actions/apply-snapshot",
            "with": {
                "head-sha": "${{ needs.detect.outputs.head_sha }}",
                "waves-json": FIRST_WAVES,
                **APP_KEY,
            },
        },
    ],
}


def test_the_lock_job_acquires_every_cell_with_the_engine_key():
    """`match` is the first step, so a changed decision refuses before any lock is taken; the
    pre-flight of the run's first env-level across lanes and lane 0's first-level snapshot follow
    `lock-acquire`, in that order, and nothing follows them.

    Mutations: drop `cells` from `lock-acquire`; pre-flight lane 0's first level as `waves-json`
    in place of `bindings`; remove `environment`; `if:` to `always()`; move `verify` after
    `snap`; snapshot `levels)[1]`; `permissions: { actions: read, checks: write }`; drop the
    `admitted` clause from `if:`, so a `taken` run locks; re-add the `apply-release` release step
    after `snap`; re-add the `by_wave: ${{ steps.snap.outputs.by_wave }}` output."""
    assert workflow_jobs("apply-run.yml")["lock"] == LOCK_JOB


def _match(tmp_path, review, detect):
    """Run `lock`'s `match` step; return (exit code, stdout, outputs)."""
    (step,) = [s for s in workflow_jobs("apply-run.yml")["lock"]["steps"] if s.get("id") == "match"]
    out_file = tmp_path / "github_output"
    out_file.write_text("", encoding="utf-8")
    env = {**os.environ, "GITHUB_OUTPUT": str(out_file), "REVIEW": review, "DETECT": detect}
    proc = run_step(tmp_path, step["run"], env)
    return proc.returncode, proc.stdout, out_file.read_text(encoding="utf-8")


@bash_only
def test_one_decision_read_twice_passes(tmp_path):
    """Mutation: `==` for `!=` in the compare."""
    assert _match(tmp_path, "APPROVED", "APPROVED") == (0, "", "")


@bash_only
@pytest.mark.parametrize(
    ("review", "detect"),
    [("APPROVED", "approved"), ("", ""), ("APPROVED", ""), ("NONE", "APPROVED"), ("APPROVED", "*")],
)
def test_two_differing_or_empty_reads_refuse(tmp_path, review, detect):
    """Literal, case-sensitive and non-empty.

    Mutations: drop the empty check -- red on `''`/`''`; compare `${REVIEW,,}` -- red on the
    case pair; unquote the right side -- red on `*`."""
    said = (
        f"the review decision changed while this run started (review read '{review}', detect "
        f"read '{detect}'); comment `shipmate apply` on the pull request again"
    )
    assert _match(tmp_path, review, detect) == (1, f"::error::{said}\n", f"refusal={said}\n")


#: The whole `outputs:` of `actions/lock-acquire/action.yml`, hand-written.
_LOCK_ACQUIRE_OUTPUTS = {
    "refusal": {
        "description": (
            "The first error of the `::error::` message that failed the step (whatever its "
            "cause, a failed API call included), without the prefix, its lines joined into one, "
            "followed, when the acquisition left a cell lock, by each lock left and the remedy, "
            "within 4,000 characters; empty when the step raised none. Set although the step "
            "fails. Branch-controlled text "
            "(it can name a stack path), so a reader passes it through `env:`."
        ),
        "value": "${{ steps.a.outputs.refusal }}",
    },
    "refused_by_rule": {
        "description": (
            "`true` when the step failed because another pull request or an unknown holder locks "
            "a cell; empty otherwise, a failed API call or a refusal whose rollback failed "
            "included. Set although the step fails."
        ),
        "value": "${{ steps.a.outputs.refused_by_rule }}",
    },
}


def test_the_lock_acquire_action_declares_exactly_these_outputs():
    """Mutations: delete the `refused_by_rule` output; read it from `steps.l` for `steps.a`;
    read `refusal` from `steps.l`."""
    assert action_yaml("lock-acquire")["outputs"] == _LOCK_ACQUIRE_OUTPUTS


def test_the_lock_acquire_step_passes_exactly_this_env():
    """`SHIPMATE_APP_ID` filters the merged head's pending checks in the close check.
    Mutation: drop `SHIPMATE_APP_ID` from the step's `env`."""
    (step,) = [s for s in action_yaml("lock-acquire")["runs"]["steps"] if s.get("id") == "a"]
    assert step["env"] == {
        "GH_TOKEN": "${{ steps.token.outputs.token }}",
        "SHIPMATE_CELLS": "${{ inputs.cells }}",
        "SHIPMATE_PR_NUMBER": "${{ inputs.pr-number }}",
        "SHIPMATE_APP_ID": "${{ inputs.app-id }}",
    }
