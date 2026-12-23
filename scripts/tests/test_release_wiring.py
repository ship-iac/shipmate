"""A closed pull request's cell locks are released by `release.yml` and by `post-merge.yml`'s
`summary`, whose release step test_post_merge_summary.py compares whole. `release.yml` also
deletes a drift pull request's branch.

Threat model: accidental regression in the wiring. A dropped `environment` leaves the mint with no
App key; a checkout puts branch content beside the key; a dropped `SHIPMATE_*` variable refuses
every release. Each site is compared whole against a hand-written constant.
"""

from _loader import ENGINE_ENVIRONMENT, action_steps, action_yaml, workflow_yaml

_APP = {
    "app-id": "${{ vars.SHIPMATE_APP_ID }}",
    "private-key": "${{ secrets.SHIPMATE_APP_PRIVATE_KEY }}",
}

RELEASE_WORKFLOW = {
    "name": "release",
    "on": {
        "workflow_call": {
            "inputs": {
                "runs_on": {"required": False, "default": "ubuntu-26.04-arm", "type": "string"}
            },
            "secrets": {"SHIPMATE_APP_PRIVATE_KEY": {"required": False}},
        }
    },
    "permissions": {},
    "jobs": {
        "release": {
            "runs-on": "${{ inputs.runs_on }}",
            "timeout-minutes": 30,
            "environment": ENGINE_ENVIRONMENT,
            "permissions": {},
            "steps": [
                {
                    "uses": "$/actions/lock-release",
                    "with": {
                        "pr-number": "${{ github.event.pull_request.number }}",
                        "head-sha": "${{ github.event.pull_request.head.sha }}",
                        "merged": "${{ github.event.pull_request.merged }}",
                        "closed-at": "${{ github.event.pull_request.closed_at }}",
                        **_APP,
                    },
                },
                {
                    "uses": "$/actions/drift-branch-delete",
                    "if": (
                        "${{ !cancelled() && startsWith(github.event.pull_request.head.ref, "
                        "'shipmate/drift/') && github.event.pull_request.head.repo.id == "
                        "github.event.repository.id }}"
                    ),
                    "with": {
                        "pr-number": "${{ github.event.pull_request.number }}",
                        "head-sha": "${{ github.event.pull_request.head.sha }}",
                        **_APP,
                    },
                },
            ],
        }
    },
}


def test_release_workflow_releases_the_closed_pull_requests_locks():
    """Mutations: remove `environment`; add an `actions/checkout` step; pass `merged` as
    `'true'`; drop the `SHIPMATE_APP_PRIVATE_KEY` secret; reduce the drift branch step's `if:` to
    `startsWith(...)` alone, which skips it after a failed release and runs it for a fork."""
    assert workflow_yaml("release.yml") == RELEASE_WORKFLOW


#: The `post-merge-detect` action's whole `outputs` map.
POST_MERGE_DETECT_ACTION_OUTPUTS = {
    "head_sha": {
        "description": "PR head SHA for the merged commit.",
        "value": "${{ steps.detect.outputs.head_sha }}",
    },
    "pr_number": {
        "description": (
            "Number of the pull request the commit merged; empty for a push that merged none."
        ),
        "value": "${{ steps.detect.outputs.pr_number }}",
    },
    "refusal": {
        "description": (
            "The first error of the `::error::` message that failed the step, without the "
            "prefix, on one line, cut at 4,000 characters; empty when the step raised none. "
            "Set although the step fails. Branch-controlled text (it names stack paths), so a "
            "reader passes it through `env:`."
        ),
        "value": "${{ steps.detect.outputs.refusal }}",
    },
    "refusal_cut": {
        "description": (
            "`true` when `refusal` was cut at 4,000 characters; empty otherwise. Set although "
            "the step fails."
        ),
        "value": "${{ steps.detect.outputs.refusal_cut }}",
    },
    "warm": {
        "description": (
            "JSON list of `{stack, tf_vars}`, one managed stack of the merged tree per "
            "distinct provider lock digest, changed or not, up to 256; one tools-only row "
            '`{"stack": "", "tf_vars": {}}` when none has a lock naming a provider or the '
            "list could not be built."
        ),
        "value": "${{ steps.detect.outputs.warm }}",
    },
    "max_parallel": {
        "description": "The `warm` matrix's `max-parallel`, the table's validated `max_parallel`.",
        "value": "${{ steps.detect.outputs.max_parallel }}",
    },
    "push": {
        "description": (
            'JSON `{"stacks": [...], "outside": <bool>}`: the stacks the push changed, '
            "module dependents included, and whether it changed a path outside every stack "
            '(also true when the previous tip is unknown). `{"stacks": null, "outside": '
            "true}` past 64 KiB; empty when the diff failed or detect refused before "
            "reading the changed stacks."
        ),
        "value": "${{ steps.detect.outputs.push }}",
    },
}


def test_post_merge_detect_action_hands_every_output_to_the_job():
    """Mutations: read the action's `refusal` from `steps.detect.outputs.refusl`; reword
    `refusal_cut`'s description."""
    assert action_yaml("post-merge-detect")["outputs"] == POST_MERGE_DETECT_ACTION_OUTPUTS


LOCK_RELEASE_STEPS = [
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
            "permission-contents": "write",
            "permission-checks": "read",
            "permission-pull-requests": "read",
        },
    },
    {
        "name": "Release the cell locks",
        "shell": "bash",
        "env": {
            "GH_TOKEN": "${{ steps.token.outputs.token }}",
            "SHIPMATE_PR_NUMBER": "${{ inputs.pr-number }}",
            "SHIPMATE_HEAD_SHA": "${{ inputs.head-sha }}",
            "SHIPMATE_MERGED": "${{ inputs.merged }}",
            "SHIPMATE_CLOSED_AT": "${{ inputs.closed-at }}",
            "SHIPMATE_APP_ID": "${{ inputs.app-id }}",
        },
        "run": 'exec python3 "$GITHUB_ACTION_PATH/../../scripts/cell-lock" release',
    },
]


#: The `lock-release` action's whole `inputs` map.
LOCK_RELEASE_INPUTS = {
    "pr-number": {"description": "The pull request whose locks are released.", "required": True},
    "head-sha": {
        "description": (
            "The pull request's head SHA, whose pending apply checks keep their locks on a merge."
        ),
        "required": True,
    },
    "merged": {
        "description": "'true' for a merge, 'false' for a close without merge; any other value "
        "refuses.",
        "required": True,
    },
    "closed-at": {
        "description": "ISO-8601 time the pull request closed; read only when merged is 'false'.",
        "required": False,
        "default": "",
    },
    "app-id": {"description": "shipmate App id (repo/org variable).", "required": True},
    "private-key": {
        "description": "shipmate App private key (from the shipmate-engine environment secret).",
        "required": True,
    },
}


def test_lock_release_runs_the_release_command_with_its_inputs():
    """Mutations: drop `SHIPMATE_CLOSED_AT`; drop `permission-checks`; run `acquire`; re-declare
    a `release-pending` input -- the whole `inputs` map differs."""
    found = (action_steps("lock-release"), action_yaml("lock-release")["inputs"])
    assert found == (LOCK_RELEASE_STEPS, LOCK_RELEASE_INPUTS)
