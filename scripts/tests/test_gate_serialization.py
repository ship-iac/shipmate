"""The gate-writing jobs queue per head, and a cancelled plan summary leaves a hold.

Threat model: accidental interleaving of engine jobs on one head -- a pre-merge apply's gate
refresh, a same-head re-plan's summary, a summary re-run, a post-merge deploy. Each `summary` job
runs in the group `shipmate-gate-<head sha>` with `cancel-in-progress: false` and `queue: max`: a
job-level group in a called workflow is shared across runs and across called workflows, up to 100
arrivals wait in it, and an arrival at a full queue is cancelled. GitHub rejects `queue: max`
beside `cancel-in-progress: true`. The `github.run_id` fallback keeps an empty head SHA (a failed
`detect` or `facts`) in a group of its own instead of one every such run shares.

A plan `summary` cancelled while its run was not never publishes its cells, so plan.yml's
`gate-hold` writes a hold naming the recovery. A `summary` that failed may have left this run's
`pending` publish hold, so `gate-hold` turns it `failure` (`gate-status end`, which writes over
nothing else). It runs outside the group: either write only closes the gate.

actionlint 1.7.12 rejects the `queue` key, so `.github/actionlint.yaml` ignores that one message.
The ignore must not hide another unknown `concurrency` key.
"""

import re

import pytest
from _loader import ENGINE, ENGINE_ENVIRONMENT, workflow_jobs, workflow_yaml

#: Hand-written per workflow: each names its head SHA differently, and a hyphen/underscore slip
#: keys an empty value, which the fallback turns into a group of one.
EXPECTED = {
    "plan.yml": {
        "group": "shipmate-gate-${{ needs.facts.outputs.head-sha || github.run_id }}",
        "cancel-in-progress": False,
        "queue": "max",
    },
    "apply-run.yml": {
        "group": "shipmate-gate-${{ inputs.ref || github.run_id }}",
        "cancel-in-progress": False,
        "queue": "max",
    },
    "deploy.yml": {
        "group": "shipmate-gate-${{ needs.detect.outputs.head_sha || github.run_id }}",
        "cancel-in-progress": False,
        "queue": "max",
    },
}


@pytest.mark.parametrize("workflow", sorted(EXPECTED))
def test_every_gate_writing_summary_is_serialized_per_head(workflow):
    """Mutations: delete `concurrency` from any one summary; drop `queue: max` from any one;
    `queue: single`; `cancel-in-progress: true` beside `queue: max`; drop the
    `|| github.run_id` fallback."""
    assert workflow_jobs(workflow)["summary"].get("concurrency") == EXPECTED[workflow]


HOLD_DESCRIPTION = (
    "re-plan this pull request (comment shipmate plan or push): its plan summary was cancelled "
    "before it published"
)
END_DESCRIPTION = (
    "re-plan this pull request (comment shipmate plan or push): its plan summary failed before "
    "it published"
)
_GATE_REFRESH_WITH = {
    "head-sha": "${{ needs.facts.outputs.head-sha }}",
    "app-id": "${{ vars.SHIPMATE_APP_ID }}",
    "private-key": "${{ secrets.SHIPMATE_APP_PRIVATE_KEY }}",
}
#: The whole job, hand-written. No step reads a `summary` output: a lost runner leaves them empty.
#: The last step ends a dispatched plan's `shipmate / plan run` check `failure`. When `summary`
#: skipped because `detect` planned another head or base branch than `facts` names, the last two
#: run: the third logs both heads and base branches, which `outcome`'s ended reply points to.
EXPECTED_GATE_HOLD = {
    "needs": ["facts", "detect", "summary", "retarget"],
    "if": (
        "${{ !cancelled() && (needs.summary.result == 'cancelled' || "
        "needs.summary.result == 'failure' || (needs.summary.result == 'skipped' && "
        "needs.facts.result == 'success' && needs.detect.result == 'success' && "
        "!(needs.facts.outputs.head-sha != '' && "
        "needs.detect.outputs.head_sha == needs.facts.outputs.head-sha && "
        "needs.detect.outputs.base_ref == needs.facts.outputs.base-ref))) }}"
    ),
    "runs-on": "ubuntu-slim",
    "environment": ENGINE_ENVIRONMENT,
    "permissions": {},
    "steps": [
        {
            "if": "${{ needs.summary.result == 'cancelled' }}",
            "uses": "$/actions/gate-refresh",
            "with": {**_GATE_REFRESH_WITH, "hold-description": HOLD_DESCRIPTION},
        },
        {
            "if": "${{ needs.summary.result == 'failure' }}",
            "uses": "$/actions/gate-refresh",
            "with": {**_GATE_REFRESH_WITH, "end-description": END_DESCRIPTION},
        },
        {
            "name": "Name the head or base branch mismatch",
            "if": "${{ needs.summary.result == 'skipped' }}",
            "env": {
                "DETECT_HEAD": "${{ needs.detect.outputs.head_sha }}",
                "DETECT_BASE": "${{ needs.detect.outputs.base_ref }}",
                "FACTS_HEAD": "${{ needs.facts.outputs.head-sha }}",
                "FACTS_BASE": "${{ needs.facts.outputs.base-ref }}",
            },
            "run": (
                'echo "::notice::this run planned nothing: detect read head $DETECT_HEAD on base '
                "branch $DETECT_BASE, facts read head $FACTS_HEAD on base branch $FACTS_BASE; "
                'comment shipmate plan to plan the pull request as it is now"'
            ),
        },
        {
            "name": "End the plan run check",
            "if": (
                "${{ always() && github.event_name == 'workflow_dispatch' && "
                "needs.facts.result == 'success' && needs.facts.outputs.head-repo != '' && "
                "needs.facts.outputs.head-repo == github.repository }}"
            ),
            "uses": "$/actions/apply-run-check",
            "continue-on-error": True,
            "timeout-minutes": 1,
            "with": {
                **_GATE_REFRESH_WITH,
                "mode": "finish",
                "kind": "plan",
                "conclusion": "failure",
                "unpublished": "true",
            },
        },
    ],
}


def test_a_cancelled_or_failed_plan_summary_leaves_a_hold():
    """Mutations: drop `|| needs.summary.result == 'failure'`; drop the skipped-summary clause;
    drop its `needs.facts.result` clause; drop the mismatch step's `if:`; read a SHA through
    `${{ }}` inside `run:`; drop `detect` from `needs`; `always()` for `!cancelled()`;
    swap the two steps' inputs; drop step 1's `if:`; drop `hold-description` (a refresh greens
    the head instead)."""
    assert workflow_jobs("plan.yml")["gate-hold"] == EXPECTED_GATE_HOLD


@pytest.mark.parametrize("description", [HOLD_DESCRIPTION, END_DESCRIPTION])
def test_the_hold_fits_the_statuses_api(description):
    """The statuses API keeps 140 characters. Mutation: lengthen either description past 140."""
    assert len(description) <= 140


QUEUE_IGNORE = 'unexpected key "queue" for "concurrency" section'
#: Hand-written: the `.github/workflows/*.yml` ignore list, whole.
EXPECTED_WORKFLOW_IGNORES = [
    r'specifying action "\$/actions/[a-z-]+" in invalid format because ref is missing',
    'property "workflow_repository" is not defined in object type',
    'property "workflow_sha" is not defined in object type',
    'unexpected key "cache-mode" for "workflow" section',
    QUEUE_IGNORE,
]
#: actionlint 1.7.12's messages for `queue` and for a second unknown key in one `concurrency`
#: block, copied from a run of the release binary.
ACTIONLINT_QUEUE_MESSAGE = (
    'unexpected key "queue" for "concurrency" section. expected one of "cancel-in-progress", '
    '"group" [syntax-check]'
)
ACTIONLINT_BOGUS_MESSAGE = (
    'unexpected key "bogus" for "concurrency" section. expected one of "cancel-in-progress", '
    '"group" [syntax-check]'
)


def _workflow_ignores():
    config = workflow_yaml(ENGINE / ".github" / "actionlint.yaml")
    return config["paths"][".github/workflows/*.yml"]["ignore"]


def test_actionlint_ignores_exactly_the_known_messages():
    """Mutations: drop the `queue` entry; widen it to
    `'unexpected key "[a-z-]+" for "concurrency" section'`."""
    assert _workflow_ignores() == EXPECTED_WORKFLOW_IGNORES


def test_the_queue_ignore_hides_queue_and_no_other_key():
    """Python `re.search` stands in for actionlint's Go regexp; the entry uses no syntax where
    they differ. Mutations: drop the `queue` entry; widen it to
    `'unexpected key "[a-z-]+" for "concurrency" section'`."""
    entries = [e for e in _workflow_ignores() if re.search(e, ACTIONLINT_QUEUE_MESSAGE)]
    assert len(entries) == 1
    assert not re.search(entries[0], ACTIONLINT_BOGUS_MESSAGE)
