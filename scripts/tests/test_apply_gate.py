import io
import json

import pytest
from _detect_fixtures import (
    AUTOPLAN_CREATED,
    autoplans_read,
    deferred_auto_failed_jobs,
    deferred_in_progress_jobs,
    listed_autoplan,
)
from _loader import FIXTURES, jobs_text, load_script, setup_cancelled_job

ag = load_script("apply-gate")


def _run(name, status, conclusion, started_at="2026-07-18T10:00:00Z", run_id=1):
    return {
        "name": name,
        "status": status,
        "conclusion": conclusion,
        "started_at": started_at,
        "id": run_id,
    }


_EU = "shipmate / apply / dev-eu / stacks/app"
_US = "shipmate / apply / dev-us / stacks/app"


def test_the_cell_names_are_these_whole_values():
    """Mutations: `APPLY_PREFIX = "apply / "`; `check_name` returns `<stack> / <env>`;
    `parse_check_name` returns `(env, stack)`, keeps the `shipmate / apply / ` prefix or splits on
    the last ` / ` (a stack holding ` / ` then misparses); `plan_check_name` drops `CALLER_PREFIX`;
    a step name or the held title changes."""
    assert ag.check_name("stacks/app", "dev-eu") == "shipmate / apply / dev-eu / stacks/app"
    assert ag.parse_check_name("shipmate / apply / dev-eu / stacks/app") == ("stacks/app", "dev-eu")
    assert ag.parse_check_name("shipmate / apply / dev / stacks/a / x") == ("stacks/a / x", "dev")
    assert ag.plan_check_name("stacks/app", "dev-eu") == "shipmate / plan / dev-eu / stacks/app"
    assert (ag.PRE_APPLY_STEP, ag.APPLY_STEP, ag.STATE_STEP, ag.HELD_TITLE) == (
        "Pre-apply check",
        "Apply the cell",
        "Confirm the cell's state",
        "State not confirmed",
    )


def test_a_check_of_the_old_name_is_not_read():
    """Mutations: `parse_check_name` also accepts the `apply / ` prefix; `latest_by_name` also
    accepts it."""
    old = "apply / dev-eu / stacks/a"
    assert ag.parse_check_name(old) is None
    assert ag.latest_by_name([_run(old, "queued", None)]) == {}


@pytest.mark.parametrize(
    "name",
    [
        "shipmate / apply / stacks/app / dev-eu",
        "shipmate / plan / dev-eu / stacks/app",
        "shipmate / apply / dev-eu",
        "shipmate / apply / dev-eu / ",
        "shipmate / apply / Dev / stacks/app",
        "dev-eu / stacks/app",
        "",
    ],
)
def test_a_name_outside_the_grammar_parses_to_none(name):
    """A stack-first name, a plan check name, a name without a stack, an environment outside
    the charset, a name without the prefix and the empty string each parse to None.
    Mutations: read the name stack first when the first segment is no environment name; drop
    the `is_env_name` check; drop the prefix check; drop the empty-stack check."""
    assert ag.parse_check_name(name) is None


def test_a_one_segment_stack_parses_env_first():
    """A one-segment stack parses like any other. A stack-first one-segment name, `shipmate / apply
    / dns / dev-us`, parses the same way, as stack `dev-us` in environment `dns`: shape cannot tell
    the two orders apart. Mutation: reject a stack without `/`."""
    assert ag.parse_check_name("shipmate / apply / dev-us / dns") == ("dns", "dev-us")


@pytest.mark.parametrize(
    ("job_name", "stack", "env", "expected"),
    [
        ("L0-W0 / dev-eu / stacks/app / apply", "stacks/app", "dev-eu", "apply"),
        (
            "apply / run / waves / L2-W10 / dev-eu / stacks/app / save",
            "stacks/app",
            "dev-eu",
            "save",
        ),
        ("deploy / waves / L0-W3 / dev-eu / stacks/app / apply", "stacks/app", "dev-eu", "apply"),
        (
            "apply / run / waves / lane 1 of 2 / L0-W3 / dev-eu / stacks/app / save",
            "stacks/app",
            "dev-eu",
            "save",
        ),
        ("apply / run / detect", "detect", "run", None),
        ("L0-W0 / dev-eu / stacks/app / apply", "stacks/app", "eu", None),
        ("dev-eu / stacks/app / apply", "stacks/app", "dev-eu", None),
        ("L0-W0 / dev-eu / stacks/app", "stacks/app", "dev-eu", None),
        ("L0-W0 / dev-eu / stacks/app / plan", "stacks/app", "dev-eu", None),
        ("L0-W0 / dev-eu / stacks/app / apply / x", "stacks/app", "dev-eu", None),
        ("apply / run / L0 / dev-eu / stacks/app / apply", "stacks/app", "dev-eu", None),
        ("apply / run / waves / W0 / dev-eu / stacks/app / apply", "stacks/app", "dev-eu", None),
        ("apply / run / waves / L0-W / dev-eu / stacks/app / apply", "stacks/app", "dev-eu", None),
    ],
)
def test_cell_part_reads_these_literal_names(job_name, stack, env, expected):
    """The old `L<n>` shape, `W0` and `L0-W` are no stage. Mutations: drop `STAGE` from the
    pattern; loosen `STAGE` to `L[0-9]+`; `search` for `fullmatch`; accept any last segment
    as the part."""
    assert ag.cell_part(job_name, stack, env) == expected


_LEVELED = [
    {"id": 1, "name": "apply / run / waves / L0-W0 / dev-eu / stacks/app / apply"},
    {"id": 2, "name": "apply / run / waves / L0-W0 / dev-eu / stacks/app / save"},
    {"id": 3, "name": "apply / run / waves / L1-W0 / complete"},
    {"id": 4, "name": "apply / run / waves / L1-W0 / dev-eu / stacks/app / apply"},
    {"id": 5, "name": "apply / run / waves / L0-W0 / dev-us / stacks/app / save"},
]


def test_level_of_reads_a_cell_row_and_a_row_directly_under_the_level():
    """Mutation: `level_of` cuts only the last segment, so a cell row's level reads
    `<level> / <env> / <stack>`."""
    assert ag.level_of(_LEVELED, 2) == "apply / run / waves / L0-W0"
    assert ag.level_of(_LEVELED, 3) == "apply / run / waves / L1-W0"
    assert ag.level_of(_LEVELED, 99) == ""


@pytest.mark.parametrize(
    ("name", "level", "prefix"),
    [
        (
            "apply / run / waves / L0-W2 / dev-eu / stacks/app / apply",
            "apply / run / waves / L0-W2",
            "apply / run / waves",
        ),
        (
            "deploy / waves / L1-W0 / dev-eu / app / save",
            "deploy / waves / L1-W0",
            "deploy / waves",
        ),
        (
            "apply / run / waves / L0-W2 / entry",
            "apply / run / waves / L0-W2",
            "apply / run / waves",
        ),
        (
            "L3-W1 / run / waves / L0-W2 / dev-eu / app / apply",
            "L3-W1 / run / waves / L0-W2",
            "L3-W1 / run / waves",
        ),
        (
            "L3-W1 / run / waves / L0-W2 / entry",
            "L3-W1 / run / waves / L0-W2",
            "L3-W1 / run / waves",
        ),
        (
            "apply / run / waves / lane 1 of 2 / L0-W2 / dev-eu / app / apply",
            "apply / run / waves / lane 1 of 2 / L0-W2",
            "apply / run / waves / lane 1 of 2",
        ),
        ("apply / run / L0 / dev-eu / stacks/app / apply", "", ""),
        ("apply / run / L1 / complete", "", ""),
        (
            "shipmate / apply / run / waves / lane 0 of 1 / L0-W2 / dev-eu / app / apply",
            "shipmate / apply / run / waves / lane 0 of 1 / L0-W2",
            "shipmate / apply / run / waves / lane 0 of 1",
        ),
        (
            "shipmate / deploy / waves / lane 0 of 1 / L1-W0 / entry",
            "shipmate / deploy / waves / lane 0 of 1 / L1-W0",
            "shipmate / deploy / waves / lane 0 of 1",
        ),
    ],
)
def test_level_of_and_stage_prefix_read_the_stage_from_the_jobs_suffix(name, level, prefix):
    """A cell, an `entry` of either caller, a caller named like a stage, the old `L<n>` shape,
    which reads no stage, and the entry job's `apply` call and the previous engine's `deploy` call,
    a prefix the readers accept. Mutations: `level_of`
    scans for the first stage-shaped segment -- the `L3-W1` caller reads as the stage;
    `stage_prefix` returns `level` whole."""
    jobs = [{"id": 1, "name": name}]
    assert (ag.level_of(jobs, 1), ag.stage_prefix(ag.level_of(jobs, 1))) == (level, prefix)


def test_cell_rows_are_the_rows_of_one_level_by_part():
    """Mutations: `cell_rows` drops the level from the name; a row of another env counts."""
    assert ag.cell_rows(_LEVELED, "apply / run / waves / L0-W0", "stacks/app", "dev-eu") == {
        "apply": [_LEVELED[0]],
        "save": [_LEVELED[1]],
    }
    assert ag.cell_rows(_LEVELED, "", "stacks/app", "dev-eu") == {"apply": [], "save": []}


_MOVED = [
    {
        "id": 1,
        "run_attempt": 1,
        "name": "apply / run / waves / lane 1 of 2 / L0-W1 / eu / app / apply",
    },
    {
        "id": 2,
        "run_attempt": 1,
        "name": "apply / run / waves / lane 1 of 2 / L0-W1 / eu / app / save",
    },
    {
        "id": 3,
        "run_attempt": 2,
        "name": "apply / run / waves / lane 0 of 1 / L0-W2 / eu / app / apply",
    },
    {
        "id": 4,
        "run_attempt": 2,
        "name": "apply / run / waves / lane 0 of 1 / L0-W2 / dev-eu / app / save",
    },
    {
        "id": 5,
        "run_attempt": 2,
        "name": "other / run / waves / lane 0 of 1 / L0-W2 / eu / app / save",
    },
    {"id": 6, "run_attempt": 1, "name": "apply / run / L0 / eu / app / save"},
    {
        "id": 7,
        "run_attempt": 1,
        "name": "apply / run / waves / lanes 0 of 1 / L0-W1 / eu / app / save",
    },
    {
        "id": 8,
        "run_attempt": 1,
        "name": "apply / run / waves / lane x of 1 / L0-W1 / eu / app / save",
    },
    {"id": 9, "run_attempt": 1, "name": "apply / run / waves / lane 0 / L0-W1 / eu / app / save"},
]


def test_cell_rows_any_stage_finds_a_cell_that_moved_lane_and_stage_between_attempts():
    """Attempt 1 ran the cell in lane 1 of 2, `L0-W1`; attempt 2, this job's, in lane 0 of 1,
    `L0-W2`. Env `dev-eu`'s row, another caller's row, an old `L<n>` row and the lane segments
    `lanes 0 of 1`, `lane x of 1` and `lane 0` are not the cell's. Mutations: keep the lane in
    the prefix -- attempt 1's rows drop; match the lane segment as `[^/]+` -- rows 7, 8 and 9
    count; drop the ` / ` boundary before the env -- the `dev-eu` row counts."""
    assert ag.cell_rows_any_stage(_MOVED, "apply / run / waves / lane 0 of 1", "app", "eu") == {
        "apply": [_MOVED[0], _MOVED[2]],
        "save": [_MOVED[1]],
    }


@pytest.mark.parametrize(
    "prefix", ["", "apply / run / waves", "lane 0 of 1", "apply / run / waves / lane 0"]
)
def test_cell_rows_any_stage_refuses_a_prefix_that_ends_in_no_lane(prefix):
    """No rows would read as no earlier attempt, and the apply would go ahead. Mutation: return
    empty rows instead of raising -- red."""
    with pytest.raises(ValueError) as exc:
        ag.cell_rows_any_stage(_MOVED, prefix, "app", "eu")
    assert str(exc.value) == f"the stage path {prefix!r} does not end in a lane"


def test_held_names_are_the_newest_in_progress_runs_titled_held():
    """Mutations: `held_names` reads the oldest run of a name; it ignores the status; it reads
    the title from the top level."""
    held = {"output": {"title": "State not confirmed"}}
    runs = [
        {**_run(_EU, "in_progress", None, run_id=1), **held},
        {**_run(_US, "in_progress", None, run_id=2), **held},
        _run(_US, "completed", "success", run_id=3),
        {**_run("shipmate / apply / dev-eu / stacks/db", "completed", "failure", run_id=4), **held},
        {
            **_run("shipmate / apply / dev-eu / stacks/net", "in_progress", None, run_id=5),
            "output": None,
        },
    ]
    assert ag.held_names(runs) == {_EU}


# Rows copied from jobs?filter=all listings of runs 44161778000 (applied, save failed, failed
# save re-run) and 44164180908 (cancelled while pending), names re-keyed to the cell grammar.
_APPLY = "apply / run / waves / L0-W0 / dev-eu / stacks/app / apply"
_SAVE = "apply / run / waves / L0-W0 / dev-eu / stacks/app / save"
_PROBE_STEP = (
    'Run echo "PROBE {} start $(date -u +%FT%T.%3NZ) group=$GROUP attempt=$GITHUB_RUN_ATTEMPT"'
)


def _step(name, conclusion):
    return {"name": name, "status": "completed", "conclusion": conclusion}


_RR_APPLY_1 = {
    "id": 134317220991,
    "run_attempt": 1,
    "name": _APPLY,
    "status": "completed",
    "conclusion": "success",
    "started_at": "2026-11-17T19:44:19Z",
    "steps": [
        _step("Set up job", "success"),
        _step(_PROBE_STEP.format("apply"), "success"),
        _step("Complete job", "success"),
    ],
}
_RR_SAVE_1 = {
    "id": 134317522397,
    "run_attempt": 1,
    "name": _SAVE,
    "status": "completed",
    "conclusion": "failure",
    "started_at": "2026-11-17T19:44:46Z",
    "steps": [
        _step("Set up job", "success"),
        _step(_PROBE_STEP.format("saver"), "failure"),
        _step("Run actions/cache/save@55cc8345863c7cc4c66a329aec7e433d2d1c52a9", "skipped"),
        _step("Complete job", "success"),
    ],
}
_RR_APPLY_2 = {
    "id": 134320891783,
    "run_attempt": 2,
    "name": _APPLY,
    "status": "completed",
    "conclusion": "success",
    "started_at": "2026-11-17T19:44:19Z",
    "steps": [],
}
_RR_SAVE_2 = {
    "id": 134322335889,
    "run_attempt": 2,
    "name": _SAVE,
    "status": "completed",
    "conclusion": "failure",
    "started_at": "2026-11-17T19:52:28Z",
    "steps": [
        _step("Set up job", "success"),
        _step(_PROBE_STEP.format("saver"), "failure"),
        _step("Run actions/cache/save@55cc8345863c7cc4c66a329aec7e433d2d1c52a9", "skipped"),
        _step("Complete job", "success"),
    ],
}
_PENDING_CANCEL = {
    "id": 134326095848,
    "run_attempt": 1,
    "name": _APPLY,
    "status": "completed",
    "conclusion": "cancelled",
    "started_at": "2026-11-17T19:58:24Z",
    "steps": [],
    "runner_id": 0,
}
_RR = [_RR_APPLY_1, _RR_SAVE_1, _RR_APPLY_2, _RR_SAVE_2]


def test_a_carried_row_is_a_copy_of_an_earlier_attempts_row():
    """Mutations: `is_carried` matches on the name alone; it matches a later attempt's row."""
    assert ag.is_carried(_RR_APPLY_2, _RR)
    assert not ag.is_carried(_RR_APPLY_1, _RR)
    assert not ag.is_carried({**_RR_APPLY_2, "started_at": "2026-11-17T19:52:18Z"}, _RR)


def test_a_later_attempts_successful_save_credits_the_earlier_attempt():
    """Mutation: `saved` reads only the attempt's own `save` row."""
    credited = [*_RR[:3], {**_RR_SAVE_2, "conclusion": "success"}]
    assert ag.attempts(credited, "stacks/app", "dev-eu") == {
        1: {"applied": True, "saved": True},
        2: {"applied": False, "saved": True},
    }
    assert ag.unsaved(credited, "stacks/app", "dev-eu") == []


def test_a_later_attempts_failed_save_leaves_the_earlier_attempt_unsaved():
    """A carried `apply` row is attempt 1's apply, not attempt 2's. Mutations: count a carried
    row as an apply of its re-run attempt; `unsaved` counts `before` itself."""
    assert ag.attempts(_RR, "stacks/app", "dev-eu") == {
        1: {"applied": True, "saved": False},
        2: {"applied": False, "saved": False},
    }
    assert ag.unsaved(_RR, "stacks/app", "dev-eu") == [1]
    assert ag.unsaved(_RR, "stacks/app", "dev-eu", before=1) == []
    assert ag.unsaved(_RR, "stacks/us", "dev-eu") == []


def test_steps_free_apply_rows_read_by_whether_an_earlier_row_explains_them():
    """A row cancelled while pending reads not applied; a steps-free row an earlier same-name
    row does not explain reads unknown, and an unknown apply with no save is unsaved. Mutation:
    read every `steps: []` row as not applied."""
    assert ag.attempts([_PENDING_CANCEL], "stacks/app", "dev-eu") == {
        1: {"applied": False, "saved": None}
    }
    assert ag.unsaved([_PENDING_CANCEL], "stacks/app", "dev-eu") == []
    unexplained = {**_RR_APPLY_2, "started_at": "2026-11-17T19:52:18Z"}
    assert ag.attempts([_RR_APPLY_1, unexplained], "stacks/app", "dev-eu") == {
        1: {"applied": True, "saved": None},
        2: {"applied": None, "saved": None},
    }
    assert ag.unsaved([_RR_APPLY_1, unexplained], "stacks/app", "dev-eu") == [1, 2]


_NO_RUNNER = object()


@pytest.mark.parametrize(
    ("status", "conclusion", "runner", "applied"),
    [
        ("completed", "cancelled", 0, False),
        ("completed", "skipped", 0, False),
        ("completed", "failure", 0, False),
        ("completed", "success", 0, None),
        ("completed", "cancelled", None, False),
        ("completed", "failure", None, False),
        ("completed", "cancelled", 7, None),
        ("completed", "failure", 7, None),
        ("completed", "cancelled", _NO_RUNNER, None),
        ("completed", "failure", _NO_RUNNER, None),
        ("waiting", "cancelled", 0, False),
        ("queued", "cancelled", 0, False),
        ("queued", "cancelled", None, False),
        ("queued", "failure", None, False),
        ("waiting", "skipped", 0, False),
        ("waiting", "timed_out", 0, False),
        ("completed", "timed_out", 0, False),
        ("waiting", "timed_out", 7, None),
        ("queued", "cancelled", 123, None),
        ("waiting", "cancelled", 123, None),
        ("queued", "cancelled", _NO_RUNNER, None),
        ("queued", "success", None, None),
        ("pending", "cancelled", 0, None),
        ("requested", "cancelled", 0, None),
        ("in_progress", "cancelled", 1000029338, None),
        ("in_progress", "cancelled", 0, None),
        ("in_progress", "cancelled", None, None),
        ("queued", None, 0, None),
        ("waiting", None, 0, None),
        ("in_progress", None, 1, None),
    ],
)
def test_a_steps_free_row_with_no_earlier_row_reads_not_applied_only_once_it_ended(
    status, conclusion, runner, applied
):
    """`waiting` and `queued` `cancelled` with runner 0 are s0's `apply`, and `completed`
    `cancelled` with runner 0 l0's, in sample runs 46253526552 and 46268829353, cancelled before
    a runner picked them up; the same runs list null on the jobs no runner ran. `failure` and
    `skipped` with no runner (a group conflict, a rejected `<env>-apply` deployment), `pending`
    and `requested` are unprobed. A positive or missing runner may have applied. Mutations: read
    the conclusion only under `completed` or `waiting` -> queued-cancelled reads None; drop the
    runner test from `_applied` -> the completed rows with runner 7 and missing read False;
    replace the key-present test with `job.get("runner_id") in (0, None)` -> the missing-runner
    rows read False; accept a positive runner -> the
    runner-7 and runner-123 rows read False; also read it for a runnerless `in_progress` -> the
    in_progress rows with runner 0 and null read False; read a steps-free row as not applied
    whatever its conclusion -> the unconcluded rows read False; read only `cancelled`,
    `skipped` and `failure` as ended -> the timed_out rows with no runner read None; read
    `success` as ended in `_applied` -> completed-success with runner 0 reads False."""
    row = {**_PENDING_CANCEL, "status": status, "conclusion": conclusion, "runner_id": runner}
    if runner is _NO_RUNNER:
        del row["runner_id"]
    assert ag.attempts([row], "stacks/app", "dev-eu") == {1: {"applied": applied, "saved": None}}


@pytest.mark.parametrize(
    ("status", "conclusion", "runner", "expected"),
    [
        ("queued", "cancelled", 0, "cancelled"),
        ("waiting", "cancelled", 0, "cancelled"),
        ("queued", "cancelled", None, "cancelled"),
        ("queued", "failure", None, "failure"),
        ("waiting", "skipped", 0, "skipped"),
        ("queued", "success", None, None),
        ("waiting", "success", 0, None),
        ("queued", "neutral", None, "neutral"),
        ("waiting", "timed_out", 0, "timed_out"),
        ("waiting", "timed_out", 7, None),
        ("queued", "cancelled", 7, None),
        ("queued", "failure", 7, None),
        ("queued", "cancelled", _NO_RUNNER, None),
        ("in_progress", "cancelled", 0, None),
        ("completed", "success", 7, "success"),
    ],
)
def test_concluded_reads_a_runnerless_queued_or_waiting_job_only_when_it_ended_unrun(
    status, conclusion, runner, expected
):
    """Mutations: accept `success` in the queued or waiting exception -> queued-success and
    waiting-success read success; replace the key-present test with
    `job.get("runner_id") in (0, None)` -> queued-cancelled with no runner key reads cancelled;
    accept a positive runner -> the runner-7 rows read their conclusion; read only
    `cancelled`, `failure` and `skipped` -> queued-neutral and waiting-timed_out read None."""
    job = {"status": status, "conclusion": conclusion, "runner_id": runner, "steps": []}
    if runner is _NO_RUNNER:
        del job["runner_id"]
    assert ag.concluded(job) == expected


@pytest.mark.parametrize(
    ("status", "conclusion", "runner", "expected"),
    [
        ("completed", None, 7, True),
        ("queued", "cancelled", 0, True),
        ("queued", False, 0, False),
        ("queued", "", 0, False),
        ("queued", "cancelled", False, False),
    ],
    ids=[
        "completed-null",
        "queued-cancelled",
        "false-conclusion",
        "empty-conclusion",
        "false-runner",
    ],
)
def test_ended_needs_a_str_conclusion_and_an_int_or_null_runner(
    status, conclusion, runner, expected
):
    """Mutations: drop the str test on the conclusion -> false-conclusion reads ended; read
    the runner by `in (0, None)` -> false-runner reads ended (`False == 0`)."""
    job = {"status": status, "conclusion": conclusion, "runner_id": runner}
    assert ag.ended(job) is expected


@pytest.mark.parametrize("conclusion", [None, "", 5])
def test_concluded_reads_no_conclusion_that_is_not_a_non_empty_str(conclusion):
    """An ended job with no usable conclusion has none to read. Mutation: return the raw
    `conclusion` once `ended` -- the empty and int rows read it, red."""
    job = {"status": "completed", "conclusion": conclusion, "runner_id": 7}
    assert ag.concluded(job) is None


def test_an_empty_steps_apply_a_runner_took_with_a_failed_save_is_unsaved():
    """A runner took the job, so it may have applied before its steps were reported; its save
    failed. Mutation: drop the runner test from `_applied` -> attempt 1 reads not applied and
    nothing is unsaved."""
    took = {**_PENDING_CANCEL, "runner_id": 7}
    jobs = [took, {**_RR_SAVE_1, "started_at": "2026-11-17T19:58:40Z"}]
    assert ag.attempts(jobs, "stacks/app", "dev-eu") == {1: {"applied": None, "saved": False}}
    assert ag.unsaved(jobs, "stacks/app", "dev-eu") == [1]


def test_an_applied_cell_whose_save_is_listed_queued_success_is_unsaved():
    """A queued or waiting job with no runner reads as ended with any conclusion but `success`,
    so a `success` save in that shape has not ended. Mutation: accept `success` in that shape ->
    the save reads safe and nothing is unsaved."""
    save = {**_RR_SAVE_1, "status": "queued", "conclusion": "success", "runner_id": 0, "steps": []}
    assert ag.unsaved([_RR_APPLY_1, save], "stacks/app", "dev-eu") == [1]


def test_a_save_listed_running_with_a_success_conclusion_is_not_safe():
    """Mutation: read the job conclusion raw in `state_safe` -> the running save is safe."""
    running = {"status": "in_progress", "conclusion": "success", "runner_id": 1, "steps": []}
    assert (ag.state_safe(running), ag.state_safe({**running, "status": "completed"})) == (
        False,
        True,
    )


def test_a_rerun_row_cancelled_while_pending_reads_not_applied():
    """Attempt 2 re-ran the cell's `apply`, cancelled before it started: its own row, under a
    new start, is no carried copy and never applied. Mutation: read a steps-free row whose name an
    earlier attempt lists as unknown -- attempt 2 reads None, red."""
    pending = {**_PENDING_CANCEL, "run_attempt": 2}
    assert ag.attempts([_RR_APPLY_1, pending], "stacks/app", "dev-eu") == {
        1: {"applied": True, "saved": None},
        2: {"applied": False, "saved": None},
    }


@pytest.mark.parametrize(
    ("steps", "applied"),
    [
        ([_step("Pre-apply check", "failure"), _step("Apply the cell", "failure")], False),
        ([_step("Pre-apply check", "success"), _step("Apply the cell", "skipped")], False),
        ([_step("Pre-apply check", "success"), _step("Apply the cell", "failure")], True),
    ],
)
def test_a_refused_or_skipped_apply_step_reads_not_applied(steps, applied):
    """Mutations: `Pre-apply check` failure reads applied; a skipped `Apply the cell` reads
    applied."""
    row = {**_RR_APPLY_1, "steps": steps}
    assert ag.attempts([row], "stacks/app", "dev-eu") == {1: {"applied": applied, "saved": None}}


_SETUP = _step("Set up job", "cancelled")


@pytest.mark.parametrize(
    ("changed", "applied"),
    [
        ({}, False),
        ({"conclusion": "failure", "steps": [_step("Set up job", "failure")]}, True),
        ({"conclusion": "failure"}, True),
        ({"conclusion": "timed_out"}, True),
        ({"conclusion": "skipped"}, True),
        ({"steps": [_step("Set up job", "failure")]}, True),
        ({"steps": [_step("Set up job", "skipped")]}, True),
        ({"steps": [_step("Set up job", "success")]}, True),
        ({"steps": [_step("Set up job", None)]}, True),
        ({"steps": [_step("Set up job", "")]}, True),
        ({"steps": [_SETUP, _step("Complete job", "success")]}, True),
        ({"steps": [_step("Complete job", "cancelled")]}, True),
        ({"status": "in_progress"}, True),
        ({"status": "in_progress", "conclusion": None}, True),
        ({"conclusion": None}, True),
        ({"conclusion": "success"}, True),
    ],
    ids=[
        "as-captured",
        "setup-failed",
        "job-failed",
        "job-timed-out",
        "job-skipped",
        "step-failed",
        "step-skipped",
        "setup-succeeded",
        "setup-unconcluded",
        "setup-empty-conclusion",
        "second-step",
        "other-step",
        "running-cancelled",
        "running",
        "no-conclusion",
        "job-succeeded",
    ],
)
def test_only_a_job_cancelled_in_its_setup_step_reads_not_applied(changed, applied):
    """Testbed run 52114460279: the run was cancelled while the runner set up the `apply` job.
    A lost runner ends its job `failure`, so no other conclusion is proof. Mutations: drop the
    setup branch of `_applied` -> as-captured reads True; accept any non-success job conclusion
    -> job-failed, job-timed-out and job-skipped read False; accept any non-success step
    conclusion -> step-failed and step-skipped; accept both -> setup-failed too; accept a
    successful `Set up job` -> setup-succeeded; accept a null or an empty step conclusion ->
    setup-unconcluded or setup-empty-conclusion; drop the one-step test -> second-step; read the
    single step whatever its name -> other-step; read the job's raw conclusion ->
    running-cancelled; drop the job's conclusion test -> the job-* cases and the last four."""
    row = {**setup_cancelled_job(), **changed}
    assert ag.attempts([row], "bench/l0", "dev") == {1: {"applied": applied, "saved": None}}
    assert ag.unsaved([row], "bench/l0", "dev") == ([1] if applied else [])


def test_an_apply_refused_by_its_key_step_reads_not_applied():
    """The key refusal is `apply`'s first step: it fails and both later steps skip. An unknown
    verdict would hold the check as a lost state. Mutation: drop the skipped `Apply the cell`
    clause -- reads applied, red."""
    refused = [
        _step("Set up job", "success"),
        _step("Refuse an apply job that holds the App key", "failure"),
        _step("Pre-apply check", "skipped"),
        _step("Apply the cell", "skipped"),
        _step("Complete job", "success"),
    ]
    row = {**_RR_APPLY_1, "conclusion": "failure", "steps": refused}
    assert ag.attempts([row], "stacks/app", "dev-eu") == {1: {"applied": False, "saved": None}}
    assert ag.unsaved([row], "stacks/app", "dev-eu") == []


def test_an_early_apply_whose_wait_failed_reads_not_applied():
    """The wait for the release fails and every later step skips. Mutation: read only a failed
    `Pre-apply check` as not applied -- red."""
    steps = [
        _step("Set up job", "success"),
        _step("Refuse an apply job that holds the App key", "success"),
        _step("Run $/actions/setup", "success"),
        _step("Wait for the stage's release", "failure"),
        _step("Pre-apply check", "skipped"),
        _step("Apply the cell", "skipped"),
        _step("Complete job", "success"),
    ]
    row = {**_RR_APPLY_1, "conclusion": "failure", "steps": steps}
    assert ag.attempts([row], "stacks/app", "dev-eu") == {1: {"applied": False, "saved": None}}


def _save(conclusion, *steps):
    """A `save` row shaped as the `filter=all` listing returns it, around `steps`."""
    return {**_RR_SAVE_1, "conclusion": conclusion, "steps": list(steps)}


_CACHE_SAVE = "Run actions/cache/save@55cc8345863c7cc4c66a329aec7e433d2d1c52a9"
_WRITE_STEP = "Complete this cell's apply check"


@pytest.mark.parametrize(
    ("save", "saved"),
    [
        pytest.param(
            _save(
                "failure",
                _step("Set up job", "success"),
                _step("Confirm the cell's state", "success"),
                _step(_WRITE_STEP, "failure"),
                _step("Complete job", "success"),
            ),
            True,
            id="state-ok-write-failed",
        ),
        pytest.param(
            _save(
                "failure",
                _step("Set up job", "success"),
                _step("Confirm the cell's state", "failure"),
                _step(_WRITE_STEP, "skipped"),
                _step("Complete job", "success"),
            ),
            False,
            id="state-failed",
        ),
        pytest.param(_save("failure"), False, id="lost-runner-no-steps"),
        pytest.param(
            _save(
                "success",
                _step("Set up job", "success"),
                _step(_CACHE_SAVE, "success"),
                _step("Complete job", "success"),
            ),
            True,
            id="job-success-without-the-step",
        ),
        pytest.param(
            _save(
                "failure",
                _step("Set up job", "success"),
                _step("Confirm the cell's state extra", "success"),
                _step("Confirm the cell's state", "failure"),
                _step("Complete job", "success"),
            ),
            False,
            id="only-a-longer-name-succeeded",
        ),
    ],
)
def test_a_save_reads_saved_from_its_state_step_or_its_job(save, saved):
    """Raw-shaped rows of a `filter=all` listing, an applied attempt 1. Mutations: drop the
    step clause of `state_safe` (state-ok-write-failed reads unsaved); match the step by
    prefix (only-a-longer-name-succeeded reads saved); drop the job-success clause
    (job-success-without-the-step reads unsaved)."""
    jobs = [_RR_APPLY_1, save]
    assert ag.attempts(jobs, "stacks/app", "dev-eu") == {1: {"applied": True, "saved": saved}}
    assert ag.unsaved(jobs, "stacks/app", "dev-eu") == ([] if saved else [1])


def test_a_hold_with_the_old_title_and_step_name_still_holds():
    """Mutations: `STATE_STEP` reads `Save the cell's state` (the attempt reads saved);
    `_is_done` reads any `in_progress` run as done."""
    save = _save("failure", _step("Save the cell's state", "success"))
    assert ag.unsaved([_RR_APPLY_1, save], "stacks/app", "dev-eu") == [1]
    held = {**_run(_EU, "in_progress", None), "output": {"title": "State not saved"}}
    assert ag.done_names([held]) == set()


@pytest.mark.parametrize(
    ("runs", "expected"),
    [
        pytest.param(
            [_run(_EU, "completed", "success"), _run(_US, "completed", "success")],
            "complete",
            id="all_applies_succeeded",
        ),
        pytest.param(
            [_run(_EU, "completed", "success"), _run(_US, "queued", None)],
            "pending",
            id="one_apply_still_queued",
        ),
        pytest.param(
            [_run(_EU, "completed", "failure"), _run(_US, "completed", "success")],
            "pending",
            id="failed_apply_does_not_complete_gate",
        ),
        # plan-cell completes a no-changes cell's apply check with conclusion=neutral.
        pytest.param(
            [_run(_EU, "completed", "neutral"), _run(_US, "completed", "success")],
            "complete",
            id="neutral_no_change_apply_counts_as_done",
        ),
        # A re-created check, a plan rerun superseding an older pending one for instance, must
        # be judged by its newest run, picked by check-run id, which is creation order.
        pytest.param(
            [
                _run(_EU, "queued", None, started_at="2026-07-18T10:00:00Z", run_id=1),
                _run(_EU, "completed", "success", started_at="2026-07-18T11:00:00Z", run_id=2),
            ],
            "complete",
            id="latest_run_per_name_wins",
        ),
        pytest.param(
            [
                _run(_EU, "completed", "success", started_at="2026-07-18T10:00:00Z", run_id=1),
                _run(_EU, "queued", None, started_at="2026-07-18T11:00:00Z", run_id=2),
            ],
            "pending",
            id="stale_completed_run_does_not_mask_newer_pending",
        ),
        pytest.param(
            [
                _run("stacks/app / dev-eu", "completed", "success"),
                _run("shipmate / gate", "queued", None),
                _run(_EU, "completed", "success"),
            ],
            "complete",
            id="non_apply_checks_ignored",
        ),
        # `all([])` is True, so an empty listing must not read complete. Mutation: drop
        # `latest and` from `verdict` -- the empty listing reads `complete`.
        pytest.param(
            [_run("stacks/app / dev-eu", "completed", "success")],
            "pending",
            id="no_apply_checks_at_all_is_pending",
        ),
        pytest.param(
            [_run(_EU, "completed", "cancelled")],
            "pending",
            id="cancelled_apply_stays_pending",
        ),
        pytest.param(
            [{"name": _EU, "status": "completed", "conclusion": "success"}],
            "complete",
            id="verdict_does_not_crash_on_runs_missing_started_at_and_id",
        ),
    ],
)
def test_verdict(runs, expected):
    assert ag.verdict(runs) == expected


def test_done_names_excludes_completed_failure():
    runs = [_run("shipmate / apply / dev-eu / stacks/app", "completed", "failure")]
    assert ag.done_names(runs) == set()


def test_done_names_includes_completed_success_and_neutral():
    runs = [
        _run("shipmate / apply / dev-eu / stacks/app", "completed", "success"),
        _run("shipmate / apply / dev-us / stacks/app", "completed", "neutral"),
    ]
    assert ag.done_names(runs) == {
        "shipmate / apply / dev-eu / stacks/app",
        "shipmate / apply / dev-us / stacks/app",
    }


def test_done_names_uses_latest_run_per_name():
    runs = [
        _run(
            "shipmate / apply / dev-eu / stacks/app",
            "completed",
            "success",
            started_at="2026-07-18T10:00:00Z",
            run_id=1,
        ),
        _run(
            "shipmate / apply / dev-eu / stacks/app",
            "queued",
            None,
            started_at="2026-07-18T11:00:00Z",
            run_id=2,
        ),
    ]
    assert ag.done_names(runs) == set()


def test_parse_jsonl_returns_objects_for_valid_lines():
    lines = ['{"a": 1}', "", '{"b": 2}']
    assert ag.parse_jsonl(lines) == [{"a": 1}, {"b": 2}]


def test_parse_jsonl_malformed_line_raises_systemexit_naming_line():
    lines = ['{"a": 1}', "not-json-garbage-{{{", '{"b": 2}']
    with pytest.raises(SystemExit) as exc_info:
        ag.parse_jsonl(lines)
    assert "not-json-garbage" in str(exc_info.value)


def test_latest_by_name_handles_missing_id_key():
    # A run missing the 'id' key entirely must not KeyError. Fails when `run.get("id") or 0`
    # becomes a plain `run["id"]`.
    runs = [
        {
            "name": "shipmate / apply / dev-eu / stacks/app",
            "status": "completed",
            "conclusion": "success",
            "started_at": "2026-07-18T10:00:00Z",
        },
    ]
    latest = ag.latest_by_name(runs)
    assert latest["shipmate / apply / dev-eu / stacks/app"]["started_at"] == "2026-07-18T10:00:00Z"


def test_latest_by_name_newer_queued_null_started_at_beats_older_completed():
    """A queued duplicate created after an apply completed carries a null started_at but a
    higher, newer id. Ordering by id means the newer queued run wins, so the name is judged
    pending and is not masked by the older completed run.

    Fails under a (started_at, id) ordering: the null started_at ('') sorts below the completed
    run's real timestamp, the completed run wins, and unapplied work is silently marked
    done."""
    older_completed = {
        "name": "shipmate / apply / dev-eu / stacks/app",
        "status": "completed",
        "conclusion": "success",
        "started_at": "2026-07-18T10:00:00Z",
        "id": 1,
    }
    newer_queued_null = {
        "name": "shipmate / apply / dev-eu / stacks/app",
        "status": "queued",
        "conclusion": None,
        "started_at": None,
        "id": 2,
    }
    latest = ag.latest_by_name([older_completed, newer_queued_null])
    assert latest["shipmate / apply / dev-eu / stacks/app"]["id"] == 2
    assert ag.done_names([older_completed, newer_queued_null]) == set()


def test_parse_jsonl_truncates_long_offending_line():
    long_garbage = "x" * 500
    with pytest.raises(SystemExit) as exc_info:
        ag.parse_jsonl([long_garbage])
    msg = str(exc_info.value)
    assert len(msg) < 300
    assert "xxx" in msg


def test_latest_by_name_empty_prefix_gathers_all_latest_per_name():
    """summary-comment calls latest_by_name(prefix="") to gather every check-run on the head
    SHA, because the plan-link anchor is check_url's exact `shipmate / plan / <env> / <stack>`
    lookup rather than a prefix filter. Latest-id-per-name still applies, and the coexisting apply
    check keeps its distinct `shipmate / apply / ` name."""
    runs = [
        {"name": "shipmate / plan / dev-eu / stacks/app", "id": 1, "html_url": "u1"},
        {"name": "shipmate / plan / dev-eu / stacks/app", "id": 3, "html_url": "u3"},
        {"name": "shipmate / apply / dev-eu / stacks/app", "id": 2, "html_url": "u2"},
    ]
    latest = ag.latest_by_name(runs, prefix="")
    assert set(latest) == {
        "shipmate / plan / dev-eu / stacks/app",
        "shipmate / apply / dev-eu / stacks/app",
    }
    assert latest["shipmate / plan / dev-eu / stacks/app"]["html_url"] == "u3"


def _run_obj(name, status="completed", conclusion="success", id=1, app_id=999):
    return {
        "name": name,
        "status": status,
        "conclusion": conclusion,
        "id": id,
        "app": {"id": app_id},
    }


def test_from_app_filters_foreign_and_missing_app():
    ours = _run_obj("shipmate / apply / dev-eu / stacks/app", app_id=999)
    foreign = _run_obj("shipmate / apply / dev-eu / stacks/app", id=2, app_id=15368)
    no_app = {
        "name": "shipmate / apply / dev-eu / stacks/app",
        "status": "completed",
        "conclusion": "success",
        "id": 3,
    }
    assert ag.from_app([ours, foreign, no_app], "999") == [ours]


def test_forged_newer_completed_duplicate_cannot_green_a_pending_name():
    pending = _run_obj(
        "shipmate / apply / dev-eu / stacks/app",
        status="queued",
        conclusion=None,
        id=10,
        app_id=999,
    )
    forged = _run_obj("shipmate / apply / dev-eu / stacks/app", id=11, app_id=15368)
    runs = ag.from_app([pending, forged], "999")
    assert ag.verdict(runs) == "pending"


def test_the_running_apply_run_check_never_holds_the_verdict():
    """The App's `shipmate / apply run` stays in progress while the gate is refreshed.

    Mutations: `latest_by_name(check_runs, prefix="")` in `verdict`, or `prefix=""` as
    `latest_by_name`'s default, or drop `latest_by_name`'s prefix filter -- `pending`; read
    `run["started_at"]` in `latest_by_name` -- `KeyError`, since no `_run_obj` run carries
    one."""
    done = _run_obj("shipmate / apply / dev-eu / stacks/app", id=1)
    running = _run_obj("shipmate / apply run", status="in_progress", conclusion=None, id=2)
    assert ag.verdict([done, running]) == "complete"
    assert ag.latest_by_name([done, running]) == {
        "shipmate / apply / dev-eu / stacks/app": {
            "name": "shipmate / apply / dev-eu / stacks/app",
            "status": "completed",
            "conclusion": "success",
            "id": 1,
            "app": {"id": 999},
        }
    }


def test_from_app_empty_app_id_fails_loud():
    # An unset SHIPMATE_APP_ID renders as '', and int('') must not raw-traceback with a
    # ValueError that takes down the whole detect, gate or apply run. It fails loud with a
    # message naming the variable instead.
    runs = [_run_obj("shipmate / apply / dev-eu / stacks/app")]
    with pytest.raises(SystemExit, match="SHIPMATE_APP_ID"):
        ag.from_app(runs, "")


def test_app_done_names_excludes_foreign_app_completed():
    """The real guard for detect scripts' main(): app_done_names ever ceasing to call from_app
    internally must redden here. A foreign-App completed check (15368, github-actions) must
    never appear in the result, even though an App-authored one (999) for a different name
    does."""
    ours = json.dumps(_run_obj("shipmate / apply / dev-eu / stacks/app", id=1, app_id=999))
    foreign = json.dumps(_run_obj("shipmate / apply / dev-us / stacks/app", id=2, app_id=15368))
    names = ag.app_done_names([ours, foreign], "999")
    assert names == {"shipmate / apply / dev-eu / stacks/app"}
    assert "shipmate / apply / dev-us / stacks/app" not in names


def _ext(name, id, external_id, app_id=999, started_at="2026-07-18T10:00:00Z"):
    run = _run_obj(name, id=id, app_id=app_id)
    run["external_id"] = external_id
    run["started_at"] = started_at
    return json.dumps(run)


# Must contain letters: an all-digit "hex" string parses as a JSON int, so it exercises the
# non-dict guard instead of the JSONDecodeError path this pins.
LEGACY_HEX = "a3f" + "b" * 61


def _record(plan_run="111", pr="8", **extra):
    """A record as pending-checks writes it, `pr` included unless None."""
    record = {"plan_run": plan_run, **extra}
    if pr is not None:
        record["pr"] = pr
    return json.dumps(record)


def test_plan_records_newest_app_run_supplies_the_record():
    """id order and started_at order deliberately disagree, and the higher id is listed first:
    the higher id wins although it started earlier. Mutation: iterate
    `{r["name"]: r for r in app_runs(...)}` (last seen per name) instead of latest_by_name."""
    older = _ext(
        "shipmate / apply / dev-eu / stacks/app",
        1,
        _record(plan_run="111", plan_sha256="a" * 64),
        started_at="2026-07-18T12:00:00Z",
    )
    newer = _ext(
        "shipmate / apply / dev-eu / stacks/app",
        2,
        _record(plan_run="222", plan_sha256="b" * 64),
        started_at="2026-07-18T09:00:00Z",
    )
    assert ag.plan_records([newer, older], "999") == {
        "shipmate / apply / dev-eu / stacks/app": ("222", "b" * 64, "8")
    }


def test_behind_names_reads_only_a_newest_app_record_whose_behind_is_true():
    """`a` is behind on its newest run; `b`'s behind record sits under a newer plain one; `c`
    and `d` hold `"true"` and `1`; `e`'s newest behind record is another App's, over ours.

    Mutation: read every App run, not the newest per name -- `b` is listed, red.
    Mutation: test `record.get("behind")` for truth -- `c` and `d` are listed, red.
    Mutation: parse the lines without `from_app` -- `e` is listed, red."""
    behind = _record(behind=True, cells=1)
    lines = [
        _ext("shipmate / apply / dev-eu / a", 1, behind),
        _ext("shipmate / apply / dev-eu / b", 2, behind),
        _ext("shipmate / apply / dev-eu / b", 3, _record(plan_sha256="a" * 64)),
        _ext("shipmate / apply / dev-eu / c", 4, _record(behind="true")),
        _ext("shipmate / apply / dev-eu / d", 5, _record(behind=1)),
        _ext("shipmate / apply / dev-eu / e", 6, _record(plan_sha256="a" * 64)),
        _ext("shipmate / apply / dev-eu / e", 7, behind, app_id=15368),
    ]
    assert ag.behind_names(lines, "999") == {"shipmate / apply / dev-eu / a"}


def test_draft_names_reads_only_a_newest_app_record_whose_draft_is_true():
    """`a` is draft on its newest run; `b`'s draft record sits under a newer plain one; `c` and
    `d` hold `"true"` and `1`; `e` holds no `draft` key;
    `f`'s newest draft record is another App's, over ours.

    Mutation: test `record.get("draft")` for truth -- `c` and `d` are listed, red.
    Mutation: read an absent key as draft (`record.get("draft", True) is True`) -- `b`, `e` and
    `f` are listed, red.
    Mutation: read every App run, not the newest per name -- `b` is listed, red.
    Mutation: parse the lines without `from_app` -- `f` is listed, red."""
    draft = _record(action="synchronize", draft=True)
    lines = [
        _ext("shipmate / apply / sbx / a", 1, draft),
        _ext("shipmate / apply / sbx / b", 2, draft),
        _ext("shipmate / apply / sbx / b", 3, _record(action="synchronize")),
        _ext("shipmate / apply / sbx / c", 4, _record(draft="true")),
        _ext("shipmate / apply / sbx / d", 5, _record(draft=1)),
        _ext("shipmate / apply / sbx / e", 6, _record(action="synchronize")),
        _ext("shipmate / apply / sbx / f", 7, _record(action="synchronize")),
        _ext("shipmate / apply / sbx / f", 8, draft, app_id=15368),
    ]
    assert ag.draft_names(lines, "999") == {"shipmate / apply / sbx / a"}


def test_base_digest_is_the_first_8_hex_of_the_refs_sha256():
    """Hand-written: sha256(b"main") and sha256 of 255 `b`s, computed once off the tree.
    Mutation: hash with another length (`[:7]`) -- red."""
    assert ag.base_digest("main") == "0d6e4079"
    assert ag.base_digest("b" * 255) == "7bfe48f6"


def test_plan_bases_reads_only_an_8_hex_base():
    """Mutation: return the record's `base` unchecked -- the uppercase, long and integer rows,
    red. Mutation: drop the newest-per-name grouping -- `a` reads the older record's base, red."""
    lines = [
        _ext("shipmate / apply / dev / a", 2, _record(base="0d6e4079")),
        _ext("shipmate / apply / dev / a", 1, _record(base="ffffffff")),
        _ext("shipmate / apply / dev / upper", 3, _record(base="0D6E4079")),
        _ext("shipmate / apply / dev / long", 4, _record(base="0d6e40790")),
        _ext("shipmate / apply / dev / int", 5, _record(base=12345678)),
        _ext("shipmate / apply / dev / none", 6, _record()),
        _ext("shipmate / apply / dev / undecodable", 7, "not json"),
    ]
    assert ag.plan_bases(lines, "999") == {
        "shipmate / apply / dev / a": "0d6e4079",
        "shipmate / apply / dev / upper": None,
        "shipmate / apply / dev / long": None,
        "shipmate / apply / dev / int": None,
        "shipmate / apply / dev / none": None,
    }


def test_plan_records_ignores_foreign_app_even_when_newest():
    """Mutation: iterate `parse_jsonl(check_run_lines)` instead of `app_runs(...)`."""
    ours = _ext(
        "shipmate / apply / dev-eu / stacks/app", 1, _record(plan_run="111", plan_sha256="a" * 64)
    )
    foreign = _ext(
        "shipmate / apply / dev-eu / stacks/app",
        2,
        _record(plan_run="222", plan_sha256="b" * 64),
        app_id=15368,
    )
    assert ag.plan_records([ours, foreign], "999") == {
        "shipmate / apply / dev-eu / stacks/app": ("111", "a" * 64, "8")
    }


# "1" * 64 is the only case that reaches the isinstance(record, dict) guard, because it parses
# as a JSON int rather than a dict. A bare 64-hex LEGACY_HEX is not JSON: it reads as absent,
# never as a JSONDecodeError traceback.
@pytest.mark.parametrize("external_id", [None, "", "not json at all", "1" * 64, LEGACY_HEX])
def test_plan_records_unusable_external_id_is_absent(external_id):
    """Mutations, in `_shipmate.decoded`: parse with `json.loads` (the non-JSON cases raise);
    drop the `isinstance(record, dict)` guard (`"1" * 64` raises on `.get`)."""
    line = _ext("shipmate / apply / dev-eu / stacks/app", 1, external_id)
    assert ag.plan_records([line], "999") == {}


@pytest.mark.parametrize(
    "record",
    [
        {},
        {"plan_run": "12x4"},
        {"plan_run": ""},
        {"plan_run": 1234},
    ],
)
def test_plan_records_bad_plan_run_value_reads_as_none(record):
    """Mutation: keep any truthy `plan_run` (`plan_run if plan_run else None`); `"12x4"` and
    `1234` turn red."""
    line = _ext("shipmate / apply / dev-eu / stacks/app", 1, json.dumps(record))
    assert ag.plan_records([line], "999") == {
        "shipmate / apply / dev-eu / stacks/app": (None, None, None)
    }


def test_plan_records_only_apply_prefixed_names():
    """latest_by_name's default prefix must not be overridden: a plan check with a well-formed
    record contributes nothing, and a record that carries no digest reads None in the digest
    slot, not a placeholder (with_plan_runs refuses on a falsy digest). Mutations:
    `latest_by_name(..., prefix="")`; `else ""` for the digest slot."""
    apply_line = _ext("shipmate / apply / dev-eu / stacks/app", 1, _record())
    plan_line = _ext("stacks/app / dev-eu", 2, _record())
    assert ag.plan_records([apply_line, plan_line], "999") == {
        "shipmate / apply / dev-eu / stacks/app": ("111", None, "8")
    }


def test_plan_records_reads_the_recorded_digest():
    """Mutation: read the digest from `record.get("fingerprint")`, also 64 lowercase hex."""
    line = _ext("shipmate / apply / dev-eu / stacks/app", 1, _record(plan_sha256="c" * 64))
    assert ag.plan_records([line], "999") == {
        "shipmate / apply / dev-eu / stacks/app": ("111", "c" * 64, "8")
    }


# 64 chars where the value is merely not lowercase hex, so a length-only substitute for the
# fullmatch cannot absorb the case; sha256sum on the runner prints lowercase, so a mixed-case
# record would never match at apply anyway. The int exercises the isinstance guard: without it,
# re.fullmatch would raise TypeError rather than read as None.
@pytest.mark.parametrize(
    "digest",
    [None, "", "z" * 64, "c" * 63, "c" * 65, "C" * 64, "ABCDEF" + "a" * 58, 1234],
)
def test_plan_records_unusable_digest_reads_as_none(digest):
    """Mutation: the digest pattern `.{64}`; `"z" * 64` and both upper-case rows turn red."""
    line = _ext("shipmate / apply / dev-eu / stacks/app", 1, _record(plan_sha256=digest))
    assert ag.plan_records([line], "999") == {
        "shipmate / apply / dev-eu / stacks/app": ("111", None, "8")
    }


@pytest.mark.parametrize("pr", ["8", "1", "4096"])
def test_plan_records_reads_the_recorded_pull_request(pr):
    """Mutation: read the pull request from `record.get("plan_run")`, also decimal -- red."""
    line = _ext("shipmate / apply / dev-eu / stacks/app", 1, _record(plan_sha256="c" * 64, pr=pr))
    assert ag.plan_records([line], "999") == {
        "shipmate / apply / dev-eu / stacks/app": ("111", "c" * 64, pr)
    }


# Each value is truthy or a non-string: "0" and "012" are not pull request numbers, 8 is a JSON
# number where pending-checks writes a string, "8 " fails the fullmatch, and eleven digits
# exceed `is_pr_number`'s bound.
@pytest.mark.parametrize("pr", [None, "", "0", "012", "12a", "8 ", "12345678901", 8, True])
def test_plan_records_unusable_pull_request_reads_as_none(pr):
    """Mutation: keep any truthy `pr` (`pr if pr else None`); `"0"`, `"012"`, `"12a"`, `8` and
    `True` turn red. Mutation: drop the `isinstance(pr, str)` guard; `8` and `True` raise.
    Mutation: `re.fullmatch(r"[1-9][0-9]*", pr)` for `is_pr_number(pr)`; `"12345678901"` red.
    Mutation: the pattern `[0-9]+`; `"0"`, `"012"` and `"12345678901"` red."""
    line = _ext("shipmate / apply / dev-eu / stacks/app", 1, _record(plan_sha256="c" * 64, pr=pr))
    assert ag.plan_records([line], "999") == {
        "shipmate / apply / dev-eu / stacks/app": ("111", "c" * 64, None)
    }


def _plan_runs_stdout(monkeypatch, capsys, *lines):
    monkeypatch.setattr(ag.sys, "stdin", io.StringIO("\n".join(lines)))
    monkeypatch.setenv("SHIPMATE_APP_ID", "999")
    ag.main()
    return capsys.readouterr().out


def test_main_prints_the_run_projection(monkeypatch, capsys):
    """comment-ops' reviewed-plan lookup is `main`'s output, read by authorize as PLAN_RUN_JSON; its
    bytes are compared whole. Mutation: project every record, `None` runs included -- the
    record without a plan run prints as `null`, red. Mutation: project only records carrying a
    `pr` -- `stacks/web`, recorded before pull requests were, drops out, red."""
    out = _plan_runs_stdout(
        monkeypatch,
        capsys,
        _ext("shipmate / apply / dev-eu / stacks/app", 1, _record(plan_run="777")),
        _ext("shipmate / apply / dev-eu / stacks/api", 2, LEGACY_HEX),
        _ext("shipmate / apply / dev-eu / stacks/dns", 3, json.dumps({"plan_sha256": "c" * 64})),
        _ext(
            "shipmate / apply / dev-eu / stacks/web",
            4,
            _record(plan_run="778", plan_sha256="c" * 64, pr=None),
        ),
    )
    assert (
        out == '{"shipmate / apply / dev-eu / stacks/app": "777", '
        '"shipmate / apply / dev-eu / stacks/web": "778"}\n'
    )


def test_main_is_identical_with_and_without_a_digest(monkeypatch, capsys):
    """authorize reads `main`'s membership; a name must not drop out of it because
    its record carries no digest, or an operator is told their plan does not exist. Both
    outputs are compared whole against the same hand-written literal. Mutation: project only
    records carrying both a run and a digest -- the digest-less one prints `{}`, red."""
    expected = '{"shipmate / apply / dev-eu / stacks/app": "111"}\n'
    with_hash = _ext("shipmate / apply / dev-eu / stacks/app", 1, _record(plan_sha256="c" * 64))
    without_hash = _ext("shipmate / apply / dev-eu / stacks/app", 1, _record())
    assert _plan_runs_stdout(monkeypatch, capsys, with_hash) == expected
    assert _plan_runs_stdout(monkeypatch, capsys, without_hash) == expected


_MISSING = object()


def _counted(name, id, plan_run, cells=_MISSING, status="queued", app_id=999):
    """An App-authored check whose record names `plan_run` and declares `cells`, or no
    `cells` key when left out."""
    record = {"plan_run": plan_run, "pr": "8"}
    if cells is not _MISSING:
        record["cells"] = cells
    conclusion = "success" if status == "completed" else None
    run = _run_obj(name, status=status, conclusion=conclusion, id=id, app_id=app_id)
    run["external_id"] = json.dumps(record)
    return json.dumps(run)


_A, _B, _C = (
    "shipmate / apply / dev / a",
    "shipmate / apply / dev / b",
    "shipmate / apply / dev / c",
)


@pytest.mark.parametrize(
    ("lines", "expected"),
    [
        pytest.param([_counted(_A, 1, "7", 2), _counted(_B, 2, "7", 2)], {}, id="complete"),
        pytest.param([_counted(_A, 1, "7", 2)], {"7": (1, (2,), False)}, id="partial"),
        pytest.param([_counted(_A, 1, "7")], {"7": (1, (), True)}, id="missing"),
        pytest.param([_counted(_A, 1, "7", "1")], {"7": (1, (), True)}, id="string"),
        pytest.param([_counted(_A, 1, "7", True)], {"7": (1, (), True)}, id="true"),
        pytest.param(
            [_counted(_A, 1, "7", 2), _counted(_B, 2, "7")],
            {"7": (2, (2,), True)},
            id="uncounted-sibling",
        ),
        pytest.param(
            [_counted(_A, 1, "7", 2), _counted(_B, 2, "7", 3)],
            {"7": (2, (2, 3), False)},
            id="disagreeing",
        ),
        pytest.param(
            [_counted(_A, 1, "7", 2), _counted(_B, 2, "7", 2), _counted(_C, 3, "7", 2)],
            {"7": (3, (2,), False)},
            id="over-count",
        ),
        pytest.param(
            [
                _counted(_A, 1, "7", 3),
                _counted(_B, 2, "7", 3),
                _counted(_C, 3, "7", 3),
                _counted(_A, 4, "8", 2),
                _counted(_B, 5, "8", 2),
            ],
            {},
            id="superseded",
        ),
        pytest.param(
            [_counted(_A, 1, "7", 2, status="completed"), _counted(_B, 2, "7", 2)],
            {},
            id="completed",
        ),
        pytest.param(
            [
                _counted(_A, 1, "7", 2),
                _counted(_B, 2, "7", 2),
                _counted("shipmate / plan / dev / c", 3, "7", 2),
            ],
            {},
            id="mirror",
        ),
        pytest.param(
            [
                _counted(_A, 1, "7", 2),
                _counted(_B, 2, "7", 2),
                _counted(_C, 3, "7", 2, app_id=15368),
            ],
            {},
            id="other-app",
        ),
    ],
)
def test_incomplete_runs(lines, expected):
    """A run is complete only when its declared counts are exactly {distinct names}, counted
    over every App-authored apply check, of any status, whose record names it. Mutations, each
    red on its row: `latest_by_name(app_runs(...))` for `app_runs(...)` (superseded); drop the
    `APPLY_PREFIX` filter (mirror); `parse_jsonl(check_run_lines)` for `app_runs(...)`
    (other-app); drop `not isinstance(cells, bool)` (true); `int(cells)` for a digit string
    (string); skip `completed` checks (completed); `len(named) >= max(counts)` for the equality
    (over-count); `len(named) <= min(counts)` for the equality (partial); compare only the
    first declared count (disagreeing); skip a record with no valid count instead of marking
    its run (uncounted-sibling); `False` for `None in counts[run]` (uncounted-sibling)."""
    assert ag.incomplete_runs(lines, "999") == expected


_HEAD = "a" * 40


def _newest(*lines):
    """`newest_autoplan` over listing `lines`, each jobs read answered by the zero-cell plan
    listing, and every argv it ran."""
    argv = []

    def run(args):
        argv.append(args)
        if args == autoplans_read("o/r", _HEAD):
            return "\n".join(lines)
        return _jobs_body("zero-cell-router")

    return ag.newest_autoplan("o/r", _HEAD, run=run), argv


def test_newest_autoplan_returns_the_whole_listed_run_of_the_greatest_id():
    """Lines from two pages, the greatest id neither first nor last; run 12's jobs are read once.
    Mutation: `min` for `max` (run 5). Mutation: return the id instead of the object. Mutation:
    list again in `newest_autoplan` (the argv lists it twice). Mutation: drop `_walk`'s sort
    (run 5)."""
    newest, argv = _newest(
        json.dumps(listed_autoplan(5, _HEAD)),
        json.dumps(listed_autoplan(12, _HEAD, event="x")),
        json.dumps(listed_autoplan(7, _HEAD)),
    )
    assert newest == {
        "id": 12,
        "event": "x",
        "head_sha": _HEAD,
        "created_at": AUTOPLAN_CREATED,
        "actor": {"login": "k3np"},
        "triggering_actor": {"login": "k3np"},
    }
    assert argv == [autoplans_read("o/r", _HEAD), _jobs_argv(12)]


def test_autoplan_runs_returns_every_listed_run_in_listing_order():
    """The rows carry `status` and `conclusion`, which `replan` judges. Mutation: return only the
    newest row; drop `status, conclusion` from the projection (the argv differs)."""
    rows = [
        listed_autoplan(5, _HEAD, status="completed", conclusion="success"),
        listed_autoplan(12, _HEAD, status="queued", conclusion=None),
    ]
    argv = []

    def run(args):
        argv.append(args)
        return "".join(json.dumps(row) + "\n" for row in rows)

    assert ag.autoplan_runs("o/r", _HEAD, run=run) == [
        {
            "id": 5,
            "event": "pull_request_target",
            "head_sha": _HEAD,
            "created_at": AUTOPLAN_CREATED,
            "actor": {"login": "k3np"},
            "triggering_actor": {"login": "k3np"},
            "status": "completed",
            "conclusion": "success",
        },
        {
            "id": 12,
            "event": "pull_request_target",
            "head_sha": _HEAD,
            "created_at": AUTOPLAN_CREATED,
            "actor": {"login": "k3np"},
            "triggering_actor": {"login": "k3np"},
            "status": "queued",
            "conclusion": None,
        },
    ]
    assert argv == [autoplans_read("o/r", _HEAD)]


def test_autoplan_runs_retries_a_transient_listing_failure(monkeypatch):
    """Mutation: call `run([...])` without `retried` -- the 502 raises."""
    slept = []
    monkeypatch.setattr("_shipmate._sleep", slept.append)
    argv = []

    def run(args):
        argv.append(args)
        if len(argv) == 1:
            raise SystemExit("::error::command failed (1): gh api x\ngh: Bad Gateway (HTTP 502)")
        return json.dumps(listed_autoplan(5, _HEAD)) + "\n"

    assert ag.autoplan_runs("o/r", _HEAD, run=run) == [listed_autoplan(5, _HEAD)]
    assert (argv, slept) == ([autoplans_read("o/r", _HEAD)] * 2, [2])


def test_newest_autoplan_of_an_empty_listing_is_none():
    """Mutation: `default=0` for `default=None` in the `max`."""
    assert _newest()[0] is None


@pytest.mark.parametrize(
    "line",
    [
        pytest.param("7", id="not-an-object"),
        pytest.param(json.dumps(listed_autoplan(True, _HEAD)), id="bool-id"),
        pytest.param(
            json.dumps({k: v for k, v in listed_autoplan(12, _HEAD).items() if k != "head_sha"}),
            id="no-head-sha",
        ),
    ],
)
def test_newest_autoplan_raises_value_error_on_a_malformed_line(line):
    """Both callers wrap `ValueError` only. Mutation: drop the `isinstance(listed, dict)` check
    (not-an-object raises `TypeError`). Mutation: accept a bool id (`isinstance(listed["id"],
    int)`; bool-id returns). Mutation: drop the key check (no-head-sha returns)."""
    with pytest.raises(ValueError):
        _newest(json.dumps(listed_autoplan(5, _HEAD)), line)


_OTHER = "b" * 40
_PUSHED = {"x": ("7", "synchronize", False), "y": ("7", "opened", False)}


@pytest.mark.parametrize(
    ("newest", "cells", "expected"),
    [
        pytest.param(listed_autoplan(7, _HEAD), _PUSHED, None, id="pass"),
        pytest.param(listed_autoplan(7, _HEAD), {}, None, id="pass-no-cells"),
        pytest.param(None, _PUSHED, ("unlisted", None), id="unlisted"),
        pytest.param(listed_autoplan(8, _HEAD), _PUSHED, ("newer", 8), id="newer"),
        pytest.param(listed_autoplan(6, _HEAD), _PUSHED, ("newer", 6), id="older"),
        pytest.param(
            listed_autoplan(8, _HEAD, event="workflow_dispatch"), {}, ("newer", 8), id="newer-first"
        ),
        pytest.param(
            listed_autoplan(7, _HEAD, event="workflow_dispatch"),
            _PUSHED,
            ("event", "workflow_dispatch"),
            id="event",
        ),
        pytest.param(
            listed_autoplan(7, _HEAD, event="push", head_sha=_OTHER),
            {},
            ("event", "push"),
            id="event-first",
        ),
        pytest.param(
            listed_autoplan(7, _HEAD, head_sha=_OTHER), _PUSHED, ("head", _OTHER), id="head"
        ),
        pytest.param(
            listed_autoplan(7, _HEAD, head_sha=_OTHER),
            {"x": ("8", None, False)},
            ("head", _OTHER),
            id="head-first",
        ),
        pytest.param(
            listed_autoplan(7, _HEAD),
            {
                "x": ("7", "synchronize", False),
                "y": ("8", "synchronize", False),
                "z": (None, "opened", False),
            },
            ("record", [("y", "8"), ("z", None)]),
            id="record",
        ),
        pytest.param(
            listed_autoplan(7, _HEAD),
            {"x": ("7", "reopened", False), "y": ("8", "synchronize", False)},
            ("record", [("y", "8")]),
            id="record-first",
        ),
        pytest.param(
            listed_autoplan(7, _HEAD),
            {
                "x": ("7", "reopened", False),
                "y": ("7", "ready_for_review", False),
                "z": ("7", None, False),
            },
            ("action", [("x", "reopened"), ("z", None)]),
            id="action",
        ),
    ],
)
def test_provenance_reason_names_the_first_failing_check(newest, cells, expected):
    """Plan run "7" of `_HEAD`. Mutation: drop the `newest is None` check (unlisted raises
    `TypeError`). Mutation: drop the id check, or `<` for `!=` (newer and older pass or refuse
    otherwise). Mutation: drop the event check (event passes). Mutation: drop the head check
    (head passes). Mutation: drop the record check (record passes). Mutation: drop the action
    check, or `==` for `!=` in the record check (action passes, or pass refuses). Mutation:
    test the event before the id (newer-first reads `event`). Mutation: drop `ready_for_review`
    from `AUTO_ACTIONS` (action lists `y`)."""
    assert ag.provenance_reason(newest, "7", _HEAD, cells, newest) == expected


def test_provenance_reason_compares_run_ids_as_strings():
    """A record `"07"` names no run 7. Mutation: `newest["id"] != int(plan_run)` (passes)."""
    plan = listed_autoplan(7, _HEAD)
    assert ag.provenance_reason(plan, "07", _HEAD, {}, plan) == ("newer", 7)


@pytest.mark.parametrize(
    ("authorizer", "cells", "expected"),
    [
        pytest.param(
            listed_autoplan(7, _HEAD),
            {"x": ("7", "synchronize", True), "y": ("7", "opened", False)},
            ("draft", ["x"]),
            id="the-plan-authorizes",
        ),
        pytest.param(None, {"x": ("7", "synchronize", True)}, ("draft", ["x"]), id="no-authorizer"),
        pytest.param(
            listed_autoplan(8, _HEAD, actor={"login": "octocat"}),
            {"x": ("7", "synchronize", True)},
            None,
            id="a-deferred-ready-run-authorizes",
        ),
        pytest.param(
            listed_autoplan(7, _HEAD),
            {"x": ("7", "reopened", True), "y": ("7", "synchronize", True)},
            ("action", [("x", "reopened")]),
            id="action-first",
        ),
        pytest.param(
            listed_autoplan(7, _HEAD), {"x": ("7", "synchronize", False)}, None, id="not-draft"
        ),
    ],
)
def test_provenance_reason_refuses_a_draft_origin_record_no_distinct_run_authorizes(
    authorizer, cells, expected
):
    """Plan run "7" of `_HEAD`, listed. Mutation: drop the `draft` check (the-plan-authorizes and
    no-authorizer pass). Mutation: pass a draft record whenever `authorizer` is not None
    (the-plan-authorizes passes). Mutation: refuse every draft record (a-deferred-ready-run-
    authorizes refuses). Mutation: test `draft` before the action (action-first reads
    `draft`)."""
    plan = listed_autoplan(7, _HEAD)
    assert ag.provenance_reason(plan, "7", _HEAD, cells, authorizer) == expected


_SHA = "b" * 40


@pytest.mark.parametrize(
    ("cause", "detail", "text"),
    [
        pytest.param(
            "unlisted",
            None,
            "plan run 7 is not listed, and no autoplan run of the head is listed",
            id="unlisted",
        ),
        pytest.param(
            "newer", 9, "plan run 7 is not the newest autoplan of the head (run 9 is)", id="newer"
        ),
        pytest.param("event", "push", "plan run 7 is a `push` run, not an autoplan", id="event"),
        pytest.param(
            "event", None, "plan run 7 is a `missing` run, not an autoplan", id="null-event"
        ),
        pytest.param("head", _SHA, f"plan run 7 planned {_SHA}, not the head {_HEAD}", id="head"),
        pytest.param(
            "head", None, f"plan run 7 planned missing, not the head {_HEAD}", id="null-head"
        ),
        pytest.param(
            "record",
            [("x", "8"), ("y", None)],
            "the plan records of x, y name other plan runs than 7",
            id="record",
        ),
        pytest.param(
            "action",
            [("x", "reopened"), ("y", None)],
            "the plan records of x ('reopened'), y (None) name no event action that starts an "
            "auto apply (opened, synchronize or ready_for_review)",
            id="action",
        ),
        pytest.param(
            "draft",
            ["x", "y"],
            "the plan records of x, y say their plan's push landed on a draft, and no "
            "ready-for-review run of the head that deferred to plan run 7 is listed, so nothing "
            "authorizes it",
            id="draft",
        ),
    ],
)
def test_provenance_text_words_each_cause(cause, detail, text):
    """Mutation: drop the `draft` branch (draft falls through to the action wording and raises).
    Mutation: the event/head branch renders `detail` raw (null-event and null-head read
    `None`). Mutation: render `newer` without `detail` (newer red)."""
    assert ag.provenance_text(cause, detail, "7", _HEAD) == text


def test_provenance_text_words_a_draft_origin_record():
    """Literal beside the parametrization. Mutation: drop the `draft` branch (raises)."""
    assert ag.provenance_text("draft", ["shipmate / apply / dev / app"], "7", _HEAD) == (
        "the plan records of shipmate / apply / dev / app say their plan's push landed on a draft, "
        "and no ready-for-review run of the head that deferred to plan run 7 is listed, so nothing "
        "authorizes it"
    )


def test_newest_autoplan_selects_by_id_not_by_creation():
    """The greatest id is created first here. Mutation: select by `created_at` (run 5)."""
    newest, _ = _newest(
        json.dumps(listed_autoplan(5, _HEAD, created_at="2026-11-15T22:47:49Z")),
        json.dumps(listed_autoplan(12, _HEAD, created_at="2026-11-15T22:47:48Z")),
    )
    assert newest["id"] == 12


def _jobs_body(kind, **over):
    """`fixtures/jobs-<kind>.json`, each job with `over` set on it. `deferred` is hand-built
    from the `draft-skipped` capture: `shipmate / plan / defer` `success`, `shipmate / plan /
    summary` `skipped`; no run had a `defer` job then. Replace it with a raw capture once the live
    check records one. `zero-cell-router` is synthetic, no router capture of this shape: the
    raw zero-cell capture with the `shipmate / ` segment added to every job name."""
    body = json.loads(jobs_text(kind))
    body["jobs"] = [job | over for job in body["jobs"]]
    return json.dumps(body)


def _jobs_argv(run_id):
    return ["gh", "api", f"repos/o/r/actions/runs/{run_id}/jobs?filter=latest&per_page=100&page=1"]


def _walk(rows, jobs=None):
    """`newest_autoplan` over listing `rows`, each jobs read of run id `k` answered by
    `jobs[k]` (raised when an exception), and every argv it ran."""
    argv = []

    def run(args):
        argv.append(args)
        if args == autoplans_read("o/r", _HEAD):
            return "".join(json.dumps(row) + "\n" for row in rows)
        answer = (jobs or {})[int(args[2].split("/")[5])]
        if isinstance(answer, BaseException):
            raise answer
        return answer

    return ag.newest_autoplan("o/r", _HEAD, run=run), argv


def _ended(run_id, conclusion="success", status="completed"):
    return listed_autoplan(run_id, _HEAD, status=status, conclusion=conclusion, run_attempt=1)


_EARLIER, _READY = _ended(5), _ended(9)
#: The jobs of a run that planned.
_PLANNED = _jobs_body("zero-cell-router")


def test_newest_autoplan_reads_past_a_deferred_ready_run():
    """The listing is in ascending id order; run 9's jobs, then run 5's, are read once each.
    Mutation: drop the skip (return the newest run, R). Mutation: drop `_walk`'s sort (run 5
    is read first and returns unread past)."""
    newest, argv = _walk([_EARLIER, _READY], {9: _jobs_body("deferred"), 5: _PLANNED})
    assert newest == {
        "id": 5,
        "event": "pull_request_target",
        "head_sha": _HEAD,
        "created_at": AUTOPLAN_CREATED,
        "actor": {"login": "k3np"},
        "triggering_actor": {"login": "k3np"},
        "status": "completed",
        "conclusion": "success",
        "run_attempt": 1,
    }
    assert argv == [autoplans_read("o/r", _HEAD), _jobs_argv(9), _jobs_argv(5)]


def test_newest_autoplan_returns_a_cancelled_ready_run_after_one_jobs_read():
    """Its jobs are read once, for the route. Mutation: read past any completed run whose jobs
    are deferred (run 5 returns)."""
    ready = _ended(9, conclusion="cancelled")
    newest, argv = _walk([_EARLIER, ready], {9: _jobs_body("deferred")})
    assert (newest, argv) == (ready, [autoplans_read("o/r", _HEAD), _jobs_argv(9)])


@pytest.mark.parametrize("status", ["queued", "in_progress"])
def test_newest_autoplan_returns_a_live_ready_run_after_one_jobs_read(status):
    """Its jobs are read once, for the route. Mutation: skip any run whose jobs show `shipmate /
    plan / defer` success, whatever its listed state (run 5 returns)."""
    ready = _ended(9, conclusion=None, status=status)
    newest, argv = _walk([_EARLIER, ready], {9: _jobs_body("deferred")})
    assert (newest, argv) == (ready, [autoplans_read("o/r", _HEAD), _jobs_argv(9)])


@pytest.mark.parametrize(
    ("status", "runner"), [("queued", 0), ("waiting", None)], ids=["queued-0", "waiting-null"]
)
def test_a_detect_cancelled_before_a_runner_did_not_plan(status, runner):
    """A `detect` listed `queued` or `waiting` `cancelled` with runner 0 or null, the shapes
    sample runs 46268829353 and 46253526552 list for a job cancelled before a runner took it,
    has ended. Mutation: raise unless `status == "completed"` in `planned` -- ValueError,
    red."""
    detect = {"name": "shipmate / plan / detect", "status": status, "conclusion": "cancelled"}
    assert ag.planned([{**detect, "runner_id": runner}]) is False


def test_a_detect_completed_with_an_empty_conclusion_cannot_tell():
    """An ended `detect` with no conclusion fails closed. Mutation: return `False` in
    `planned` when `concluded` reads None -- no raise, red."""
    with pytest.raises(ValueError, match="detect ended with no conclusion"):
        ag.planned([{"name": "shipmate / plan / detect", "status": "completed", "conclusion": ""}])


def test_a_queued_detect_with_a_runner_has_not_ended():
    """A `detect` listed `queued` with a conclusion and runner 5 is no ended shape, so the
    caller cannot tell. Mutation: test the raw `conclusion` for a str in place of `ended` in
    `planned`'s raise -- False, red."""
    detect = {"name": "shipmate / plan / detect", "status": "queued", "conclusion": "cancelled"}
    with pytest.raises(ValueError, match="is 'queued' in a run that has ended"):
        ag.planned([{**detect, "runner_id": 5}])


def test_newest_autoplan_returns_a_ready_run_that_did_not_defer():
    """A draft-skipped run lists `shipmate / plan / detect` skipped but no `shipmate / plan /
    defer`. Mutation: `deferred` reads only `detect` skipped (R is skipped, E returns)."""
    newest, argv = _walk([_EARLIER, _READY], {9: _jobs_body("router-draft-skipped-47722205710")})
    assert (newest, argv) == (_READY, [autoplans_read("o/r", _HEAD), _jobs_argv(9)])


def test_newest_autoplan_returns_a_ready_run_whose_jobs_carry_another_attempt():
    """A re-run made the deferred run live again. Mutation: drop the attempt comparison."""
    newest, argv = _walk([_EARLIER, _READY], {9: _jobs_body("deferred", run_attempt=2)})
    assert (newest, argv) == (_READY, [autoplans_read("o/r", _HEAD), _jobs_argv(9)])


def test_newest_autoplan_reads_jobs_at_another_attempt_again():
    """Jobs at another attempt than the listing (a lagging read) are not cached: the next walk
    reads them again and, now at the listed attempt, reads past the deferred run to run 5.
    Mutation: cache the listing whatever the jobs' attempt (the second walk returns run 9)."""
    argv, answers = [], [_jobs_body("deferred", run_attempt=2), _jobs_body("deferred"), _PLANNED]

    def run(args):
        argv.append(args)
        if args == autoplans_read("o/r", _HEAD):
            return "".join(json.dumps(row) + "\n" for row in [_EARLIER, _READY])
        return answers.pop(0)

    newest = [ag.newest_autoplan("o/r", _HEAD, run=run) for _ in range(2)]
    assert newest == [_READY, _EARLIER]
    assert argv == [autoplans_read("o/r", _HEAD), _jobs_argv(9)] * 2 + [_jobs_argv(5)]


def test_newest_autoplan_raises_value_error_on_an_incomplete_jobs_listing():
    """The listing counts one job more than it returns. Mutation: read an incomplete listing as
    not deferred (R returns)."""
    body = json.loads(_jobs_body("deferred"))
    body["total_count"] += 1
    with pytest.raises(ValueError, match=r"^the jobs of autoplan run 9 could not be listed$"):
        _walk([_EARLIER, _READY], {9: json.dumps(body)})


def test_newest_autoplan_returns_a_newest_run_that_did_not_defer_after_one_jobs_read():
    """Mutation: return a completed successful run before reading its jobs (the argv lacks the
    read)."""
    newest, argv = _walk([_ended(3), _EARLIER], {5: _jobs_body("zero-cell-router")})
    assert (newest, argv) == (_EARLIER, [autoplans_read("o/r", _HEAD), _jobs_argv(5)])


def test_newest_autoplan_reads_past_two_deferred_runs():
    """Mutation: skip at most one run (run 7 returns)."""
    deferred = _jobs_body("deferred")
    newest, argv = _walk([_EARLIER, _READY, _ended(7)], {9: deferred, 7: deferred, 5: _PLANNED})
    assert newest == _EARLIER
    assert argv == [autoplans_read("o/r", _HEAD), _jobs_argv(9), _jobs_argv(7), _jobs_argv(5)]


def test_newest_autoplan_reads_an_ended_runs_jobs_once_per_process():
    """Two walks of one listing read the listing twice and the jobs of runs 9 and 5 once each: a
    wave cell re-reads the newest autoplan. Mutation: read the jobs on every call (the cache
    unread)."""
    argv = []

    def run(args):
        argv.append(args)
        if args == autoplans_read("o/r", _HEAD):
            return "".join(json.dumps(row) + "\n" for row in [_EARLIER, _READY])
        return _jobs_body("deferred")

    newest = [ag.newest_autoplan("o/r", _HEAD, run=run) for _ in range(2)]
    assert newest == [_EARLIER, _EARLIER]
    assert argv == [
        autoplans_read("o/r", _HEAD),
        _jobs_argv(9),
        _jobs_argv(5),
        autoplans_read("o/r", _HEAD),
    ]


def test_newest_autoplan_returns_a_lone_completed_run_after_one_jobs_read():
    """A deferred run always has an earlier one; the lone run's jobs are read for its route.
    Mutation: return `runs[-1]` unread (the argv lacks its jobs read)."""
    newest, argv = _walk([_READY], {9: _jobs_body("deferred")})
    assert (newest, argv) == (_READY, [autoplans_read("o/r", _HEAD), _jobs_argv(9)])


_NO_JOBS = json.dumps({"total_count": 0, "jobs": []})


def test_newest_autoplan_returns_a_lone_ended_run_listing_no_job(sleeps):
    """The last run is returned without a deferred check, so an empty listing does not raise,
    and an ended empty listing costs one read. Mutations: drop `listed is runs[-1] or` from
    `_walk` (`ValueError`); re-read an ended empty listing (five reads)."""
    newest, argv = _walk([_READY], {9: _NO_JOBS})
    assert (newest, argv, sleeps) == (_READY, [autoplans_read("o/r", _HEAD), _jobs_argv(9)], [])


def test_newest_autoplan_never_reads_below_a_run_that_answers():
    """Run 5's jobs read would fail, but newer run 48511710164 routed and did not defer. Mutation:
    route-read every listed run before walking (run 5's read raises)."""
    failed = SystemExit("command failed (1): gh api x\nHTTP 502")
    jobs = {5: failed, **_TRIO_JOBS}
    assert _walk([_EARLIER, _A], jobs) == (
        _A,
        [autoplans_read("o/r", _HEAD), _jobs_argv(48511710164)],
    )
    ag.deferred_runs.clear()
    assert _source([_EARLIER, _A], jobs) == (
        (48511710164, 48511710164),
        [autoplans_read("o/r", _HEAD), _jobs_argv(48511710164)],
    )


def test_newest_autoplan_reads_an_ended_run_past_the_bound_once_per_process(sleeps):
    """An ended run whose route never settled reads True after `ROUTE_READS` reads, and that
    answer is fixed. Mutation: cache only a settled listing (the second walk reads 5 times
    again)."""
    argv = []

    def run(args):
        argv.append(args)
        if args == autoplans_read("o/r", _HEAD):
            return json.dumps(_READY) + "\n"
        return _route_body("edit-first-read")

    newest = [ag.newest_autoplan("o/r", _HEAD, run=run) for _ in range(2)]
    listing = autoplans_read("o/r", _HEAD)
    assert newest == [_READY, _READY]
    assert argv == [listing, *[_jobs_argv(9)] * 5, listing]


#: Push run 1000 by `k3np` and the ready-for-review run 1001 its clicker `octocat` started.
_CLICKER = {"login": "octocat"}
_PUSH = listed_autoplan(1000, _HEAD, status="completed", conclusion="success", run_attempt=1)
_CLICK = listed_autoplan(
    1001,
    _HEAD,
    status="completed",
    conclusion="success",
    run_attempt=1,
    actor=_CLICKER,
    triggering_actor=_CLICKER,
)
_LIVE = {**_CLICK, "status": "in_progress", "conclusion": None}


def _source(rows, jobs):
    """`auto_source`'s `(plan id, authorizer id)` over listing `rows`, each jobs read of run
    id `k` answered by `jobs[k]`, and every argv it ran."""
    argv = []

    def run(args):
        argv.append(args)
        if args == autoplans_read("o/r", _HEAD):
            return "".join(json.dumps(row) + "\n" for row in rows)
        answer = jobs[int(args[2].split("/")[5])]
        if isinstance(answer, BaseException):
            raise answer
        return answer

    plan, authorizer = ag.auto_source("o/r", _HEAD, run=run)
    return (plan and plan["id"], authorizer and authorizer["id"]), argv


def _short():
    """`deferred_in_progress_jobs` counting one job more than it lists."""
    body = json.loads(deferred_in_progress_jobs())
    body["total_count"] += 1
    return json.dumps(body)


def _defer_running():
    """`deferred_in_progress_jobs` with `shipmate / plan / defer` itself still `in_progress`."""
    body = json.loads(deferred_in_progress_jobs())
    for job in body["jobs"]:
        if job["name"] == "shipmate / plan / defer":
            job |= {"status": "in_progress", "conclusion": None}
    return json.dumps(body)


_BOTH, _TOP = [1001, 1000], [1001]


@pytest.mark.parametrize(
    ("rows", "jobs", "expected", "reads"),
    [
        pytest.param(
            [_CLICK, _PUSH], _jobs_body("deferred"), (1000, 1001), _BOTH, id="ended-deferred"
        ),
        pytest.param(
            [_PUSH, _LIVE], deferred_in_progress_jobs(), (1000, 1001), _BOTH, id="dispatching"
        ),
        pytest.param(
            [_PUSH, _CLICK], deferred_auto_failed_jobs(), (1000, 1001), _BOTH, id="dispatch-failed"
        ),
        pytest.param([_PUSH, _LIVE], _defer_running(), (1001, 1001), _TOP, id="defer-running"),
        pytest.param(
            [_PUSH, {**_LIVE, "status": "queued"}],
            json.dumps({"total_count": 0, "jobs": []}),
            (1001, 1001),
            [1001] * 5,
            id="queued-no-jobs",
        ),
        pytest.param([_PUSH, _CLICK], _PLANNED, (1001, 1001), _TOP, id="planned"),
        pytest.param(
            [{**_PUSH, "conclusion": "failure"}, _CLICK],
            _jobs_body("deferred"),
            (1001, 1001),
            _BOTH,
            id="plan-failed",
        ),
        pytest.param(
            [{**_PUSH, "head_sha": "b" * 40}, _CLICK],
            _jobs_body("deferred"),
            (1001, 1001),
            _BOTH,
            id="plan-of-another-head",
        ),
    ],
)
def test_auto_source_names_the_plan_and_the_run_that_authorizes_it(
    rows, jobs, expected, reads, sleeps
):
    """One listing, then run 1001's jobs once, and run 1000's once when 1001 deferred; a live run
    listing no job is read `ROUTE_READS` times (5). Mutation: return `(plan, plan)` (every deferred
    row names 1000 twice). Mutation: pass `live=False` for a running `T` (dispatching names 1001
    twice). Mutation: make `deferred` require every other job `skipped` or `success`
    (dispatch-failed names 1001 twice). Mutation: treat any in-progress run as deferred
    (defer-running names 1000). Mutation: skip the jobs read and treat the run as deferred (planned
    names 1000). Mutation: drop the plan-status check (plan-failed names 1000). Mutation: drop the
    head check (plan-of-another-head names 1000). Mutation: raise on a live run's empty jobs listing
    as on an ended one (queued-no-jobs raises `ValueError`). Mutation: call `autoplan_runs` twice
    (the argv lists it twice)."""
    assert _source(rows, {1001: jobs, 1000: _PLANNED}) == (
        expected,
        [autoplans_read("o/r", _HEAD), *map(_jobs_argv, reads)],
    )


def test_auto_source_raises_on_a_live_runs_short_jobs_listing(sleeps):
    """A short listing may hide `defer`; it is read `ROUTE_READS` times first. Mutation: treat a
    live run's short listing as not deferred (1001 names itself twice)."""
    with pytest.raises(ValueError, match="the jobs of autoplan run 1001 could not be listed"):
        _source([_PUSH, _LIVE], {1001: _short()})


def test_auto_source_of_an_empty_listing_is_none_twice():
    """Mutation: return `None` (unpacking it raises)."""
    assert _source([], {}) == ((None, None), [autoplans_read("o/r", _HEAD)])


def test_a_failed_dispatch_leaves_the_ready_run_read_past_by_newest_autoplan():
    """Its job-level `continue-on-error` leaves the run `success`. Mutation: make `deferred`
    require every other job `skipped` or `success` (run 1001 returns)."""
    newest, argv = _walk([_PUSH, _CLICK], {1001: deferred_auto_failed_jobs(), 1000: _PLANNED})
    assert (newest, argv) == (
        _PUSH,
        [autoplans_read("o/r", _HEAD), _jobs_argv(1001), _jobs_argv(1000)],
    )


def test_auto_source_does_not_cache_a_running_runs_jobs():
    """Two reads while run 1001 dispatches read its jobs twice: it may yet be re-run. Ended run
    1000's are read once. Mutation: cache the listing of a run still running (the second read
    skips the jobs)."""
    argv = []

    def run(args):
        argv.append(args)
        if args == autoplans_read("o/r", _HEAD):
            return "".join(json.dumps(row) + "\n" for row in [_PUSH, _LIVE])
        return deferred_in_progress_jobs()

    sources = [ag.auto_source("o/r", _HEAD, run=run) for _ in range(2)]
    assert sources == [(_PUSH, _LIVE)] * 2
    assert argv == [
        autoplans_read("o/r", _HEAD),
        _jobs_argv(1001),
        _jobs_argv(1000),
        autoplans_read("o/r", _HEAD),
        _jobs_argv(1001),
    ]


@pytest.mark.parametrize("name", ["shipmate / plan / defer", "shipmate / plan / detect"])
def test_deferred_raises_value_error_on_two_jobs_of_one_name(name):
    """Mutation: drop the count check (two `defer` jobs read as deferred, two `detect` as
    not)."""
    jobs = json.loads(_jobs_body("deferred"))["jobs"]
    with pytest.raises(ValueError):
        ag.deferred([*jobs, next(j for j in jobs if j["name"] == name)])


def test_newer_plan_names_a_counted_run_over_an_incomplete_listing():
    """Mutations: test `complete` first (the counted run reads as a listing failure); name the
    last counted run."""
    runs = [{"id": 4}, {"id": 9}]
    assert ag.newer_plan(runs, False) == ("newer-plan", {"id": 4})
    assert ag.newer_plan([], False) == ("plan-listing", None)
    assert ag.newer_plan([], True) is None


@pytest.mark.parametrize(
    ("status", "text"),
    [
        (
            "completed",
            (
                "shipmate plan run 9 of this pull request planned after plan run 4, which this "
                "auto apply applies; review its plan if it published one, then comment "
                "`shipmate apply`; if it published none, comment `shipmate plan`"
            ),
        ),
        (
            "in_progress",
            (
                "shipmate plan run 9 of this pull request is in progress and newer than plan run "
                "4, which this auto apply applies; wait for it to finish, review its plan if it "
                "published one, then comment `shipmate apply`; if it published none, comment "
                "`shipmate plan`"
            ),
        ),
        (
            "waiting",
            (
                "shipmate plan run 9 of this pull request is waiting and newer than plan run 4, "
                "which this auto apply applies; wait for it to finish, review its plan if it "
                "published one, then comment `shipmate apply`; if it published none, comment "
                "`shipmate plan`"
            ),
        ),
    ],
)
def test_newer_plan_text_names_both_remedies(status, text):
    """Mutations: the fixed remedy `review its plan, then comment `shipmate apply`` (each
    differs); word the raw status without `status_text` (in_progress differs)."""
    assert ag.newer_plan_text({"id": 9, "status": status}, "4") == text


_OUTSIDE = (
    "the run's jobs are not named under the `shipmate` entry job: `shipmate.yml` is not the "
    "published file (another caller job, or a job beside it): move any other job to its own "
    "workflow file, take the published file with `scripts/repin <consumer> <tag> --write-fence`, "
    "land it on the default branch, then push a commit to the pull request"
)


def _raw_jobs(kind):
    """The jobs of `fixtures/jobs-<kind>.json`: a raw capture named before the entry point, or
    a router capture."""
    return json.loads(jobs_text(kind))["jobs"]


def _claim_and_facts():
    """The raw zero-cell capture cut to `plan / claim` and `plan / facts`: a live run created
    before the entry point may list only these yet."""
    return [j for j in _raw_jobs("zero-cell") if j["name"] in ("plan / claim", "plan / facts")]


@pytest.mark.parametrize("reader", [ag.planned, ag.deferred], ids=["planned", "deferred"])
@pytest.mark.parametrize(
    "jobs",
    [_raw_jobs("zero-cell"), _raw_jobs("draft-skipped"), _claim_and_facts()],
    ids=["zero-cell", "draft-skipped", "claim-and-facts"],
)
def test_a_run_with_a_job_outside_the_entry_job_cannot_tell(reader, jobs):
    """Raw captures of runs whose consumer job was `plan`: no `shipmate / plan / detect` there is
    no proof the run did not plan. Mutations: drop the `_refuse_outside_entry` call from
    `planned` -- the planned rows return False; drop it from `deferred` -- the deferred rows
    return False."""
    with pytest.raises(ValueError) as exc:
        reader(jobs)
    assert str(exc.value) == _OUTSIDE


@pytest.mark.parametrize(
    "names",
    [
        ["Plan / detect"],
        ["ship / plan / detect"],
        ["plan / claim"],
        ["shipmate / plan / claim", "shipmate / plan / detect", "drift / sweep"],
    ],
    ids=["capitalized-caller", "renamed-caller", "claim-only", "mixed"],
)
def test_a_listing_with_a_job_outside_the_entry_job_cannot_tell(names):
    """A plan job named under any caller but `shipmate`, or one stray job beside the entry
    job's, is no proof the run did not plan. Mutations: test for the `plan / ` prefix the
    pre-entry runs used -- capitalized-caller and renamed-caller return False; refuse only when
    no job is named under `shipmate / ` -- mixed returns False."""
    jobs = [{"name": n, "status": "completed", "conclusion": "success"} for n in names]
    assert ag.outside_entry(jobs) is True
    with pytest.raises(ValueError) as exc:
        ag.planned(jobs)
    assert str(exc.value) == _OUTSIDE


def _probe_router_names():
    """Job names of the `probe-entry` runs in `fixtures/jobs-router-probe.txt`, copied byte for
    byte from a probe on ship-iac/repo-example-stacks at 897459e and fcd931d: a consumer job
    `shipmate` calling a router whose jobs `plan`, `release`, `comment` and `apply` call
    reusable workflows, listed `<name> TAB <status> TAB <conclusion> TAB <seconds>` under a
    `## <workflow>@<sha>` header, skipped rows and a re-run attempt included."""
    names, entry = [], False
    for line in (FIXTURES / "jobs-router-probe.txt").read_text(encoding="utf-8").splitlines():
        if line.startswith("## "):
            entry = line.startswith("## probe-entry@")
        elif entry and "\t" in line:
            names.append(line.split("\t")[0])
    return names


def test_no_router_listing_is_outside_the_entry_job():
    """An empty listing is not either. Mutation: refuse an empty listing -- red."""
    names = _probe_router_names()
    assert len(names) == 18
    assert all(n.startswith("shipmate / ") for n in names)
    assert ag.outside_entry([{"name": n} for n in names]) is False
    assert ag.outside_entry(_raw_jobs("zero-cell-router")) is False
    assert ag.outside_entry([]) is False


def test_a_draft_autoplan_neither_planned_nor_deferred():
    """`fixtures/jobs-router-draft-push-48068388248.json`: `gh api --paginate
    repos/ship-iac/repo-example-workspaces/actions/runs/48068388248/jobs`, unfiltered, captured
    2026-12-08, engine at 45d6d4ba. A draft autoplan: `draft` success, `defer` and `detect`
    skipped. Mutations: `planned` returns `conclusion is not None` -- red; `deferred` reads only
    `detect` -- red; `outside_entry` refuses a name ending `/ draft` -- red."""
    jobs = _raw_jobs("router-draft-push-48068388248")
    assert ag.planned(jobs) is False
    assert ag.deferred(jobs) is False


def test_a_ready_click_that_did_not_defer_planned():
    """`fixtures/jobs-router-ready-click-48068579901.json`: `gh api --paginate
    repos/ship-iac/repo-example-workspaces/actions/runs/48068579901/jobs`, unfiltered, captured
    2026-12-08, engine at 45d6d4ba. A ready-for-review run: `defer` success without deferring,
    `detect` success over two cells. Mutations: `planned` returns `conclusion != "success"` --
    red; `deferred` reads only `defer` -- red; `outside_entry` refuses a name ending `/ draft` --
    red."""
    jobs = _raw_jobs("router-ready-click-48068579901")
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
    draft-push capture's one literal matrix row, `skipped`. `facts` stays `success`: that job
    does not refuse a fork. `claim`, `progress`, `defer-auto`, `gate-hold` and `outcome` are
    `skipped` in the capture already, as their `if:` clauses skip them for a fork. Mutations:
    leave `summary` `success` -- red; keep the `dev-eu` plan cell beside the matrix row -- red;
    `deferred` compares each job's `status` only -- red; `planned` returns `conclusion is not None`
    -- red."""
    matrix_row = next(
        j
        for j in _raw_jobs("router-draft-push-48068388248")
        if j["name"].startswith("shipmate / plan / ${{")
    ) | {"run_id": 48068579901}
    changed = {
        "shipmate / plan / defer": "skipped",
        "shipmate / plan / detect": "failure",
        "shipmate / plan / summary": "skipped",
    }
    jobs, placed = [], False
    for job in _raw_jobs("router-ready-click-48068579901"):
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


#: Raw jobs listings of `ship-iac/repo-example-stacks` runs, engine at 5612eb17, each saved
#: unfiltered from `gh api --paginate repos/ship-iac/repo-example-stacks/actions/runs/<id>/jobs`.
#: gh version at capture: unknown; captured 2026-12-10 via gh api --paginate. Keyed by what the
#: run shows:
_ROUTES = {
    # 48511812657, a title edit: seven route rows `completed` `skipped`, at 09:11:23Z.
    "edit": "router-edit-48511812657",
    # 48511574029, a title edit, read 0.8 s after it was listed (09:09:12Z): two route rows,
    # no `shipmate / plan` row yet, while the run already read `completed` `skipped`.
    "edit-first-read": "router-edit-first-read-48511574029",
    # The same run 5 s after it completed (09:09:27Z): all seven route rows.
    "edit-settled": "router-edit-48511574029",
    # 48513459892, a `closed` run 0.9 s after it was listed (09:20:13Z): `shipmate / release /
    # release` `queued`, `shipmate / plan` `completed` `skipped`.
    "closed-live": "router-closed-live-48513459892",
    # The same run 5 s after it completed (09:20:32Z).
    "closed": "router-closed-48513459892",
    # 48511710164, a push autoplan that planned one cell (09:11:21Z).
    "plan": "router-trio-plan-48511710164",
    # 48511841960, a ready-for-review run that deferred to 48511710164 (09:11:25Z).
    "deferred": "router-trio-deferred-48511841960",
    # The same run 0.9 s after it was listed, waiting (09:10:46Z): `shipmate / plan / claim`,
    # `draft` and `defer` `pending`.
    "ready-waiting": "router-ready-waiting-48511841960",
    # 48512314447, a push autoplan the base-change run cancelled mid-plan (09:15:23Z).
    "retarget-cancelled": "router-retarget-cancelled-48512314447",
    # 48513042069, a ready-for-review run cancelled while queued (09:20:00Z): `claim`, `draft`
    # and `defer` `cancelled`, no `shipmate / plan` row.
    "queued-cancelled": "router-queued-ready-cancelled-48513042069",
}


def _route(kind):
    return _raw_jobs(_ROUTES[kind])


def _route_body(kind):
    return jobs_text(_ROUTES[kind])


#: A `shipmate / plan` row not yet `completed`: constructed, no capture lists one.
_PLAN_ROW_QUEUED = [{"name": "shipmate / plan", "status": "queued", "conclusion": None}]


@pytest.mark.parametrize(
    ("jobs", "live", "expected"),
    [
        pytest.param(_route("edit"), False, False, id="edit"),
        pytest.param(_route("edit"), True, False, id="edit-live"),
        pytest.param(_route("edit-settled"), False, False, id="edit-settled"),
        pytest.param(_route("closed"), False, False, id="closed"),
        pytest.param(_route("closed-live"), True, False, id="closed-live"),
        pytest.param(_route("plan"), False, True, id="plan"),
        pytest.param(_route("deferred"), False, True, id="deferred"),
        pytest.param(_route("ready-waiting"), True, True, id="ready-waiting"),
        pytest.param(_route("retarget-cancelled"), False, True, id="retarget-cancelled"),
        pytest.param(_route("queued-cancelled"), False, True, id="queued-cancelled"),
        pytest.param(_route("edit-first-read"), True, None, id="first-read-live"),
        pytest.param(_route("edit-first-read"), False, True, id="first-read-ended"),
        pytest.param([], True, None, id="empty-live"),
        pytest.param([], False, True, id="empty-ended"),
        pytest.param(_PLAN_ROW_QUEUED, True, None, id="plan-row-queued-live"),
        pytest.param(_PLAN_ROW_QUEUED, False, True, id="plan-row-queued-ended"),
        pytest.param(_raw_jobs("zero-cell"), True, True, id="outside-entry-live"),
    ],
)
def test_plan_routed_reads_each_listing(jobs, live, expected):
    """Mutations: return True on a `shipmate / plan` row `completed` `skipped` (edit and closed
    red); require every route row `completed` (closed-live red); return None for a live run in
    place of True on a `CALLER_PREFIX` row (ready-waiting red); return False for an undecided
    live listing (first-read-live and empty-live red); read a `shipmate / plan` row that is not
    `completed` as skipped (plan-row-queued-live and -ended red); return None for an ended run
    (first-read-ended, empty-ended red); raise on an ended shape other than the two
    (empty-ended raises); raise on an `outside_entry` listing (outside-entry-live raises)."""
    assert ag.plan_routed(jobs, live=live) is expected


@pytest.mark.parametrize("kind", ["edit", "edit-settled", "closed"])
def test_an_edit_or_closed_run_neither_planned_nor_deferred(kind):
    """`gate-status` reads these through `planned` unchanged. Mutation: `planned` returns True
    on no `detect` job (red)."""
    assert (ag.planned(_route(kind)), ag.deferred(_route(kind))) == (False, False)


def test_the_route_reads_span_twice_the_settle_time():
    """Edit and `closed` runs listed every route row within 5.6 s of their first listing.
    Mutation: `ROUTE_READS = 1` or `ROUTE_GAP = 2` (red)."""
    assert (ag.ROUTE_READS, ag.ROUTE_GAP) == (5, 5)


def _route_reads(listed, answers):
    """`_routed` over run `listed`, each jobs read answered by the next of `answers` (raised when
    an exception), and every argv it ran."""
    argv = []

    def run(args):
        argv.append(args)
        answer = answers.pop(0)
        if isinstance(answer, BaseException):
            raise answer
        return answer

    return ag._routed("o/r", listed, run), argv


_LIVE_EDIT = listed_autoplan(
    48511574029, _HEAD, status="in_progress", conclusion=None, run_attempt=1
)
_ENDED_EDIT = {**_LIVE_EDIT, "status": "completed", "conclusion": "skipped"}


def test_routed_reads_a_live_run_again_until_its_route_settles(sleeps):
    """Mutations: `ROUTE_READS = 1` (None after one read); read an undecided listing as decided
    (None after one read); sleep before the first read (two sleeps)."""
    routed, argv = _route_reads(
        _LIVE_EDIT, [_route_body("edit-first-read"), _route_body("edit-settled")]
    )
    assert routed == (False, _route("edit-settled"))
    assert argv == [_jobs_argv(48511574029)] * 2
    assert sleeps == [ag.ROUTE_GAP]


def test_routed_gives_up_undetermined_after_route_reads(sleeps):
    """Mutations: read once more or once less (the argv differs); return False past the bound
    (False)."""
    routed, argv = _route_reads(_LIVE_EDIT, [_route_body("edit-first-read")] * 9)
    assert routed == (None, _route("edit-first-read"))
    assert argv == [_jobs_argv(48511574029)] * ag.ROUTE_READS
    assert sleeps == [ag.ROUTE_GAP] * (ag.ROUTE_READS - 1)


def test_routed_reads_a_live_run_that_cannot_be_listed_as_undetermined(sleeps):
    """A live run's failed reads are read again and stay undetermined. Mutation: raise on a live
    run's failed read as on an ended one (ValueError)."""
    failed = SystemExit("::error::command failed (1): gh api")
    routed, argv = _route_reads(_LIVE_EDIT, [failed] * ag.ROUTE_READS)
    assert routed == (None, None)
    assert len(argv) == ag.ROUTE_READS


def test_routed_raises_on_an_ended_run_that_cannot_be_listed():
    """A run listed `completed` `success` with an older run listed, whose jobs every reader
    read before routes were read. Every reader maps the `ValueError` to a refusal or `UNREAD`.
    Mutation: read every ended run's failed read as a candidate (returns, no raise)."""
    failed = SystemExit("::error::command failed (1): gh api")
    with pytest.raises(ValueError, match=r"^the jobs of autoplan run 48511574029 could not"):
        _route_reads({**_ENDED_EDIT, "conclusion": "success"}, [failed])


_FAILED_READ = SystemExit("command failed (1): gh api x\nHTTP 404")


def test_newest_autoplan_keeps_an_oldest_run_whose_jobs_cannot_be_listed():
    """Run 9 deferred; oldest run 5's failed read leaves it the answer, as on main, which
    returned it unread. Mutation: raise on every ended run's failed read (`ValueError`)."""
    newest, argv = _walk([_EARLIER, _READY], {9: _jobs_body("deferred"), 5: _FAILED_READ})
    assert (newest, argv) == (
        _EARLIER,
        [autoplans_read("o/r", _HEAD), _jobs_argv(9), _jobs_argv(5)],
    )


def test_a_failed_top_run_whose_jobs_cannot_be_listed_stays_the_answer():
    """Run 9 ended `failure`; main returned it unread from both readers. Mutation: raise on
    every ended run's failed read (`ValueError`)."""
    failed = _ended(9, conclusion="failure")
    jobs = {9: _FAILED_READ, 5: _PLANNED}
    top = [autoplans_read("o/r", _HEAD), _jobs_argv(9)]
    assert _walk([_EARLIER, failed], jobs) == (failed, top)
    assert _source([_EARLIER, failed], jobs) == ((9, 9), top)


def test_routed_reads_an_ended_run_with_no_route_row_again(sleeps):
    """An ended run listed two of its seven route rows for a few seconds. Mutation: decide an
    ended run on its first listing (True after one read)."""
    routed, argv = _route_reads(
        _ENDED_EDIT, [_route_body("edit-first-read"), _route_body("edit-settled")]
    )
    assert routed == (False, _route("edit-settled"))
    assert argv == [_jobs_argv(48511574029)] * 2
    assert sleeps == [ag.ROUTE_GAP]


def test_routed_reads_an_ended_run_once_per_process():
    """Mutations: cache nothing (two reads); cache a live run's listing (see the live test)."""
    argv = []

    def run(args):
        argv.append(args)
        return _route_body("edit")

    ended = {**_ENDED_EDIT, "id": 48511812657}
    assert [ag._routed("o/r", ended, run)[0] for _ in range(2)] == [False, False]
    assert argv == [_jobs_argv(48511812657)]


def test_routed_reads_a_live_run_on_every_call():
    """Mutation: cache a live run's listing (one read)."""
    argv = []

    def run(args):
        argv.append(args)
        return _route_body("ready-waiting")

    ready = listed_autoplan(48511841960, _HEAD, status="pending", conclusion=None, run_attempt=1)
    assert [ag._routed("o/r", ready, run)[0] for _ in range(2)] == [True, True]
    assert argv == [_jobs_argv(48511841960)] * 2


_A = listed_autoplan(48511710164, _HEAD, status="completed", conclusion="success", run_attempt=1)
_E = listed_autoplan(48511812657, _HEAD, status="completed", conclusion="skipped", run_attempt=1)
_R = listed_autoplan(48511841960, _HEAD, status="completed", conclusion="success", run_attempt=1)
#: A live run whose jobs read `edit-first-read` on every read: undetermined, and an older plan.
_U = _LIVE_EDIT
_P = listed_autoplan(5, _HEAD, status="completed", conclusion="success", run_attempt=1)
_TRIO_JOBS = {
    5: _route_body("plan"),
    48511710164: _route_body("plan"),
    48511812657: _route_body("edit"),
    48511841960: _route_body("deferred"),
    48511574029: _route_body("edit-first-read"),
}


def test_newest_autoplan_steps_past_an_edit_run():
    """Mutation: drop the step-past from `_walk` (E returns)."""
    newest, argv = _walk([_A, _E], _TRIO_JOBS)
    assert newest == _A
    assert argv == [autoplans_read("o/r", _HEAD), _jobs_argv(48511812657), _jobs_argv(48511710164)]


def test_newest_autoplan_reads_past_a_deferred_run_and_an_edit_run():
    """Mutations: drop the step-past from `_walk` (E returns); stop at a deferred run (R
    returns)."""
    newest, argv = _walk([_A, _E, _R], _TRIO_JOBS)
    assert newest == _A
    assert argv == [
        autoplans_read("o/r", _HEAD),
        _jobs_argv(48511841960),
        _jobs_argv(48511812657),
        _jobs_argv(48511710164),
    ]


def test_newest_autoplan_of_a_lone_edit_run_is_none_after_one_read():
    """Mutation: return `runs[-1]` unread (E returns, no jobs read)."""
    assert _walk([_E], _TRIO_JOBS) == (
        None,
        [autoplans_read("o/r", _HEAD), _jobs_argv(48511812657)],
    )


def test_newest_autoplan_returns_an_undetermined_live_run(sleeps):
    """Main's answer for a live run. Mutations: read an undetermined live listing as False (P
    returns); raise `ValueError` on it (raises)."""
    newest, argv = _walk([_P, _U], _TRIO_JOBS)
    assert newest == _U
    assert argv == [autoplans_read("o/r", _HEAD)] + [_jobs_argv(48511574029)] * ag.ROUTE_READS


def test_newest_autoplan_keeps_an_ended_run_of_another_shape_a_candidate(sleeps):
    """An ended run listing no job (cancelled before any job) stays the candidate after one read,
    as on main. Mutations: raise on an ended shape other than the edit and `closed` ones
    (raises); re-read an ended empty listing (five reads)."""
    empty = json.dumps({"total_count": 0, "jobs": []})
    cancelled = listed_autoplan(9, _HEAD, status="completed", conclusion="cancelled", run_attempt=1)
    newest, argv = _walk([_P, cancelled], {9: empty, **_TRIO_JOBS})
    assert newest == cancelled
    assert argv == [autoplans_read("o/r", _HEAD), _jobs_argv(9)]


def test_auto_source_drops_an_edit_run_before_choosing_the_top():
    """Mutation: keep E as `T` (E names itself twice)."""
    assert _source([_A, _E], _TRIO_JOBS) == (
        (48511710164, 48511710164),
        [autoplans_read("o/r", _HEAD), _jobs_argv(48511812657), _jobs_argv(48511710164)],
    )


def test_auto_source_names_the_plan_a_ready_run_deferred_to_past_an_edit_run():
    """Mutations: keep E as `T` (E names itself twice); drop the step-past from `_walk` (E is
    the plan, not `success`, so R names itself twice)."""
    assert _source([_A, _E, _R], _TRIO_JOBS) == (
        (48511710164, 48511841960),
        [
            autoplans_read("o/r", _HEAD),
            _jobs_argv(48511841960),
            _jobs_argv(48511812657),
            _jobs_argv(48511710164),
        ],
    )


def test_newest_autoplan_returns_a_deferred_run_over_only_edit_runs():
    """No run below R routed, so the deferred run read past is the answer. Mutation: drop
    `passed = listed` (None returns)."""
    assert _walk([_E, _R], _TRIO_JOBS) == (
        _R,
        [autoplans_read("o/r", _HEAD), _jobs_argv(48511841960), _jobs_argv(48511812657)],
    )


def test_auto_source_of_a_deferred_run_over_only_edit_runs_names_it_twice():
    """R deferred, but the only older run is an edit run, so no plan is left. Mutation: drop the
    `plan is None` check (indexing None raises `TypeError`)."""
    assert _source([_E, _R], _TRIO_JOBS) == (
        (48511841960, 48511841960),
        [autoplans_read("o/r", _HEAD), _jobs_argv(48511841960), _jobs_argv(48511812657)],
    )


def test_auto_source_of_only_edit_runs_is_none_twice():
    """Mutation: return the last run unread when every run reads False (E names itself)."""
    assert _source([_E], _TRIO_JOBS) == (
        (None, None),
        [autoplans_read("o/r", _HEAD), _jobs_argv(48511812657)],
    )


def test_auto_source_returns_an_undetermined_live_top_as_main_does(sleeps):
    """Main (544525ab) answers `(U, U)` here too: an undetermined top takes today's path."""
    assert _source([_P, _U], _TRIO_JOBS)[0] == (48511574029, 48511574029)
