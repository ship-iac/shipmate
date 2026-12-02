"""actions/apply-cell's `download` step and the Compose step's reading of it.

Threat model: an accidental edit that lets the apply proceed past a failed download, drops the
path the remedy names, or feeds the blocked reason another step's refusal. Whole parsed values
against hand-written constants.
"""

from _loader import step_by

#: The whole `download` step: no `if` and no `continue-on-error`, so a refusal halts the cell.
DOWNLOAD = {
    "name": "Download reviewed plan artifact (fail-safe if missing)",
    "id": "download",
    "shell": "bash",
    "env": {
        "GH_TOKEN": "${{ github.token }}",
        "RUN_ID": "${{ inputs.plan-run-id }}",
        "ART": "plan.${{ inputs.env }}.${{ steps.ids.outputs.slug }}",
        "ENV": "${{ inputs.env }}",
        "STACK": "${{ inputs.stack }}",
        "DEPLOY": "${{ inputs.deploy }}",
        "AUTO": "${{ inputs.auto }}",
    },
    "run": 'python3 "$GITHUB_ACTION_PATH/../../scripts/plan-download"',
}


def test_the_download_step_is_whole():
    """Mutations: add `continue-on-error: true`; drop `AUTO`."""
    assert step_by("apply-cell", id="download") == DOWNLOAD


def test_the_compose_step_reads_the_downloads_refusal_and_the_path():
    """Mutations: point `DOWNLOAD_REFUSAL` at `steps.pre-apply.outputs.refusal`; swap the
    `DOWNLOAD_OUTCOME` and `PLANNED_HEAD_OUTCOME` expressions."""
    env = step_by("apply-cell", name="Compose cell summary")["env"]
    assert {k: env[k] for k in ("DOWNLOAD_OUTCOME", "DOWNLOAD_REFUSAL", "DEPLOY", "AUTO")} == {
        "DOWNLOAD_OUTCOME": "${{ steps.download.outcome }}",
        "DOWNLOAD_REFUSAL": "${{ steps.download.outputs.refusal }}",
        "DEPLOY": "${{ inputs.deploy }}",
        "AUTO": "${{ inputs.auto }}",
    }
