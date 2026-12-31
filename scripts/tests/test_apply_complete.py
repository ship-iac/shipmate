"""Unit tests for scripts/apply-complete and its action."""

import json
import os
import subprocess
import sys

import _shipmate
import pytest
from _loader import (
    API_VERSION_ARGS,
    ENGINE,
    ENGINE_ENVIRONMENT,
    SCRIPTS,
    WORKFLOWS,
    _run_with_gh,
    action_steps,
    action_yaml,
    bash_only,
    evaluate,
    fail_script,
    jsonl,
    load_script,
    read_calls,
    run_step,
    run_with_gh_recorder,
    setup_cancelled_job,
    workflow_jobs,
    write_python3_shim,
    write_stub,
)

apply_complete = load_script("apply-complete")
post_merge_detect = load_script("post-merge-detect")

BY_WAVE = {
    "L0-W0": {"shipmate / apply / dev-eu / stacks/dns": [1]},
    "L0-W1": {"shipmate / apply / dev-eu / stacks/app": [2, 3]},
    "L0-W2": {"shipmate / apply / dev-eu / stacks/web": [4]},
}
#: Every wave ran.
RAN = {"L0-W0": "success", "L0-W1": "success", "L0-W2": "success"}
_IDS = iter(range(100, 10_000))
#: The steps of an `apply` job whose apply step ran.
APPLIED = [
    {"name": "Pre-apply check", "conclusion": "success"},
    {"name": "Apply the cell", "conclusion": "success"},
]
#: The steps of an `apply` job whose pre-apply check refused: it never applied.
REFUSED = [
    {"name": "Pre-apply check", "conclusion": "failure"},
    {"name": "Apply the cell", "conclusion": "failure"},
]


def job(name, conclusion, jid=None, *, attempt=1, steps=APPLIED):
    jid = next(_IDS) if jid is None else jid
    return {
        "id": jid,
        "name": name,
        "conclusion": conclusion,
        "status": "in_progress" if conclusion is None else "completed",
        "run_attempt": attempt,
        "started_at": f"2026-11-20T10:{jid // 60 % 60:02d}:{jid % 60:02d}Z",
        "steps": steps,
        "html_url": f"https://github.com/acme/demo/actions/runs/7/job/{jid}",
    }


def cell(prefix, apply, save="success", *, attempt=1, steps=APPLIED):
    """The `apply` and `save` jobs of the cell `prefix`, `<level> / <env> / <stack>`."""
    return [
        job(f"{prefix} / apply", apply, attempt=attempt, steps=steps),
        job(f"{prefix} / save", save, attempt=attempt, steps=[]),
    ]


def row(check, ids, j=None):
    return {
        "check": check,
        "ids": ids,
        "conclusion": None if j is None else j["conclusion"],
        "job_id": None if j is None else j["id"],
        "url": None if j is None else j["html_url"],
    }


def held(check, ids):
    return {**row(check, ids), "held": True}


def _by_check(rows):
    return {r["check"]: r for r in rows}


#: This completion job of stage `L0-W0`, check run id 900, in run attempt 1.
OWN = job("apply / run / waves / L0-W0 / complete", None, jid=900)


def _from_listing(by_wave, results, listing, job_id):
    """`classify` as `main` calls it: the stage path and attempt of the listed job `job_id`."""
    level = apply_complete.ag.level_of(listing, job_id)
    attempt = apply_complete._own(listing, job_id).get("run_attempt")
    return apply_complete.classify(by_wave, results, listing, level, attempt)


def _classify(jobs, by_wave=BY_WAVE, results=None, own=OWN):
    """`classify` with `results` defaulting to every stage of `by_wave` run."""
    results = {k: RAN[k] for k in by_wave} if results is None else results
    return _from_listing(by_wave, results, [own, *jobs], own["id"])


DNS = "shipmate / apply / dev-eu / stacks/dns"
APP = "shipmate / apply / dev-eu / stacks/app"
WEB = "shipmate / apply / dev-eu / stacks/web"
#: A skipped wave's one listing row: GitHub never expands a skipped job's matrix.
SKIPPED_ROW = "deploy / waves / L1-W0 / ${{ matrix.environment }} / ${{ matrix.stack }}"
SKIPPED_L0 = "apply / run / waves / L0-W0 / ${{ matrix.environment }} / ${{ matrix.stack }}"


def test_each_cell_takes_its_apply_jobs_row():
    """Mutations: drop the job id or URL from a row -> the rows differ; take the `save` job's
    row -> every row differs."""
    dns, app, web = (
        cell("apply / run / waves / L0-W0 / dev-eu / stacks/dns", "success"),
        cell("apply / run / waves / L0-W0 / dev-eu / stacks/app", "failure"),
        cell("apply / run / waves / L0-W0 / dev-eu / stacks/web", "cancelled"),
    )
    rows, unresolved = _classify([*dns, *app, *web])
    assert unresolved == []
    assert _by_check(rows) == {
        DNS: row(DNS, [1], dns[0]),
        APP: row(APP, [2, 3], app[0]),
        WEB: row(WEB, [4], web[0]),
    }


@pytest.mark.parametrize("level", ["apply / run / waves / L0-W0", "deploy / waves / L2-W0"])
def test_matches_the_cell_jobs_under_this_jobs_level(level):
    """A called workflow's jobs display as `<caller job> / <called job> / <job>`, and the cell
    jobs are `<env> / <stack> / apply|save`; the same stack in another env matches nothing.
    Mutation: `apply-gate.cell_job_name` builds `<stack> / <env>`."""
    own = job(f"{level} / complete", None, jid=901)
    by_wave = {"L0-W1": BY_WAVE["L0-W1"]}
    mine = cell(f"{level} / dev-eu / stacks/app", "success")
    other = cell(f"{level} / dev-us / stacks/app", "success")
    assert _classify(mine, by_wave, own=own) == ([row(APP, [2, 3], mine[0])], [])
    assert _classify([*other, *mine], by_wave, own=own) == ([row(APP, [2, 3], mine[0])], [])
    assert _classify(other, by_wave, own=own) == ([], ["dev-eu / stacks/app"])


def test_a_cell_of_another_level_is_not_this_jobs():
    """Mutation: match the cell jobs at any level (`apply-gate.cell_part` instead of
    `cell_rows`) -> APP takes the `L1` row."""
    by_wave = {"L0-W1": BY_WAVE["L0-W1"]}
    assert _classify(
        cell("apply / run / waves / L1-W0 / dev-eu / stacks/app", "success"), by_wave
    ) == (
        [],
        ["dev-eu / stacks/app"],
    )


@pytest.mark.parametrize(
    ("by_wave", "prefix"),
    [
        ({"L0-W0": {"shipmate / apply / run / detect": [5]}}, "apply / run / detect"),
        (BY_WAVE, "apply / verify / dev-eu / stacks/app"),
    ],
    ids=["orchestration-job", "non-wave-cell-job"],
)
def test_only_a_wave_job_completes_or_holds_a_cell(by_wave, prefix):
    """A job outside a stage can end in ` / <env> / <stack> / apply`: an
    orchestration job `apply / run / detect / apply` would for env `run` and root stack
    `detect`. Its unsaved apply holds nothing. Mutation: `apply-gate.cell_part` drops the
    stage segment -> the cell is held."""
    rows, unresolved = _classify(cell(prefix, "success", "failure"), by_wave)
    assert (rows, len(unresolved)) == ([], len(by_wave))


def test_the_write_reads_this_attempts_rows():
    """Attempt 2 re-ran the cell after attempt 1 failed. Mutation: read the rows of every attempt
    (the last listed is attempt 1's) -> DNS reads the failure."""
    own = job("apply / run / waves / L0-W0 / complete", None, jid=902, attempt=2)
    again = cell("apply / run / waves / L0-W0 / dev-eu / stacks/dns", "success", attempt=2)
    first = cell("apply / run / waves / L0-W0 / dev-eu / stacks/dns", "failure")
    rows, _ = _classify([*again, *first], {"L0-W0": BY_WAVE["L0-W0"]}, own=own)
    assert rows == [row(DNS, [1], again[0])]


def test_never_completes_a_cell_that_was_not_snapshotted():
    rows, _ = _classify(
        [
            *cell("apply / run / waves / L0-W0 / dev-eu / stacks/rogue", "success"),
            *cell("apply / run / waves / L0-W0 / dev-eu / stacks/dns", "failure"),
        ]
    )
    assert all(r["conclusion"] != "success" for r in rows)


def test_a_job_of_a_longer_env_name_cannot_complete_or_hold_the_cell_it_shadows():
    """A "dev-eu / stacks/dns" job shares its trailing characters with env `eu`'s cell job
    "eu / stacks/dns" but is another env, so only a ` / `-boundary-respecting suffix may
    count. Same idiom as scripts/apply-comment's _job_url, pinned in
    test_apply_comment.py::test_job_url_does_not_false_match_on_bare_endswith.
    Mutation: `apply-gate.cell_part` drops its ` / ` boundary -> the cell is held."""
    by_wave = {"L0-W0": {"shipmate / apply / eu / stacks/dns": [1]}}
    assert (
        _classify(
            cell("apply / run / waves / L0-W0 / dev-eu / stacks/dns", "success", "failure"), by_wave
        )[0]
        == []
    )


def test_suffix_collisions_on_similar_stack_and_env_names_never_complete():
    """Two real cells, "stacks/app" and a bare "app", plus two decoy cells sharing a trailing
    substring with each without naming them: a different stack ("stacks/my-app") and a
    different env ("prod-dev-eu"). None of it may complete or hold anything.
    Mutation: `apply-gate.cell_part` drops its ` / ` boundary -> both cells are held."""
    by_wave = {
        "L0-W0": {
            "shipmate / apply / dev-eu / stacks/app": [2, 3],
            "shipmate / apply / dev-eu / app": [99],
        }
    }
    jobs = [
        *cell("apply / run / waves / L0-W0 / dev-eu / stacks/my-app", "success", "failure"),
        *cell("apply / run / waves / L0-W0 / prod-dev-eu / stacks/app", "success", "failure"),
    ]
    assert _classify(jobs, by_wave)[0] == []


def test_a_job_present_without_a_conclusion_is_unresolved_and_gets_an_unresolved_row():
    """The listing lagging a finished job is the whole reason for the retry loop: a null
    conclusion must be reported, never read as "did not run". Its `unresolved` row withholds
    an earlier attempt's outcome in `merge`. Mutations: give it a `Not run` row -> DNS's row
    differs; drop the `unresolved` row -> DNS has none."""
    rows, unresolved = _classify(
        [
            *cell("apply / run / waves / L0-W0 / dev-eu / stacks/dns", None, None),
            *cell("apply / run / waves / L0-W0 / dev-eu / stacks/app", "success"),
            *cell("apply / run / waves / L0-W0 / dev-eu / stacks/web", "success"),
        ]
    )
    assert unresolved == ["dev-eu / stacks/dns"]
    assert _by_check(rows)[DNS] == {**row(DNS, [1]), "unresolved": True}
    assert sorted(_by_check(rows)) == [APP, DNS, WEB]


@pytest.mark.parametrize(
    "listed",
    [
        pytest.param(
            cell("apply / run / waves / L0-W0 / dev-eu / stacks/app", "success", None),
            id="save-lagging",
        ),
        pytest.param(
            cell("apply / run / waves / L0-W0 / dev-eu / stacks/app", "success")[:1],
            id="save-not-listed",
        ),
        pytest.param(
            cell("apply / run / waves / L0-W0 / dev-eu / stacks/app", "success")[1:],
            id="apply-not-listed",
        ),
    ],
)
def test_a_lagging_save_is_unresolved_not_held(listed):
    """A `save` row the listing has not concluded or not shown yet reads as an unsaved apply.
    Mutation: decide the hold before the lag -> APP is held (save-lagging, save-not-listed)."""
    rows, unresolved = _classify(listed, {"L0-W1": BY_WAVE["L0-W1"]})
    assert (rows, unresolved) == (
        [{**row(APP, [2, 3]), "unresolved": True}],
        ["dev-eu / stacks/app"],
    )


def test_an_applied_cell_whose_save_failed_is_held():
    """Mutation: write `queued` for apply `success` and save `failure` (drop the hold) -> APP
    takes the apply row."""
    rows, unresolved = _classify(
        cell("apply / run / waves / L0-W0 / dev-eu / stacks/app", "success", "failure"),
        {"L0-W1": BY_WAVE["L0-W1"]},
    )
    assert (rows, unresolved) == ([held(APP, [2, 3])], [])


def test_a_rerun_after_an_unsaved_attempt_is_held():
    """ "Re-run all jobs" after attempt 1 applied and did not save: attempt 2's pre-apply refuses
    and its `save` fails on the lookup. Mutation: read the hold from this attempt's rows only
    (`unsaved(..., before=None)` over attempt 2) -> APP reads `Failed` of the `save` job."""
    own = job("apply / run / waves / L0-W0 / complete", None, jid=903, attempt=2)
    jobs = [
        *cell("apply / run / waves / L0-W0 / dev-eu / stacks/app", "success", "failure"),
        *cell(
            "apply / run / waves / L0-W0 / dev-eu / stacks/app",
            "failure",
            "failure",
            attempt=2,
            steps=REFUSED,
        ),
    ]
    rows, _ = _classify(jobs, {"L0-W1": BY_WAVE["L0-W1"]}, own=own)
    assert rows == [held(APP, [2, 3])]


def test_a_skipped_wave_after_an_unsaved_attempt_is_held():
    """Mutation: write `Not run` for a cell of a skipped wave before the hold -> APP reads
    `Not run`."""
    own = job("apply / run / waves / L0-W0 / complete", None, jid=904, attempt=2)
    jobs = [
        *cell("apply / run / waves / L0-W0 / dev-eu / stacks/app", "success", "failure"),
        job(SKIPPED_L0, "skipped", attempt=2),
    ]
    rows, _ = _classify(jobs, {"L0-W1": BY_WAVE["L0-W1"]}, {"L0-W1": "skipped"}, own=own)
    assert rows == [held(APP, [2, 3])]


@pytest.mark.parametrize(
    ("apply", "title"),
    [("failure", "failure"), ("cancelled", "cancelled"), ("timed_out", "timed_out")],
)
def test_a_saved_cell_writes_its_apply_jobs_outcome(apply, title):
    """Mutation: take the `save` job's row when it succeeded -> the conclusion is `success`."""
    jobs = cell("apply / run / waves / L0-W0 / dev-eu / stacks/app", apply)
    rows, _ = _classify(jobs, {"L0-W1": BY_WAVE["L0-W1"]})
    assert rows == [row(APP, [2, 3], jobs[0])]
    assert rows[0]["conclusion"] == title


def _save_steps(state, write):
    """A `save` job's raw listed steps: its state step, then its check step."""
    return [
        {"name": "Set up job", "conclusion": "success"},
        {"name": "Confirm the cell's state", "conclusion": state},
        {"name": "Complete this cell's apply check", "conclusion": write},
        {"name": "Complete job", "conclusion": "success"},
    ]


def test_an_applied_cell_whose_save_failed_after_its_state_step_succeeds():
    """The `save` job failed at a step after its state step succeeded. Mutation:
    `_decide` reads the `save` job's conclusion instead of `apply-gate.state_safe` -> APP
    takes the failed `save` row."""
    apply = job("apply / run / waves / L0-W0 / dev-eu / stacks/app / apply", "success")
    save = job(
        "apply / run / waves / L0-W0 / dev-eu / stacks/app / save",
        "failure",
        steps=_save_steps("success", "failure"),
    )
    rows, unresolved = _classify([apply, save], {"L0-W1": BY_WAVE["L0-W1"]})
    assert (rows, unresolved) == ([row(APP, [2, 3], apply)], [])


def test_an_applied_cell_whose_state_step_failed_is_held():
    """Mutation: `apply-gate.state_safe` reads any listed step success as saved -> APP
    takes the `apply` row."""
    apply = job("apply / run / waves / L0-W0 / dev-eu / stacks/app / apply", "success")
    save = job(
        "apply / run / waves / L0-W0 / dev-eu / stacks/app / save",
        "failure",
        steps=_save_steps("failure", "skipped"),
    )
    rows, unresolved = _classify([apply, save], {"L0-W1": BY_WAVE["L0-W1"]})
    assert (rows, unresolved) == ([held(APP, [2, 3])], [])


def test_a_failed_save_of_a_cell_that_never_applied_fails_with_the_save_job():
    """The pre-apply check refused, so nothing applied, and the save failed. Mutation: take the
    `apply` job's row -> APP's job id is the `apply` job's."""
    apply, save = cell(
        "apply / run / waves / L0-W0 / dev-eu / stacks/app", "failure", "failure", steps=REFUSED
    )
    rows, _ = _classify([apply, save], {"L0-W1": BY_WAVE["L0-W1"]})
    assert rows == [row(APP, [2, 3], save) | {"conclusion": "failure"}]


def test_a_cell_cancelled_while_pending_is_cancelled():
    """Cancelled while waiting on its group: the `apply` row ended with no steps and no `save`
    row is listed. Mutation: retry it (unresolved) -> APP has an unresolved row."""
    pending = {
        **job("apply / run / waves / L0-W0 / dev-eu / stacks/app / apply", "cancelled", steps=[]),
        "runner_id": 0,
    }
    rows, unresolved = _classify([pending], {"L0-W1": BY_WAVE["L0-W1"]})
    assert (rows, unresolved) == ([row(APP, [2, 3], pending)], [])


def test_a_conclusion_under_a_running_status_is_retried_not_held():
    """An `apply` row listed `in_progress` `cancelled` with no steps and runner 0 is no shape
    `apply-gate.concluded` reads, so the listing lags. Mutation: read `lagging` from the raw
    conclusion -> APP is held."""
    running = {
        **job("apply / run / waves / L0-W0 / dev-eu / stacks/app / apply", "cancelled", steps=[]),
        "status": "in_progress",
        "runner_id": 0,
    }
    rows, unresolved = _classify([running], {"L0-W1": BY_WAVE["L0-W1"]})
    assert (rows, unresolved) == (
        [{**row(APP, [2, 3]), "unresolved": True}],
        ["dev-eu / stacks/app"],
    )


@pytest.mark.parametrize(
    ("capture", "s0_ids", "l0_apply_id", "own_id"),
    [
        (
            "jobs-cancel-waiting-46253526552.txt",
            (141317123665, 141317127369),
            141317123699,
            "141317179893",
        ),
        (
            "jobs-cancel-queued-46268829353.txt",
            (141365162004, 141365174051),
            141365162062,
            "141365233586",
        ),
    ],
    ids=["waiting", "queued"],
)
def test_a_cell_cancelled_before_a_runner_picked_it_up_is_cancelled(
    capture, s0_ids, l0_apply_id, own_id
):
    """Sample runs 46253526552 and 46268829353: s0's `apply` is listed `waiting` or `queued`
    `cancelled` with no steps and runner 0, and its `save` `failure`. With that `save` turned
    `success`, the shape a `state-confirm` pass gives (l0's), s0 writes `Cancelled`; with the
    `save` as captured, s0 is not held. Mutations: read a row as lagging while its `status` is
    not `completed` -> s0 unresolved; read the conclusion only under `completed` in
    `apply-gate.concluded` -> the captured s0 is held."""
    text = (ENGINE / "scripts" / "tests" / "fixtures" / capture).read_text(encoding="utf-8")
    jobs = json.loads("".join(x for x in text.splitlines(True) if not x.startswith("#")))["jobs"]
    by_id = {j["id"]: j for j in jobs}
    (s0_apply, s0_save), l0_apply = (by_id[i] for i in s0_ids), by_id[l0_apply_id]
    s0, l0 = (
        "shipmate / apply / dev-eu / stacks/m37b/s0",
        "shipmate / apply / dev-eu / stacks/m37b/l0",
    )
    by_wave = {"L0-W0": {s0: [1], l0: [2]}}
    saved = [{**j, "conclusion": "success"} if j is s0_save else j for j in jobs]
    rows, unresolved = _from_listing(by_wave, {"L0-W0": "cancelled"}, saved, own_id)
    assert (rows, unresolved) == ([row(l0, [2], l0_apply), row(s0, [1], s0_apply)], [])
    assert apply_complete.writes(rows[1], "o/r") == [
        {"id": 1, "body": {"status": "queued"}, "title": "Cancelled"}
    ]
    rows, unresolved = _from_listing(by_wave, {"L0-W0": "cancelled"}, jobs, own_id)
    assert (rows, unresolved) == ([row(l0, [2], l0_apply), row(s0, [1], s0_save)], [])


def test_a_cell_cancelled_while_its_job_was_set_up_is_cancelled():
    """Testbed run 52114460279: the `apply` job as captured, beside the `save` a `state-confirm`
    pass gives and, once that `save` fails, that failure. Mutation: drop the setup branch of
    `apply-gate._applied` -> the cell with the failed `save` is held."""
    apply = setup_cancelled_job()
    level = apply["name"].removesuffix(" / dev / bench/l0 / apply")
    check = "shipmate / apply / dev / bench/l0"
    own = job(f"{level} / complete", None, jid=900)
    saves = [job(f"{level} / dev / bench/l0 / save", c, steps=[]) for c in ("success", "failure")]
    (saved, _), (failed, _) = (
        _from_listing({"L0-W0": {check: [1]}}, {"L0-W0": "cancelled"}, [own, apply, s], "900")
        for s in saves
    )
    assert (saved, failed) == ([row(check, [1], apply)], [row(check, [1], saves[1])])
    assert apply_complete.writes(saved[0], "o/r") == [
        {"id": 1, "body": {"status": "queued"}, "title": "Cancelled"}
    ]


@pytest.mark.parametrize(
    "steps", [pytest.param(APPLIED, id="with-steps"), pytest.param([], id="no-steps")]
)
def test_an_ended_apply_with_no_save_listed_is_unresolved(steps):
    """Mutation: write `Cancelled` for any `apply` row with no `save` row -> APP has a row."""
    ended = job("apply / run / waves / L0-W0 / dev-eu / stacks/app / apply", "failure", steps=steps)
    rows, unresolved = _classify([ended], {"L0-W1": BY_WAVE["L0-W1"]})
    assert (rows, unresolved) == (
        [{**row(APP, [2, 3]), "unresolved": True}],
        ["dev-eu / stacks/app"],
    )


#: This completion job at level `deploy / waves / L1-W0`, check run id 900.
OWN_L1 = job("deploy / waves / L1-W0 / complete", None, jid=900)


def test_a_cell_of_a_skipped_wave_gets_a_not_run_row():
    """A failed release or a failed earlier wave skips the wave, which never starts. Mutations:
    count every skipped job as the cell's -> APP takes the skipped row; read `skipped` like a
    wave that ran -> APP is unresolved."""
    ok = cell("apply / run / waves / L0-W0 / dev-eu / stacks/dns", "success")
    rows, unresolved = _classify(
        [*ok, job(SKIPPED_L0, "skipped")], results={**RAN, "L0-W1": "skipped", "L0-W2": "skipped"}
    )
    assert unresolved == []
    assert rows == [row(DNS, [1], ok[0]), row(APP, [2, 3]), row(WEB, [4])]


@pytest.mark.parametrize("literal", ["cancelled", "skipped"])
def test_a_cancelled_wave_that_never_expanded_is_not_run(literal):
    """A cancel between the release and the wave lists the wave's literal row under this job's
    level, concluded: `cancelled`, or `skipped` when the cancel landed after `entry`'s release
    and the cell job's `if:` skipped it. Mutations: read a `cancelled` wave like one that ran ->
    both unresolved; require the literal row `cancelled` -> skipped unresolved."""
    unexpanded = job(SKIPPED_ROW, literal)
    rows, unresolved = _from_listing(
        {"L0-W1": BY_WAVE["L0-W1"]}, {"L0-W1": "cancelled"}, [OWN_L1, unexpanded], "900"
    )
    assert (rows, unresolved) == ([row(APP, [2, 3])], [])


def test_a_literal_row_cancelled_before_a_runner_writes_the_stage_not_run():
    """The literal row listed `queued` `cancelled` with runner 0, the shape sample run
    46268829353 lists for a job cancelled before a runner took it, has ended. Mutation: read
    `status == "completed"` in `unexpanded` -> APP unresolved."""
    literal = {**job(SKIPPED_ROW, "cancelled"), "status": "queued", "runner_id": 0}
    rows, unresolved = _from_listing(
        {"L0-W1": BY_WAVE["L0-W1"]}, {"L0-W1": "cancelled"}, [OWN_L1, literal], "900"
    )
    assert (rows, unresolved) == ([row(APP, [2, 3])], [])


def test_a_cancel_right_after_the_release_writes_the_stage_not_run():
    """Sample run 46262231780, which pins the lane path `... / waves / lane <k> of <n> / L<i>-W<w>`
    the parametrized case above does not: the run was cancelled right after lane 0's first
    `entry` released L0-W0, and the cell matrix's literal row is listed `skipped` with no cell
    row. Mutation: require the literal row `cancelled` in `unexpanded` -> DNS unresolved."""
    stage = "apply / run / waves / lane 0 of 1 / L0-W0"
    own = job(f"{stage} / complete", None, jid=900)
    literal = job(stage + " / ${{ matrix.environment }} / ${{ matrix.stack }}", "skipped")
    rows, unresolved = _from_listing(
        {"L0-W0": BY_WAVE["L0-W0"]}, {"L0-W0": "cancelled"}, [own, literal], "900"
    )
    assert (rows, unresolved) == ([row(DNS, [1])], [])


@pytest.mark.parametrize(
    "listed",
    [
        pytest.param([OWN_L1], id="no-literal-row"),
        pytest.param(
            [
                OWN_L1,
                job(
                    "deploy / waves / L0-W0 / ${{ matrix.environment }} / ${{ matrix.stack }}",
                    "cancelled",
                ),
            ],
            id="another-level",
        ),
        pytest.param([OWN_L1, job(SKIPPED_ROW, None)], id="unconcluded-row"),
        pytest.param([OWN_L1, job(SKIPPED_ROW, "failure")], id="failed-row"),
        pytest.param(
            [OWN_L1, {**job(SKIPPED_ROW, "cancelled"), "status": "in_progress"}], id="unended-row"
        ),
        pytest.param([job(SKIPPED_ROW, "cancelled")], id="own-job-not-listed"),
        pytest.param(
            [{**OWN_L1, "run_attempt": 2}, job(SKIPPED_ROW, "cancelled")], id="another-attempt"
        ),
    ],
)
def test_a_missing_cell_of_a_cancelled_wave_that_may_have_started_is_unresolved(listed):
    """A wave cancelled after its matrix expanded may have applied the cell. Mutations: treat
    every `cancelled` wave as not run -> APP gets a `Not run` row; match the literal row under
    any level -> another-level gets a row; accept any completed row -> failed-row gets a row;
    accept any row -> unconcluded-row and failed-row get one; drop the `status` test in
    `unexpanded` -> unended-row gets one; match the literal row of any attempt ->
    another-attempt gets a row."""
    rows, unresolved = _from_listing(
        {"L0-W1": BY_WAVE["L0-W1"]}, {"L0-W1": "cancelled"}, listed, "900"
    )
    assert (rows, unresolved) == ([], ["dev-eu / stacks/app"])


@pytest.mark.parametrize("result", ["success", "failure", "", "weird"])
def test_a_missing_cell_of_a_wave_that_ran_is_unresolved_and_never_not_run(result):
    """A wave that ran lists every cell job, so a missing one is a lagging or lost listing; a
    `Not run` write would turn a completed `success` back to `queued`. Mutation: write `Not
    run` for any missing cell -> APP gets a row."""
    ok = cell("apply / run / waves / L0-W0 / dev-eu / stacks/dns", "success")
    rows, unresolved = _classify(ok, results={"L0-W0": "success", "L0-W1": result})
    assert (rows, unresolved) == ([row(DNS, [1], ok[0])], ["dev-eu / stacks/app"])


def test_a_cancelled_wave_keeps_its_listed_cells_rows():
    """Only cells with no job read the wave's result. Mutation: write `Not run` for every cell
    of a cancelled wave -> APP loses its `cancelled` row."""
    stopped = cell("apply / run / waves / L0-W0 / dev-eu / stacks/app", "cancelled", steps=REFUSED)
    rows, _ = _classify(stopped, {"L0-W1": BY_WAVE["L0-W1"]}, {"L0-W1": "cancelled"})
    assert rows == [row(APP, [2, 3], stopped[0])]


def test_a_stages_complete_reads_only_its_own_stages_cells():
    """A level's first stage snapshots every stage of the level, and stage L0-W0 listed APP.
    Mutation: read the cell rows of any stage of the level (`cell_rows_any_stage` over
    `stage_prefix`) -> APP takes L0-W0's `success`."""
    own = job("apply / run / waves / L0-W2 / complete", None, jid=905)
    by_wave = {"L0-W0": {DNS: [1]}, "L0-W2": {APP: [2, 3]}}
    jobs = [
        *cell("apply / run / waves / L0-W0 / dev-eu / stacks/dns", "success"),
        *cell("apply / run / waves / L0-W0 / dev-eu / stacks/app", "success"),
        job(
            "apply / run / waves / L0-W2 / ${{ matrix.environment }} / ${{ matrix.stack }}",
            "skipped",
        ),
    ]
    assert _classify(jobs, by_wave, {"L0-W2": "skipped"}, own=own) == ([row(APP, [2, 3])], [])


def _write(conclusion, *, url="https://u/job/9", job_id=9, ids=(5,), repo="acme/demo"):
    r = {"check": APP, "ids": list(ids), "conclusion": conclusion, "job_id": job_id, "url": url}
    return apply_complete.writes(r, repo)


@pytest.fixture
def annotations(monkeypatch):
    """`gh_json` for the annotation read: returns `notes["value"]`, raising it when it is an
    exception; each path is appended to `notes["calls"]`."""
    notes = {"value": [], "calls": []}

    def gh_json(path, run=None, *, retry=True):
        notes["calls"].append((path, retry))
        if isinstance(notes["value"], BaseException):
            raise notes["value"]
        return notes["value"]

    monkeypatch.setattr(apply_complete, "gh_json", gh_json)
    return notes


def test_success_completes_with_the_job_link_and_the_record_title():
    """Mutations: drop `details_url`; send a title string -> `title` is not None."""
    assert _write("success", ids=(5, 6)) == [
        {
            "id": 5,
            "body": {
                "status": "completed",
                "conclusion": "success",
                "details_url": "https://u/job/9",
            },
            "title": None,
        },
        {
            "id": 6,
            "body": {
                "status": "completed",
                "conclusion": "success",
                "details_url": "https://u/job/9",
            },
            "title": None,
        },
    ]


def test_failure_returns_to_queued_with_the_error_and_the_job_link(annotations):
    """Mutations: drop `details_url` from the failure body; read with retries -> `retry` True."""
    annotations["value"] = [
        {"annotation_level": "warning", "message": "deprecated"},
        {"annotation_level": "failure", "message": "Error: boom\nsecond line"},
    ]
    assert _write("failure") == [
        {
            "id": 5,
            "body": {"status": "queued", "details_url": "https://u/job/9"},
            "title": "Failed: Error: boom",
        }
    ]
    assert annotations["calls"] == [
        ("repos/acme/demo/check-runs/9/annotations?per_page=100", False)
    ]


@pytest.mark.parametrize(
    ("conclusion", "title"),
    [
        ("cancelled", "Cancelled"),
        ("skipped", "Not run"),
        (None, "Not run"),
        ("timed_out", "Not applied (timed_out)"),
        ("action_required", "Not applied (action_required)"),
        ("neutral", "Not applied (neutral)"),
        ("stale", "Not applied (stale)"),
        ("something-new", "Not applied (something-new)"),
    ],
)
def test_every_other_outcome_returns_to_queued_with_its_title(conclusion, title):
    """Never `success` and no job link. Mutations: map `cancelled` to `Not run`; map an unknown
    conclusion to success; map `timed_out` to `Not run`; add the job link to every write."""
    assert _write(conclusion) == [{"id": 5, "body": {"status": "queued"}, "title": title}]


@pytest.mark.parametrize(
    ("message", "title"),
    [
        ("Error: one\ntwo", "Failed: Error: one"),
        ("a\x1b[31mred\x00\x07b", "Failed: a[31mredb"),
        ("x" * 121, "Failed: " + "x" * 120),
        ("x" * 120, "Failed: " + "x" * 120),
        ("\n", "Failed"),
    ],
    ids=["newline", "control", "cap-121", "cap-120", "blank"],
)
def test_the_error_line_is_sanitised(annotations, message, title):
    """Mutations: keep control characters; cap at 121; take the whole message."""
    annotations["value"] = [{"annotation_level": "failure", "message": message}]
    assert apply_complete.error_line(9, "acme/demo") == title


RUNNER_LINE = "Process completed with exit code 1."


@pytest.mark.parametrize(
    ("messages", "title"),
    [
        (
            [RUNNER_LINE, "the step 'Release the stage' ended with 'failure'"],
            "Failed: the step 'Release the stage' ended with 'failure'",
        ),
        ([RUNNER_LINE], f"Failed: {RUNNER_LINE}"),
        (
            [f"tofu apply: {RUNNER_LINE} See the log", "later"],
            f"Failed: tofu apply: {RUNNER_LINE} See the log",
        ),
        ([f"{RUNNER_LINE} See the log", "later"], f"Failed: {RUNNER_LINE} See the log"),
    ],
    ids=["runner-line-first", "runner-line-alone", "phrase-inside", "phrase-at-start"],
)
def test_the_runners_own_exit_line_gives_way_to_the_scripts_error(annotations, messages, title):
    """GitHub lists the runner's exit line before the script's `::error::`. Mutations: take the
    first failure annotation; skip by substring; match only the start; drop the fallback."""
    annotations["value"] = [{"annotation_level": "failure", "message": m} for m in messages]
    assert apply_complete.error_line(9, "acme/demo") == title


def test_no_failure_annotation_titles_failed(annotations):
    """Mutation: take the first annotation of any level -> `Failed: deprecated`."""
    annotations["value"] = [{"annotation_level": "warning", "message": "deprecated"}]
    assert apply_complete.error_line(9, "acme/demo") == "Failed"


def test_a_failed_annotation_read_titles_failed(annotations, capsys):
    """The title only names the error, so the read degrades. Mutation: let the read's exit
    propagate -> SystemExit."""
    annotations["value"] = SystemExit("::error::command failed (1): gh api x\nHTTP 403")
    assert apply_complete.error_line(9, "acme/demo") == "Failed"
    assert capsys.readouterr().err == (
        "::warning::could not read the annotations of job 9: "
        "command failed (1): gh api x%0AHTTP 403\n"
    )


def test_a_job_id_that_is_not_an_integer_reads_nothing(annotations):
    """Mutation: drop the `isinstance` check -> a read with `None` in the path."""
    assert apply_complete.error_line(None, "acme/demo") == "Failed"
    assert annotations["calls"] == []


#: The run page of run 999 of acme/demo.
HELD_URL = "https://github.com/acme/demo/actions/runs/999"


@pytest.fixture
def run_env(monkeypatch):
    monkeypatch.setenv("GITHUB_SERVER_URL", "https://github.com")
    monkeypatch.setenv("GITHUB_REPOSITORY", "acme/demo")
    monkeypatch.setenv("GITHUB_RUN_ID", "999")


def test_a_held_row_holds_each_check_in_progress_linked_to_the_run_page(run_env):
    """Mutations: write `queued` -> the status differs; link the `save` job
    (`<run page>/job/<id>`) -> the link differs; drop the `held` key -> `patch-checks` drops
    the entry on a re-run."""
    held_body = {"status": "in_progress", "details_url": HELD_URL}
    assert apply_complete.writes(held(APP, [5, 6]), "acme/demo") == [
        {"id": 5, "body": held_body, "title": "State not confirmed", "held": True},
        {"id": 6, "body": held_body, "title": "State not confirmed", "held": True},
    ]


@pytest.mark.parametrize(
    ("link", "cause"),
    [(HELD_URL, ("live", "999")), (HELD_URL + "/job/12", ("unknown", "5"))],
    ids=["run-page", "job-page"],
)
def test_the_holder_reader_names_the_run_from_the_held_link(run_env, link, cause):
    """The apply and post-merge detects read the holding run from the link: the reader strips the
    run-page prefix and needs a run id, so a job link reads `unknown`. Pins the reader's parse of
    both links; the held write's link is pinned whole above. Mutation: link the `save` job -> the
    held write reads `unknown`."""
    entry = apply_complete.writes(held(APP, [5]), "acme/demo")[0]
    assert entry["body"]["details_url"] == HELD_URL
    check = {"id": 5, "details_url": link}
    assert post_merge_detect.ad.holder_state("acme/demo", {}, check, {"999": ("live", [])}) == cause


def test_merge_ranks_a_hold_below_a_success_and_above_any_other_row():
    """A success from any attempt wins; else a hold from any attempt, over an earlier or later
    failure and a later unresolved listing. Mutations: drop the held overlay -> APP takes the
    unresolved row (no write); overlay holds after successes -> DNS is held."""
    ok = job("apply / run / waves / L0-W0 / dev-eu / stacks/dns / apply", "success")
    failed = job("apply / run / waves / L0-W0 / dev-eu / stacks/app / apply", "failure")
    every = [
        row(APP, [2, 3], failed),
        held(APP, [2, 3]),
        row(DNS, [1], ok),
        row(APP, [2, 3], failed),
        held(DNS, [1]),
        {**row(APP, [2, 3]), "unresolved": True},
    ]
    assert apply_complete.merge(every) == [held(APP, [2, 3]), row(DNS, [1], ok)]


def test_merge_keeps_a_success_any_attempt_saw_and_otherwise_the_last_row_seen():
    """Replicas differ: a later listing can lose a row an earlier one saw. Mutations: the last
    row wins whatever its conclusion -> DNS reads `cancelled`; the first row wins -> APP keeps
    its failure; successes only (`out = {}`) -> APP and WEB have no row."""
    ok = job("apply / run / waves / L0-W0 / dev-eu / stacks/dns / apply", "success")
    failed = job("apply / run / waves / L0-W0 / dev-eu / stacks/app / apply", "failure")
    stopped = job("apply / run / waves / L0-W0 / dev-eu / stacks/app / apply", "cancelled")
    first = [row(DNS, [1], ok), row(APP, [2, 3], failed), row(WEB, [4], failed)]
    last = [row(DNS, [1], stopped), row(APP, [2, 3], stopped)]
    assert apply_complete.merge(first + last) == [
        row(APP, [2, 3], stopped),
        row(DNS, [1], ok),
        row(WEB, [4], failed),
    ]


_STOPPED = cell("deploy / waves / L1-W0 / dev-eu / stacks/app", "cancelled")
_LITERAL = [job(SKIPPED_ROW, "cancelled")]


@pytest.mark.parametrize(
    ("listings", "merged"),
    [
        pytest.param([_STOPPED[:1], _LITERAL], [], id="no-save-then-literal"),
        pytest.param([_LITERAL, _STOPPED[:1]], [], id="literal-then-no-save"),
        pytest.param(
            [_STOPPED[:1], _STOPPED, _LITERAL],
            [row(APP, [2, 3], _STOPPED[0])],
            id="resolved-then-literal",
        ),
        pytest.param([_LITERAL], [row(APP, [2, 3])], id="literal-only"),
    ],
)
def test_a_cell_any_listing_showed_is_never_written_not_run(listings, merged):
    """A wave cancelled while APP applied, read in several listings. Mutations: let the last row
    win -> no-save-then-literal and resolved-then-literal write `Not run`; drop every `Not run`
    row in `merge`, or read every missing cell as unresolved in `_decide` -> literal-only writes
    nothing."""
    every = []
    for listed in listings:
        every += _from_listing(
            {"L0-W1": BY_WAVE["L0-W1"]}, {"L0-W1": "cancelled"}, [OWN_L1, *listed], "900"
        )[0]
    assert apply_complete.merge(every) == merged


def test_merge_withholds_an_earlier_outcome_a_later_attempt_lists_unresolved():
    """Attempt 1 wrote APP `Not run`; a later attempt lists APP's job without a conclusion, so
    APP gets no write. A success still wins over a later unresolved row. Mutation: drop the
    `unresolved` filter -> APP's unresolved row is returned (a `Not run` write)."""
    ok = job("apply / run / waves / L0-W0 / dev-eu / stacks/dns / apply", "success")
    later = [{**row(APP, [2, 3]), "unresolved": True}, {**row(DNS, [1]), "unresolved": True}]
    assert apply_complete.merge([row(APP, [2, 3]), row(DNS, [1], ok), *later]) == [
        row(DNS, [1], ok)
    ]


def _run(by_wave, results, jobs):
    return subprocess.run(
        [sys.executable, str(SCRIPTS / "apply-complete")],
        input="\n".join(json.dumps(j) for j in jobs),
        env={
            **os.environ,
            "SHIPMATE_BY_WAVE_JSON": json.dumps(by_wave),
            "SHIPMATE_WAVE_RESULTS_JSON": json.dumps(results),
            "SHIPMATE_JOB_ID": "900",
            "SHIPMATE_EARLIER_ROWS": os.devnull,
        },
        capture_output=True,
        text=True,
    )


@pytest.mark.parametrize("results", ["", "[]", "{}"])
def test_main_refuses_wave_results_that_are_no_non_empty_object(results):
    """An empty `wave-results` would trace back, and `{}` would decide no cell and exit 0.
    Mutation: drop the check (a traceback for `""`, exit 0 for `[]` and `{}`)."""
    done = subprocess.run(
        [sys.executable, str(SCRIPTS / "apply-complete")],
        input=jsonl(OWN, *cell("apply / run / waves / L0-W0 / dev-eu / stacks/dns", "success")),
        env={
            **os.environ,
            "SHIPMATE_BY_WAVE_JSON": json.dumps(BY_WAVE),
            "SHIPMATE_WAVE_RESULTS_JSON": results,
            "SHIPMATE_JOB_ID": "900",
        },
        capture_output=True,
        text=True,
    )
    assert done.returncode == 1
    assert done.stdout == ""
    assert done.stderr == "::error::wave-results must be a non-empty JSON object of wave results\n"


def test_main_refuses_a_wave_results_key_the_snapshot_lacks():
    """Mutation: restore `by_wave.get(wave) or {}` without the refusal -- exit 0, red."""
    done = _run({"L0-W0": BY_WAVE["L0-W0"]}, {"L0-W1": "success"}, [OWN])
    assert (done.returncode, done.stdout) == (1, "")
    assert done.stderr == "::error::the stage snapshot holds no stage 'L0-W1'\n"


def test_main_exits_with_the_retry_code_and_names_the_unresolved_cells():
    """A missing cell of a wave that ran retries like a lagging one. Mutation: exit 0 when a
    cell is unresolved -> returncode 0."""
    done = _run(
        BY_WAVE, RAN, [OWN, *cell("apply / run / waves / L0-W0 / dev-eu / stacks/web", None, None)]
    )
    assert done.returncode == apply_complete.UNRESOLVED_EXIT
    assert done.stderr == (
        apply_complete.RETRY_PREFIX
        + "the jobs listing shows no conclusion for these cells of waves that ran: "
        + "dev-eu / stacks/app, dev-eu / stacks/dns, dev-eu / stacks/web\n"
    )
    assert [json.loads(line) for line in done.stdout.splitlines()] == [
        {**row(WEB, [4]), "unresolved": True}
    ]


def test_main_prints_the_rows_and_exits_zero_when_every_cell_resolved():
    dns, app = (
        cell("apply / run / waves / L0-W0 / dev-eu / stacks/dns", "success"),
        cell("apply / run / waves / L0-W0 / dev-eu / stacks/app", "failure"),
    )
    done = _run(BY_WAVE, {**RAN, "L0-W2": "skipped"}, [OWN, *dns, *app])
    assert (done.returncode, done.stderr) == (0, "")
    assert [json.loads(line) for line in done.stdout.splitlines()] == [
        row(DNS, [1], dns[0]),
        row(APP, [2, 3], app[0]),
        row(WEB, [4]),
    ]


def test_plan_mode_writes_the_merged_rows(tmp_path):
    """The last attempt's fetch failed, so it decided nothing; the earlier success and the
    earlier `Cancelled` are both written. Mutation: `merge` keeps successes only (`out = {}`)
    -> WEB gets no write."""
    ok = job("apply / run / waves / L0-W0 / dev-eu / stacks/dns / apply", "success", jid=11)
    stopped = job("apply / run / waves / L0-W0 / dev-eu / stacks/web / apply", "cancelled", jid=12)
    every = tmp_path / "all.jsonl"
    every.write_text(jsonl(row(DNS, [1], ok), row(WEB, [4], stopped)), encoding="utf-8")
    done = subprocess.run(
        [sys.executable, str(SCRIPTS / "apply-complete"), "plan", str(every)],
        env={**os.environ, "GITHUB_REPOSITORY": "acme/demo"},
        capture_output=True,
        text=True,
    )
    assert (done.returncode, done.stderr) == (0, "")
    assert [json.loads(line) for line in done.stdout.splitlines()] == [
        {
            "id": 1,
            "body": {"status": "completed", "conclusion": "success", "details_url": ok["html_url"]},
            "title": None,
        },
        {"id": 4, "body": {"status": "queued"}, "title": "Cancelled"},
    ]


def test_plan_mode_writes_a_hold_over_an_earlier_failure(tmp_path):
    """Mutation: drop the held overlay in `merge` -> APP is written `Failed`."""
    failed = {
        **job("apply / run / waves / L0-W0 / dev-eu / stacks/app / apply", "failure"),
        "id": "app",
    }
    every = tmp_path / "all.jsonl"
    every.write_text(jsonl(held(APP, [2]), row(APP, [2], failed)), encoding="utf-8")
    done = subprocess.run(
        [sys.executable, str(SCRIPTS / "apply-complete"), "plan", str(every)],
        env={
            **os.environ,
            "GITHUB_REPOSITORY": "acme/demo",
            "GITHUB_SERVER_URL": "https://github.com",
            "GITHUB_RUN_ID": "999",
        },
        capture_output=True,
        text=True,
    )
    assert (done.returncode, done.stderr) == (0, "")
    assert [json.loads(line) for line in done.stdout.splitlines()] == [
        {
            "id": 2,
            "body": {"status": "in_progress", "details_url": HELD_URL},
            "title": "State not confirmed",
            "held": True,
        }
    ]


@pytest.mark.parametrize(
    "argv",
    [
        ["plan"],
        ["ids", "a"],
        ["plan", "a", "b"],
        ["list", "a"],
        ["stranded"],
        ["own", "[1]"],
    ],
)
def test_a_wrong_argument_list_refuses(argv):
    """Mutation: drop the argument-count check -> `plan` with no files raises TypeError."""
    with pytest.raises(SystemExit) as exc:
        apply_complete.main(argv)
    assert str(exc.value) == (
        "::error::usage: apply-complete [list | plan <rows> | stranded <reasons> | "
        "own <by_wave> <stack> <env> <job id>]"
    )


#: `apply-complete list`'s one gh call, whole, as the script names it and as `gh` receives it.
_LIST = [
    "api",
    "--paginate",
    "--jq",
    ".jobs[]",
    "repos/acme/demo/actions/runs/999/jobs?filter=all&per_page=100",
]
LIST_ARGV = [*_LIST, *API_VERSION_ARGS]
LIST_CMD = (
    "command failed (1): gh api --paginate --jq .jobs[] "
    "repos/acme/demo/actions/runs/999/jobs?filter=all&per_page=100"
)


class _JobsRun:
    """`run` double for `list_jobs`: records each argv with its timeout and answers one job."""

    def __init__(self):
        self.calls = []

    def __call__(self, args, secrets=(), stdin=None, *, env=None, timeout=None):
        self.calls.append((args, timeout))
        return '{"id": 1}\n'


def test_list_jobs_bounds_the_listing_per_page(monkeypatch, capsys):
    """The listing takes `run`'s paginated bound, 91 pages at 10 s past the 120 s base: 1,030 s.
    The stub tests below run in a subprocess and cannot see the timeout. Mutations: pass
    `timeout=220` (the double reads 220); bound `--paginate` by `_MAX_PAGES` in `gh_timeout` (it
    reads 220)."""
    monkeypatch.setenv("GITHUB_REPOSITORY", "acme/demo")
    monkeypatch.setenv("GITHUB_RUN_ID", "999")
    double = _JobsRun()
    monkeypatch.setattr(apply_complete, "run", double)
    apply_complete.list_jobs()
    argv = ["gh", *_LIST]
    assert double.calls == [(argv, None)]
    assert _shipmate.gh_timeout(argv) == 1030
    assert capsys.readouterr().out == '{"id": 1}\n'


def test_list_jobs_exits_unresolved_on_a_timed_out_listing(monkeypatch, capsys):
    """A killed listing is transient: the action's re-read loop asks again. Mutation: refuse
    every failure in `list_jobs` (`if True:` for `if not is_transient(exc):`) -- exit 1."""
    monkeypatch.setenv("GITHUB_REPOSITORY", "acme/demo")
    monkeypatch.setenv("GITHUB_RUN_ID", "999")
    cause = "gh did not answer within 1030 s: gh api x"

    def hang(args, **_):
        raise _shipmate.GhTimeout(cause)

    monkeypatch.setattr(apply_complete, "run", hang)
    with pytest.raises(SystemExit) as exc:
        apply_complete.list_jobs()
    assert (exc.value.code, capsys.readouterr().err.splitlines()[-1]) == (
        apply_complete.UNRESOLVED_EXIT,
        "retry: " + cause,
    )


def _list(tmp_path, **gh):
    env = {**os.environ, "GITHUB_REPOSITORY": "acme/demo", "GITHUB_RUN_ID": "999"}
    body = f'python3 "{(SCRIPTS / "apply-complete").as_posix()}" list'
    return run_with_gh_recorder(tmp_path, body, env, **gh)


@bash_only
def test_list_prints_the_listing_unchanged_from_one_gh_call(tmp_path):
    """Mutations: add `filter=latest` to the path; call through `gh_json`."""
    listing = jsonl(
        job("apply / run / waves / L0-W0 / dev-eu / dns / apply", "success", jid=1),
        job("apply / run / waves / L0-W0 / dev-eu / app / apply", None, jid=2),
    )
    proc, calls = _list(tmp_path, listing=listing)
    assert (proc.returncode, proc.stdout, proc.stderr) == (0, listing, "")
    assert calls == [LIST_ARGV]


@bash_only
def test_list_does_not_validate_the_jobs(tmp_path):
    """The classifier reads what the listing holds, as the `jq` call did. Mutation: validate
    the jobs as `listed_jobs` does (exit 75 on a job with no `name` or `status`)."""
    listing = '{"id": 1}\n{"name": "apply / run / waves / L0-W0 / dev-eu / dns / apply"}\n'
    proc, _ = _list(tmp_path, listing=listing)
    assert (proc.returncode, proc.stdout) == (0, listing)


@bash_only
def test_a_failed_list_prints_its_cause_once_escaped_and_retries(tmp_path):
    """gh's stderr can hold lines that would start workflow commands, broken by any line end
    `splitlines` knows; the cause prints as one escaped `::error::` and one `retry: ` line on
    one line, raw lines nowhere. Mutations: print `e.code` raw; exit 1; drop the `retry: ` line;
    pass the cause to `print_annotated` unjoined (two annotations); join `one_line` on CR and LF
    only (two annotations)."""
    stderr = "::error::boom\r\n::warning::careful 100%0A\nHTTP 502\u2028::error::sep"
    proc, calls = _list(tmp_path, listing="", list_rc=1, list_stderr=stderr)
    cause = f"{LIST_CMD} | ::error::boom | ::warning::careful 100%0A | HTTP 502 | ::error::sep"
    escaped = cause.replace("%", "%25")
    assert (proc.returncode, proc.stdout) == (apply_complete.UNRESOLVED_EXIT, "")
    assert proc.stderr == f"::error::{escaped}\n{apply_complete.RETRY_PREFIX}{cause}\n"
    assert calls == [LIST_ARGV]


@bash_only
def test_a_permanent_list_failure_refuses_at_once(tmp_path):
    """A 403 or a 404 is no lag: asking again only spends the retry budget. Mutation: exit 75
    for every failure -> exit 75 and a `retry: ` line."""
    proc, calls = _list(tmp_path, listing="", list_rc=1, list_stderr="gh: Not Found (HTTP 404)")
    assert (proc.returncode, proc.stdout) == (1, "")
    assert proc.stderr == f"::error::{LIST_CMD} | gh: Not Found (HTTP 404)\n"
    assert calls == [LIST_ARGV]


@bash_only
def test_an_empty_list_retries(tmp_path):
    """Mutation: exit 0 on an empty listing."""
    proc, _ = _list(tmp_path, listing="")
    assert (proc.returncode, proc.stdout) == (apply_complete.UNRESOLVED_EXIT, "")
    assert proc.stderr == (
        "retry: the run jobs listing came back empty; cannot tell which wave cells succeeded\n"
    )


LISTING_STEP = "List run jobs and decide each apply check's write"


def _loop_body():
    return _step(LISTING_STEP)["run"]


def _fail_body():
    return _step("Fail over any cell the jobs listing never resolved")["run"]


def _case_arms(body):
    """The `case "$rc"` arms of the retry loop, as pattern -> body text."""
    arms = {}
    for line in body.splitlines():
        stripped = line.strip()
        pat, sep, rest = stripped.partition(")")
        if sep and rest.rstrip().endswith(";;"):
            arms[pat] = rest.rstrip()[:-2].strip()
    return arms


def test_the_retry_arm_sleeps_and_only_the_fallthrough_arm_leaves_the_loop():
    # Pinning the digits alone is satisfiable by swapping the two arms' bodies, which turns
    # "ask me again" into an instant apply-halting failure.
    arms = _case_arms(_loop_body())
    retry = arms[f"{apply_complete.UNRESOLVED_EXIT}"]
    assert "sleep" in retry
    assert "exit" not in retry and "break" not in retry
    assert "exit" in arms["*"]
    assert "break" in arms["0"] and "sleep" not in arms["0"]


def test_diagnostics_are_echoed_after_the_retry_loop():
    # Inside the loop it would repeat the same warning once per attempt, and the file is
    # rewritten every attempt, so only the last one describes the outcome.
    lines = [ln.strip() for ln in _loop_body().splitlines()]
    done = max(i for i, ln in enumerate(lines) if ln == "done")
    echo = max(i for i, ln in enumerate(lines) if 'diagnostics.txt" >&2' in ln)
    assert echo > done


# `sleep` is a bash function, which bash resolves before PATH, so it only records its argument.
# `python3` is `write_python3_shim`'s, wrapped to log each script and subcommand it runs, so the
# real scripts decide every cell and their `gh` calls reach `GH_STUB`.

SLEEP_STUB = 'sleep() { echo "$1" >> "$SLEEPS"; }\n'

#: A bash `gh`: a `--paginate` listing serves `$FIXTURES/<n>.jsonl` on its nth call, the last
#: fixture after that; one starting `FAIL` prints the rest and `$FAKE_LIST_STDERR` and exits 1.
#: Any other call is recorded in `$CALLS` and answers an `in_progress` check.
GH_STUB = r"""
if [ "$2" = --paginate ]; then
  n=$(( $(cat "$ATTEMPT") + 1 ))
  printf '%s' "$n" > "$ATTEMPT"
  f="$FIXTURES/$n.jsonl"
  [ -f "$f" ] || f="$FIXTURES/$LAST_FIXTURE.jsonl"
  if [ "$(head -n 1 "$f")" = FAIL ]; then
    tail -n +2 "$f"
    printf '%s' "${FAKE_LIST_STDERR:-}" >&2
    exit 1
  fi
  cat "$f"
  exit 0
fi
printf '%s\n' "$@" -- >> "$CALLS"
echo '{"status": "in_progress"}'
"""

HARNESS_BY_WAVE = {
    "L0-W0": {"shipmate / apply / dev-eu / dns": [11], "shipmate / apply / dev-eu / app": [22]},
    "L0-W1": {"shipmate / apply / dev-eu / web": [33]},
}
HARNESS_RAN = {"L0-W0": "success", "L0-W1": "success"}


def _bin(tmp_path, list_rc=None):
    """`bin/` with the python3 shim, `GH_STUB` and a `python3` that logs `<script> <subcommand>`
    (`stdin` for none) to `script-calls`; with `list_rc`, `apply-complete list` exits it."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    write_python3_shim(bin_dir)
    write_stub(bin_dir, "gh", GH_STUB)
    if list_rc is not None:
        fail_script(bin_dir, "apply-complete", list_rc, "listing broke", subcommand="list")
    (bin_dir / "python3").rename(bin_dir / "python3-logged")
    log = (tmp_path / "script-calls").as_posix()
    write_stub(
        bin_dir,
        "python3",
        f'printf \'%s %s\\n\' "${{1##*/}}" "${{2:-stdin}}" >> "{log}"\n'
        f'exec "{(bin_dir / "python3-logged").as_posix()}" "$@"',
    )
    return bin_dir


def _script_calls(tmp_path):
    path = tmp_path / "script-calls"
    return path.read_text(encoding="utf-8").splitlines() if path.exists() else []


def _select(
    tmp_path, listings, results=None, *, list_stderr="HTTP 502", list_rc=None, extra_env=None
):
    """Execute the selection step with `listings[n]` served on attempt n; return the process,
    the `{id: entry}` write plan, the attempt count and the env.

    A listing is a jsonl string, ``""`` for an empty one, or ``None`` for a fetch that writes
    one row and then fails with `list_stderr`. The last entry is served for every further
    attempt. With `list_rc`, `apply-complete list` exits it instead.
    """
    fixtures = tmp_path / "fixtures"
    fixtures.mkdir()
    for i, listing in enumerate(listings, 1):
        (fixtures / f"{i}.jsonl").write_text(
            "FAIL\n" + _all_success("dns") if listing is None else listing,
            encoding="utf-8",
            newline="\n",
        )
    runner_temp = tmp_path / "runner"
    runner_temp.mkdir()
    (tmp_path / "attempt").write_text("0", encoding="utf-8")
    bin_dir = _bin(tmp_path, list_rc)
    env = {
        **os.environ,
        "PATH": f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}",
        "GH_TOKEN": "x",
        "GITHUB_REPOSITORY": "acme/demo",
        "GITHUB_RUN_ID": "999",
        "GITHUB_ACTION_PATH": str(ENGINE / "actions" / "apply-complete").replace("\\", "/"),
        "RUNNER_TEMP": str(runner_temp).replace("\\", "/"),
        "SHIPMATE_BY_WAVE_JSON": json.dumps(HARNESS_BY_WAVE),
        "SHIPMATE_WAVE_RESULTS_JSON": json.dumps(results or HARNESS_RAN),
        "SHIPMATE_JOB_ID": "900",
        "FIXTURES": str(fixtures).replace("\\", "/"),
        "LAST_FIXTURE": str(len(listings)),
        "ATTEMPT": str(tmp_path / "attempt").replace("\\", "/"),
        "SLEEPS": str(tmp_path / "sleeps").replace("\\", "/"),
        "CALLS": (tmp_path / "gh-calls").as_posix(),
        "FAKE_LIST_STDERR": list_stderr,
        "SHIPMATE_ENTRY_PHASE": "",
        "SHIPMATE_REPAIR": "false",
        **(extra_env or {}),
    }
    proc = run_step(tmp_path, SLEEP_STUB + _loop_body(), env, timeout=120)
    writes_path = runner_temp / "writes.jsonl"
    lines = writes_path.read_text(encoding="utf-8").splitlines() if writes_path.exists() else []
    plan = {e["id"]: e for e in map(json.loads, lines)}
    attempts = int((tmp_path / "attempt").read_text(encoding="utf-8"))
    return proc, plan, attempts, env


def _listing(*jobs):
    """A listing of this completion job, `OWN`, and `jobs`."""
    return jsonl(OWN, *jobs)


def _all_success(*cells):
    return _listing(
        *(j for c in cells for j in cell(f"apply / run / waves / L0-W0 / dev-eu / {c}", "success"))
    )


def _outcomes(plan):
    return {
        cid: e["body"]["status"] if e["title"] is None else e["title"] for cid, e in plan.items()
    }


ALL_DONE = {11: "completed", 22: "completed", 33: "completed"}


@bash_only
def test_the_listing_is_refetched_on_every_attempt(tmp_path):
    # The property that makes this a retry at all: hoisting the fetch above the `for` re-reads
    # one frozen snapshot on every attempt and sleeps the whole budget over it.
    lagging = _listing(
        *cell("apply / run / waves / L0-W0 / dev-eu / dns", "success"),
        *cell("apply / run / waves / L0-W0 / dev-eu / app", "success"),
        *cell("apply / run / waves / L0-W0 / dev-eu / web", None, None),
    )
    proc, plan, attempts, _ = _select(
        tmp_path, [lagging, lagging, _all_success("dns", "app", "web")]
    )
    assert proc.returncode == 0, proc.stderr
    assert attempts == 3
    assert _outcomes(plan) == ALL_DONE


@bash_only
def test_an_empty_listing_is_retried_rather_than_failed_on_the_first_attempt(tmp_path):
    proc, plan, attempts, _ = _select(tmp_path, ["", "", _all_success("dns", "app", "web")])
    assert proc.returncode == 0, proc.stderr
    assert attempts == 3
    assert _outcomes(plan) == ALL_DONE


@bash_only
def test_a_failed_fetch_never_feeds_its_half_written_file_to_the_selection(tmp_path):
    # A truncated listing is never read: the cells it holds would be written from it.
    proc, plan, attempts, _ = _select(tmp_path, [None, _all_success("dns", "app", "web")])
    assert proc.returncode == 0, proc.stderr
    assert attempts == 2
    assert _outcomes(plan) == ALL_DONE


@bash_only
def test_a_listing_matching_no_cell_at_all_is_retried_and_writes_nothing_meanwhile(tmp_path):
    # Cells of waves that ran with no job retry through the loop rather than around it.
    proc, plan, attempts, _ = _select(
        tmp_path, [_all_success("rogue"), _all_success("dns", "app", "web")]
    )
    assert proc.returncode == 0, proc.stderr
    assert attempts == 2
    assert _outcomes(plan) == ALL_DONE


@bash_only
def test_a_success_seen_by_one_attempt_survives_a_staler_later_listing(tmp_path):
    """Replicas differ, so a later read can be missing a row an earlier one had. A later read
    may add a completion; it may never revoke one. Mutation: feed `plan` the last attempt's
    `attempt-rows.jsonl` -> dns and app get no write."""
    first = _listing(
        *cell("apply / run / waves / L0-W0 / dev-eu / dns", "success"),
        *cell("apply / run / waves / L0-W0 / dev-eu / app", "success"),
        *cell("apply / run / waves / L0-W0 / dev-eu / web", None, None),
    )
    staler = _all_success("web")  # dns and app have vanished from this replica.
    proc, plan, _, _ = _select(tmp_path, [first, staler])
    assert proc.returncode == 0, proc.stderr
    assert _outcomes(plan) == ALL_DONE


@bash_only
@pytest.mark.parametrize("result", ["skipped", "cancelled"])
def test_a_wave_that_did_not_run_writes_not_run_at_once(tmp_path, result):
    """A failed release, or a cancel between the release and the wave, lists no cell job, only
    the wave's literal row under this job's level. Mutation: treat a `skipped` or `cancelled`
    wave as one that ran -> 14 attempts and no write."""
    skipped = _listing(job(SKIPPED_L0, result))
    proc, plan, attempts, _ = _select(
        tmp_path, [skipped], results={"L0-W0": result, "L0-W1": "skipped"}
    )
    assert (proc.returncode, attempts) == (0, 1), proc.stderr
    assert _outcomes(plan) == {11: "Not run", 22: "Not run", 33: "Not run"}


@bash_only
def test_a_failure_one_attempt_saw_survives_later_empty_listings(tmp_path):
    """Attempt 1 lists app `failure` and web lagging; every later attempt's listing comes back
    empty, so the retries run out. App still gets its `Failed` write. (A job id that is not an
    integer keeps the annotation read out of the step.) Mutation: the step feeds `plan` only
    the last attempt's `attempt-rows.jsonl` -> app gets no write."""
    app = cell("apply / run / waves / L0-W0 / dev-eu / app", "failure")
    first = _listing(
        *cell("apply / run / waves / L0-W0 / dev-eu / dns", "success"),
        {**app[0], "id": "app"},
        app[1],
        *cell("apply / run / waves / L0-W0 / dev-eu / web", None, None),
    )
    proc, plan, attempts, _ = _select(tmp_path, [first, ""])
    assert (proc.returncode, attempts) == (0, 14), proc.stderr
    assert _outcomes(plan) == {11: "completed", 22: "Failed"}


@bash_only
def test_exhaustion_keeps_the_decided_writes_and_then_fails_naming_only_the_stranded(tmp_path):
    """One cell resolves, one of a wave that ran is missing from the listing, one never
    resolves. The decided write must still reach the write step; the other two get no write,
    since a missing cell of a wave that ran may already be completed, and both are named in
    the `::error::`. Mutation: write `Not run` for a missing cell whatever its wave's result
    -> app gets a write.

    The waits back off from 2 s to a 110 s total, and the last attempt does not sleep.
    Mutations: the first delay 2 -> 10; one later delay 10 -> 20; the last attempt sleeps
    (`set -u` aborts on the missing delay); `attempts` drops its `+ 1`."""
    lagging = _listing(
        *cell("apply / run / waves / L0-W0 / dev-eu / dns", "success"),
        *cell("apply / run / waves / L0-W0 / dev-eu / web", None, None),
    )
    proc, plan, attempts, env = _select(tmp_path, [lagging])
    assert proc.returncode == 0, proc.stderr
    assert attempts == 14
    sleeps = (tmp_path / "sleeps").read_text(encoding="utf-8").splitlines()
    assert sleeps == ["2", "3", "5", "10", "10", "10", "10", "10", "10", "10", "10", "10", "10"]
    assert _outcomes(plan) == {11: "completed"}

    fail = run_step(tmp_path, _fail_body(), env, timeout=120)
    assert fail.returncode == 1
    assert fail.stderr == (
        "::error::the retries were exhausted and these apply checks are left pending: the jobs "
        "listing shows no conclusion for these cells of waves that ran: dev-eu / app, "
        "dev-eu / web\n"
    )


_UNSAVED = _listing(cell("apply / run / waves / L0-W0 / dev-eu / dns", "cancelled")[0])
_UNEXPANDED = _listing(job(SKIPPED_L0, "cancelled"))
_ENDED = _listing(*cell("apply / run / waves / L0-W0 / dev-eu / dns", "cancelled", "failure"))
_SIBLING = _listing(*cell("apply / run / waves / L0-W0 / dev-eu / app", "cancelled", steps=REFUSED))
_FAILED = cell("apply / run / waves / L0-W0 / dev-eu / dns", "failure")


@bash_only
@pytest.mark.parametrize(
    ("listings", "attempts", "outcomes", "refusal"),
    [
        pytest.param(
            [_UNSAVED, _UNEXPANDED],
            14,
            {},
            "::error::the retries were exhausted and these apply checks are left pending: the jobs "
            "listing shows no conclusion for these cells of waves that ran: dev-eu / dns\n",
            id="never-listed-again",
        ),
        pytest.param(
            [_UNSAVED, _UNEXPANDED, _ENDED],
            3,
            {11: apply_complete.ag.HELD_TITLE},
            "",
            id="listed-again",
        ),
    ],
)
def test_a_cell_only_an_earlier_listing_showed_is_retried_and_then_named(
    tmp_path, listings, attempts, outcomes, refusal
):
    """A listing that shows only the literal row decides the cell `Not run`, but an earlier one
    showed its job. Mutations: exit 0 on the literal-only listing -> both cases stop at attempt 2;
    leave the cell out of the `retry: ` line -> never-listed-again does not name it."""
    proc, plan, tried, env = _select(
        tmp_path,
        listings,
        {"L0-W0": "cancelled"},
        extra_env={
            "GITHUB_SERVER_URL": "https://github.com",
            "SHIPMATE_BY_WAVE_JSON": json.dumps(
                {"L0-W0": {"shipmate / apply / dev-eu / dns": [11]}}
            ),
        },
    )
    assert (proc.returncode, tried, _outcomes(plan)) == (0, attempts, outcomes), proc.stderr
    fail = run_step(tmp_path, _fail_body(), env, timeout=120)
    assert (fail.returncode, fail.stderr) == (1 if refusal else 0, refusal)


@bash_only
def test_a_cell_missing_beside_a_listed_sibling_is_retried_and_then_named(tmp_path):
    """Listing 1 shows app and omits dns; every later one shows only the literal row. Mutation:
    give the missing cell no row -> the loop stops at attempt 2 and dns gets a `Not run` write."""
    proc, plan, tried, env = _select(
        tmp_path,
        [_SIBLING, _UNEXPANDED],
        {"L0-W0": "cancelled"},
    )
    assert (proc.returncode, tried, _outcomes(plan)) == (0, 14, {22: "Cancelled"}), proc.stderr
    fail = run_step(tmp_path, _fail_body(), env, timeout=120)
    assert (fail.returncode, fail.stderr) == (
        1,
        (
            "::error::the retries were exhausted and these apply checks are left pending: the jobs "
            "listing shows no conclusion for these cells of waves that ran: dev-eu / dns\n"
        ),
    )


@bash_only
def test_a_listing_that_lost_this_job_holds_no_cell(tmp_path):
    """Listing 1 lacks the `complete` job and the failed apply's `save`; listing 2 has both.
    Mutation: decide listing 1 -> dns is held, and the hold outranks the `Failed` of listing 2."""
    failed = [{**_FAILED[0], "id": "dns"}, _FAILED[1]]
    proc, plan, tried, _ = _select(
        tmp_path,
        [jsonl(failed[0]), _listing(*failed)],
        {"L0-W0": "failure"},
        extra_env={
            "GITHUB_SERVER_URL": "https://github.com",
            "SHIPMATE_BY_WAVE_JSON": json.dumps(
                {"L0-W0": {"shipmate / apply / dev-eu / dns": [11]}}
            ),
        },
    )
    assert (proc.returncode, tried, _outcomes(plan)) == (0, 2, {11: "Failed"}), proc.stderr


@bash_only
def test_a_fully_resolved_run_leaves_nothing_for_the_stranded_step_to_fail_on(tmp_path):
    proc, plan, _, env = _select(tmp_path, [_all_success("dns", "app", "web")])
    assert proc.returncode == 0, proc.stderr
    assert _outcomes(plan) == ALL_DONE
    assert run_step(tmp_path, _fail_body(), env, timeout=120).returncode == 0


def _write_body():
    return _step("Write the apply checks")["run"]


@bash_only
def test_a_listing_failing_after_one_resolved_cell_writes_it_and_fails_naming_the_cause(tmp_path):
    """Attempt 1 resolves dns and leaves the rest; every later listing fails. The decided write
    still lands, the diagnostics log line shows gh's text as gh wrote it, and the final refusal
    names the listing's cause escaped, so the runner decodes gh's literal `%0A` back to itself,
    not to a line break. Mutations: `|| true` on the `list` call (the classifier's retry line
    replaces the cause); drop the `cat` of `attempt-rows.jsonl` into `rows.jsonl` (no write); no
    escaping in the fail-over step (`%0A`); escape the cause in `list`'s `retry: ` line instead
    (the log line shows `%250A`)."""
    first = _listing(
        *cell("apply / run / waves / L0-W0 / dev-eu / dns", "success"),
        *cell("apply / run / waves / L0-W0 / dev-eu / web", None, None),
    )
    proc, plan, attempts, env = _select(tmp_path, [first, None], list_stderr="HTTP 502 a%0Ab")
    assert (proc.returncode, attempts) == (0, 14), proc.stderr
    assert _outcomes(plan) == {11: "completed"}
    cause = f"{LIST_CMD} | HTTP 502 a%0Ab"
    assert f"{apply_complete.RETRY_PREFIX}{cause}" in proc.stderr.splitlines()
    stranded = tmp_path / "runner" / "stranded.txt"
    assert stranded.read_text(encoding="utf-8") == cause + "\n"

    env = {**env, "GITHUB_RUN_ATTEMPT": "1"}
    write = run_step(tmp_path, _write_body(), env, timeout=120)
    assert write.returncode == 0, write.stderr
    patched = [c[3] for c in read_calls(tmp_path / "gh-calls") if "PATCH" in c]
    assert patched == ["repos/acme/demo/check-runs/11"]

    fail = run_step(tmp_path, _fail_body(), env, timeout=120)
    assert fail.returncode == 1
    assert fail.stderr == (
        "::error::the retries were exhausted and these apply checks are left pending: "
        f"{cause.replace('%', '%25')}\n"
    )


@bash_only
def test_the_fail_over_escapes_a_stranded_cell_name(tmp_path):
    """The classifier's `retry: ` line names cells raw; a stack path holding `%0A` stays itself
    in the refusal, and a CR or LF in the reasons becomes a ` | ` separator. Mutations: skip
    `one_line` (the line ends print as `%0D` and `%0A`); bypass `command_data` in
    `print_annotated` (`%0A`); print the refusal to stdout instead of raising it."""
    runner_temp = tmp_path / "runner"
    runner_temp.mkdir()
    (runner_temp / "stranded.txt").write_bytes(
        b"the jobs listing shows no conclusion for these cells of waves that ran: "
        b"stacks/a%0Ab\r / dev-eu\nthe other\n"
    )
    bin_dir = _bin(tmp_path)
    env = {
        **os.environ,
        "PATH": f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}",
        "RUNNER_TEMP": runner_temp.as_posix(),
        "GITHUB_ACTION_PATH": (ENGINE / "actions" / "apply-complete").as_posix(),
    }
    fail = run_step(tmp_path, _fail_body(), env, timeout=120)
    assert (fail.returncode, fail.stdout) == (1, "")
    assert fail.stderr == (
        "::error::the retries were exhausted and these apply checks are left pending: the jobs "
        "listing shows no conclusion for these cells of waves that ran: stacks/a%250Ab |  / "
        "dev-eu | the other\n"
    )


@bash_only
def test_a_permanent_list_failure_ends_the_loop_without_sleeping(tmp_path):
    """The real `list` exits 1 on a 404, and the loop passes it on. Mutation: `list` exits 75
    for every failure -> 14 attempts."""
    proc, plan, attempts, _ = _select(tmp_path, [None], list_stderr="gh: Not Found (HTTP 404)")
    assert (proc.returncode, attempts, plan) == (1, 1, {})
    assert not (tmp_path / "sleeps").exists()


@bash_only
def test_any_other_list_exit_propagates_at_once(tmp_path):
    """Mutation: treat every non-zero `list` exit as 75 (14 attempts)."""
    proc, plan, _, _ = _select(tmp_path, [_all_success("dns", "app", "web")], list_rc=3)
    assert proc.returncode == 3
    assert plan == {}
    assert _script_calls(tmp_path) == ["apply-complete list"]


@bash_only
def test_the_classifier_runs_only_on_a_listing_that_came_back(tmp_path):
    """An empty and a failed listing are not classified. Mutation: run the classifier after
    every `list`."""
    proc, plan, attempts, _ = _select(tmp_path, ["", None, _all_success("dns", "app", "web")])
    assert (proc.returncode, attempts) == (0, 3), proc.stderr
    assert _outcomes(plan) == ALL_DONE
    assert _script_calls(tmp_path) == [
        "apply-complete list",
        "apply-complete list",
        "apply-complete list",
        "apply-complete stdin",
        "apply-complete plan",
    ]


@bash_only
@pytest.mark.parametrize(
    ("phase", "outcomes"),
    [
        ("releasing", {11: "Not run", 22: "Not run", 33: "Not run"}),
        ("", {11: "Not run", 22: "Not run", 33: "Not run"}),
        ("refused", {}),
    ],
)
def test_a_stage_refused_before_its_release_writes_nothing(tmp_path, phase, outcomes):
    """A release whose PATCH failed partway skips the cells, and `complete` returns the stage to
    `queued`. A refusal before the release flipped nothing, and a write would retitle checks
    that may carry another run's title. Mutation: drop the `phase` test in `main` -> refused
    writes `Not run`."""
    skipped = _listing(job(SKIPPED_L0, "skipped"))
    proc, plan, attempts, _ = _select(
        tmp_path,
        [skipped],
        results={"L0-W0": "skipped", "L0-W1": "skipped"},
        extra_env={"SHIPMATE_ENTRY_PHASE": phase},
    )
    assert (proc.returncode, attempts) == (0, 1), proc.stderr
    assert _outcomes(plan) == outcomes


def _step(name):
    return next(s for s in action_steps("apply-complete") if s.get("name") == name)


def test_the_steps_are_exactly_these():
    """Mutations: restore the revert step -> the list gains it; re-add the `pr-number` input ->
    the inputs gain it; move the mint before the listing, or the fail-over before `Write the
    apply checks` -> the order changes."""
    assert sorted(action_yaml("apply-complete")["inputs"]) == [
        "app-id",
        "by-wave",
        "job-id",
        "phase",
        "private-key",
        "repair",
        "wave-results",
    ]
    assert [s.get("name") for s in action_steps("apply-complete")] == [
        "Verify the App key arrived",
        "List run jobs and decide each apply check's write",
        "Mint App installation token",
        "Write the apply checks",
        "Fail over any cell the jobs listing never resolved",
    ]


def test_no_step_carries_an_if():
    """A failed listing ends the job before the mint, and a missing key already fails at
    verify-app-key. Mutation: restore the mint's `always()`."""
    assert [s.get("if") for s in action_steps("apply-complete")] == [None] * 5


def test_the_write_token_writes_checks_and_nothing_more():
    """Mutations: re-add `permission-pull-requests: read`; grant checks `read`."""
    assert _step("Mint App installation token")["with"] == {
        "client-id": "${{ inputs.app-id }}",
        "private-key": "${{ inputs.private-key }}",
        "permission-checks": "write",
    }


def test_the_write_step_env_is_whole():
    """Mutations: drop `SHIPMATE_REPAIR`; write with the job token."""
    assert _step("Write the apply checks")["env"] == {
        "GH_TOKEN": "${{ steps.token.outputs.token }}",
        "SHIPMATE_REPAIR": "${{ inputs.repair }}",
    }


def test_the_repair_input_has_no_default():
    """GHA does not enforce `required` on a composite input, so an omitted `repair` arrives
    empty and refuses. Mutation: add `default: "false"` -> the input differs."""
    assert action_yaml("apply-complete")["inputs"]["repair"] == {
        "description": (
            "`true` when a cell's `save` could not write its check, or when the stage's `entry` "
            "job left no `phase` and did not end `failure`: write only the stage's checks still "
            "`in_progress` under this run, continue past a failed write and fail at the end. "
            "`false` writes as before. Any other value, empty included, refuses before any read."
        ),
        "required": True,
    }


def _run_action_step(tmp_path, name, *, plan, **gh):
    """Run step `name` with a recording gh; `plan` is the write plan in writes.jsonl."""
    runner_temp = tmp_path / "runner"
    runner_temp.mkdir()
    (runner_temp / "writes.jsonl").write_text(jsonl(*plan), encoding="utf-8")
    env = {
        **os.environ,
        "GH_TOKEN": "x",
        "GITHUB_REPOSITORY": "acme/demo",
        "GITHUB_RUN_ATTEMPT": "1",
        "GITHUB_ACTION_PATH": (ENGINE / "actions" / "apply-complete").as_posix(),
        "RUNNER_TEMP": runner_temp.as_posix(),
    }
    proc, calls = run_with_gh_recorder(tmp_path, _step(name)["run"], env, **gh)
    return proc, [c[3] for c in calls], runner_temp


@bash_only
def test_the_write_step_writes_the_plan(tmp_path):
    """The bodies are pinned in-process by `test_patch_checks.py`; this pins the step's input
    to writes.jsonl. Mutation: feed `rows.jsonl` instead -> no write."""
    plan = [
        {"id": 1, "body": {"status": "completed", "conclusion": "success"}},
        {"id": 2, "body": {"status": "queued"}},
    ]
    proc, patched, _ = _run_action_step(tmp_path, "Write the apply checks", plan=plan)
    assert proc.returncode == 0, proc.stderr
    assert patched == ["repos/acme/demo/check-runs/1", "repos/acme/demo/check-runs/2"]


@bash_only
@pytest.mark.parametrize("repair", ["", "yes", "true\n::error::x"])
def test_the_listing_step_refuses_an_invalid_repair_flag_before_listing(tmp_path, repair):
    """The value never reaches the log: it is an input, and a raw echo could start a workflow
    command. Mutations: move the check below the retry loop -> attempts above 0; echo the value
    to stderr -> stderr differs; echo it to stdout -> stdout not empty."""
    proc, plan, attempts, _ = _select(
        tmp_path, [_all_success("dns", "app", "web")], extra_env={"SHIPMATE_REPAIR": repair}
    )
    assert (proc.returncode, attempts, plan) == (1, 0, {})
    assert (proc.stdout, proc.stderr) == ("", "::error::the repair input must be true or false\n")


#: A bash `gh`: every call is recorded in `$CALLS`; a PATCH answers `{}`, a read of
#: `check-runs/<id>` answers `$CHECKS/<id>.json`.
CHECKS_STUB = r"""
printf '%s\n' "$@" -- >> "$CALLS"
if [ "$2" = -X ]; then echo '{}'; exit 0; fi
cat "$CHECKS/${2##*/}.json"
"""


def _declared_env(name, context):
    """Step `name`'s `env:` with each `${{ <expr> }}` value looked up in `context`."""
    return {
        k: context[v.removeprefix("${{ ").removesuffix(" }}")]
        for k, v in _step(name)["env"].items()
    }


@bash_only
def test_the_write_step_repairs_only_this_runs_open_checks(tmp_path):
    """The step's own `env:` carries the flag. Mutation: drop `SHIPMATE_REPAIR` from the write
    step -> 1 is written too."""
    run_url = "https://github.com/acme/demo/actions/runs/77"
    checks = tmp_path / "checks"
    checks.mkdir()
    for cid, status in ((1, "completed"), (2, "in_progress")):
        (checks / f"{cid}.json").write_text(
            json.dumps({"status": status, "details_url": run_url}), encoding="utf-8"
        )
    runner_temp = tmp_path / "runner"
    runner_temp.mkdir()
    success = {"status": "completed", "conclusion": "success"}
    (runner_temp / "writes.jsonl").write_text(
        jsonl({"id": 1, "body": success}, {"id": 2, "body": success}), encoding="utf-8"
    )
    inputs = {"inputs.repair": "true"}
    host = {k: v for k, v in os.environ.items() if not k.startswith("SHIPMATE_")}
    env = {
        **host,
        **_declared_env("Write the apply checks", {**inputs, "steps.token.outputs.token": "x"}),
        "GITHUB_REPOSITORY": "acme/demo",
        "GITHUB_SERVER_URL": "https://github.com",
        "GITHUB_RUN_ID": "77",
        "GITHUB_RUN_ATTEMPT": "1",
        "GITHUB_ACTION_PATH": (ENGINE / "actions" / "apply-complete").as_posix(),
        "RUNNER_TEMP": runner_temp.as_posix(),
    }
    proc, calls = _run_with_gh(
        tmp_path, _write_body(), env, CHECKS_STUB, {"CHECKS": checks.as_posix()}
    )
    assert proc.returncode == 0, proc.stderr
    assert [c[3] for c in calls if "PATCH" in c] == ["repos/acme/demo/check-runs/2"]


def test_the_listing_step_reads_this_job_and_the_wave_results():
    """Mutations: drop `SHIPMATE_JOB_ID`; map `SHIPMATE_WAVE_RESULTS_JSON` to `by-wave`; drop
    `SHIPMATE_ENTRY_PHASE`; add `SHIPMATE_MODE: ${{ inputs.mode }}`; drop `SHIPMATE_REPAIR`."""
    assert _step("List run jobs and decide each apply check's write")["env"] == {
        "GH_TOKEN": "${{ github.token }}",
        "SHIPMATE_BY_WAVE_JSON": "${{ inputs.by-wave }}",
        "SHIPMATE_WAVE_RESULTS_JSON": "${{ inputs.wave-results }}",
        "SHIPMATE_JOB_ID": "${{ inputs.job-id }}",
        "SHIPMATE_ENTRY_PHASE": "${{ inputs.phase }}",
        "SHIPMATE_REPAIR": "${{ inputs.repair }}",
    }


def test_a_cancelled_wave_with_a_listed_cell_started_so_its_missing_sibling_is_unresolved():
    """A wave whose matrix expanded lists all its cells at once; the level's literal row is
    L0-W2's, which never expanded. Mutation: drop the expanded-sibling condition -> L0-W1's
    missing cell gets a `Not run` row."""
    by_wave = {
        "L0-W1": {APP: [2, 3], "shipmate / apply / dev-eu / stacks/api": [5]},
        "L0-W2": BY_WAVE["L0-W2"],
    }
    listed, saved = cell("deploy / waves / L1-W0 / dev-eu / stacks/api", "cancelled")
    rows, unresolved = _from_listing(
        by_wave,
        {"L0-W1": "cancelled", "L0-W2": "cancelled"},
        [OWN_L1, listed, saved, job(SKIPPED_ROW, "cancelled")],
        "900",
    )
    assert (rows, unresolved) == (
        [
            row("shipmate / apply / dev-eu / stacks/api", [5], listed),
            {**row(APP, [2, 3]), "unresolved": True, "unlisted": True},
            row(WEB, [4]),
        ],
        ["dev-eu / stacks/app"],
    )


@pytest.mark.parametrize("result", ["failure", "skipped"])
@pytest.mark.parametrize(
    "listed",
    [
        cell("deploy / waves / L1-W0 / dev-eu / stacks/app", "failure"),
        cell("deploy / waves / L1-W0 / dev-eu / stacks/app", "failure")[:1],
    ],
    ids=["save", "no-save"],
)
def test_a_listing_without_this_job_decides_no_cell(listed, result):
    """It names no stage, so no lagging row of the cell is told from an unsaved one. Mutations:
    drop the empty-`level` branch of `classify` -> no-save is held and a skipped wave's saved cell
    reads `Not run`; give the cells a row there."""
    by_wave = {"L0-W1": BY_WAVE["L0-W1"]}
    assert _from_listing(by_wave, {"L0-W1": result}, listed, "900") == ([], ["dev-eu / stacks/app"])


def test_an_unlisted_cell_beside_a_listed_sibling_outranks_not_run_only():
    """The sibling proves the matrix expanded. APP then keeps the outcome an earlier or a later
    listing decided. Mutations: rank the row below `Not run`; rank it as a listed job's row."""
    unlisted = {**row(APP, [2, 3]), "unresolved": True, "unlisted": True}
    failed = row(APP, [2, 3], job("a / L0-W0 / dev-eu / stacks/app / apply", "failure"))
    merge = apply_complete.merge
    assert merge([unlisted, row(APP, [2, 3])]) == merge([row(APP, [2, 3]), unlisted]) == []
    assert merge([failed, unlisted]) == merge([unlisted, failed]) == [failed]


_APP = {
    "app-id": "${{ vars.SHIPMATE_APP_ID }}",
    "private-key": "${{ secrets.SHIPMATE_APP_PRIVATE_KEY }}",
}

#: `stage.yml`'s whole `complete` job, hand-written. It writes nothing after a refusal before the
#: release (`phase` `refused`), and otherwise runs on any failure or cancel of either `entry` job or
#: the cells, or when a cell's `save` could not write its check.
#: A lost `entry` runner leaves no `by_wave`: it then re-snapshots this stage alone, counted, and
#: accepts a cell whose `save` completed its check.
STAGE_COMPLETE = {
    "needs": ["entry", "entry-beside", "cell"],
    "if": (
        "${{ always() && (needs.entry.outputs.phase || needs.entry-beside.outputs.phase) "
        "!= 'refused' && "
        "(cancelled() || needs.entry.result == 'failure' || needs.entry.result == 'cancelled' || "
        "needs.entry-beside.result == 'failure' || needs.entry-beside.result == 'cancelled' || "
        "needs.cell.result == 'failure' || needs.cell.result == 'cancelled' || "
        "needs.cell.outputs.unwritten == 'shipmate-check-write-failed') }}"
    ),
    "runs-on": "ubuntu-slim",
    "permissions": {"actions": "read", "checks": "read"},
    "environment": ENGINE_ENVIRONMENT,
    "steps": [
        {
            "id": "resnap",
            "if": (
                "${{ (needs.entry.outputs.by_wave || needs.entry-beside.outputs.by_wave) == '' }}"
            ),
            "uses": "$/actions/apply-snapshot",
            "with": {
                "head-sha": "${{ inputs.head_sha }}",
                "waves-json": "${{ inputs.level_projection }}",
                "key": "${{ inputs.key }}",
                "stage": "${{ inputs.key }}",
                "mode": "recover",
                **_APP,
            },
        },
        {
            "uses": "$/actions/apply-complete",
            "with": {
                "by-wave": (
                    "${{ needs.entry.outputs.by_wave || needs.entry-beside.outputs.by_wave || "
                    "steps.resnap.outputs.by_wave }}"
                ),
                "wave-results": '{"${{ inputs.key }}": "${{ needs.cell.result }}"}',
                "phase": ("${{ needs.entry.outputs.phase || needs.entry-beside.outputs.phase }}"),
                "job-id": "${{ job.check_run_id }}",
                "repair": (
                    "${{ needs.cell.outputs.unwritten == 'shipmate-check-write-failed' || "
                    "(needs.entry.outputs.phase || needs.entry-beside.outputs.phase) == '' && "
                    "needs.entry.result != 'failure' && needs.entry-beside.result != 'failure' }}"
                ),
                **_APP,
            },
        },
    ],
}


def test_a_stages_complete_job_writes_its_own_stage_from_its_cells_result():
    """Mutations: drop any one clause from `if:`; drop `entry-beside` from `needs`; drop
    `mode: recover` from `resnap`; drop `key` from `resnap`; drop `stage` from it;
    replace `key` with `waves-json: ${{ toJSON(fromJSON(inputs.level_projection)[inputs.key]) }}`;
    `wave-results` keyed `L0-W0`; drop `phase`; `continue-on-error: true` on the job; prefix
    `by-wave` with `inputs.by_wave ||`; drop `needs.entry-beside.outputs.by_wave ||` from it; drop
    `repair`; key `repair` on `needs.cell.result == 'success'`; compare `unwritten` `!= ''`; drop
    the `unwritten` arm from `repair`; compare it there `!= ''`; drop `checks: read` from
    `permissions`."""
    assert workflow_jobs("stage.yml")["complete"] == STAGE_COMPLETE


@pytest.mark.parametrize("ran", ["entry", "entry-beside"])
@pytest.mark.parametrize(
    ("result", "phase", "cell", "changed", "expected"),
    [
        pytest.param("failure", "refused", "skipped", {}, (False, False), id="refused"),
        pytest.param("failure", "refused", "failure", {}, (False, False), id="refused-early"),
        pytest.param(
            "cancelled",
            "refused",
            "skipped",
            {"cancelled()": True},
            (False, False),
            id="refused-cancel",
        ),
        pytest.param("success", "releasing", "success", {}, (False, False), id="green"),
        pytest.param("success", "releasing", "failure", {}, (True, False), id="cell-failed"),
        pytest.param("success", "releasing", "cancelled", {}, (True, False), id="cell-cancelled"),
        pytest.param(
            "success", "releasing", "skipped", {"cancelled()": True}, (True, False), id="run-cancel"
        ),
        pytest.param(
            "success",
            "releasing",
            "success",
            {"needs.cell.outputs.unwritten": "shipmate-check-write-failed"},
            (True, True),
            id="unwritten",
        ),
        pytest.param("failure", "releasing", "skipped", {}, (True, False), id="release-failed"),
        pytest.param(
            "cancelled", "releasing", "skipped", {}, (True, False), id="release-cancelled"
        ),
        pytest.param("failure", "", "skipped", {}, (True, False), id="failed-without-phase"),
        pytest.param("cancelled", "", "skipped", {}, (True, True), id="lost"),
        pytest.param("cancelled", "", "success", {}, (True, True), id="lost-after-the-release"),
        pytest.param(
            "skipped", "", "skipped", {"cancelled()": True}, (True, True), id="never-started"
        ),
        pytest.param("skipped", "", "skipped", {}, (False, True), id="neither-ran"),
    ],
)
def test_complete_runs_and_repairs_by_the_entry_job_that_ran(
    ran, result, phase, cell, changed, expected
):
    """`(runs, repairs)`, the other `entry` job skipped with empty outputs. An `entry` that lost
    its runner ends `cancelled` with none of its outputs (testbed run 52977397406).

    Mutations: read only `needs.entry` in the phase, or in the results -- entry-beside cases red;
    restore the clause that skips a `cancelled` job without a phase -- lost red; drop the empty
    phase from `repair` -- lost and never-started red; drop
    `needs.entry-beside.result != 'failure'` from it -- failed-without-phase red;
    let `cancelled()` pass a refused stage -- refused-cancel red; run on an empty phase alone --
    neither-ran red."""
    ctx = {"cancelled()": False, "needs.cell.result": cell, "needs.cell.outputs.unwritten": ""}
    for job in ("entry", "entry-beside"):
        ctx[f"needs.{job}.result"] = result if job == ran else "skipped"
        ctx[f"needs.{job}.outputs.phase"] = phase if job == ran else ""
    ctx.update(changed)
    complete = workflow_jobs("stage.yml")["complete"]
    (repair,) = [s["with"]["repair"] for s in complete["steps"] if "repair" in s["with"]]
    assert (evaluate(complete["if"], ctx), evaluate(repair, ctx)) == expected


def test_only_complete_snapshots_in_recover():
    """Every `apply-snapshot` step of the workflows with its `mode` (None: `before`). Mutations:
    `mode: recover` on `entry`'s or `save`'s step -- a completed check no longer refuses there;
    drop it from `complete`."""
    found = {
        (path.name, job_id): step["with"].get("mode")
        for path in sorted(WORKFLOWS.glob("*.yml"))
        for job_id, job in workflow_jobs(path).items()
        for step in job.get("steps") or []
        if step.get("uses") == "$/actions/apply-snapshot"
    }
    assert found == {
        ("apply-run.yml", "lock"): None,
        ("stage.yml", "entry"): None,
        ("stage.yml", "entry-beside"): None,
        ("stage.yml", "complete"): "recover",
        ("cell.yml", "save"): "applied",
    }
