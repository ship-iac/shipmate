"""A reusable workflow's jobs cannot request a `GITHUB_TOKEN` scope above what the calling job
granted: permissions only ever narrow across a `uses:` boundary, never widen.
`stage.yml`'s `entry` job requests `checks: read`, so every caller job that `uses:` it, and
every caller of `lane.yml` and `waves.yml` above it, must grant at least that, and
`apply.yml`'s `run` must grant everything `apply-run.yml`'s jobs request, and each `entry.yml`
route everything its callee's jobs request. Otherwise GitHub fails the run at
workflow-resolution time, and every run that route reaches breaks before a single job runs.

The ceiling of the apply path is the grant `entry.yml` gives its `apply` and `auto` jobs, narrower
than the consumer's one `shipmate` job grants: a hop that requests more start-fails every apply.

Source-derived, not a hardcoded list of caller sites. Per callee, it reads the union of every
job's `permissions:` inside it and checks it against each caller found by scanning
every engine workflow for a `uses:` pointing at it, so a job added to the callee, or a new
caller, is covered instead of silently falling outside a stale list.
"""

import re

import pytest
from _loader import WORKFLOWS, workflow_yaml

#: Each callee with its own `uses:` match: `apply-run.yml` must not match `apply.yml` or a
#: longer name ending in it.
CALLEES = {
    "plan.yml": re.compile(r"/plan\.yml(?:@|$)"),
    "release.yml": re.compile(r"/release\.yml(?:@|$)"),
    "comment-ops.yml": re.compile(r"/comment-ops\.yml(?:@|$)"),
    "post-merge.yml": re.compile(r"/post-merge\.yml(?:@|$)"),
    "apply.yml": re.compile(r"/apply\.yml(?:@|$)"),
    "unlock.yml": re.compile(r"/unlock\.yml(?:@|$)"),
    "apply-run.yml": re.compile(r"/apply-run\.yml(?:@|$)"),
    "waves.yml": re.compile(r"/waves\.yml(?:@|$)"),
    "lane.yml": re.compile(r"/lane\.yml(?:@|$)"),
    "stage.yml": re.compile(r"/stage\.yml(?:@|$)"),
    "cell.yml": re.compile(r"/cell\.yml(?:@|$)"),
}

# GitHub's permission scale for a single scope: absence and `none` grant nothing, `read` and
# `write` are strictly ordered above it. For every scope, a caller must grant a level at least
# what the callee's jobs collectively require.
_RANK = {"none": 0, "read": 1, "write": 2}


def _rank(level):
    return _RANK.get(level, 0)


def _callee_permission_union(callee):
    """The union, per scope, of every job's `permissions:` inside the callee: the ceiling a
    caller must clear for every one of the callee's jobs to run."""
    jobs = workflow_yaml(callee)["jobs"]
    union = {}
    for job in jobs.values():
        for scope, level in (job.get("permissions") or {}).items():
            if _rank(level) > _rank(union.get(scope, "none")):
                union[scope] = level
    return union


def _callers(callee):
    """(workflow filename, job id, job dict) per job in any engine workflow whose `uses:` targets
    the callee."""
    found = []
    for path in sorted(WORKFLOWS.glob("*.yml")):
        if path.name == callee:
            continue
        spec = workflow_yaml(path.name)
        for job_id, job in (spec.get("jobs") or {}).items():
            uses = job.get("uses")
            if uses and CALLEES[callee].search(uses):
                found.append((path.name, job_id, job))
    return found


#: The callers each callee must have, hand-written, so a `uses:` match that stops matching
#: reds here instead of leaving the grant check vacuous.
EXPECTED_CALLERS = {
    "plan.yml": {("entry.yml", "plan")},
    "release.yml": {("entry.yml", "release")},
    "comment-ops.yml": {("entry.yml", "comment")},
    "post-merge.yml": {("entry.yml", "post-merge")},
    "apply.yml": {("entry.yml", "apply"), ("entry.yml", "auto")},
    "unlock.yml": {("entry.yml", "unlock")},
    "apply-run.yml": {("apply.yml", "run")},
    "waves.yml": {("apply-run.yml", "waves")},
    "lane.yml": {("waves.yml", "lane")},
    "stage.yml": {("lane.yml", "stage")},
    "cell.yml": {("stage.yml", "cell")},
}


@pytest.mark.parametrize("callee", sorted(CALLEES))
def test_each_callee_has_exactly_its_callers(callee):
    """Otherwise test_every_caller_grants_at_least_the_callees_permission_union would pass
    vacuously over an empty list. Mutations: point `apply.yml`'s `run` at `./.github/workflows/
    apply-run.yaml` -- red; point `post-merge.yml` back at `waves.yml`."""
    got = {(wf, job_id) for wf, job_id, _ in _callers(callee)}
    assert got == EXPECTED_CALLERS[callee], f"{callee} callers are {sorted(got)}"


def test_the_post_merge_callee_is_registered():
    """A literal case beside the registry parametrization. Mutation: delete the `post-merge.yml`
    entry from `CALLEES` and `EXPECTED_CALLERS` -- red."""
    got = {(wf, job_id) for wf, job_id, _ in _callers("post-merge.yml")}
    assert got == {("entry.yml", "post-merge")}


@pytest.mark.parametrize("callee", sorted(CALLEES))
def test_every_caller_grants_at_least_the_callees_permission_union(callee):
    """Mutations: add `issues: write` to `apply-run.yml`'s `detect` -- red for `apply-run.yml`;
    drop `actions: read` from `stage.yml`'s `cell` -- red for `cell.yml`; drop `id-token: write`
    from `entry.yml`'s `apply` -- red for `apply.yml`."""
    ceiling = _callee_permission_union(callee)
    # `release.yml`'s one job requests nothing; any other empty union is a broken read.
    assert ceiling or callee == "release.yml", f"{callee} declares no job permissions"
    for wf_name, job_id, job in _callers(callee):
        granted = job.get("permissions") or {}
        for scope, required_level in ceiling.items():
            got = granted.get(scope, "none")
            assert _rank(got) >= _rank(required_level), (
                f"{wf_name}:{job_id} `uses: {callee}` but grants "
                f"{scope}: {got!r}, which is below the callee's own "
                f"{scope}: {required_level!r} -- the run will fail at "
                "workflow-resolution time (permissions only narrow across a "
                "`uses:` boundary, never widen)"
            )


#: `entry.yml`'s grant on every job that calls `apply.yml`, hand-written: not the
#: consumer's wider block, so an apply-path job asking `pull-requests: write` stays red.
GRANT = {
    "contents": "read",
    "checks": "read",
    "pull-requests": "read",
    "actions": "read",
    "id-token": "write",
}

#: Each engine hop from the consumer's call to `cell.yml`, as (workflow, calling job).
HOPS = [
    ("entry.yml", "apply"),
    ("entry.yml", "auto"),
    ("apply.yml", "run"),
    ("apply-run.yml", "waves"),
    ("waves.yml", "lane"),
    ("lane.yml", "stage"),
    ("stage.yml", "cell"),
]


def _entry_apply_calls():
    """(job id, callee, permissions) per `entry.yml` job that calls `apply.yml`."""
    for name, job in workflow_yaml("entry.yml")["jobs"].items():
        callee = job["uses"].removeprefix("./.github/workflows/")
        if callee == "apply.yml":
            yield name, callee, job.get("permissions")


def test_the_entry_apply_path_grant_is_exactly_this():
    """Mutation: `checks: write` on `entry.yml`'s `auto` job."""
    assert sorted(_entry_apply_calls()) == [
        ("apply", "apply.yml", GRANT),
        ("auto", "apply.yml", GRANT),
    ]


def test_every_hop_grants_exactly_the_apply_path_grant():
    """Mutations: `checks: write` on `stage.yml`'s `cell`; drop `id-token: write` from
    `waves.yml`'s `lane`, then from `lane.yml`'s `stage`."""
    found = {hop: workflow_yaml(hop[0])["jobs"][hop[1]].get("permissions") for hop in HOPS}
    assert found == dict.fromkeys(HOPS, GRANT)


@pytest.mark.parametrize(
    "workflow",
    ["apply.yml", "apply-run.yml", "waves.yml", "lane.yml", "stage.yml", "cell.yml"],
)
def test_no_job_on_the_apply_path_requests_more_than_the_apply_path_grant(workflow):
    """Mutations: `checks: write` on `stage.yml`'s `entry`; `issues: read` on `lane.yml`'s
    `stage`; `pull-requests: write` on `stage.yml`'s `entry`."""
    for scope, level in _callee_permission_union(workflow).items():
        assert _rank(level) <= _rank(GRANT.get(scope, "none")), (
            f"{workflow} requests {scope}: {level}, above the apply-path grant"
        )
