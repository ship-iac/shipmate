"""Engine readers over raw job listings of runs routed through the entry job.

Each `fixtures/jobs-router-<kind>-<run id>.json` holds the bytes of `gh api
'repos/ship-iac/repo-example-stacks/actions/runs/<run id>/jobs?per_page=100&filter=all'`
saved to a file (not a TTY) on 2026-12-07, engine commit 060954d2, the sample's one-job
`shipmate.yml` calling `entry.yml`. `deploy-waiting` was read while run 47726650756 waited in
its concurrency group; `deploy-second` is the same run once it ended.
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
    assert len(_CAPTURES) == 12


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
    assert ag.planned(_jobs(kind)) is planned


def test_a_push_cancelled_run_did_not_defer():
    """Its `defer` succeeded but its `detect` ran too."""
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
    assert cl._deploying(_jobs(kind), 1) is deploying


def test_summary_completed():
    jobs = _jobs("autoplan-47722377673")
    assert gs._summary_completed(47722377673, jobs) == "2026-12-07T00:27:45Z"
