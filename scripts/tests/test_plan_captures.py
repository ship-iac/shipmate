"""Gate answers over raw jobs listings of plan runs with the `draft` job and the `defer` job.

- `fixtures/jobs-g3-draft-push-48068388248.json`:
  `gh api --paginate repos/ship-iac/repo-example-workspaces/actions/runs/48068388248/jobs`,
  unfiltered, captured 2026-12-08, engine at 45d6d4ba.
- `fixtures/jobs-g3-ready-click-48068579901.json`:
  `gh api --paginate repos/ship-iac/repo-example-workspaces/actions/runs/48068579901/jobs`,
  unfiltered, captured 2026-12-08, engine at 45d6d4ba.
"""

import json
import pathlib

from _loader import load_script

ag = load_script("apply-gate")

_FIXTURES = pathlib.Path(__file__).parent / "fixtures"


def _jobs(kind):
    """The jobs of `fixtures/jobs-g3-<kind>.json`."""
    text = (_FIXTURES / f"jobs-g3-{kind}.json").read_text(encoding="utf-8")
    return json.loads(text)["jobs"]


def test_a_draft_autoplan_neither_planned_nor_deferred():
    """`draft` success, `defer` and `detect` skipped. Mutations: `planned` returns
    `conclusion is not None` -- red; `deferred` reads only `detect` -- red; `outside_entry`
    refuses a name ending `/ draft` -- red."""
    jobs = _jobs("draft-push-48068388248")
    assert ag.outside_entry(jobs) is False
    assert ag.planned(jobs) is False
    assert ag.deferred(jobs) is False


def test_a_ready_click_that_did_not_defer_planned():
    """`defer` success without deferring, `detect` success over two cells. Mutations:
    `planned` returns `conclusion != "success"` -- red; `deferred` reads only `defer` -- red;
    `outside_entry` refuses a name ending `/ draft` -- red."""
    jobs = _jobs("ready-click-48068579901")
    assert ag.outside_entry(jobs) is False
    assert ag.planned(jobs) is True
    assert ag.deferred(jobs) is False


def test_a_fork_ready_click_neither_planned_nor_deferred():
    """Derived, not captured: the ready-click capture with `defer` `skipped` (its job `if:` needs
    the head repository id to be this one's), `detect` `failure` (its `refuse-fork` step), and
    the two plan cell rows replaced by the draft-push capture's one literal matrix row, `skipped`.
    `facts` stays `success`: that job does not refuse a fork. `defer-auto` is `skipped` in the
    capture already. Mutations: `deferred` compares each job's `status` only -- red; `planned`
    returns `conclusion is not None` -- red."""
    matrix_row = next(
        j for j in _jobs("draft-push-48068388248") if j["name"].startswith("shipmate / plan / ${{")
    )
    jobs, placed = [], False
    for job in _jobs("ready-click-48068579901"):
        if job["name"] == "shipmate / plan / defer":
            job = {**job, "conclusion": "skipped"}
        elif job["name"] == "shipmate / plan / detect":
            job = {**job, "conclusion": "failure"}
        elif job["name"].startswith("shipmate / plan / dev-"):
            if placed:
                continue
            job, placed = matrix_row, True
        jobs.append(job)
    assert [j["name"] for j in jobs if j["name"].startswith("shipmate / plan / ${{")] == [
        "shipmate / plan / ${{ matrix.environment }} / ${{ matrix.stack }}"
    ]
    assert ag.planned(jobs) is False
    assert ag.deferred(jobs) is False
