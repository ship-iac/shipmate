"""Each pre-merge apply cell runs the pre-apply check, read-only, on every apply and every attempt:
its pull request still holds the cell's lock and is open at the applied head, the base tip is the
one detect read, the cell's newest plan record still names the stage row's plan run and digest, and,
under the auto form, the plan run detect bound is still the head's newest autoplan. A stage can wait
hours on an environment approval, and "Re-run failed jobs" re-runs a failed stage without its
`detect` and `lock` jobs. The check follows only the App-key refusal in `cell.yml`'s `apply`, before
the cloud credentials. Its failure skips every step but apply-cell, which runs only to refuse, so
the cell reports a blocked reason: the check's own refusal. The reads use the `apply` job's
GITHUB_TOKEN.

Whole parsed values against hand-written constants: the check's step, the cell steps that read
its outcome, the cell's and `stage.yml`'s `cell` job's permissions, apply-cell's refusing step and
the callers' permissions.
"""

from _loader import action_yaml, checkouts, secrets_refs, step_by, workflow_jobs

VERIFY_STEP = {
    "name": "Pre-apply check",
    "id": "verify",
    "shell": "bash",
    "env": {
        "GH_TOKEN": "${{ github.token }}",
        "SHIPMATE_PR_NUMBER": "${{ inputs.pr-number }}",
        "SHIPMATE_ENV": "${{ inputs.env }}",
        "STACK": "${{ inputs.stack }}",
        "SHIPMATE_HEAD_SHA": "${{ inputs.head-sha }}",
        "SHIPMATE_AUTO": "${{ inputs.auto }}",
        "SHIPMATE_PROVENANCE_RUN": "${{ inputs.provenance-run }}",
        "SHIPMATE_BASE_SHA": "${{ inputs.base-sha }}",
        "SHIPMATE_PLAN_RUN_ID": "${{ inputs.plan-run-id }}",
        "SHIPMATE_PLAN_SHA256": "${{ inputs.plan-sha256 }}",
        "SHIPMATE_APP_ID": "${{ inputs.app-id }}",
    },
    "run": 'exec python3 "$GITHUB_ACTION_PATH/../../scripts/cell-lock" verify',
}

#: The `pre-apply` action's whole `inputs` map.
INPUTS = {
    "pr-number": {
        "description": "The pull request that must hold the lock. Empty refuses.",
        "required": True,
    },
    "env": {"description": "Environment name, e.g. dev-eu.", "required": True},
    "stack": {"description": "Stack path, e.g. stacks/app.", "required": True},
    "head-sha": {
        "description": "The applied head; the pull request must be open at it.",
        "required": True,
    },
    "auto": {
        "description": "true for an auto apply, false otherwise; any other value refuses.",
        "required": True,
    },
    "provenance-run": {
        "description": "The auto apply's plan run, from detect. Empty refuses when auto is true.",
        "required": False,
        "default": "",
    },
    "base-sha": {
        "description": "The base tip detect read. Empty refuses.",
        "required": False,
        "default": "",
    },
    "plan-run-id": {
        "description": "The plan run the wave row applies, from detect. Empty refuses.",
        "required": False,
        "default": "",
    },
    "plan-sha256": {
        "description": "The plan-text digest the wave row applies, from detect. Empty refuses.",
        "required": False,
        "default": "",
    },
    "app-id": {
        "description": "The shipmate App id, whose apply checks carry the plan records.",
        "required": False,
        "default": "",
    },
}

WAVE_VERIFY = {
    "name": "Pre-apply check",
    "id": "pre-apply",
    "uses": "$/actions/pre-apply",
    "with": {
        "pr-number": "${{ inputs.pr_number }}",
        "env": "${{ inputs.environment }}",
        "stack": "${{ inputs.stack }}",
        "head-sha": "${{ inputs.head_sha }}",
        "auto": "${{ inputs.auto }}",
        "provenance-run": "${{ inputs.provenance_run }}",
        "base-sha": "${{ inputs.base_sha }}",
        "plan-run-id": "${{ fromJSON(inputs.cell).plan_run_id }}",
        "plan-sha256": "${{ fromJSON(inputs.cell).plan_sha256 }}",
        "app-id": "${{ vars.SHIPMATE_APP_ID }}",
    },
}


def test_pre_apply_runs_the_check_with_the_job_token():
    """Mutations: read the token from `secrets.GITHUB_TOKEN`; run `cell-lock marks`; drop
    `SHIPMATE_AUTO` (every auto cell refuses as a malformed mode); drop the step `id` (the
    action's `refusal` output reads empty); drop `SHIPMATE_PLAN_SHA256` (every pre-merge cell
    refuses as missing its digest). The inputs map is whole too. Mutation: re-declare a `deploy`
    input -- red."""
    found = (step_by("pre-apply", name="Pre-apply check"), action_yaml("pre-apply")["inputs"])
    assert found == (VERIFY_STEP, INPUTS)


PERMISSIONS = {
    "contents": "read",
    "actions": "read",
    "checks": "read",
    "pull-requests": "read",
    "id-token": "write",
}


def test_the_cell_checks_first_and_refuses_through_apply_cell():
    """Mutations: restore `if: ${{ inputs.pr_number != '' || inputs.deploy }}` (an empty-number
    command skips the check and reaches checkout, setup and the credentials step before
    apply-cell refuses); add `if: ${{ github.run_attempt > 1 }}` (first attempts skip the
    check); move the step after the credentials step; pass
    `inputs.provenance_run` as `base-sha`; drop `plan-run-id` from `with:` (every pre-merge
    cell refuses as missing its plan run); drop apply-cell's `if:` (a failed check skips
    apply-cell and the cell reports no blocked reason); drop its `!cancelled() &&`; pass
    `steps.pre-apply.conclusion`; drop the refusal input (the blocked reason names no cause);
    drop `slug:` from apply-cell's `with:`, or pass `inputs.stack` (the cell's artifacts and state
    key lose their name);
    drop `contents: read`, `pull-requests: read` or `checks: read` from `cell.yml`'s `apply`
    permissions, or from `stage.yml`'s `cell`, which caps it (a read 403s and every pre-merge
    cell refuses)."""
    apply = workflow_jobs("cell.yml")["apply"]
    steps = apply["steps"]
    (cell,) = [s for s in steps if str(s.get("uses", "")).endswith("apply-cell")]
    found = (
        apply["permissions"],
        steps[1],
        cell.get("if"),
        cell["with"],
    )
    expected = (
        PERMISSIONS,
        WAVE_VERIFY,
        "${{ !cancelled() && (success() || steps.pre-apply.outcome == 'failure') }}",
        {
            "tf-vars": "${{ toJSON(fromJSON(inputs.cell).tf_vars) }}",
            "github-vars": "${{ toJSON(vars) }}",
            "consumer-secrets": "${{ secrets.SHIPMATE_SECRETS }}",
            "stack": "${{ inputs.stack }}",
            "slug": "${{ fromJSON(inputs.cell).slug }}",
            "env": "${{ inputs.environment }}",
            "plan-run-id": "${{ fromJSON(inputs.cell).plan_run_id }}",
            "plan-sha256": "${{ fromJSON(inputs.cell).plan_sha256 }}",
            "encryption-key": "${{ secrets.SHIPMATE_ENCRYPTION_KEY }}",
            "pre-apply-outcome": "${{ steps.pre-apply.outcome }}",
            "pre-apply-refusal": "${{ steps.pre-apply.outputs.refusal }}",
            "deploy": "${{ inputs.deploy }}",
            "auto": "${{ inputs.auto }}",
        },
    )
    assert found == expected
    assert workflow_jobs("stage.yml")["cell"]["permissions"] == PERMISSIONS


def test_the_cell_checks_out_the_head_without_persisting_the_token():
    """`save` checks nothing out (`test_cell_workflow.py`). Mutation: delete
    `persist-credentials` from `apply`'s checkout."""
    found = [s.get("with") for s in checkouts(workflow_jobs("cell.yml")["apply"]["steps"])]
    assert found == [{"ref": "${{ inputs.head_sha }}", "persist-credentials": False}]


def test_the_cell_references_exactly_these_secrets():
    """`apply` runs pull request code, so every secret it references reaches that code; `save`
    references only the App key, in its check write and its result comment. Which steps name it is
    `test_cells_hold_no_app_key.py`'s. Mutation: an `env: { K: ${{ secrets.SHIPMATE_VARS }} }`
    on the apply-cell step."""
    jobs = workflow_jobs("cell.yml")
    assert {j: secrets_refs(jobs[j]) for j in ("apply", "save")} == {
        "apply": [
            "secrets.SHIPMATE_APP_PRIVATE_KEY",
            "secrets.SHIPMATE_ENCRYPTION_KEY",
            "secrets.SHIPMATE_SECRETS",
        ],
        "save": ["secrets.SHIPMATE_APP_PRIVATE_KEY", "secrets.SHIPMATE_APP_PRIVATE_KEY"],
    }


def test_pre_apply_exposes_the_checks_refusal():
    """Mutation: point `refusal` at `steps.pre-apply.outputs.refusal` (no such inner step)."""
    assert action_yaml("pre-apply")["outputs"]["refusal"]["value"] == (
        "${{ steps.verify.outputs.refusal }}"
    )


def test_apply_cell_refuses_unless_the_pre_apply_check_passed():
    """The whole condition refuses `skipped`, `cancelled`, `failure` and an empty value.
    Mutations: accept `skipped` again (`&& [ "$OUTCOME" != skipped ]`); refuse only on
    `failure` (`= failure`: an empty, dropped input proceeds); drop `exit 1`."""
    assert step_by("apply-cell", id="pre-apply") == {
        "name": "Refuse a cell whose pre-apply check did not pass",
        "id": "pre-apply",
        "shell": "bash",
        "env": {
            "ENV": "${{ inputs.env }}",
            "STACK": "${{ inputs.stack }}",
            "OUTCOME": "${{ inputs.pre-apply-outcome }}",
        },
        "run": (
            'if [ "$OUTCOME" != success ]; then\n'
            '  echo "::error::apply aborted for $ENV/$STACK: the pre-apply check did not pass '
            "(outcome: '$OUTCOME'); the job's Pre-apply check step names why\"\n"
            "  exit 1\n"
            "fi\n"
        ),
    }


def test_apply_cell_hands_the_refusal_to_the_cell_summary():
    """Mutation: pass `inputs.pre-apply-outcome` as the refusal."""
    env = step_by("apply-cell", name="Compose cell summary")["env"]
    assert {k: env[k] for k in ("PRE_APPLY_OUTCOME", "PRE_APPLY_REFUSAL")} == {
        "PRE_APPLY_OUTCOME": "${{ steps.pre-apply.outcome }}",
        "PRE_APPLY_REFUSAL": "${{ inputs.pre-apply-refusal }}",
    }


def test_every_stage_call_grants_what_the_cell_requests():
    """A reusable workflow cannot exceed its caller's permissions, so a call missing one the
    cell requests fails at load. The `waves` call's `with:` block is pinned whole by
    `test_no_stage_call_passes_a_cap`. Mutation: drop `pull-requests: read` from
    `apply-run.yml`'s `waves` permissions; from `waves.yml`'s `lane`; from `lane.yml`'s
    `stage`."""
    calls = [
        ("apply-run.yml", "waves"),
        ("waves.yml", "lane"),
        ("lane.yml", "stage"),
    ]
    found = {(w, j): workflow_jobs(w)[j]["permissions"] for w, j in calls}
    assert found == dict.fromkeys(
        calls,
        {
            "contents": "read",
            "checks": "read",
            "actions": "read",
            "pull-requests": "read",
            "id-token": "write",
        },
    )
