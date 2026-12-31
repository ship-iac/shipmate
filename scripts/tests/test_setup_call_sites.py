"""Every workflow call site hands `actions/setup` exactly the `with:` it should.

`actions/setup` resolves both versions from the consumer table's `tools`, else the release's
own `VERSIONS` file, once per run: each detect job passes `resolve: "true"` and outputs the pair
as `tools`, and each cell passes its detect job's `tools` as `versions`, so a `tools` merge
mid-run cannot give one run two versions. A composite action only warns on an undeclared input,
so a call site passing `${{ vars.TOFU_VERSION }}` would read as an override and silently do
nothing.

Each step, `uses:` aside, is asserted whole against a hand-written table: `id: setup` and `resolve:
"true"` at the five detect jobs, whose `tools` output reads that id; `versions` at every cell, from
its detect job's output (`cell.yml` from its `tools` input, which `apply-run.yml` fills through
`waves.yml`, `lane.yml` and `stage.yml`) and at `post-merge.yml`'s `warm` job, which installs
OpenTofu to fill the provider cache; `tofu: "false"` at the detect jobs, which never run OpenTofu;
`cache-save: "true"` at `post-merge.yml`'s two sites and `drift.yml`'s `drift` site, the jobs that
save the release files and run the default branch's merged code; and `if: false` on the
manifest-load parse probe.
"""

from _loader import engine_steps, local_action

#: Both spellings of the action: every engine job reaches it through `$/`, and
#: `manifest-load.yml`'s remote `@main` probe is the one call site that cannot.
SETUP = {local_action("setup"), "ship-iac/shipmate/actions/setup"}


def _setup_steps():
    """Every `actions/setup` step in the engine's workflows, keyed by file name.

    Matched on the path part alone, so the manifest-load probe's `@main` cannot slip past.
    """
    found = {}
    for label, step in engine_steps():
        if label.endswith(".yml") and str(step.get("uses", "")).split("@")[0] in SETUP:
            found.setdefault(label, []).append(step)
    return found


#: Each setup step but its `uses:`, per workflow file, in file order. Only the detect jobs skip
#: OpenTofu; a cell given `tofu: "false"` would fail at its first `tofu` command.
_DETECT = {"id": "setup", "with": {"tofu": "false", "resolve": "true"}}
_FROM_DETECT = "${{ needs.detect.outputs.tools }}"
EXPECTED_STEPS = {
    "apply-run.yml": [_DETECT],
    # An early cell installs before it waits, any other after its checkout.
    "cell.yml": [
        {"if": "${{ inputs.early }}", "with": {"versions": "${{ inputs.tools }}"}},
        {"if": "${{ !inputs.early }}", "with": {"versions": "${{ inputs.tools }}"}},
    ],
    "post-merge.yml": [
        {"id": "setup", "with": {"tofu": "false", "cache-save": "true", "resolve": "true"}},
        {"with": {"cache-save": "true", "versions": _FROM_DETECT}},
    ],
    "drift.yml": [_DETECT, {"with": {"cache-save": "true", "versions": _FROM_DETECT}}],
    # The remote parse probe never runs a step.
    "manifest-load.yml": [{"if": False}],
    "plan.yml": [_DETECT, {"with": {"versions": _FROM_DETECT}}],
    "unlock.yml": [_DETECT, {"with": {"versions": _FROM_DETECT}}],
}


def test_setup_call_sites_resolve_once_and_pass_only_the_switches():
    """Mutations: drop `tofu` from plan.yml's detect site; add `tofu: "false"` to drift.yml's
    cell site; add `tofu-version: x` to apply-run.yml's detect site; delete drift.yml's cell
    site; rename plan.yml's detect site `id: setup` to `id: tools`; drop `cache-save: "true"` from
    post-merge.yml's warm site; add `cache-save: "true"` to apply-run.yml's detect site; add
    `cache-save: "true"` to drift.yml's detect site; add `cache-save: "false"` to plan.yml's cell
    site; add `resolve: "true"` to plan.yml's cell site; set `cell.yml`'s `versions` to `""`; drop
    either `if:` in `cell.yml`; drop
    `resolve` from post-merge.yml's detect site; add `tofu: "false"` to post-merge.yml's warm site.
    """
    got = {
        name: [{k: v for k, v in s.items() if k != "uses"} for s in steps]
        for name, steps in _setup_steps().items()
    }
    assert got == EXPECTED_STEPS
