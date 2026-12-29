"""apply-cell records how its apply ended for the cell's `save` job and saves nothing itself.

Threat model: an accidental edit to `actions/apply-cell` that (a) skips the record after a failed
or cancelled apply, whose end then never reaches `save`; (b) publishes the apply's output before
`scripts/apply-end` judged it; (c) saves a cache entry from the cell, where pull-request code
runs. A hostile edit to the engine file is out of scope: it is SHA-pinned and reviewed. Whole
parsed values are compared to hand-written constants.
"""

from _loader import action_steps, action_yaml, step_by

_END = {
    "name": "Record how the apply ended",
    "id": "end",
    "if": "always()",
    "shell": "bash",
    "env": {"APPLY_OUTCOME": "${{ steps.apply.outcome }}"},
    "run": 'python3 "$GITHUB_ACTION_PATH/../../scripts/apply-end"',
}


def test_the_end_is_recorded_after_every_apply_outcome():
    """A failed or cancelled apply still mutated state, so the `if:` is exactly `always()`.
    Mutations: drop the `if:`; drop `APPLY_OUTCOME` from the `env`; read
    `steps.plan-digest.outcome` as `APPLY_OUTCOME`."""
    assert step_by("apply-cell", name="Record how the apply ended") == _END


def test_the_state_output_is_the_recorded_end():
    """`save` reads how the apply ended from this output. Mutation: read
    `steps.apply.outputs.state`."""
    assert action_yaml("apply-cell")["outputs"] == {
        "state": {
            "description": (
                "`<value> attempt=<run attempt>` from scripts/apply-end, which the cell's `save` "
                "job reads; empty when how the apply ended is not known."
            ),
            "value": "${{ steps.end.outputs.state }}",
        }
    }


def test_no_apply_cell_step_saves_a_cache_entry():
    """Pull-request code runs in the cell, so the cell saves nothing. Mutation: restore
    `Save provider cache` (`actions/cache/save`)."""
    saves = [
        s.get("name")
        for s in action_steps("apply-cell")
        if s.get("uses", "").split("@")[0] == "actions/cache/save"
    ]
    assert saves == []


def test_the_cell_summary_reads_the_apply_outcome_and_no_lost_save():
    """Mutations: keep `LOST_SAVE_OUTCOME` in the env; map `APPLY_OUTCOME` to
    `steps.plan-digest.outcome`."""
    env = step_by("apply-cell", name="Compose cell summary")["env"]
    assert "LOST_SAVE_OUTCOME" not in env
    assert env["APPLY_OUTCOME"] == "${{ steps.apply.outcome }}"
