"""One workflow file per verb: `apply.yml` applies (its jobs run in `apply-run.yml`),
`unlock.yml` unlocks, and neither can do the other's work.

This replaces the `mode`-input split that kept the two paths apart inside a single file, so the
guard holds in both directions -- a test that only read `unlock.yml` would go quiet on
`apply.yml` growing an unlock job back, the exact regression the file split rules out.

Pinned on the apply side:

- its `workflow_call` inputs, whole, in both files. The retired `mode` rail coming back is the
  regression, and an absence nothing compares is fail-open by construction;
- its job ids, whole, in both files, and that no step anywhere in either calls `unlock-cell`;
- the `waves` job's `if:`, which must carry no verb clause;
- every `summary` action step running unconditionally: an `if:` there was only ever the unlock
  skip.

Pinned on the unlock side:

- its `workflow_call` inputs, whole. The dispatch body `actions/dispatch` sends is exactly what
  this set declares, and an undeclared input on a reusable workflow is a load-time rejection
  with no job and no log;
- every `uses:` its jobs call, in order and with the SHA dropped, so a step re-aimed at
  `apply-cell`, or a `gate-refresh` or `apply-summary` bolted on, reds rather than passing on
  the absence of a name;
- the unlock job's `if:`. Its skip-propagation form over `guard` and `detect` is what stops a
  rejected dispatch from fanning out, since a skipped `detect` reads its outputs as empty
  strings and `'' != '[]'` is true;
- `detect`'s `unlock-detect` inputs, whole;
- `detect`'s environment pre-flight. The unlock job binds `<env>-apply`, and GitHub creates a
  missing environment on demand with no reviewers and no branch policy, then keeps it, so an
  unlock into a missing environment would retire the reviewer gate for every later apply of
  that env. The apply path gets this refusal from apply-run's `lock` job for the first populated
  env-level and from the first `entry` job of each later level, and of each lane's first level
  but lane 0's, in `stage.yml` for the others.
- `detect`'s and `unlock`'s `permissions`, whole, keyed by job id. `entry.yml`'s `unlock` job
  grants `pull-requests: write`, and these blocks keep it from reaching `unlock`, which runs the
  pull request's HCL.

Not re-pinned here, to keep one selector per property: the empty workflow-level `permissions`
floor (`test_workflow_permissions_floor.py`), the bot-actor `guard` job
(`test_apply_dispatch_actor_guard.py` covers both files), the `<env>-apply` environment binding
(`test_apply_env_binding_guard.py`), the unlock job's whole `strategy`
(`test_matrix_max_parallel_guard.py`), the concurrency group shared with the wave jobs
(`test_apply_cell_concurrency_guard.py`), each job's `needs` list (the actor guard's
whole-list-per-job map), and the `result` job whole (`test_unlock_result_wiring.py`).

Threat model is accidental regression -- a clause dropped in a refactor, a matrix pointed at the
wrong output, a step re-aimed at the apply family -- not a hostile edit to files every consumer
reviews.
"""

import pytest
from _loader import (
    action_yaml,
    checkouts,
    local_action,
    secrets_refs,
    workflow_jobs,
    workflow_yaml,
)

APPLY = "apply.yml"
APPLY_RUN = "apply-run.yml"
UNLOCK = "unlock.yml"

#: The whole `workflow_call.inputs` mapping of each file, hand-written; `apply.yml` forwards
#: every input to `apply-run.yml`, so the two declare the same set. `mode` is absent from
#: the apply side and never existed on the unlock side. On the unlock side the required inputs
#: are also the dispatch contract: an input the body sends that this file does not declare kills
#: the run at startup with no job, no check-run and no retrievable log.
APPLY_INPUTS = {
    "environment": {"required": False, "type": "string", "default": ""},
    "ref": {"required": True, "type": "string"},
    "pr_number": {"required": True, "type": "string"},
    "runs_on": {"required": False, "default": "ubuntu-26.04-arm", "type": "string"},
    # `entry.yml`'s `auto` job writes this as a literal; no job forwards a verb into it.
    "auto": {"required": False, "type": "boolean", "default": False},
}
UNLOCK_INPUTS = {
    "environment": {"required": True, "type": "string"},
    "ref": {"required": True, "type": "string"},
    "runs_on": {"required": False, "default": "ubuntu-26.04-arm", "type": "string"},
}

#: The whole job-id set of each file. The apply side is listed so pasting an `unlock` job back
#: in reds on the job list as well as on the action check below: a guard that only looks for a
#: forbidden action name passes whenever the leaked job reaches for a different one.
APPLY_JOBS = {
    APPLY: {"guard", "run", "queue", "outcome"},
    APPLY_RUN: {
        "review",
        "waiters",
        "detect",
        "lock",
        "waves",
        "summary",
    },
}
UNLOCK_JOBS = {"guard", "detect", "unlock", "result"}

#: Every `uses:` each unlock job declares, in order, SHA dropped: a repin must not redden this,
#: a reordered or added step must. This is the positive form of "calls nothing from the apply
#: family" -- there is no room in the list for one. The one checkout is the consumer's tree.
UNLOCK_STEP_ACTIONS = {
    "guard": [local_action("unlock-rocket")],
    "detect": [
        "actions/checkout",
        local_action("setup"),
        local_action("unlock-detect"),
        local_action("verify-environments"),
    ],
    "unlock": [
        "actions/checkout",
        local_action("setup"),
        "aws-actions/configure-aws-credentials",
        local_action("unlock-cell"),
        "actions/upload-artifact",
    ],
    "result": [
        "actions/download-artifact",
        local_action("unlock-result"),
    ],
}

#: `run:` steps per unlock job, hand-written. The `uses:` list above cannot see a shell step,
#: and `tofu apply` pasted into the unlock job would run with the `<env>-apply` binding,
#: id-token: write and an already-assumed apply role. The apply side takes no mirror of this,
#: because `apply.yml` legitimately runs shell, so a `tofu force-unlock` pasted there stays a
#: blind spot rather than a second selector here. The `unlock` job's one is its outcome record,
#: pinned whole by `test_unlock_result_wiring.py`.
UNLOCK_RUN_STEPS = {"guard": 1, "detect": 0, "unlock": 1, "result": 0}

UNLOCK_PERMISSIONS = {
    "detect": {"contents": "read", "checks": "read", "actions": "read"},
    "unlock": {"contents": "read", "actions": "read", "id-token": "write"},
}

#: The whole `outputs:` mapping of unlock's `detect`. `test_matrix_max_parallel_guard.py` pins
#: the consumer end of this wire, and without this one the producer end can be re-aimed at
#: `waves`, the empty string here, which fans the job out and dies at fromJSON.
DETECT_OUTPUTS = {
    "cells": "${{ steps.d.outputs.cells }}",
    "queue": "${{ steps.d.outputs.queue }}",
    "tools": "${{ steps.setup.outputs.tools }}",
}

#: Named so a failure says which one leaked in.
APPLY_FAMILY = ("apply-cell", "apply-complete", "gate-refresh", "apply-summary")

#: Every workflow each verb's file reaches through the `uses:` of its jobs, whole: `apply.yml`
#: reaches `apply-cell` only through this chain, and `unlock.yml` reaches no workflow at all.
REACHED_WORKFLOWS = {
    APPLY: ["apply-run.yml", "waves.yml", "lane.yml", "stage.yml", "cell.yml"],
    UNLOCK: [],
}

#: The whole `if:` of `waves`. The mode clause went with the input, and it must not come back as a
#: verb clause either. `lock` skipped stops every stage unless it skipped for a one-lane run that
#: `review` admitted, whose first `entry` locks.
WAVES_IF = (
    "${{ !failure() && !cancelled() && needs.detect.outputs.empty != 'true'"
    " && !contains(join(needs.*.result, ','), 'cancelled') && (needs.lock.result == 'success'"
    " || (needs.lock.result == 'skipped' && needs.detect.outputs.lock_in_entry == 'true'"
    " && needs.review.outputs.admitted == 'true')) }}"
)

#: The whole `if:` of the unlock job. `guard` is in its `needs` too, so a rejected dispatch
#: reaches `!failure()` here instead of leaving `detect` skipped, whose outputs read as empty
#: strings, and `'' != '[]'` is true.
UNLOCK_IF = "${{ !failure() && !cancelled() && needs.detect.outputs.cells != '[]' }}"

#: The whole `with:` of unlock's `unlock-detect` step. GitHub only warns on an undeclared
#: composite input, so this compare is what catches a stray key.
DETECT_WITH = {
    "environment": "${{ inputs.environment }}",
    "head-sha": "${{ inputs.ref }}",
    "app-id": "${{ vars.SHIPMATE_APP_ID }}",
    "github-vars": "${{ toJSON(vars) }}",
}

#: The whole `if:` and `with:` of the environment pre-flight. The queue is one flat array and
#: the script's input shape is the waves object, hence the single-wave wrapper. `!= '[]'` is
#: load-bearing because the script refuses an empty cell set by design.
PREFLIGHT_ACTION = local_action("verify-environments")
PREFLIGHT_IF = "${{ steps.d.outputs.cells != '[]' }}"
PREFLIGHT_WITH = {
    "waves-json": "${{ format('{{\"wave0\":{0}}}', steps.d.outputs.queue) }}",
}


def _inputs(workflow):
    on = workflow_yaml(workflow).get("on")
    return (on["workflow_call"].get("inputs") or {}) if isinstance(on, dict) else {}


def _job(workflow, job_id):
    jobs = workflow_jobs(workflow)
    assert job_id in jobs, f"{workflow} declares no {job_id!r} job"
    return jobs[job_id]


def _uses(job):
    return [str(s["uses"]) for s in (job.get("steps") or []) if s.get("uses")]


def _runs(job):
    return [s for s in (job.get("steps") or []) if s.get("run")]


def _reached(workflow):
    """`(workflows, actions)`: every workflow `workflow` calls, transitively and in first-call
    order, and every step `uses:` (SHA dropped) of its jobs and theirs."""
    workflows, actions = [], set()
    for job in workflow_jobs(workflow).values():
        actions |= {u.split("@")[0] for u in _uses(job)}
        called = str(job.get("uses", ""))
        if not called.startswith("./.github/workflows/"):
            continue
        name = called.removeprefix("./.github/workflows/")
        more, more_actions = _reached(name)
        workflows += [w for w in [name, *more] if w not in workflows]
        actions |= more_actions
    return workflows, actions


def test_the_apply_workflow_declares_no_mode_rail():
    """Mutation: drop `auto` from `apply-run.yml`'s inputs -- red."""
    for name in (APPLY, APPLY_RUN):
        got = _inputs(name)
        assert got == APPLY_INPUTS, (
            f"{name}'s workflow_call inputs are {got!r}, not {APPLY_INPUTS!r} -- the verb "
            "is the workflow file now, so a `mode` input coming back is a second rail "
            "deciding what an apply dispatch does"
        )


def test_the_apply_workflow_can_release_no_lock():
    for name, expected in APPLY_JOBS.items():
        jobs = workflow_jobs(name)
        assert set(jobs) == expected, (
            f"{name}'s jobs are {sorted(jobs)}, not {sorted(expected)} -- an unlock job "
            "back in this file force-unlocks state on the apply dispatch's authority"
        )
        leaked = {
            job_id: [u for u in _uses(job) if "/actions/unlock-cell" in u]
            for job_id, job in jobs.items()
        }
        leaked = {k: v for k, v in leaked.items() if v}
        assert not leaked, (
            f"{name} calls unlock-cell from {leaked} -- releasing a lock is its own "
            "workflow, reached by its own dispatch"
        )


def test_the_waves_job_runs_on_every_apply_dispatch():
    """The whole `if:`, the cancel guard included: without it the stages run after a cancelled
    `lock`.

    Mutations: drop the cancel guard from `waves`' `if:` -- red; drop
    `needs.lock.result == 'success'` from it -- red; accept a skipped `lock` without the
    `lock_in_entry` clause -- red; without the `admitted` clause -- red."""
    got = _job(APPLY_RUN, "waves").get("if")
    assert got == WAVES_IF, (
        f"the waves job's `if:` is {got!r}, not {WAVES_IF!r} -- a verb clause here "
        "would be a second place deciding what this file does, and the file already decided"
    )


def test_every_summary_step_runs_on_every_apply_dispatch():
    """A failed result comment still refreshes the gate, and a gate refresh that finds a hold
    once every check is done, or hits an API error, fails its step and the run check's finish
    still runs. Mutations: delete the gate step's `if:` (the default `success()` skips it) --
    red; delete the run check's finish step's `if:` -- red; drop `!cancelled()` from a download
    or the warning -- red. Every step before the gate refresh skips once a one-cell run's `save`
    posted; drop that clause from the warning -- red."""
    steps = _job(APPLY_RUN, "summary")["steps"]
    assert len(steps) == 6, f"summary no longer has exactly six steps: {len(steps)}"
    conditions = [s.get("if") for s in steps]
    assert conditions == [
        "${{ !cancelled() && needs.waves.outputs.posted != 'true' }}",
        (
            "${{ !cancelled() && needs.waves.outputs.posted != 'true' && "
            "needs.detect.outputs.report_artifact != '' }}"
        ),
        (
            "${{ !cancelled() && needs.waves.outputs.posted != 'true' && "
            "steps.download.outcome == 'failure' }}"
        ),
        "${{ !cancelled() && needs.waves.outputs.posted != 'true' }}",
        "${{ !cancelled() }}",
        (
            "${{ always() && (steps.result.outputs.posted == 'true' || "
            "needs.waves.outputs.posted == 'true') }}"
        ),
    ], (
        f"summary's steps carry `if:` {conditions!r} -- a gate refresh or result comment "
        "that silently stops running leaves the developer no feedback and the gate unrefreshed"
    )


def test_the_unlock_workflow_declares_exactly_the_dispatch_body():
    got = _inputs(UNLOCK)
    assert got == UNLOCK_INPUTS, (
        f"{UNLOCK}'s workflow_call inputs are {got!r}, not {UNLOCK_INPUTS!r} -- the "
        "dispatch body is exactly ref and environment, and a required input this file "
        "declares that the body does not fill (or the reverse) is a load-time rejection with no "
        "job, no check-run and no retrievable log"
    )


def test_the_unlock_workflow_applies_nothing():
    jobs = workflow_jobs(UNLOCK)
    assert set(jobs) == UNLOCK_JOBS, (
        f"{UNLOCK}'s jobs are {sorted(jobs)}, not {sorted(UNLOCK_JOBS)}"
    )
    got = {j: [u.split("@")[0] for u in _uses(job)] for j, job in jobs.items()}
    assert got == UNLOCK_STEP_ACTIONS, (
        f"{UNLOCK}'s steps call {got!r}, not {UNLOCK_STEP_ACTIONS!r} -- releasing a lock "
        "must never mutate infrastructure, complete an apply check or refresh the gate"
    )
    named = {
        job_id: [u for u in uses if any(u.endswith(f"/actions/{a}") for a in APPLY_FAMILY)]
        for job_id, uses in got.items()
    }
    named = {k: v for k, v in named.items() if v}
    assert not named, f"{UNLOCK} calls apply-family actions {named}"
    runs = {job_id: len(_runs(job)) for job_id, job in jobs.items()}
    assert runs == UNLOCK_RUN_STEPS, (
        f"{UNLOCK}'s jobs carry {runs!r} `run:` steps, not {UNLOCK_RUN_STEPS!r} -- a shell "
        "step is invisible to the `uses:` comparison above, and a `tofu apply` in the "
        "unlock job would run with the apply environment bound and its role assumed"
    )


@pytest.mark.parametrize("workflow", sorted(REACHED_WORKFLOWS))
def test_each_verb_reaches_exactly_these_workflows(workflow):
    """`apply.yml` reaches `apply-cell` through `apply-run.yml`, `waves.yml`, `lane.yml`,
    `stage.yml` and `cell.yml`; `unlock.yml` calls no workflow, so neither the stage engine nor
    the cell that applies. Mutations: point `unlock.yml`'s `unlock` job at
    `./.github/workflows/cell.yml`; point `stage.yml`'s `cell` at `./.github/workflows/unlock.yml`;
    point `cell.yml`'s `Apply the cell` step at `$/actions/plan-cell`."""
    workflows, actions = _reached(workflow)
    assert workflows == REACHED_WORKFLOWS[workflow]
    assert (local_action("apply-cell") in actions) == (workflow == APPLY)


def test_each_unlock_job_requests_exactly_these_permissions():
    """Mutations: add `pull-requests: write` to the `unlock` job's `permissions`; add
    `pull-requests: read` to `detect`'s."""
    got = {job_id: _job(UNLOCK, job_id).get("permissions") for job_id in UNLOCK_PERMISSIONS}
    assert got == UNLOCK_PERMISSIONS, (
        f"{UNLOCK}'s job permissions are {got!r}, not {UNLOCK_PERMISSIONS!r} -- the consumer "
        "grants pull-requests: write, and only these blocks keep it from the job that runs "
        "the pull request's HCL"
    )


def test_the_unlock_detect_publishes_the_queue_and_the_tool_versions():
    got = _job(UNLOCK, "detect").get("outputs")
    assert got == DETECT_OUTPUTS, (
        f"unlock's detect publishes {got!r}, not {DETECT_OUTPUTS!r} -- the matrix reads "
        "`cells`, and a producer re-aimed at `waves` hands it the empty string, which "
        "`!= '[]'` reads as a queue and fromJSON then kills; without `tools` every unlock "
        "cell's setup refuses"
    )


def test_the_unlock_detect_action_hands_its_script_the_queue():
    """Mutations: point the action's `queue` at `steps.d.outputs.cells`, or `cells` at
    `steps.d.outputs.queue` -- red."""
    got = {k: v["value"] for k, v in action_yaml("unlock-detect")["outputs"].items()}
    assert got == {
        "cells": "${{ steps.d.outputs.cells }}",
        "queue": "${{ steps.d.outputs.queue }}",
    }


def test_the_unlock_job_runs_only_with_a_non_empty_queue():
    unlock = _job(UNLOCK, "unlock")
    # `.get`, not `[...]`: a deleted `if:` is the fail-open mutation, and a KeyError would red
    # without naming what went missing.
    got = unlock.get("if")
    assert got == UNLOCK_IF, (
        f"unlock's `if:` is {got!r}, not {UNLOCK_IF!r} -- without `!failure()` a rejected "
        "dispatch leaves `detect` skipped, whose outputs read as empty strings, and "
        "`'' != '[]'` fans out over a queue nobody computed"
    )


def test_the_unlock_detect_passes_exactly_these_inputs():
    """Mutation: add `mode: unlock` back to the step's `with:`."""
    step = next(
        s for s in _job(UNLOCK, "detect")["steps"] if "/actions/unlock-detect" in str(s.get("uses"))
    )
    got = step.get("with")
    assert got == DETECT_WITH, f"unlock's unlock-detect inputs are {got!r}, not {DETECT_WITH!r}"


def test_the_unlock_checkouts_take_the_ref_and_only_unlock_drops_the_token():
    """`unlock` runs the pull request's HCL through `tofu init`, so its checkout keeps the job
    token out of git config; `detect` runs none of it. Mutations: delete `persist-credentials`
    from `unlock`'s checkout; add `persist-credentials: false` to `detect`'s."""
    got = {
        job_id: [s.get("with") for s in checkouts(_job(UNLOCK, job_id)["steps"])]
        for job_id in ("detect", "unlock")
    }
    assert got == {
        "detect": [{"ref": "${{ inputs.ref }}"}],
        "unlock": [{"ref": "${{ inputs.ref }}", "persist-credentials": False}],
    }


def test_the_unlock_job_references_exactly_these_secrets():
    """`unlock` runs the pull request's HCL, so every secret it references reaches that code;
    it holds no encryption key. Mutation: add
    `encryption-key: ${{ secrets.SHIPMATE_ENCRYPTION_KEY }}` to the unlock-cell step's `with:`."""
    assert secrets_refs(_job(UNLOCK, "unlock")) == ["secrets.SHIPMATE_SECRETS"]


@pytest.mark.parametrize("workflow", ["plan.yml", "waves.yml", "lane.yml", "stage.yml", UNLOCK])
def test_no_workflow_level_value_hands_a_secret_to_every_job(workflow):
    """A workflow-level `env:` reaches every job, the cells that run the pull request's HCL
    included, so the per-job secret pins would not see it. Mutation: add a top-level
    `env: { K: "${{ secrets.SHIPMATE_VARS }}" }` to `stage.yml`."""
    wf = workflow_yaml(workflow)
    assert secrets_refs({k: v for k, v in wf.items() if k not in ("on", True, "jobs")}) == []


def test_the_unlock_detect_refuses_an_unlock_into_a_missing_environment():
    """Mutation: point the unlock pre-flight step's `uses:` at `$/actions/verify-app-key`."""
    steps = _job(UNLOCK, "detect")["steps"]
    preflight = [s for s in steps if PREFLIGHT_ACTION in str(s.get("uses", ""))]
    assert len(preflight) == 1, (
        f"{UNLOCK}'s detect job declares {len(preflight)} {PREFLIGHT_ACTION} steps, not 1 "
        "-- without it an unlock binding an environment nobody created gets one "
        "auto-created with no reviewers and no branch policy, and GitHub keeps it, "
        "which retires that environment's reviewer gate"
    )
    step = preflight[0]
    assert step.get("if") == PREFLIGHT_IF, (
        f"the pre-flight's `if:` is {step.get('if')!r}, not {PREFLIGHT_IF!r} -- it must run "
        "for every unlock with a queue, and the script refuses an empty cell set by design"
    )
    assert step.get("with") == PREFLIGHT_WITH, (
        f"the pre-flight's inputs are {step.get('with')!r}, not {PREFLIGHT_WITH!r} -- a "
        "queue wrapped into the wrong shape checks environments the unlock job does "
        "not bind"
    )
    assert step.get("continue-on-error") in (None, False), (
        "the pre-flight is continue-on-error: it would name the missing environment and "
        "let the unlock bind (and so create) it anyway"
    )
    assert "detect" in (_job(UNLOCK, "unlock").get("needs") or []), (
        "the unlock job no longer needs `detect`, so the environment pre-flight can no "
        "longer refuse it"
    )
