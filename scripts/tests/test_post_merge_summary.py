"""post-merge.yml, the post-merge run, starts no apply job and writes no gate.

Threat model: an accidental regression in this reviewed, SHA-pinned file that restores an apply
(a `waves` call, an `id-token` grant) or a gate write (the `gate-refresh` step, the
`shipmate-gate-` group). The jobs, `detect`'s grant, `summary` and `replan` are each compared
whole against a hand-written constant.
"""

from _loader import ENGINE_ENVIRONMENT, workflow_jobs

#: The whole `summary` job, hand-written: a value read back from the workflow passes whatever it
#: says.
EXPECTED_SUMMARY = {
    "needs": ["detect"],
    "if": "always()",
    "runs-on": "ubuntu-slim",
    "timeout-minutes": 15,
    "environment": ENGINE_ENVIRONMENT,
    "permissions": {},
    "steps": [
        {
            "name": "Reply on the merged pull request",
            "if": (
                "${{ !cancelled() && needs.detect.result == 'failure' && "
                "needs.detect.outputs.pr_number != '' }}"
            ),
            "uses": "$/actions/outcome-reply",
            "with": {
                "verb": "post-merge",
                "pr-number": "${{ needs.detect.outputs.pr_number }}",
                "refusal": "${{ needs.detect.outputs.refusal }}",
                "refusal-cut": "${{ needs.detect.outputs.refusal_cut }}",
                "summary-result": "",
                "run-cancelled": "false",
                "app-id": "${{ vars.SHIPMATE_APP_ID }}",
                "private-key": "${{ secrets.SHIPMATE_APP_PRIVATE_KEY }}",
            },
        },
        {
            "name": "Release the merged pull request's cell locks",
            "if": "${{ !cancelled() && needs.detect.outputs.pr_number != '' }}",
            "uses": "$/actions/lock-release",
            "with": {
                "pr-number": "${{ needs.detect.outputs.pr_number }}",
                "head-sha": "${{ needs.detect.outputs.head_sha }}",
                "merged": "true",
                "app-id": "${{ vars.SHIPMATE_APP_ID }}",
                "private-key": "${{ secrets.SHIPMATE_APP_PRIVATE_KEY }}",
            },
        },
    ],
}

#: The whole `replan` job, hand-written.
EXPECTED_REPLAN = {
    "needs": ["detect", "summary"],
    "if": "${{ !cancelled() }}",
    "runs-on": "${{ inputs.runs_on }}",
    "timeout-minutes": 15,
    "continue-on-error": True,
    "environment": ENGINE_ENVIRONMENT,
    "permissions": {},
    "steps": [
        {
            "name": "Re-plan the open pull requests this push may put behind",
            "uses": "$/actions/base-push-plan",
            "with": {
                "push": "${{ needs.detect.outputs.push }}",
                "app-id": "${{ vars.SHIPMATE_APP_ID }}",
                "private-key": "${{ secrets.SHIPMATE_APP_PRIVATE_KEY }}",
            },
        },
    ],
}


def test_the_post_merge_run_runs_no_waves():
    """Mutation: restore the `waves` job."""
    assert list(workflow_jobs("post-merge.yml")) == ["detect", "warm", "summary", "replan"]


def test_the_summary_writes_no_gate():
    """The reply runs only on a failed `detect` that named a pull request, whatever the attempt;
    each step's `if:` holds `!cancelled()`, so each runs after the other's failure.

    Mutations: restore the `gate-refresh` step; restore the `shipmate-gate-` concurrency group;
    drop `!cancelled()` from the reply `if:`; drop its `pr_number != ''` clause; `success()` in
    place of `needs.detect.result == 'failure'`; add `&& github.run_attempt == 1`; the release
    step's `if:` to `success()` (a refused merge keeps every lock, the applied cells' included);
    swap the two steps."""
    assert workflow_jobs("post-merge.yml")["summary"] == EXPECTED_SUMMARY


def test_the_detect_job_grants_exactly_this():
    """Mutations: drop `checks: read`; add `checks: write`."""
    assert workflow_jobs("post-merge.yml")["detect"]["permissions"] == {
        "contents": "read",
        "checks": "read",
        "actions": "read",
        "pull-requests": "read",
    }


def test_the_re_plan_job_never_fails_the_post_merge_run_and_grants_nothing():
    """Display-only: it runs after `summary` whatever `detect` and `summary` concluded, and
    `continue-on-error` keeps its failure off the run's conclusion. A permission the caller's
    `post-merge` job does not grant would startup-fail every consumer, and the App mint carries what
    it needs. Mutations: drop `continue-on-error`; `if: always()`; drop `summary` from `needs`;
    add `actions: write` to `permissions`; `runs-on: ubuntu-slim`; `timeout-minutes: 5`."""
    assert workflow_jobs("post-merge.yml")["replan"] == EXPECTED_REPLAN
