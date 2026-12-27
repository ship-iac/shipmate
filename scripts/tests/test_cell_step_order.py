"""Each cell checks its backend after `tofu init` and before its plan or apply.

The check reads the record init writes, so it must follow init. `actions/cell-init` holds both,
behind the provider cache restore that must precede init; each cell calls it as one step ahead of
its plan or apply, which carries no `if:` and so never runs after a refusal. In drift-cell the
provider cache check and save follow the `cell-init` call, so a refused backend skips that save;
accepted, because the cell has already failed and the cost is one re-download on the next sweep.

In apply-cell the pre-apply refusal follows only `Stack slug`: a refused wave skipped checkout and
setup, so a step before the refusal that needs either fails first and skips it, and the cell's
blocked reason loses the refusal. `Stack slug` stays pure bash and stays first, because the apply
summary artifact is named from its slug.

The whole ordered list of step names per cell, hand-written, so a moved, dropped or added step
reds here.
"""

import pytest
from _loader import action_steps, action_yaml, bash_only, github_outputs, run_step, step_by

_EXPECTED = {
    "cell-init": [
        "Provider cache key",
        "Restore provider cache",
        "Initialize the stack",
        "Name the restored provider cache entry",
        "Refuse a backend that loses state",
    ],
    "plan-cell": [
        "Stack slug",
        "Record the planned commit",
        "Require the encryption key",
        "Inject identity variables",
        "Initialize the stack",
        "Plan",
        "Render + classify plan",
        "Encrypt plan artifact at rest",
        "Step summary (plan text, 64KiB cap)",
        "Record the planned commit in the artifact",
        "Upload plan artifact",
        "Write cell summary",
        "Upload cell summary",
        "Write cell error",
        "Upload cell error",
    ],
    "drift-cell": [
        "Inject identity variables",
        "Stack slug",
        "Initialize the stack",
        "Check the provider cache",
        "Save provider cache",
        "Plan + classify drift",
        "Compose cell summary",
        "Upload drift summary",
    ],
    "apply-cell": [
        "Stack slug",
        "Refuse a cell whose pre-apply check did not pass",
        "Inject identity variables",
        "Download reviewed plan artifact (fail-safe if missing)",
        "Verify the plan was produced from this commit",
        "Decrypt reviewed plan artifact",
        "Verify fingerprint matches the reviewed plan",
        "Check the reviewed plan text's digest reached this action",
        "Initialize the stack",
        "Verify the stored plan renders as the reviewed plan text",
        "Apply the stored plan (exact-plan; stale -> fail-safe)",
        "Record how the apply ended",
        "Compose cell summary",
        "Upload apply summary",
    ],
}


@pytest.mark.parametrize("cell", sorted(_EXPECTED))
def test_each_cell_runs_its_steps_in_the_expected_order(cell):
    """Mutations: swap `Initialize the stack` and `Restore provider cache` in `cell-init`; move
    `Refuse a backend that loses state` above `Initialize the stack` in `cell-init`; move
    `Inject identity variables` back above the pre-apply refusal in `apply-cell`; move that refusal
    above `Stack slug` in `apply-cell`; move `Record how the apply ended` below `Compose cell
    summary` in `apply-cell`."""
    assert [s.get("name") for s in action_steps(cell)] == _EXPECTED[cell]


@pytest.mark.parametrize(
    ("cell", "name"),
    [
        ("plan-cell", "Plan"),
        ("drift-cell", "Plan + classify drift"),
        ("apply-cell", "Apply the stored plan (exact-plan; stale -> fail-safe)"),
    ],
)
def test_no_plan_or_apply_runs_after_a_refused_backend(cell, name):
    """With no `if:` the step takes the implied `success()`, which a failed `cell-init` call makes
    false. Mutation: add `if: ${{ always() }}` to each of the three steps."""
    assert "if" not in step_by(cell, name=name)


#: The `slug` input of each cell action. GitHub does not enforce `required` on a composite
#: action's input, so the step below refuses an empty one.
_SLUG_INPUT = {
    "description": (
        "The matrix row's `slug`, the stack path with `/` as `-` (`_shipmate.stack_slug`), which "
        "names the cell's artifacts. Empty, or any character outside [A-Za-z0-9._-], refuses."
    ),
    "required": True,
}

_SLUG_STEP = {
    "name": "Stack slug",
    "id": "ids",
    "shell": "bash",
    "env": {"SLUG": "${{ inputs.slug }}", "STACK": "${{ inputs.stack }}"},
    "run": (
        "s=${STACK//%/%25}; s=${s//$'\\r'/%0D}; s=${s//$'\\n'/%0A}\n"
        '[[ -n "$SLUG" ]] || { echo "::error::the slug input of stack \'$s\' is empty; this is '
        'an engine defect, report it."; exit 1; }\n'
        '[[ "$SLUG" =~ ^[A-Za-z0-9._-]+$ ]] || { echo "::error::the slug of stack '
        "'$s' holds a character outside [A-Za-z0-9._-]; rename the stack.\"; exit 1; }\n"
        'echo "slug=$SLUG" >> "$GITHUB_OUTPUT"\n'
    ),
}

_SLUG_CELLS = ["apply-cell", "drift-cell", "plan-cell"]


def _refusal(stack):
    return (
        f"::error::the slug of stack '{stack}' holds a character outside [A-Za-z0-9._-]; "
        "rename the stack.\n"
    )


def _empty(stack):
    return (
        f"::error::the slug input of stack '{stack}' is empty; this is an engine defect, "
        "report it.\n"
    )


@pytest.mark.parametrize("cell", _SLUG_CELLS)
def test_each_cell_reads_its_slug_input_and_refuses_one_outside_the_charset(cell):
    """Mutations, in one cell: drop the `slug` input -- red; restore `tr / -` on `$STACK` --
    red; drop the charset check -- red."""
    assert (action_yaml(cell)["inputs"].get("slug"), step_by(cell, name="Stack slug")) == (
        _SLUG_INPUT,
        _SLUG_STEP,
    )


@bash_only
@pytest.mark.parametrize("cell", _SLUG_CELLS)
@pytest.mark.parametrize(
    ("stack", "slug", "rc", "stdout", "outputs"),
    [
        ("stacks/app", "stacks-app", 0, "", {"slug": "stacks-app"}),
        ("stacks/app", "", 1, _empty("stacks/app"), {}),
        ("stacks/a%\r\nb", "", 1, _empty("stacks/a%25%0D%0Ab"), {}),
        ("stacks/app", "stacks/app", 1, _refusal("stacks/app"), {}),
        ("stacks/my app", "stacks-my app", 1, _refusal("stacks/my app"), {}),
        ("stacks/a%\r\nb c", "stacks-a%\r\nb c", 1, _refusal("stacks/a%25%0D%0Ab c"), {}),
    ],
    ids=["slug", "empty", "escaped-empty", "slash", "space", "escaped"],
)
def test_the_slug_step_refuses_an_empty_or_unslugged_input(
    tmp_path, cell, stack, slug, rc, stdout, outputs
):
    """The step body run under bash. Mutations: drop the empty check -- `empty` gets the
    charset refusal, red; drop the charset check -- `slash`, `space` and `escaped` write an
    output, red; drop the `%` escape -- both escaped cases red."""
    out = tmp_path / "out"
    out.write_text("", encoding="utf-8")
    body = step_by(cell, name="Stack slug")["run"]
    r = run_step(tmp_path, body, {"SLUG": slug, "STACK": stack, "GITHUB_OUTPUT": str(out)})
    assert (r.returncode, r.stdout, github_outputs(out)) == (rc, stdout, outputs)
