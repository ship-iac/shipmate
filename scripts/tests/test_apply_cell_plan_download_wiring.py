"""actions/apply-cell's `download` step and the Compose step's reading of it.

Threat model: an accidental edit that lets the apply proceed past a failed download, drops the
path the remedy names, or feeds the blocked reason another step's refusal. Whole parsed values
against hand-written constants.
"""

from _loader import action_yaml, step_by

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
        "AUTO": "${{ inputs.auto }}",
    },
    "run": 'python3 "$GITHUB_ACTION_PATH/../../scripts/plan-download"',
}


#: apply-cell's whole `inputs:` map.
INPUTS = {
    "stack": {"description": "Stack path, e.g. stacks/app.", "required": True},
    "slug": {
        "description": (
            "The matrix row's `slug`, the stack path with `/` as `-` (`_shipmate.stack_slug`), "
            "which names the cell's artifacts and state key. Empty, or any character outside "
            "[A-Za-z0-9._-], refuses."
        ),
        "required": True,
    },
    "env": {"description": "Environment name, e.g. dev-eu.", "required": True},
    "plan-run-id": {
        "description": "Plan run id holding the reviewed plan artifact.",
        "required": True,
    },
    "plan-sha256": {
        "description": (
            "sha256 of the reviewed plan text, recorded on the apply check by the trusted summary "
            "job. The apply re-renders the stored plan and refuses if it does not match."
        ),
        "required": True,
    },
    "encryption-key": {
        "description": (
            "Encryption key to decrypt the .otplan artifact and the cached local state, and to "
            "seal the state the cell hands to its save job; must match plan-cell's. Required; "
            "empty refuses the apply."
        ),
        "required": False,
        "default": "",
    },
    "tf-vars": {
        "description": (
            "The matrix row's resolved tf_vars, serialised with toJSON. Anything but a JSON "
            "object of strings is refused; the empty object is a legitimate value and an omitted "
            "input is not."
        ),
        "required": True,
    },
    "github-vars": {
        "description": (
            "The consumer's reachable GitHub variables, serialised with toJSON. Engine-built, so "
            "an empty rendering is a platform fact and not a consumer mistake; empty and null are "
            "both read as no variables."
        ),
        "required": False,
        "default": "",
    },
    "consumer-secrets": {
        "description": (
            "The consumer's SHIPMATE_SECRETS envelope. Empty is the normal case (a consumer "
            "forwarding no secrets). Values are masked before anything is written."
        ),
        "required": False,
        "default": "",
    },
    "pre-apply-outcome": {
        "description": (
            "The outcome of the apply job's pre-apply check (pre-apply), which runs on every "
            "apply before the cloud credentials. Anything but success refuses the apply, skipped "
            "and an empty value included."
        ),
        "required": True,
    },
    "pre-apply-refusal": {
        "description": (
            "The pre-apply check's refusal, which becomes the cell's blocked reason. Empty falls "
            "back to a reason that names no cause."
        ),
        "required": False,
        "default": "",
    },
    "auto": {
        "description": (
            "`true` when an `auto` apply runs this apply; a download refusal that keeps the "
            "reviewed plan then names commenting `shipmate apply`."
        ),
        "required": False,
        "default": "false",
    },
}


def test_the_download_step_is_whole():
    """The action's inputs map is whole too. Mutations: add `continue-on-error: true`; drop
    `AUTO`; re-declare a `deploy` input."""
    found = (step_by("apply-cell", id="download"), action_yaml("apply-cell")["inputs"])
    assert found == (DOWNLOAD, INPUTS)


def test_the_compose_step_reads_the_downloads_refusal_and_the_path():
    """Mutations: point `DOWNLOAD_REFUSAL` at `steps.pre-apply.outputs.refusal`; swap the
    `DOWNLOAD_OUTCOME` and `PLANNED_HEAD_OUTCOME` expressions."""
    env = step_by("apply-cell", name="Compose cell summary")["env"]
    assert {k: env[k] for k in ("DOWNLOAD_OUTCOME", "DOWNLOAD_REFUSAL", "AUTO")} == {
        "DOWNLOAD_OUTCOME": "${{ steps.download.outcome }}",
        "DOWNLOAD_REFUSAL": "${{ steps.download.outputs.refusal }}",
        "AUTO": "${{ inputs.auto }}",
    }
