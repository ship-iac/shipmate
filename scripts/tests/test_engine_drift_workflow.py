"""Engine `drift.yml`: the gates that keep a sweep off a feature branch, and the artifact
handoff that must fail rather than go quiet.

Two properties carried most of the risk when this graph lived in consumer YAML. The two jobs
that run cells and mint tokens gate on the API-resolved default branch, not on
`github.event.repository.default_branch` -- whether that field is populated under `schedule` is
the question the gate must not depend on. And the `report` job's `if:` skips an empty sweep, so
the App key is never minted for a run with no cell to report.
"""

import os

import pytest
import yaml
from _loader import (
    ENGINE_ENVIRONMENT,
    WORKFLOWS,
    bash_only,
    checkouts,
    github_outputs,
    local_action,
    run_step,
    step_using,
    workflow_jobs,
    workflow_yaml,
)

WF = WORKFLOWS / "drift.yml"

_BRANCH_GATE = "github.ref == format('refs/heads/{0}', needs.detect.outputs.default_branch)"

#: Both gated jobs' whole `if:`, hand-written rather than read back from the file. A substring
#: check over either survives `&&` -> `||`, which keeps every word and inverts the gate.
_GATED_IF = {
    "drift": "${{ needs.detect.outputs.empty == 'false' && " + _BRANCH_GATE + " }}",
    "report": "${{ always() && needs.detect.outputs.empty == 'false' && " + _BRANCH_GATE + " }}",
}


#: The `drift` cell's whole `environment:` expression, whitespace-collapsed. Hand-written: a
#: value read back from the file passes whatever the file says, literal env name included.
_CELL_ENV = "${{ matrix.env_binding }}"


def test_the_workflow_call_inputs_are_exactly_these():
    """`tags` is an input so each drift file carries its own query. Mutation: drop `tags`."""
    assert workflow_yaml(WF)["on"]["workflow_call"]["inputs"] == {
        "runs_on": {"required": False, "default": "ubuntu-26.04-arm", "type": "string"},
        "tags": {"required": False, "default": "", "type": "string"},
    }


def test_the_workflow_call_secrets_are_exactly_these():
    """`SHIPMATE_ENCRYPTION_KEY` is `required: false`: an environment-scoped secret resolves
    empty at the caller, so `required: true` would reject a legitimate call, and
    `actions/state` refuses the empty value at run time. Mutations: re-add
    `SHIPMATE_SLACK_WEBHOOK: { required: false }`; drop `SHIPMATE_ENCRYPTION_KEY`."""
    assert workflow_yaml(WF)["on"]["workflow_call"]["secrets"] == {
        "SHIPMATE_APP_PRIVATE_KEY": {"required": False},
        "SHIPMATE_SECRETS": {"required": False},
        "SHIPMATE_ENCRYPTION_KEY": {"required": False},
    }


def test_the_report_job_is_this_whole_mapping():
    """Without the download failing on an artifact-API error, that error reads as no drift; five
    minutes outlasts the 180 s a retried download holds the job. Without the queue, two sweeps
    open two pull requests for one environment, or a third evicts the one waiting. Without the job
    timeout, one hung report holds every later one for GitHub's six hours. `private-key`
    at `vars.` is exported by every plan cell and printed by the run log.

    Mutations: drop `timeout-minutes: 60`; `queue: single`; `cancel-in-progress: true`; drop the
    group; add `continue-on-error: true` to the download, change its `path` or drop its timeout;
    add a checkout; point `private-key` at `vars.`; drop `cells` or `default-branch`; drop
    `actions: read`."""
    assert workflow_jobs(WF)["report"] == {
        "needs": ["detect", "drift"],
        "if": _GATED_IF["report"],
        "runs-on": "${{ inputs.runs_on }}",
        "timeout-minutes": 60,
        "environment": ENGINE_ENVIRONMENT,
        "concurrency": {
            "group": "shipmate-drift-report",
            "cancel-in-progress": False,
            "queue": "max",
        },
        "permissions": {"actions": "read", "contents": "read"},
        "steps": [
            {
                "name": "Download drift cell summaries",
                "uses": "actions/download-artifact@9000827ccba6bdab643e8b6fd33ac0654aef8333",
                "timeout-minutes": 5,
                "with": {"pattern": "drift-summary.*", "path": "drift"},
            },
            {
                "uses": local_action("drift-pulls"),
                "with": {
                    "app-id": "${{ vars.SHIPMATE_APP_ID }}",
                    "private-key": "${{ secrets.SHIPMATE_APP_PRIVATE_KEY }}",
                    "cells": "${{ needs.detect.outputs.cells }}",
                    "default-branch": "${{ needs.detect.outputs.default_branch }}",
                },
            },
        ],
    }


def test_the_detect_job_outputs_exactly_these_expressions():
    """Mutations: drop `cells` from detect's `outputs:`, and the report job receives an empty
    string; drop `tools`, and every drift cell refuses."""
    assert workflow_jobs(WF)["detect"]["outputs"] == {
        "matrix": "${{ steps.m.outputs.matrix }}",
        "cells": "${{ steps.m.outputs.cells }}",
        "empty": "${{ steps.m.outputs.empty }}",
        "max_parallel": "${{ steps.m.outputs.max_parallel }}",
        "default_branch": "${{ steps.default_branch.outputs.default_branch }}",
        "tools": "${{ steps.setup.outputs.tools }}",
    }


def test_the_jobs_are_exactly_these():
    """Each job id is also a check-run name segment."""
    assert list(workflow_jobs(WF)) == ["detect", "drift", "report"]


def test_the_cell_and_report_jobs_gate_on_the_api_resolved_default_branch():
    """Both `if:` values compared whole. Mutations, each on either job: delete the branch
    clause; read `github.event.repository.default_branch` instead; turn a `&&` into `||`.
    On `report` also: dropping `always()` leaves no status function, so GHA adds the implicit
    `success()` and a failed cell skips the job -- exactly when a report is owed; dropping the
    emptiness clause runs the job on an empty sweep, minting the App token to download nothing.
    """
    jobs = workflow_jobs(WF)
    assert {j: " ".join(jobs[j]["if"].split()) for j in _GATED_IF} == _GATED_IF


def test_the_detect_job_is_deliberately_ungated():
    """It runs no consumer code and holds no secret. A gate here would make a feature-branch
    dispatch silently do nothing instead of failing visibly at the two jobs below."""
    assert "if" not in workflow_jobs(WF)["detect"]


def test_the_sweep_call_states_sweep_and_its_query():
    """A sweep has no pull request, and carries its file's query to build-matrix.
    Mutations: `sweep: "false"`, and build-matrix refuses every drift run; drop
    `tags: ${{ inputs.tags }}`, and every drift file sweeps every cell."""
    step = next(
        s
        for s in workflow_jobs(WF)["detect"]["steps"]
        if "actions/build-matrix" in str(s.get("uses", ""))
    )
    assert step["with"] == {
        "sweep": "true",
        "tags": "${{ inputs.tags }}",
        "github-vars": "${{ toJSON(vars) }}",
    }


def test_only_the_report_job_holds_the_app_key():
    """Mutation: reference the key from the `drift` job, which runs repository content."""
    jobs = workflow_jobs(WF)
    holders = [
        job_id for job_id, job in jobs.items() if "SHIPMATE_APP_PRIVATE_KEY" in yaml.safe_dump(job)
    ]
    assert holders == ["report"]


def test_every_job_declares_its_own_permissions():
    """Whole map. Mutations: delete the `drift` job's block, and it silently gets the floor
    instead of the `id-token: write` its OIDC step needs; drop `actions: read` from `report`."""
    assert {j: v.get("permissions") for j, v in workflow_jobs(WF).items()} == {
        "detect": {"contents": "read"},
        "drift": {"contents": "read", "id-token": "write"},
        "report": {"actions": "read", "contents": "read"},
    }


def test_every_job_binds_the_environment_it_should_and_no_other():
    """Whole map, because binding an environment is what supplies its secrets -- a job that
    names no secret still holds the App key once it binds `shipmate-engine`, and `holders`
    above cannot see that. A literal env name in place of the expression is the thing
    CLAUDE.md forbids outright.

    Mutations: `drift` bound to `shipmate-engine`; `drift`'s expression replaced by a literal
    `dev-eu`; `detect` given an `environment:`; `report` moved off `shipmate-engine`.
    """
    parsed = {j: v.get("environment") for j, v in workflow_jobs(WF).items()}
    assert parsed == {"detect": None, "drift": _CELL_ENV, "report": ENGINE_ENVIRONMENT}


def test_every_checkout_takes_no_with_block():
    """Whole `with:`, both jobs that check out. A sweep plans the default branch's own tip, so
    naming a `ref:` here would let a dispatch aim the sweep elsewhere; the two `if:` gates would
    then be the only thing left refusing it. Nothing in a sweep diffs, so the default depth of
    one commit is enough.

    Mutations: add `ref: ${{ github.sha }}` to each checkout, and add `fetch-depth: 0` to each.
    """
    for job_id in ("detect", "drift"):
        got = [s.get("with") for s in checkouts(workflow_jobs(WF)[job_id]["steps"])]
        assert got == [None], job_id


def test_the_cell_passes_this_whole_with_block():
    """The whole mapping against a hand-written constant, as the plan side is pinned: a dropped
    `with:` line reaches a composite action as the empty string rather than as an error, so a key
    checked one at a time leaves the hole wherever it does not look. An empty `env` here plans
    every cell against the wrong environment and fails nothing.

    Mutations: `env` deleted, and a `state-path:` key added back; `encryption-key` deleted,
    and every local-state restore refuses; `slug` deleted.
    """
    assert step_using(WF, "drift", "actions/drift-cell")["with"] == {
        "tf-vars": "${{ toJSON(matrix.tf_vars) }}",
        "github-vars": "${{ toJSON(vars) }}",
        "consumer-secrets": "${{ secrets.SHIPMATE_SECRETS }}",
        "encryption-key": "${{ secrets.SHIPMATE_ENCRYPTION_KEY }}",
        "stack": "${{ matrix.stack }}",
        "slug": "${{ matrix.slug }}",
        "env": "${{ matrix.environment }}",
    }


#: The default-branch step, hand-written. Reading the branch inline into the output line writes
#: `default_branch=` when `gh` fails or answers empty, and every gated job then skips green.
_DEFAULT_BRANCH_STEP = {
    "id": "default_branch",
    "shell": "bash",
    "env": {"GH_TOKEN": "${{ github.token }}"},
    "run": (
        "set -euo pipefail\n"
        "# An empty value fails the branch gate, which skips every sweep job green.\n"
        'if ! branch=$(gh api "repos/$GITHUB_REPOSITORY" --jq .default_branch'
        " -H 'X-GitHub-Api-Version: 2026-03-10'); then\n"
        "  echo \"::error::Could not read the default branch of $GITHUB_REPOSITORY; gh's error is"
        ' above. The sweep needs it to gate its jobs. Re-run the sweep."\n'
        "  exit 1\n"
        "fi\n"
        'if [ -z "$branch" ]; then\n'
        '  echo "::error::The API returned an empty default branch for $GITHUB_REPOSITORY. The'
        ' sweep needs it to gate its jobs. Re-run the sweep."\n'
        "  exit 1\n"
        "fi\n"
        'echo "default_branch=$branch" >> "$GITHUB_OUTPUT"\n'
    ),
}


def _default_branch_step():
    return workflow_jobs(WF)["detect"]["steps"][0]


def _run_default_branch_step(tmp_path, stub):
    """Run the shipped step with a `gh` whose body is `stub`; returns (process, output file)."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "gh").write_text("#!/bin/bash\n" + stub, encoding="utf-8", newline="\n")
    (bin_dir / "gh").chmod(0o755)
    out = tmp_path / "out"
    out.write_text("")
    env = {
        **os.environ,
        "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
        "GITHUB_REPOSITORY": "acme/demo",
        "GITHUB_OUTPUT": str(out),
    }
    return run_step(tmp_path, _default_branch_step()["run"], env), out


def test_the_default_branch_step_is_exactly_this():
    """Mutation: restore `echo "default_branch=$(gh api ...)" >> "$GITHUB_OUTPUT"`."""
    assert _default_branch_step() == _DEFAULT_BRANCH_STEP


@bash_only
@pytest.mark.parametrize(
    ("stub", "error"),
    [
        (
            (
                'echo \'{"message":"Not Found","status":"404"}\'\n'
                'echo "gh: Not Found (HTTP 404)" >&2\n'
                "exit 1\n"
            ),
            (
                "::error::Could not read the default branch of acme/demo; gh's error is above. The"
                " sweep needs it to gate its jobs. Re-run the sweep."
            ),
        ),
        (
            "exit 0\n",
            (
                "::error::The API returned an empty default branch for acme/demo. The sweep"
                " needs it to gate its jobs. Re-run the sweep."
            ),
        ),
    ],
    ids=["gh-fails", "gh-answers-empty"],
)
def test_the_default_branch_step_refuses_a_failed_or_empty_read(tmp_path, stub, error):
    """The real `gh` prints an HTTP error body on stdout and exits 1. Mutation: restore the
    inline `echo "default_branch=$(gh api ...)"` form, which exits 0 and writes
    `default_branch=`."""
    proc, out = _run_default_branch_step(tmp_path, stub)
    assert (proc.returncode, proc.stdout.strip(), out.read_text()) == (1, error, "")


@bash_only
def test_the_default_branch_step_writes_the_branch(tmp_path):
    """Mutation: write `default_branch=$GITHUB_REPOSITORY`."""
    proc, out = _run_default_branch_step(tmp_path, "echo trunk\n")
    assert (proc.returncode, github_outputs(out)) == (0, {"default_branch": "trunk"})
