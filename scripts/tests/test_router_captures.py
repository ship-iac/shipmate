"""Engine readers over raw job listings of runs routed through the entry job.

Each repo-example-stacks `fixtures/jobs-router-<kind>-<run id>.json` holds the bytes of `gh api
'repos/ship-iac/repo-example-stacks/actions/runs/<run id>/jobs?per_page=100&filter=all'`
saved to a file (not a TTY) on 2026-12-07, engine commit 060954d2, the sample's one-job
`shipmate.yml` calling `entry.yml`. `deploy-waiting` was read while run 47726650756 waited in
its concurrency group. The deploy captures:

- `deploy-empty`: the switch pull request's merge, no cells;
- `deploy-merge`: a merge whose cells were applied before the merge;
- `deploy-second`: the second of two back-to-back merges, ended;
- `deploy-waiting`: the same run while pending in `deploy-main`.

`rerun-failed-attempt2` is instead `.../runs/47722290560/attempts/2/jobs?per_page=100`, saved the
same way on 2026-12-07 after a re-run of that run's failed jobs.

`jobs-router-draft-push-48068388248.json` and `jobs-router-ready-click-48068579901.json` are
repo-example-workspaces captures instead: `gh api --paginate
repos/ship-iac/repo-example-workspaces/actions/runs/<run id>/jobs`, unfiltered, 2026-12-08, engine
45d6d4ba.

The ten captures of 2026-12-10 (`edit-*`, `closed-*`, `trio-*`, `ready-waiting-*`,
`retarget-cancelled-*`, `queued-ready-cancelled-*`) are repo-example-stacks `gh api --paginate
repos/ship-iac/repo-example-stacks/actions/runs/<run id>/jobs`, unfiltered, engine 5612eb17
(gh version at capture: unknown; captured 2026-12-10 via gh api --paginate); a
`*-first-read-*` or `*-live-*` one was read within a second of the run's first listing.
`test_apply_gate._ROUTES` describes each.
"""

import json
import pathlib

import pytest
from _loader import load_script

ag = load_script("apply-gate")
aq = load_script("apply-queue")
cl = load_script("cell-lock")
gs = load_script("gate-status")

_FIXTURES = pathlib.Path(__file__).parent / "fixtures"
_CAPTURES = sorted(p.name for p in _FIXTURES.glob("jobs-router-*.json"))


def _jobs(kind):
    """The jobs of `fixtures/jobs-router-<kind>.json`."""
    text = (_FIXTURES / f"jobs-router-{kind}.json").read_text(encoding="utf-8")
    return json.loads(text)["jobs"]


def test_every_capture_is_read():
    """Twenty-five captures: twenty-three from repo-example-stacks and two from
    repo-example-workspaces. Mutation: move `jobs-router-release-47722005990.json` away -- red."""
    assert len(_CAPTURES) == 25


@pytest.mark.parametrize("name", _CAPTURES)
def test_no_router_capture_is_outside_the_entry_job(name):
    """Mutation: `ENTRY_JOB = "shipmates"` -- every row red."""
    kind = name.removeprefix("jobs-router-").removesuffix(".json")
    assert ag.outside_entry(_jobs(kind)) is False


@pytest.mark.parametrize(
    ("kind", "planned"),
    [
        ("autoplan-47722377673", True),
        ("dispatched-plan-47722440403", True),
        ("draft-skipped-47722205710", False),
    ],
)
def test_planned(kind, planned):
    """Mutation: `planned` returns True for any concluded `detect` -- draft-skipped red."""
    assert ag.planned(_jobs(kind)) is planned


def test_a_push_cancelled_run_did_not_defer():
    """Its `defer` succeeded but its `detect` ran too. Mutation: `deferred` checks only
    `defer` -- red."""
    assert ag.deferred(_jobs("cancelled-by-push-47722290560")) is False


_RUN = "shipmate / {} / run / "
_LANE = "waves / lane 0 of 1 / "


@pytest.mark.parametrize(
    ("kind", "call", "cells"),
    [
        ("apply-targeted-47722872512", "apply", ["L0-W3 / dev-eu / stacks/app"]),
        (
            "apply-bare-47723182460",
            "apply",
            ["L0-W3 / dev-us / stacks/app", "L1-W0 / sbx / stacks/sandbox/box"],
        ),
        ("auto-apply-47722535684", "auto", []),
    ],
)
def test_apply_queue_reads_an_ended_apply_run(kind, call, cells):
    """Mutation: `CALLER_DEPTH = 1` -- every row red."""
    jobs, run = _jobs(kind), _RUN.format(call)
    parts = {f"{run}{_LANE}{cell} / {part}": part for cell in cells for part in ("apply", "save")}
    assert [j["name"] for j in jobs if aq._is_review(j)] == [f"{run}review"]
    assert {j["name"]: aq._cell_part(j) for j in jobs if aq._cell_part(j)} == parts
    assert {aq._lane(j) for j in jobs} - {None} == ({(0, 1)} if cells else set())
    assert (aq.idle(jobs), aq.holds(jobs)) == (False, False)


@pytest.mark.parametrize(
    ("kind", "deploying"),
    [
        ("deploy-empty-47722006096", False),
        ("deploy-merge-47725573116", False),
        ("deploy-second-47726650756", False),
        ("deploy-waiting-47726650756", True),
    ],
)
def test_deploying(kind, deploying):
    """No raw capture has an unfinished `warm` leg or a router-shaped deploy cell job; those
    cases rest on the synthetic `test_evict_proceeds_past_a_deploy_run_only_warming` and
    `test_evict_refuses_a_deploy_run_with_a_job_besides_warm_unfinished` in
    `test_cell_lock.py`. Mutation: `_deploying` reads the pre-entry prefix `deploy / ` -- the
    three ended rows red."""
    assert cl._deploying(_jobs(kind), 1) is deploying


def test_summary_completed():
    """Mutation: `_summary_completed` reads `plan / summary` without the entry job -- red."""
    jobs = _jobs("autoplan-47722377673")
    assert gs._summary_completed(47722377673, jobs) == "2026-12-07T00:27:45Z"
