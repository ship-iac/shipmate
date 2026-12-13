"""Pins which workflow values read a full matrix row.

Threat model: an accidental regression, such as a reverted line or a new step that hands full
rows to a step's environment, where Linux refuses exec past 128 KiB with no reason. A hostile
edit to these SHA-pinned, reviewed files is out of scope.
"""

import re

import pytest
from _loader import ACTIONS, WORKFLOWS, action_yaml, workflow_yaml

#: Expressions that carry full rows. Unlock's `cells` is the whole queue; elsewhere `cells` is
#: a name list.
SOURCES = [
    r"inputs\.levels(?![\w-])",
    r"inputs\.level_waves(?![\w-])",
    r"\.outputs\.levels(?![\w-])",
    r"\.outputs\.matrix(?![\w-])",
    r"toJSON\(\s*matrix\s*\)",
    r"inputs\.cell(?![\w-])",
]
UNLOCK_SOURCES = [r"steps\.d\.outputs\.cells(?![\w-])", r"needs\.detect\.outputs\.cells(?![\w-])"]
_ONE_FIELD = re.compile(r"fromJSON\(\s*inputs\.cell\s*\)\.[\w-]+", re.IGNORECASE)
_BRACKET = re.compile(r"\[\s*(['\"])([\w-]+)\1\s*\]")

#: Job-level calls that carry rows between jobs; none reaches a step's environment.
FULL_ROW_READS = {
    ("apply-run.yml", "waves", "job", "with.levels"): "${{ needs.detect.outputs.levels }}",
    ("deploy.yml", "waves", "job", "with.levels"): "${{ needs.detect.outputs.levels }}",
    ("waves.yml", "lane", "job", "with.levels"): "${{ inputs.levels }}",
    ("lane.yml", "stage", "job", "with.level_waves"): (
        "${{ fromJSON(inputs.levels)[matrix.level] }}"
    ),
    ("stage.yml", "cell", "job", "strategy.matrix.include"): (
        "${{ fromJSON(inputs.level_waves)[inputs.key] }}"
    ),
    ("stage.yml", "cell", "job", "with.cell"): "${{ toJSON(matrix) }}",
    ("unlock.yml", "unlock", "job", "strategy.matrix.include"): (
        "${{ fromJSON(needs.detect.outputs.cells) }}"
    ),
    ("plan.yml", "plan", "job", "strategy.matrix"): "${{ fromJSON(needs.detect.outputs.matrix) }}",
    ("drift.yml", "drift", "job", "strategy.matrix"): (
        "${{ fromJSON(needs.detect.outputs.matrix) }}"
    ),
}


def _reads_full_rows(value, sources):
    # GHA expressions ignore case, so the patterns do too.
    # The whole value, not each `${{ }}`: a `format()` string's `}}` ends a non-greedy match early.
    # GHA reads a['b'] as a.b; normalize first so _ONE_FIELD sees bracketed reads too.
    text = _ONE_FIELD.sub("", _BRACKET.sub(r".\2", str(value)))
    return any(re.search(source, text, re.IGNORECASE) for source in sources)


def _leaves(value, path):
    if isinstance(value, dict):
        for key, child in value.items():
            yield from _leaves(child, f"{path}.{key}")
    else:
        yield path, value


def _step_places(job, steps):
    for index, step in enumerate(steps or []):
        step_name = step.get("id") or step.get("name") or str(index)
        yield from (
            (job, step_name, key, step[key]) for key in ("env", "with", "run") if key in step
        )


def collect(name, spec):
    """`{(file, job, step or "job", key): value}` for every value that reads a full row."""
    sources = SOURCES + UNLOCK_SOURCES if name == "unlock.yml" else SOURCES
    places = [("workflow", "workflow", "env", spec["env"])] if "env" in spec else []
    for job_name, job in (spec.get("jobs") or {}).items():
        places += [
            (job_name, "job", key, job[key]) for key in ("env", "with", "strategy") if key in job
        ]
        places += _step_places(job_name, job.get("steps"))
    places += _step_places("runs", (spec.get("runs") or {}).get("steps"))
    return {
        (name, job, step, path): value
        for job, step, key, block in places
        for path, value in _leaves(block, key)
        if _reads_full_rows(value, sources)
    }


def test_only_job_level_calls_read_full_rows():
    """Mutations, each red: `stage.yml` `verify` reads `inputs.level_waves`; `unlock.yml`
    pre-flight reads `steps.d.outputs.cells`; `apply-run.yml` `lock` `snap` reads
    `fromJSON(needs.detect.outputs.levels)[0]`; `lane.yml` `stage.with` gains
    `levels: ${{ inputs.levels }}`; `cell.yml` `apply-cell` gains `cell: ${{ inputs.cell }}`."""
    found = {}
    for path in sorted(WORKFLOWS.glob("*.yml")):
        found.update(collect(path.name, workflow_yaml(path)))
    for path in sorted(ACTIONS.glob("*/action.yml")):
        found.update(collect(f"{path.parent.name}/action.yml", action_yaml(path)))
    assert found == FULL_ROW_READS


@pytest.mark.parametrize(
    ("key", "block", "expected"),
    [
        ("env", {"X": "${{ inputs.level_waves }}"}, ("env.X", "${{ inputs.level_waves }}")),
        ("with", {"cell": "${{ inputs.cell }}"}, ("with.cell", "${{ inputs.cell }}")),
        ("env", {"X": "${{ Inputs.Level_Waves }}"}, ("env.X", "${{ Inputs.Level_Waves }}")),
        ("env", {"X": "${{ inputs['level_waves'] }}"}, ("env.X", "${{ inputs['level_waves'] }}")),
        ("env", {"X": '${{ inputs["level_waves"] }}'}, ("env.X", '${{ inputs["level_waves"] }}')),
    ],
)
def test_a_step_reading_full_rows_is_collected(key, block, expected):
    """Mutations: empty `SOURCES`, every case goes red; drop `re.IGNORECASE` from the search,
    the mixed-case one goes red; drop the `_BRACKET` normalization, both bracketed ones go red."""
    spec = {"jobs": {"j": {"steps": [{"id": "s", key: block}]}}}
    assert collect("x.yml", spec) == {("x.yml", "j", "s", expected[0]): expected[1]}


def test_a_workflow_env_reading_full_rows_is_collected():
    """Mutation: `collect` stops walking the workflow-level `env`; red."""
    spec = {"env": {"X": "${{ inputs.levels }}"}, "jobs": {}}
    assert collect("x.yml", spec) == {
        ("x.yml", "workflow", "workflow", "env.X"): "${{ inputs.levels }}"
    }


def test_one_field_of_the_cell_ignores_case():
    """Mutation: drop `re.IGNORECASE` from `_ONE_FIELD`; red."""
    assert (
        collect("x.yml", {"jobs": {"j": {"with": {"s": "${{ FromJSON(Inputs.Cell).slug }}"}}}})
        == {}
    )


def test_one_bracketed_field_of_the_cell_is_one_field():
    """Mutation: apply `_BRACKET` after `_ONE_FIELD.sub`; red."""
    assert (
        collect("x.yml", {"jobs": {"j": {"with": {"s": "${{ fromJSON(inputs['cell']).slug }}"}}}})
        == {}
    )
