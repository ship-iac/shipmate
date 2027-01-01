"""Every engine job's `runs-on:`, whole map.

Jobs that run `terramate` or `tofu`, `plan.yml`'s `publish` and `summary` and `comment-ops.yml`'s
`ops` (all three parse YAML), and every `drift.yml` job take the consumer's `runs_on:` input.
`drift.yml`'s `report` runs neither tool and parses no YAML; it follows the file's one runner by
choice. `apply-run.yml`'s
`lock` and `release.yml`'s `release` run neither either, but take the input because their API calls
grow with the cell count and an `ubuntu-slim` job stops at 15 minutes; `post-merge.yml`'s `replan`
takes it for the same reason, its calls growing with the open pull requests. `apply-run.yml`'s
`review` and `summary` run neither and take it because both sit on the apply's critical path and the
slim image's start time varies. `stage.yml`'s `entry`
and its twin `entry-beside` run neither and take it on every stage, because they sit on the
stage-to-stage critical path, where the slim image's pickup and run time varied, and an
acquiring `entry`'s calls grow with the cell count. The other control jobs take the 1-CPU
`ubuntu-slim` image. `post-merge.yml`'s `warm` saves
the provider and OpenTofu cache entries the cells restore, whose keys carry the runner's OS and
architecture, so it takes the cells' runner.
`apply.yml`'s `run`, `apply-run.yml`'s `waves`, `waves.yml`'s `lane`, `lane.yml`'s `stage` and
`stage.yml`'s `cell` call a workflow and take no runner. Engine
CI (`ci.yml`, `manifest-load.yml`, `pages.yml`'s `build`) stays on `ubuntu-latest`: a
`container:` job cannot run on `ubuntu-slim`. `pages.yml`'s `deploy` takes `ubuntu-slim`. A new
job, a moved job or a flipped label fails here. Mutations: `stage.yml` `complete` to
`${{ inputs.runs_on }}`; `stage.yml` `entry` to `ubuntu-slim`; `pages.yml` `build` to
`ubuntu-slim`;
`plan.yml` `summary` to `ubuntu-slim`; `plan.yml` `facts` to `${{ inputs.runs_on }}`; the
`cell.yml` `save` job to `ubuntu-latest`; `comment-ops.yml` `ops` to `ubuntu-slim`; `unlock.yml`
`unlock` to `ubuntu-latest`; `apply-run.yml` `lock`, `review` or `summary` to `ubuntu-slim`;
`release.yml` `release` to `ubuntu-slim`; `post-merge.yml` `warm` to `ubuntu-slim`;
`post-merge.yml` `replan` to `ubuntu-slim`.
"""

from _loader import WORKFLOWS, workflow_jobs, workflow_yaml

SLIM = "ubuntu-slim"
LATEST = "ubuntu-latest"
INPUT = "${{ inputs.runs_on }}"

EXPECTED = {
    ("stage.yml", "entry"): INPUT,
    ("stage.yml", "entry-beside"): INPUT,
    ("stage.yml", "complete"): SLIM,
    ("cell.yml", "apply"): INPUT,
    ("cell.yml", "save"): INPUT,
    ("apply.yml", "guard"): SLIM,
    ("apply.yml", "queue"): SLIM,
    ("apply-run.yml", "review"): INPUT,
    ("apply-run.yml", "waiters"): SLIM,
    ("apply-run.yml", "detect"): INPUT,
    ("apply-run.yml", "lock"): INPUT,
    ("apply-run.yml", "summary"): INPUT,
    ("apply.yml", "outcome"): SLIM,
    ("ci.yml", "lint-test"): LATEST,
    ("comment-ops.yml", "ops"): INPUT,
    ("post-merge.yml", "detect"): INPUT,
    ("post-merge.yml", "summary"): SLIM,
    ("post-merge.yml", "replan"): INPUT,
    ("post-merge.yml", "warm"): INPUT,
    ("drift.yml", "detect"): INPUT,
    ("drift.yml", "drift"): INPUT,
    ("drift.yml", "report"): INPUT,
    ("manifest-load.yml", "load"): LATEST,
    ("pages.yml", "build"): LATEST,
    ("pages.yml", "deploy"): SLIM,
    ("plan.yml", "claim"): SLIM,
    ("plan.yml", "facts"): SLIM,
    ("plan.yml", "draft"): SLIM,
    ("plan.yml", "retarget"): SLIM,
    ("plan.yml", "progress"): SLIM,
    ("plan.yml", "defer"): SLIM,
    ("plan.yml", "defer-auto"): SLIM,
    ("plan.yml", "detect"): INPUT,
    ("plan.yml", "plan"): INPUT,
    ("plan.yml", "publish"): INPUT,
    ("plan.yml", "summary"): INPUT,
    ("plan.yml", "gate-hold"): SLIM,
    ("plan.yml", "outcome"): SLIM,
    ("release.yml", "release"): INPUT,
    ("unlock.yml", "guard"): SLIM,
    ("unlock.yml", "detect"): INPUT,
    ("unlock.yml", "unlock"): INPUT,
    ("unlock.yml", "result"): SLIM,
}


def test_every_job_runs_on_its_expected_label():
    actual = {
        (path.name, job): spec["runs-on"]
        for path in sorted(WORKFLOWS.glob("*.yml"))
        for job, spec in workflow_yaml(path)["jobs"].items()
        if "runs-on" in spec
    }
    assert actual == EXPECTED


def test_the_apply_run_jobs_have_these_timeouts():
    """A job on the consumer's runner has no 15-minute slim cap, so a hung `review` or gate refresh
    would hold the apply for GitHub's 6-hour default.

    Mutations: drop `timeout-minutes` from `review`; drop it from `summary` -- each red."""
    timeouts = {
        job: spec["timeout-minutes"]
        for job, spec in workflow_jobs("apply-run.yml").items()
        if "timeout-minutes" in spec
    }
    assert timeouts == {"review": 15, "waiters": 3, "lock": 30, "summary": 15}
