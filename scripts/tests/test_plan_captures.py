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


_FORK_READY_CLICK = [
    ("shipmate / plan / defer", "completed", "skipped"),
    ("shipmate / release", "completed", "skipped"),
    ("shipmate / plan / facts", "completed", "success"),
    ("shipmate / unlock", "completed", "skipped"),
    ("shipmate / comment", "completed", "skipped"),
    ("shipmate / plan / draft", "completed", "skipped"),
    ("shipmate / plan / claim", "completed", "skipped"),
    ("shipmate / deploy", "completed", "skipped"),
    ("shipmate / plan / progress", "completed", "skipped"),
    ("shipmate / apply", "completed", "skipped"),
    ("shipmate / auto", "completed", "skipped"),
    ("shipmate / plan / detect", "completed", "failure"),
    ("shipmate / plan / ${{ matrix.environment }} / ${{ matrix.stack }}", "completed", "skipped"),
    ("shipmate / plan / defer-auto", "completed", "skipped"),
    ("shipmate / plan / summary", "completed", "skipped"),
    ("shipmate / plan / gate-hold", "completed", "skipped"),
    ("shipmate / plan / outcome", "completed", "skipped"),
]


def test_a_fork_ready_click_neither_planned_nor_deferred():
    """Derived, not captured, from the ready-click capture as `plan.yml` runs a fork head's
    ready-for-review event: `defer` `skipped` (its job `if:` needs the head repository id to be
    this one's), `detect` `failure` (its `refuse-fork` step), `summary` `skipped` (its `if:`
    needs `facts`' head repository to be this one), and the two plan cell rows replaced by the
    draft-push capture's one literal matrix row, `skipped`. `facts` stays `success`: that job does
    not refuse a fork. `claim`, `progress`, `defer-auto`, `gate-hold` and `outcome` are
    `skipped` in the capture already, as their `if:` clauses skip them for a fork. Mutations:
    leave `summary` `success` -- red; keep the `dev-eu` plan cell beside the matrix row -- red;
    `deferred` compares each job's `status` only -- red; `planned` returns
    `conclusion is not None` -- red."""
    matrix_row = next(
        j for j in _jobs("draft-push-48068388248") if j["name"].startswith("shipmate / plan / ${{")
    )
    changed = {
        "shipmate / plan / defer": "skipped",
        "shipmate / plan / detect": "failure",
        "shipmate / plan / summary": "skipped",
    }
    jobs, placed = [], False
    for job in _jobs("ready-click-48068579901"):
        if job["name"] in changed:
            job = {**job, "conclusion": changed[job["name"]]}
        elif job["name"].startswith("shipmate / plan / dev-"):
            if placed:
                continue
            job, placed = matrix_row, True
        jobs.append(job)
    assert [(j["name"], j["status"], j["conclusion"]) for j in jobs] == _FORK_READY_CLICK
    assert ag.planned(jobs) is False
    assert ag.deferred(jobs) is False
