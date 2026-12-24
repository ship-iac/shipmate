"""Guards the cloud credentials wiring of the reusable workflows that run a cell.

Threat model: an accidental edit of these SHA-pinned, reviewed files. Invariants:
- every cell-running job -- cell.yml's `apply`, plan.yml's `plan`, drift.yml's `drift`,
  unlock.yml's `unlock` -- calls `actions/cloud-credentials` exactly once, before its cell step,
  and hands it the row's `cred` and nothing else. The four steps are one but for the row's
  spelling: `matrix` in a matrix job, `fromJSON(inputs.cell)` in `cell.yml`. A path that wires its
  own step hands that cell a role the table did not choose while the run stays green;
- the composite holds the engine's one AWS credentials step, gated on the row's own
  role. A gate on a step output fails open: a lost output skips the login with no refusal;
- no expression on the route reaches a `vars.*` value. GitHub evaluates `A || B` as `B` whenever
  `A` is falsy, so a `vars.*` fallback mints real credentials from a branch-editable value for
  exactly the cell the table declined to give a role. The jobs may read repository variables
  elsewhere, and this says nothing about those.

Whole parsed values, never substrings. An inverted gate must fail here.
"""

import json
import re

import pytest
from _loader import action_yaml, engine_steps, local_action, workflow_jobs

AWS_ACTION = "aws-actions/configure-aws-credentials"


def _call(cred):
    return {
        "name": "Configure cloud credentials",
        "uses": "$/actions/cloud-credentials",
        "with": {"cred": cred},
    }


#: Hand-written, never derived from the workflow files: a derived constant passes whatever the
#: files say. The table is the only source, so no expression names a repository variable.
MATRIX_CALL = _call("${{ toJSON(matrix.cred) }}")
#: `cell.yml` reads the row from its `cell` input; only the row's spelling differs.
CELL_CALL = _call("${{ toJSON(fromJSON(inputs.cell).cred) }}")
#: The composite's whole `runs`, the AWS action's ref checked apart so a repin stays green.
RUNS = {
    "using": "composite",
    "steps": [
        {
            "name": "Read the cell's credential",
            "shell": "bash",
            "env": {"CRED": "${{ inputs.cred }}"},
            "run": 'python3 "$GITHUB_ACTION_PATH/../../scripts/cloud-credentials"',
        },
        {
            "name": "Assume the AWS role",
            "if": "${{ fromJSON(inputs.cred).role != '' }}",
            "uses": AWS_ACTION,
            "with": {
                "role-to-assume": "${{ fromJSON(inputs.cred).role }}",
                "aws-region": "${{ fromJSON(inputs.cred).region }}",
            },
        },
    ],
}


@pytest.mark.parametrize(
    ("workflow", "job", "call", "cell_action"),
    [
        ("cell.yml", "apply", CELL_CALL, "apply-cell"),
        ("plan.yml", "plan", MATRIX_CALL, "plan-cell"),
        ("drift.yml", "drift", MATRIX_CALL, "drift-cell"),
        ("unlock.yml", "unlock", MATRIX_CALL, "unlock-cell"),
    ],
    ids=["cell", "plan", "drift", "unlock"],
)
def test_every_cell_job_configures_credentials_once_before_its_cell(
    workflow, job, call, cell_action
):
    """Mutations, each reddening only its own case: delete the step from unlock.yml; move it after
    the cell step in plan.yml; add `|| vars.AWS_ROLE_ARN` to `cred` in drift.yml; add an `if:` or
    `continue-on-error: true` to cell.yml's; pass `toJSON(matrix)` in plan.yml."""
    steps = workflow_jobs(workflow)[job]["steps"]
    order = [s["uses"] for s in steps if s.get("uses") in (call["uses"], local_action(cell_action))]
    assert order == [call["uses"], local_action(cell_action)]
    assert [s for s in steps if s.get("uses") == call["uses"]] == [call]


def test_the_composite_is_the_only_place_that_assumes_an_aws_role():
    """Mutation: put a direct AWS step back beside the composite in plan.yml."""
    found = [where for where, step in engine_steps() if AWS_ACTION in str(step.get("uses", ""))]
    assert found == ["cloud-credentials"]


def test_the_composite_is_whole():
    """Mutations: invert the AWS step's gate (`== ''`); gate it on `region`; drop the gate;
    read `aws-region` from `vars.AWS_REGION`; swap the two steps; make `cred` optional;
    pin the AWS action by `@v6`."""
    action = action_yaml("cloud-credentials")
    aws = action["runs"]["steps"][-1]
    aws["uses"], _, ref = aws.get("uses", "").partition("@")
    assert action["runs"] == RUNS
    assert re.fullmatch(r"[0-9a-f]{40}", ref), ref
    assert set(action["inputs"]) == {"cred"}
    assert action["inputs"]["cred"]["required"] is True
    assert "default" not in action["inputs"]["cred"]


def test_no_expression_reaches_a_repository_variable():
    """Read on the constants, not the files: the threat is the fix-the-test move, where someone
    adds a `vars.*` fallback to a workflow and retypes the constant to match without noticing what
    it stopped saying. Every other test here goes green again and only this property reds.

    Mutation: append `|| vars.AWS_CRED` to `cred` in plan.yml, drift.yml, unlock.yml and
    `MATRIX_CALL`."""
    text = json.dumps([MATRIX_CALL, CELL_CALL, RUNS])
    assert "vars." not in text and "vars[" not in text, (
        "an expression reaches a repository variable -- branch-editable configuration would "
        "select the role for a cell the table declined to give one"
    )
