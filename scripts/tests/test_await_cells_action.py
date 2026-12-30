"""`actions/await-cells` and `actions/accept-cells`: a wait that gave up and a refused download end
their step green with an empty output, any other failure of `wait-cells` fails it.
"""

import os
import re

import pytest
from _loader import (
    ACTIONS,
    action_steps,
    action_yaml,
    bash_only,
    github_outputs,
    load_script,
    local_action,
    run_step,
    step_by,
    write_stub,
)

wc = load_script("wait-cells")

CELLS = '[{"environment": "dev", "stack": "stacks/a"}]'

#: (action, step id) -> (its `env:`, the script call it must make, its output on success).
CALLS = {
    ("await-cells", "wait"): (
        {"GH_TOKEN": "${{ steps.token.outputs.token }}", "SHIPMATE_CELLS": "${{ inputs.cells }}"},
        ["uploaded"],
        {"ready": "true"},
    ),
    ("accept-cells", "accept"): (
        {"SHIPMATE_CELLS": "${{ inputs.cells }}", "FROM": "${{ inputs.from }}"},
        ["accept", "cells 1", "cells"],
        {"accepted": "true"},
    ),
}

#: The bash `python3`: it records its arguments and exits FAKE_RC.
_PYTHON3 = """\
printf '%s\\n' "$@" > argv
printf '%s' "$SHIPMATE_CELLS" > cells.json
exit "$FAKE_RC"
"""


def test_await_cells_is_exactly_these_steps():
    """Doctor gets the planned cells, whose files do not exist yet.

    Mutations: drop `cells` from the doctor step; move the wait before it; add an `if:` or a
    `continue-on-error` to any step."""
    steps = action_steps("await-cells")
    app = {"app-id": "${{ inputs.app-id }}", "private-key": "${{ inputs.private-key }}"}
    assert steps[0] == {
        "name": "Verify the App key arrived",
        "uses": local_action("verify-app-key"),
        "with": app,
    }
    assert (steps[1]["id"], set(steps[1])) == ("token", {"name", "id", "uses", "with"})
    assert steps[2] == {
        "uses": local_action("plan-doctor"),
        "id": "doctor",
        "with": {
            "token": "${{ steps.token.outputs.token }}",
            "cells": "${{ inputs.cells }}",
            "app-id": "${{ inputs.app-id }}",
            "github-vars": "${{ inputs.github-vars }}",
            "head-sha": "${{ inputs.head-sha }}",
        },
    }
    (accept,) = action_steps("accept-cells")
    assert [s["id"] for s in (*steps[3:], accept)] == ["wait", "accept"]
    for step in (steps[3], accept):
        assert set(step) == {"name", "id", "shell", "env", "run"}


@pytest.mark.parametrize(
    ("action", "inputs", "outputs"),
    [
        (
            "await-cells",
            {
                "cells": {"required": True},
                "app-id": {"required": True},
                "private-key": {"required": True},
                "head-sha": {"required": True},
                "github-vars": {"required": False, "default": ""},
            },
            {
                "ready": {"value": "${{ steps.wait.outputs.ready }}"},
                "warned": {"value": "${{ steps.doctor.outputs.warned }}"},
                "warnings": {"value": "${{ steps.doctor.outputs.warnings }}"},
            },
        ),
        (
            "accept-cells",
            {"cells": {"required": True}, "from": {"required": True}},
            {"accepted": {"value": "${{ steps.accept.outputs.accepted }}"}},
        ),
    ],
)
def test_each_action_declares_exactly_these_names(action, inputs, outputs):
    """Every entry whole but its description. Mutation: bind `ready` to
    `steps.wait.outcome == 'success'`, true for a wait that gave up -- red."""
    doc = action_yaml(action)
    for entry in [*doc["inputs"].values(), *doc["outputs"].values()]:
        entry.pop("description")
    assert (doc["inputs"], doc["outputs"]) == (inputs, outputs)


@bash_only
@pytest.mark.parametrize(
    ("rc", "code", "good"),
    [(0, 0, True), (3, 0, False), (1, 1, False), (2, 2, False)],
    ids=["good", "stopped", "environment", "other"],
)
@pytest.mark.parametrize("call", sorted(CALLS))
def test_only_a_clean_stop_is_green_with_an_empty_output(tmp_path, call, rc, code, good):
    """Mutations, in either step: write the output on exit 3 -- `stopped` red; let exit 3 fail the
    step -- `stopped` red; exit 0 on every failure -- `environment` and `other` red; pass `$FROM`
    unquoted, or swap the two directories -- red."""
    declared, argv, output = CALLS[call]
    action, step_id = call
    step = step_by(action, id=step_id)
    assert step["env"] == declared
    bin_dir, out = tmp_path / "bin", tmp_path / "out"
    bin_dir.mkdir()
    out.write_text("", encoding="utf-8")
    write_stub(bin_dir, "python3", _PYTHON3)
    env = {
        **os.environ,
        "PATH": f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}",
        "GH_TOKEN": "x",
        "SHIPMATE_CELLS": CELLS,
        "FROM": "cells 1",
        "FAKE_RC": str(rc),
        "GITHUB_ACTION_PATH": str(ACTIONS / action),
        "GITHUB_OUTPUT": str(out),
    }
    proc = run_step(tmp_path, step["run"], env)
    script = f"{ACTIONS / action}/../../scripts/wait-cells"
    assert proc.returncode == code, proc.stderr
    assert (tmp_path / "argv").read_text(encoding="utf-8").splitlines() == [script, *argv]
    assert (tmp_path / "cells.json").read_text(encoding="utf-8") == CELLS
    assert github_outputs(out) == (output if good else {})


@pytest.mark.parametrize("call", sorted(CALLS))
def test_the_green_exit_code_is_the_scripts_clean_stop(call):
    """Mutation: renumber `STOPPED` to 4 in `scripts/wait-cells`."""
    run = step_by(call[0], id=call[1])["run"]
    assert re.findall(r'"\$rc" = ([1-9])', run) == [str(wc.STOPPED)]
