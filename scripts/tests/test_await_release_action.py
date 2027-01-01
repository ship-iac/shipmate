"""`actions/await-release`: one step runs `scripts/wait-release` with the job's own token."""

import os

import pytest
from _loader import ACTIONS, action_yaml, bash_only, run_step, write_stub


def test_the_action_is_exactly_this_step():
    """Mutations: `continue-on-error: true` on the step; `|| true` after the script; `STACK` from
    `inputs.environment`; another token; make `job-id` optional; add an output."""
    action = action_yaml("await-release")
    for declared in action["inputs"].values():
        declared.pop("description")
    assert action["inputs"] == {
        "job-id": {"required": True},
        "environment": {"required": True},
        "stack": {"required": True},
    }
    assert "outputs" not in action
    assert action["runs"] == {
        "using": "composite",
        "steps": [
            {
                "name": "Wait for the release",
                "shell": "bash",
                "env": {
                    "GH_TOKEN": "${{ github.token }}",
                    "JOB_ID": "${{ inputs.job-id }}",
                    "ENV_NAME": "${{ inputs.environment }}",
                    "STACK": "${{ inputs.stack }}",
                },
                "run": 'python3 "$GITHUB_ACTION_PATH/../../scripts/wait-release"',
            }
        ],
    }


@bash_only
@pytest.mark.parametrize("rc", [0, 1])
def test_the_step_ends_as_the_script_does(tmp_path, rc):
    """Mutations: `|| true` after the script; name another script."""
    (step,) = action_yaml("await-release")["runs"]["steps"]
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    write_stub(bin_dir, "python3", f"printf '%s\\n' \"$@\" > argv\nexit {rc}")
    env = {
        **os.environ,
        "PATH": f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}",
        "GITHUB_ACTION_PATH": str(ACTIONS / "await-release"),
    }
    assert run_step(tmp_path, step["run"], env).returncode == rc
    script = f"{ACTIONS / 'await-release'}/../../scripts/wait-release"
    assert (tmp_path / "argv").read_text(encoding="utf-8") == f"{script}\n"
