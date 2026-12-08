"""Guards `actions/apply-run-check` and its three call sites: `review` and `summary` in
`apply-run.yml`, `outcome` in `apply.yml`.

The check only shows a running apply on the pull request, and nothing reads it to decide, so no
site may fail its job. Threat model is accidental regression -- `continue-on-error` dropped, an
`if:` that skips the finish after a failed step or runs it before a result was posted, `start`
moved ahead of the review that binds `ref` to the head, the mint widened or narrowed -- not a
hostile edit to a SHA-pinned engine file. Each value is compared whole against a hand-written
constant.
"""

from _loader import action_yaml, workflow_jobs

USES = "$/actions/apply-run-check"
START = "Show the running apply on the pull request"
FINISH = "End the running apply check"


def _with(mode):
    return {
        "mode": mode,
        "head-sha": "${{ inputs.ref }}",
        "app-id": "${{ vars.SHIPMATE_APP_ID }}",
        "private-key": "${{ secrets.SHIPMATE_APP_PRIVATE_KEY }}",
    }


INPUTS = {
    "mode": {"description": "`start` or `finish`.", "required": True},
    "head-sha": {
        "description": "The pull request head SHA the check is on.",
        "required": True,
    },
    "kind": {
        "description": "`apply` (`shipmate / apply run`) or `plan` (`shipmate / plan run`).",
        "default": "apply",
    },
    "conclusion": {
        "description": "`finish` only: `success`, `failure`, `cancelled` or `neutral`.",
        "default": "neutral",
    },
    "superseded": {
        "description": "`finish` only: `true` titles a plan check `Plan superseded`.",
        "default": "false",
    },
    "unpublished": {
        "description": (
            "`finish` only: `true` says the plan run ended before it published its plan comment."
        ),
        "default": "false",
    },
    "unposted": {
        "description": "`finish` only: `true` says the plan run could not write its plan comment.",
        "default": "false",
    },
    "app-id": {
        "description": "shipmate App id (a repo/org variable, not a secret).",
        "required": True,
    },
    "private-key": {
        "description": "shipmate App private key (from the shipmate-engine environment secret).",
        "required": True,
    },
}

STEPS = [
    {
        "name": "Verify the App key arrived",
        "uses": "$/actions/verify-app-key",
        "with": {"app-id": "${{ inputs.app-id }}", "private-key": "${{ inputs.private-key }}"},
    },
    {
        "name": "Mint App installation token",
        "id": "token",
        "uses": "actions/create-github-app-token@f418cff399f7aef4c2f0ad47e25ca7a6abbdd6fc",
        "with": {
            "client-id": "${{ inputs.app-id }}",
            "private-key": "${{ inputs.private-key }}",
            "permission-checks": "write",
            "permission-actions": "read",
        },
    },
    {
        "name": "Create or complete the run check",
        "shell": "bash",
        "env": {
            "GH_TOKEN": "${{ steps.token.outputs.token }}",
            "SHIPMATE_APP_ID": "${{ inputs.app-id }}",
            "MODE": "${{ inputs.mode }}",
            "HEAD_SHA": "${{ inputs.head-sha }}",
            "KIND": "${{ inputs.kind }}",
            "CONCLUSION": "${{ inputs.conclusion }}",
            "SUPERSEDED": "${{ inputs.superseded }}",
            "UNPUBLISHED": "${{ inputs.unpublished }}",
            "UNPOSTED": "${{ inputs.unposted }}",
        },
        "run": (
            'python3 "$GITHUB_ACTION_PATH/../../scripts/apply-run-check" "$MODE" "$HEAD_SHA" '
            '--kind "$KIND" --conclusion "$CONCLUSION" --superseded "$SUPERSEDED" '
            '--unpublished "$UNPUBLISHED" --unposted "$UNPOSTED"'
        ),
    },
]

#: `review`'s step, whole: after `rd`, with no status function in its `if:`, so only a review
#: that claimed the command and bound `ref` to the head starts a check.
REVIEW_STEP = {
    "name": START,
    "if": "${{ steps.admit.outputs.admitted == 'true' }}",
    "uses": USES,
    "continue-on-error": True,
    "timeout-minutes": 1,
    "with": _with("start"),
}

#: `summary`'s step, whole: last, after the comment and the gate refresh, once either `summary`
#: or a one-cell run's `save` posted the result.
SUMMARY_STEP = {
    "name": FINISH,
    "if": (
        "${{ always() && (steps.result.outputs.posted == 'true' || "
        "needs.waves.outputs.posted == 'true') }}"
    ),
    "uses": USES,
    "continue-on-error": True,
    "timeout-minutes": 1,
    "with": _with("finish"),
}

#: `outcome`'s step, whole: after the no-result reply, when it or the result comment posted.
OUTCOME_STEP = {
    "name": FINISH,
    "if": (
        "${{ always() && (steps.reply.outputs.posted == 'true' || "
        "needs.run.outputs.posted == 'true') }}"
    ),
    "uses": USES,
    "continue-on-error": True,
    "timeout-minutes": 1,
    "with": _with("finish"),
}


def _site(workflow, job):
    """(the step before, the one step that calls the action) in `workflow`'s `job`."""
    steps = workflow_jobs(workflow)[job]["steps"]
    found = [i for i, s in enumerate(steps) if s.get("uses") == USES]
    assert len(found) == 1, f"{workflow}:{job} calls {USES} {len(found)} times"
    assert found[0] > 0, f"{workflow}:{job} calls {USES} first"
    return steps[found[0] - 1], steps[found[0]]


def test_the_action_inputs_are_whole():
    """Mutations: drop `required: true` from `head-sha`; `kind` default `plan`; `conclusion`
    default `success` -- each red."""
    assert action_yaml("apply-run-check")["inputs"] == INPUTS


def test_the_action_has_no_outputs():
    """No check id is handed between jobs: a plan finish matches its attempt's `external_id`.
    Mutation: restore the `check-id` output -- red."""
    assert "outputs" not in action_yaml("apply-run-check")


def test_the_action_steps_are_whole():
    """Mutations: drop `permission-checks: write`; drop `permission-actions: read`; add
    `permission-pull-requests: write`; drop `SHIPMATE_APP_ID` from the env; drop
    `--unposted "$UNPOSTED"` -- each red."""
    assert action_yaml("apply-run-check")["runs"]["steps"] == STEPS


def test_review_starts_the_check_after_rd():
    """Mutations: drop `continue-on-error`; `mode: finish`; `head-sha: ${{ github.sha }}`;
    move the step before `rd`; drop its `if:` (a `taken` run starts a check) -- each red."""
    before, step = _site("apply-run.yml", "review")
    assert before["id"] == "rd"
    assert step == REVIEW_STEP


def test_summary_finishes_the_check_after_the_apply_comment():
    """`finish` is last, after the apply comment and the gate refresh, in that order.
    Mutations: drop `continue-on-error`; drop `always() && ` from the `if:`; drop the
    `posted` clause; drop the `waves` `posted` clause; `head-sha: ${{ github.sha }}`; move the
    step before the gate step -- each red."""
    _, step = _site("apply-run.yml", "summary")
    steps = workflow_jobs("apply-run.yml")["summary"]["steps"]
    assert [s.get("name") for s in steps[-3:]] == [
        "Post apply result comment",
        "Complete gate if every apply check is done",
        FINISH,
    ]
    assert step == SUMMARY_STEP


def test_outcome_finishes_the_check_after_the_reply():
    """Mutations: drop `continue-on-error`; the `if:` as `${{ always() }}`; drop `always() && `;
    `head-sha: ${{ github.sha }}`; move the step before the reply -- each red."""
    before, step = _site("apply.yml", "outcome")
    assert before["id"] == "reply"
    assert before["uses"] == "$/actions/outcome-reply"
    assert step == OUTCOME_STEP
