"""The plan and drift matrices and the merge deploy's `warm` matrix run at most `max_parallel`
jobs at once; apply cells and unlock do not.

Only jobs binding `<env>-apply` are exempt: its reviewers and wait timer would fire again for
every batch, so a stage's cells and unlock stay uncapped. `warm` binds no environment, so it is
capped. `waves.yml`'s lane matrix binds nothing and runs every lane at once, and a failed lane
stops none of the others (`fail-fast: false`, no `max-parallel`). `lane.yml`'s stage matrix binds
nothing and runs one stage at a time, in order, and a failed stage stops the later ones
(`max-parallel: 1`, `fail-fast: true`).

Threat model: an accidental regression -- a dropped or edited `max-parallel`, a new matrix job
written without one, a cap added to a stage's cells or to unlock -- not a hostile edit to a
SHA-pinned engine file. GitHub runs a matrix with `max-parallel: 0` unbounded, and fails the run
when the expression is empty or a string, so the expression must be `fromJSON` over the detect's
validated output.

Every expected value is hand-written, never read from the files under test.
"""

from _loader import WORKFLOWS, workflow_jobs, workflow_yaml

_FROM_DETECT = "${{ fromJSON(needs.detect.outputs.max_parallel) }}"

#: The whole `strategy:` of every job in every engine workflow whose strategy holds a matrix.
EXPECTED_STRATEGIES = {
    ("plan.yml", "plan"): {
        "fail-fast": False,
        "max-parallel": _FROM_DETECT,
        "matrix": "${{ fromJSON(needs.detect.outputs.matrix) }}",
    },
    ("drift.yml", "drift"): {
        "fail-fast": False,
        "max-parallel": _FROM_DETECT,
        "matrix": "${{ fromJSON(needs.detect.outputs.matrix) }}",
    },
    ("unlock.yml", "unlock"): {
        "fail-fast": False,
        "matrix": {"include": "${{ fromJSON(needs.detect.outputs.cells) }}"},
    },
    ("waves.yml", "lane"): {
        "fail-fast": False,
        "matrix": {"include": "${{ fromJSON(inputs.lanes) }}"},
    },
    ("lane.yml", "stage"): {
        "max-parallel": 1,
        "fail-fast": True,
        "matrix": {"include": "${{ fromJSON(inputs.stages) }}"},
    },
    ("stage.yml", "cell"): {
        "fail-fast": False,
        "matrix": {"include": "${{ fromJSON(inputs.level_waves)[inputs.key] }}"},
    },
    ("deploy.yml", "warm"): {
        "fail-fast": False,
        "max-parallel": _FROM_DETECT,
        "matrix": {"include": "${{ fromJSON(needs.detect.outputs.warm) }}"},
    },
}

_PASS_THROUGH = {
    "head_sha": "${{ needs.detect.outputs.head_sha }}",
    "runs_on": "${{ inputs.runs_on }}",
    "tools": "${{ needs.detect.outputs.tools }}",
}
_STAGES = {
    "lanes": "${{ needs.detect.outputs.lanes }}",
    "levels": "${{ needs.detect.outputs.levels }}",
    "projections": "${{ needs.detect.outputs.projections }}",
}

#: `apply-run.yml`'s lock handoff: the cells and both decisions when lane 0's first `entry` locks,
#: else `lock-job`.
_LOCK_HANDOFF = (
    "${{ needs.detect.outputs.lock_in_entry == 'true' && "
    'format(\'{{"cells":{0},"review":{1},"detect":{2}}}\', needs.detect.outputs.cells, '
    "toJSON(needs.review.outputs.decision), toJSON(needs.detect.outputs.decision)) || 'lock-job' }}"
)
_LANE_LOCK = "${{ matrix.n == 0 && inputs.lock || '' }}"
#: `apply-run.yml`'s reply payload: a one-cell run's environment, cells, report name and auto
#: form, for its cell's `save` to post the result comment; empty on any other run.
_REPLY = (
    "${{ needs.detect.outputs.one_cell == 'true' && "
    'format(\'{{"environment":{0},"cells":{1},"report":{2},"auto":{3}}}\', '
    "toJSON(inputs.environment), needs.detect.outputs.cells || '[]', "
    "toJSON(needs.detect.outputs.report_artifact), toJSON(inputs.auto)) || '' }}"
)

#: Each caller's whole `waves` `with:`. The pre-merge apply passes its pull request and its lock
#: handoff; the merge deploy passes the merged pull request with `deploy: true` and no handoff, so
#: each cell refuses only a lock another pull request holds. Neither passes a snapshot: every
#: lane's first stage takes its own.
EXPECTED_WAVES_WITH = {
    "apply-run.yml": {
        **_STAGES,
        **_PASS_THROUGH,
        "pr_number": "${{ inputs.pr_number }}",
        "auto": "${{ inputs.auto }}",
        "provenance_run": "${{ needs.detect.outputs.provenance_run }}",
        "base_sha": "${{ needs.detect.outputs.base_sha }}",
        "lock": _LOCK_HANDOFF,
        "reply": _REPLY,
    },
    "deploy.yml": {
        **_STAGES,
        **_PASS_THROUGH,
        "pr_number": "${{ needs.detect.outputs.pr_number }}",
        "deploy": True,
    },
}

_CALL_PASS_THROUGH = {
    "head_sha": "${{ inputs.head_sha }}",
    "runs_on": "${{ inputs.runs_on }}",
    "tools": "${{ inputs.tools }}",
    "pr_number": "${{ inputs.pr_number }}",
    "auto": "${{ inputs.auto }}",
    "provenance_run": "${{ inputs.provenance_run }}",
    "base_sha": "${{ inputs.base_sha }}",
    "deploy": "${{ inputs.deploy }}",
}

#: `waves.yml`'s whole `lane` `with:`.
EXPECTED_LANE_WITH = {
    "stages": "${{ toJSON(matrix.stages) }}",
    "keys": "${{ toJSON(matrix.keys) }}",
    "counts": "${{ toJSON(matrix.counts) }}",
    "levels": "${{ inputs.levels }}",
    "projections": "${{ inputs.projections }}",
    **_CALL_PASS_THROUGH,
    "lock": "${{ inputs.lock }}",
    "reply": "${{ inputs.reply }}",
}

#: `lane.yml`'s whole `stage` `with:`.
EXPECTED_STAGE_WITH = {
    "level_waves": "${{ fromJSON(inputs.levels)[matrix.level] }}",
    "level_projection": "${{ fromJSON(inputs.projections)[matrix.level] }}",
    "key": "${{ matrix.key }}",
    "n": "${{ matrix.n }}",
    "first": "${{ matrix.first }}",
    "keys": "${{ inputs.keys }}",
    "counts": "${{ inputs.counts }}",
    **_CALL_PASS_THROUGH,
    "lock": _LANE_LOCK,
    "reply": "${{ inputs.reply }}",
}

_OPTIONAL = {
    "pr_number": {"required": False, "type": "string", "default": ""},
    "auto": {"required": False, "type": "boolean", "default": False},
    "provenance_run": {"required": False, "type": "string", "default": ""},
    "base_sha": {"required": False, "type": "string", "default": ""},
    "deploy": {"required": False, "type": "boolean", "default": False},
    "lock": {"required": False, "type": "string", "default": ""},
    "reply": {"required": False, "type": "string", "default": ""},
}
_REQUIRED = {
    "head_sha": {"required": True, "type": "string"},
    "runs_on": {"required": True, "type": "string"},
    "tools": {"required": True, "type": "string"},
}

#: The whole `workflow_call.inputs` of the three stage workflows.
EXPECTED_INPUTS = {
    "waves.yml": {
        "lanes": {"required": True, "type": "string"},
        "levels": {"required": True, "type": "string"},
        "projections": {"required": True, "type": "string"},
        **_REQUIRED,
        **_OPTIONAL,
    },
    "lane.yml": {
        "stages": {"required": True, "type": "string"},
        "keys": {"required": True, "type": "string"},
        "counts": {"required": True, "type": "string"},
        "levels": {"required": True, "type": "string"},
        "projections": {"required": True, "type": "string"},
        **_REQUIRED,
        **_OPTIONAL,
    },
    "stage.yml": {
        "level_waves": {"required": True, "type": "string"},
        "level_projection": {"required": True, "type": "string"},
        "key": {"required": True, "type": "string"},
        "n": {"required": True, "type": "number"},
        "first": {"required": True, "type": "boolean"},
        "keys": {"required": True, "type": "string"},
        "counts": {"required": True, "type": "string"},
        **_REQUIRED,
        **_OPTIONAL,
    },
}

#: The detect `max_parallel` output each workflow exposes; `None` where none may exist.
EXPECTED_DETECT_OUTPUT = {
    "plan.yml": "${{ steps.matrix.outputs.max_parallel }}",
    "drift.yml": "${{ steps.m.outputs.max_parallel }}",
    "unlock.yml": None,
    "apply-run.yml": None,
    "deploy.yml": "${{ steps.d.outputs.max_parallel }}",
}


def _workflow_files():
    """Both spellings GitHub loads a workflow from."""
    return sorted(p for p in WORKFLOWS.iterdir() if p.suffix in (".yml", ".yaml"))


def test_every_matrix_job_carries_exactly_this_strategy():
    """`fail-fast: false` everywhere: on unlock, one cell that cannot determine its lock state
    must not strand its siblings' locks. Unlock's matrix reads `cells`, the only list its
    detect writes; any other `needs.detect.outputs.*` reads '' and `fromJSON('')` fails.

    Mutations: add `max-parallel` to `unlock` or to `stage.yml`'s `cell`; remove it from `plan`;
    write `drift`'s as `${{ needs.detect.outputs.max_parallel }}` with no `fromJSON`; drop it from
    `deploy.yml`'s `warm`; add a matrix
    job to `unlock.yml`; add a `foo.yaml` holding a matrix job; `max-parallel: 2` or
    `fail-fast: false` on `lane.yml`'s `stage`; `fail-fast: true` on `waves.yml`'s `lane`."""
    found = {
        (path.name, job_id): job["strategy"]
        for path in _workflow_files()
        for job_id, job in workflow_jobs(path).items()
        if (job.get("strategy") or {}).get("matrix") is not None
    }
    assert found == EXPECTED_STRATEGIES


def test_the_stage_workflows_take_no_cap():
    """Mutations: declare a `max_parallel` input on `stage.yml`; make `waves.yml`'s `tools`
    optional; `stage.yml`'s `n` of type `string`; make `lane.yml`'s `keys` optional; declare an
    optional `by_wave` input on `stage.yml`."""
    found = {w: workflow_yaml(w)["on"]["workflow_call"]["inputs"] for w in EXPECTED_INPUTS}
    assert found == EXPECTED_INPUTS


#: The whole `workflow_call.outputs` of the three stage workflows: `stage.yml` publishes its
#: `entry`'s lock refusal, an acquiring entry's or a refused handoff's, and its cell's `posted`,
#: and `lane.yml` and `waves.yml` pass them up.
EXPECTED_OUTPUTS = {
    "waves.yml": {
        "entry_refusal": {"value": "${{ jobs.lane.outputs.entry_refusal }}"},
        "entry_refused_by_rule": {"value": "${{ jobs.lane.outputs.entry_refused_by_rule }}"},
        "posted": {"value": "${{ jobs.lane.outputs.posted }}"},
    },
    "lane.yml": {
        "entry_refusal": {"value": "${{ jobs.stage.outputs.entry_refusal }}"},
        "entry_refused_by_rule": {"value": "${{ jobs.stage.outputs.entry_refused_by_rule }}"},
        "posted": {"value": "${{ jobs.stage.outputs.posted }}"},
    },
    "stage.yml": {
        "entry_refusal": {"value": "${{ jobs.entry.outputs.refusal }}"},
        "entry_refused_by_rule": {"value": "${{ jobs.entry.outputs.refused_by_rule }}"},
        "posted": {"value": "${{ jobs.cell.outputs.posted }}"},
    },
}


def test_the_stage_workflows_publish_only_these_outputs():
    """Mutations: add a `by_wave` output to `waves.yml`'s `on.workflow_call.outputs`; drop
    `entry_refused_by_rule` from `stage.yml`'s; drop `entry_refusal` from `lane.yml`'s; read
    `waves.yml`'s `posted` from `jobs.lane.outputs.entry_refusal`."""
    found = {w: workflow_yaml(w)["on"]["workflow_call"].get("outputs") for w in EXPECTED_INPUTS}
    assert found == EXPECTED_OUTPUTS


def test_no_stage_call_passes_a_cap():
    """Mutations: pass `max_parallel` in `deploy.yml`'s `waves` call; drop `deploy: true`
    from it; pass `deploy` in `apply-run.yml`'s; pass `by_wave: ${{ needs.lock.outputs.by_wave }}`
    in `apply-run.yml`'s; pass `by_wave: ''` in `deploy.yml`'s; pass
    `by_wave: ${{ matrix.level == 0 && inputs.by_wave || '' }}` in `lane.yml`'s; pass `lock` to
    every stage in `lane.yml`'s."""
    found = {
        workflow: job["with"]
        for workflow in ("apply-run.yml", "deploy.yml")
        for job in workflow_jobs(workflow).values()
        if job.get("uses") == "./.github/workflows/waves.yml"
    }
    assert found == EXPECTED_WAVES_WITH
    assert workflow_jobs("waves.yml")["lane"]["with"] == EXPECTED_LANE_WITH
    assert workflow_jobs("lane.yml")["stage"]["with"] == EXPECTED_STAGE_WITH


_FORWARD = "${{ inputs.reply }}"
#: Every job in every engine workflow calling a stage workflow: its callee and the `lock`,
#: `deploy` and `reply` it passes (`None`: not passed). A deploy takes no lock handoff and no
#: reply; a pre-merge apply is not a deploy; `waves.yml` and `lane.yml` forward all three.
EXPECTED_STAGE_CALLERS = {
    ("apply-run.yml", "waves"): ("waves.yml", _LOCK_HANDOFF, None, _REPLY),
    ("deploy.yml", "waves"): ("waves.yml", None, True, None),
    ("waves.yml", "lane"): ("lane.yml", "${{ inputs.lock }}", "${{ inputs.deploy }}", _FORWARD),
    ("lane.yml", "stage"): ("stage.yml", _LANE_LOCK, "${{ inputs.deploy }}", _FORWARD),
}


def test_every_stage_workflow_call_passes_these_lock_and_deploy():
    """Found by scanning every workflow, so a new caller of `waves`, `lane` or `stage` is red
    until it is listed. Mutations: drop `deploy: true` from `deploy.yml`'s call; pass `lock`
    in it; pass `deploy` in `apply-run.yml`'s; drop `lock` from `waves.yml`'s `lane` call;
    pass `reply` in `deploy.yml`'s call; drop it from `lane.yml`'s `stage` call."""
    callees = {f"./.github/workflows/{w}": w for w in ("waves.yml", "lane.yml", "stage.yml")}
    found = {
        (path.name, job_id): (
            callees[job["uses"]],
            (job.get("with") or {}).get("lock"),
            (job.get("with") or {}).get("deploy"),
            (job.get("with") or {}).get("reply"),
        )
        for path in _workflow_files()
        for job_id, job in workflow_jobs(path).items()
        if job.get("uses") in callees
    }
    assert found == EXPECTED_STAGE_CALLERS


def test_only_the_capped_workflows_expose_the_detect_output():
    """Mutations: drop `max_parallel` from `plan.yml`'s detect `outputs:` -- the plan matrix
    reads `fromJSON('')` and the run fails; add it to `unlock.yml`'s."""
    found = {
        workflow: workflow_jobs(workflow)["detect"]["outputs"].get("max_parallel")
        for workflow in EXPECTED_DETECT_OUTPUT
    }
    assert found == EXPECTED_DETECT_OUTPUT
