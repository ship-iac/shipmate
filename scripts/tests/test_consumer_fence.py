"""The published consumer `shipmate.yml` fence: one job, `shipmate`, calling engine `entry.yml`.

Each fence is read through `scripts/onboard`'s own selector, the text it writes into a
consumer repository, and parsed by the YAML 1.2 loader. Threat model: an accidental regression
in the published page (a dropped scope, secret or line), not a hostile edit.
"""

from _loader import ENGINE, load_script, workflow_yaml
from _shipmate import load_workflow_text

RUNNER = "ubuntu-26.04-arm"
ENTRY_PATH = "ship-iac/shipmate/.github/workflows/entry.yml"
ENGINE_SECRETS = {
    "SHIPMATE_APP_PRIVATE_KEY": "${{ secrets.SHIPMATE_APP_PRIVATE_KEY }}",
    "SHIPMATE_ENCRYPTION_KEY": "${{ secrets.SHIPMATE_ENCRYPTION_KEY }}",
    "SHIPMATE_SECRETS": "${{ secrets.SHIPMATE_SECRETS }}",
}
CONSUMER_GRANT = {
    "contents": "read",
    "checks": "read",
    "actions": "read",
    "issues": "write",
    "pull-requests": "write",
    "id-token": "write",
}
_LEVEL = {"read": 1, "write": 2}


def _fence_text(name):
    return load_script("onboard")._fence(
        (ENGINE / "docs" / "getting-started.md").read_text(encoding="utf-8"), name
    )


def _jobs(name):
    return load_workflow_text(_fence_text(name))["jobs"]


def _entry_grant_union():
    union = {}
    for job in workflow_yaml("entry.yml")["jobs"].values():
        for scope, level in job["permissions"].items():
            if _LEVEL[level] > _LEVEL.get(union.get(scope), 0):
                union[scope] = level
    return union


def test_the_fence_is_one_entry_job():
    """A called workflow is capped at the caller's grant, so the one job grants the union of what
    `entry.yml`'s jobs request.

    Mutations: rename the job `shipmate`; drop `checks: read`; drop `SHIPMATE_SECRETS`; point
    `uses` at `entry2.yml`; add `pages: read` to `entry.yml`'s `comment` job."""
    jobs = _jobs("shipmate")
    assert list(jobs) == ["shipmate"]
    job = dict(jobs["shipmate"])
    uses = job.pop("uses")
    assert uses.split("@", 1)[0] == ENTRY_PATH
    assert job == {
        "permissions": CONSUMER_GRANT,
        "secrets": ENGINE_SECRETS,
        "with": {"runs_on": RUNNER},
    }
    assert _entry_grant_union() == CONSUMER_GRANT


def test_job_name_constants_bind_to_the_fence_and_entry_yml():
    """Each reader constant equals the `entry.yml` jobs that call its workflow, whole.

    Mutations: rename the fence's `shipmate` job; rename `entry.yml`'s `plan`, `deploy` or
    `auto` job; set `DEPLOY_JOB = "release"`; drop `"auto"` from `APPLY_JOBS`."""
    (fence_id,) = _jobs("shipmate")
    entry = workflow_yaml("entry.yml")["jobs"]

    def calling(workflow):
        return {k for k, j in entry.items() if j["uses"] == f"./.github/workflows/{workflow}"}

    (plan_id,) = calling("plan.yml")
    (deploy_id,) = calling("deploy.yml")
    ag = load_script("apply-gate")
    assert fence_id == ag.ENTRY_JOB
    assert f"{fence_id} / {plan_id} / " == ag.CALLER_PREFIX
    assert deploy_id == load_script("cell-lock").DEPLOY_JOB
    assert set(load_script("apply-queue").APPLY_JOBS) == calling("apply.yml")


def test_drift_runs_on_the_default_runner():
    """Mutation: the drift fence's `runs_on:` line deleted."""
    assert (_jobs("shipmate drift")["drift"].get("with") or {}).get("runs_on") == RUNNER
