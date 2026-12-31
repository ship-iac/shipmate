"""`scripts/state-confirm` and `actions/state-confirm`: one cell's `save` job, which runs no
pull-request code, passes only when no apply of the cell may have left its state unwritten.

Threat model: an accidental edit that (a) passes a failed state write or a cancelled apply, (b)
reads an apply that may have run as one that did not (an empty output, a carried row, a listing
that failed or is short), or (c) passes over an earlier attempt whose state is not confirmed.
The gh call is stubbed: `listed_jobs` for the run's jobs.
"""

import ast
import json

import pytest
from _loader import ENGINE, action_yaml, load_script, setup_cancelled_job

sc = load_script("state-confirm")

LEVEL = "apply / run / waves / lane 0 of 1 / L0-W0"
APPLY = f"{LEVEL} / dev-eu / stacks/app / apply"
SAVE = f"{LEVEL} / dev-eu / stacks/app / save"
STARTED = [
    {"name": "Pre-apply check", "conclusion": "success"},
    {"name": "Apply the cell", "conclusion": "success"},
]
NOT_STARTED = [
    {"name": "Pre-apply check", "conclusion": "failure"},
    {"name": "Apply the cell", "conclusion": "skipped"},
]
OWN_ID = 900


def _apply(attempt, steps=STARTED, *, started_at=None, conclusion="success"):
    return {
        "id": 100 + attempt,
        "run_attempt": attempt,
        "name": APPLY,
        "status": "completed",
        "conclusion": conclusion,
        "started_at": started_at or f"2026-11-17T19:4{attempt}:00Z",
        "steps": steps,
    }


def _carried(attempt, source):
    """An `apply` row a re-run lists again under `attempt` without running it: the source
    row's name and start, no steps."""
    return {**source, "id": 100 + attempt, "run_attempt": attempt, "steps": []}


def _save(attempt, conclusion, steps=()):
    return {
        "id": OWN_ID if conclusion is None else 200 + attempt,
        "run_attempt": attempt,
        "name": SAVE,
        "status": "in_progress" if conclusion is None else "completed",
        "conclusion": conclusion,
        "started_at": f"2026-11-17T19:5{attempt}:00Z",
        "steps": list(steps),
    }


#: `sc.REMEDY` written out.
_REMEDY = (
    "Never re-run this job or its workflow run. While this cell's apply check is held, a "
    "shipmate apply of this head refuses it; an apply of a later head or of another pull "
    "request is not held and can create the same resources again. Before you apply or merge "
    "any plan of this stack in this environment, on any pull request, follow "
    "docs/troubleshooting.md section The apply step ran and its state is not confirmed."
)
_NOT_WRITTEN = "OpenTofu could not write the state"
_CANCELLED = "the apply was cancelled while it ran"
_UNREADABLE = "the run's job listing failed or does not list this job"


def _earlier(attempts):
    return f"run attempts {attempts} of this cell may have applied without a confirmed state"


def _unknown(state):
    return f"the apply job's state output reads {state!r} after its apply may have run"


def _refusal(reason, stack="stacks/app"):
    return f"::error::{reason}, so the state of dev-eu / {stack} is not confirmed. {_REMEDY}"


class _Job:
    """`main` with gh stubbed. `jobs` is the run's listing (None: it failed); a `short` one
    fails only its count. `calls` records every listing."""

    def __init__(self, monkeypatch, *, state, attempt=1, jobs=None, short=False, **env):
        self.calls = []
        base = {
            "STACK": "stacks/app",
            "ENV_NAME": "dev-eu",
            "STATE": state,
            "JOB_ID": str(OWN_ID),
            "GITHUB_RUN_ATTEMPT": str(attempt),
            "GITHUB_RUN_ID": "77",
            "GITHUB_REPOSITORY": "o/r",
        }
        for k, v in {**base, **env}.items():
            monkeypatch.setenv(k, v)

        def listed(repo, run_id, run=None, *, counted=False, job_filter="latest"):
            self.calls.append((repo, run_id, job_filter, counted))
            return None if counted and short else jobs

        monkeypatch.setattr(sc, "listed_jobs", listed)

    def __call__(self):
        try:
            sc.main()
        except SystemExit as exc:
            return exc.code
        return 0


LISTED = [("o/r", "77", "all", True)]


@pytest.mark.parametrize("value", ["ended", "not-applied"])
def test_attempt_one_passes_without_any_call(monkeypatch, capsys, value):
    """A pass prints one line. Mutation: list the run before the attempt-1 pass."""
    job = _Job(monkeypatch, state=f"{value} attempt=1")
    assert (job(), job.calls) == (0, [])
    assert (
        capsys.readouterr().out == "state-confirm: the state of dev-eu / stacks/app is confirmed\n"
    )


@pytest.mark.parametrize(("own", "n"), [(1, 1), (2, 2), (2, 1)], ids=["first", "own", "carried"])
@pytest.mark.parametrize(
    ("value", "reason"), [("state-not-written", _NOT_WRITTEN), ("cancelled", _CANCELLED)]
)
def test_an_unwritten_state_or_a_cancelled_apply_refuses(monkeypatch, own, n, value, reason):
    """The listing would pass each case. Mutations: pass on `cancelled`; pass on
    `state-not-written`; refuse only a value of this attempt."""
    jobs = [_apply(1), _save(1, "success"), _carried(2, _apply(1)), _save(2, None)]
    job = _Job(monkeypatch, state=f"{value} attempt={n}", attempt=own, jobs=jobs)
    assert (job(), job.calls) == (_refusal(reason), [])


@pytest.mark.parametrize(
    ("steps", "conclusion", "runner", "expected"),
    [
        (NOT_STARTED, "failure", 7, 0),
        ([], "cancelled", 0, 0),
        (STARTED, "failure", 7, _refusal(_unknown(""))),
        (
            [STARTED[0], {**STARTED[1], "conclusion": None}],
            "failure",
            7,
            _refusal(_unknown("")),
        ),
        ([], "failure", 0, 0),
        ([], "failure", 7, _refusal(_unknown(""))),
        ([], "success", 0, _refusal(_unknown(""))),
    ],
    ids=[
        "skipped",
        "cancelled-pending",
        "started",
        "lost-runner",
        "rejected-deployment",
        "no-steps-runner-took",
        "no-steps-success",
    ],
)
def test_attempt_one_with_an_empty_output_reads_the_apply_row(
    monkeypatch, steps, conclusion, runner, expected
):
    """An `apply` job that failed with no steps and no runner, as one whose `<env>-apply`
    deployment was rejected, never started and passes. Mutations: pass on an empty value without
    the listing; read `steps: []` as never started (`apply-gate._applied`)."""
    jobs = [{**_apply(1, steps, conclusion=conclusion), "runner_id": runner}, _save(1, None)]
    job = _Job(monkeypatch, state="", jobs=jobs)
    assert (job(), job.calls) == (expected, LISTED)


def _captured_jobs(name):
    """The jobs of a raw `gh api` capture in `fixtures/`, its `#` header lines dropped."""
    text = (ENGINE / "scripts" / "tests" / "fixtures" / name).read_text(encoding="utf-8")
    return json.loads("".join(x for x in text.splitlines(True) if not x.startswith("#")))["jobs"]


@pytest.mark.parametrize(
    ("capture", "save_id", "run_id"),
    [
        ("jobs-cancel-waiting-46253526552.txt", "141317127369", "46253526552"),
        ("jobs-cancel-queued-46268829353.txt", "141365174051", "46268829353"),
    ],
    ids=["waiting", "queued"],
)
def test_a_cell_cancelled_before_a_runner_picked_it_up_passes(
    monkeypatch, capture, save_id, run_id
):
    """Sample runs, their listings as captured: s0's `apply` stays `waiting` or `queued`
    `cancelled` with no steps and runner 0, its state output empty. Mutation: read the
    conclusion only under `completed` in `apply-gate.concluded` -- both refuse, red."""
    job = _Job(
        monkeypatch,
        state="",
        jobs=_captured_jobs(capture),
        STACK="stacks/m37b/s0",
        JOB_ID=save_id,
        GITHUB_RUN_ID=run_id,
    )
    assert (job(), job.calls) == (0, [("o/r", run_id, "all", True)])


def test_a_cell_cancelled_while_its_job_was_set_up_passes(monkeypatch):
    """Testbed run 52114460279: the `apply` job as captured, its state output empty. Mutation:
    drop the setup branch of `apply-gate._applied` -- refuses, red."""
    apply = setup_cancelled_job()
    save = {**_save(1, None), "name": apply["name"].removesuffix("apply") + "save"}
    job = _Job(monkeypatch, state="", jobs=[apply, save], STACK="bench/l0", ENV_NAME="dev")
    assert (job(), job.calls) == (0, LISTED)


def test_an_early_cell_whose_wait_failed_passes(monkeypatch):
    """No later step ran, so its state output is empty. Mutation: read a skipped `Apply the cell`
    as applied in `apply-gate._applied` -- refuses, red."""
    steps = [
        {"name": "Wait for the stage's release", "conclusion": "failure"},
        {"name": "Pre-apply check", "conclusion": "skipped"},
        {"name": "Apply the cell", "conclusion": "skipped"},
    ]
    job = _Job(monkeypatch, state="", jobs=[_apply(1, steps, conclusion="failure"), _save(1, None)])
    assert (job(), job.calls) == (0, LISTED)


_ONE_UNSTARTED = [_apply(1, NOT_STARTED), _save(1, None)]


@pytest.mark.parametrize(
    ("jobs", "reason"),
    [
        (None, _UNREADABLE),
        ([_apply(1, NOT_STARTED)], _UNREADABLE),
        ([_save(1, None)], _unknown("")),
        (
            [{**j, "name": j["name"].replace("lane 0 of 1 / ", "")} for j in _ONE_UNSTARTED],
            "the stage path 'apply / run / waves' does not end in a lane",
        ),
    ],
    ids=["failed", "own-job-unlisted", "no-apply-row", "no-lane"],
)
def test_an_unreadable_listing_refuses(monkeypatch, jobs, reason):
    """Mutations: pass when the listing fails; read a listing without this job as nothing
    unconfirmed; read a missing `apply` row as never started."""
    job = _Job(monkeypatch, state="", jobs=jobs)
    assert (job(), job.calls) == (_refusal(reason), LISTED)


_A1 = _apply(1)
_RERUN_FAILED = [_A1, _save(1, "failure"), _carried(2, _A1), _save(2, None)]


def test_a_short_listing_refuses(monkeypatch):
    """A listing short of its `total_count` could hide an earlier attempt. Mutation: list with
    `counted=False`."""
    job = _Job(monkeypatch, state="ended attempt=2", attempt=2, jobs=_RERUN_FAILED, short=True)
    assert (job(), job.calls) == (_refusal(_UNREADABLE), LISTED)


@pytest.mark.parametrize("state", ["ended attempt=1", ""], ids=["carried-output", "no-output"])
def test_rerun_failed_jobs_refuses_over_the_unconfirmed_attempt(monkeypatch, state):
    """ "Re-run failed jobs" after attempt 1 applied and its save failed: `apply` is carried,
    with its output or none. Mutations: ignore earlier attempts; count a carried row as an apply
    of its re-run attempt (`apply-gate.attempts`), so an empty output reads as unknown."""
    job = _Job(monkeypatch, state=state, attempt=2, jobs=_RERUN_FAILED)
    assert (job(), job.calls) == (_refusal(_earlier("1")), LISTED)


@pytest.mark.parametrize("state", ["ended attempt=1", ""], ids=["carried-output", "no-output"])
def test_rerun_failed_jobs_passes_over_a_confirmed_attempt(monkeypatch, state):
    """Attempt 1's `save` confirmed the state and failed at its check write. Mutations: refuse
    every carried value; the old `apply-gate.STATE_STEP`."""
    confirmed = [
        {"name": "Confirm the cell's state", "conclusion": "success"},
        {"name": "Complete this cell's apply check", "conclusion": "failure"},
    ]
    jobs = [_A1, _save(1, "failure", confirmed), _carried(2, _A1), _save(2, None)]
    job = _Job(monkeypatch, state=state, attempt=2, jobs=jobs)
    assert (job(), job.calls) == (0, LISTED)


@pytest.mark.parametrize("value", ["ended", "not-applied"])
def test_a_carried_value_of_an_unlisted_attempt_refuses(monkeypatch, value):
    """The listing holds no row of attempt 1, so it proves nothing about it. Mutation: accept a
    carried value whose attempt is not listed."""
    jobs = [_carried(2, _A1), _save(2, None)]
    job = _Job(monkeypatch, state=f"{value} attempt=1", attempt=2, jobs=jobs)
    assert (job(), job.calls) == (_refusal(_earlier("1")), LISTED)


def test_a_second_rerun_of_failed_jobs_names_only_the_attempt_that_applied(monkeypatch):
    """Attempts 2 and 3 each re-ran only the failed `save`, carrying `apply`. Mutation: count
    carried rows as applies of their re-run attempt (`apply-gate.attempts`), which names attempts
    1 and 2."""
    jobs = [
        _A1,
        _save(1, "failure"),
        _carried(2, _A1),
        _save(2, "failure"),
        _carried(3, _A1),
        _save(3, None),
    ]
    job = _Job(monkeypatch, state="ended attempt=1", attempt=3, jobs=jobs)
    assert job() == _refusal(_earlier("1"))


@pytest.mark.parametrize("value", ["ended", "not-applied"])
def test_rerun_all_jobs_refuses_over_an_unconfirmed_attempt(monkeypatch, value):
    """Mutation: pass on a value of this attempt whatever the attempt."""
    own = _apply(2) if value == "ended" else _apply(2, NOT_STARTED, conclusion="failure")
    jobs = [_A1, _save(1, "failure"), own, _save(2, None)]
    job = _Job(monkeypatch, state=f"{value} attempt=2", attempt=2, jobs=jobs)
    assert (job(), job.calls) == (_refusal(_earlier("1")), LISTED)


@pytest.mark.parametrize("value", ["ended", "not-applied"])
def test_rerun_all_jobs_passes_over_confirmed_attempts(monkeypatch, value):
    """Mutation: refuse every value past attempt 1."""
    own = _apply(2) if value == "ended" else _apply(2, NOT_STARTED, conclusion="failure")
    jobs = [_A1, _save(1, "success"), own, _save(2, None)]
    job = _Job(monkeypatch, state=f"{value} attempt=2", attempt=2, jobs=jobs)
    assert (job(), job.calls) == (0, LISTED)


def test_a_cell_that_moved_stage_refuses_over_the_earlier_stages_attempt(monkeypatch):
    """A changed `needs` edge moved the cell from lane 1 of 2, `L0-W1` (attempt 1) to lane 0 of 1,
    `L0-W2` (attempt 2). Mutation: read the rows of this job's stage only (`cell_rows` at
    `level_of`) -- passes, red."""
    earlier = [_A1, _save(1, "failure")]
    own = [_apply(2, NOT_STARTED, conclusion="failure"), _save(2, None)]
    jobs = [
        {**j, "name": j["name"].replace("lane 0 of 1 / L0-W0", "lane 1 of 2 / L0-W1")}
        for j in earlier
    ] + [{**j, "name": j["name"].replace("L0-W0", "L0-W2")} for j in own]
    job = _Job(monkeypatch, state="not-applied attempt=2", attempt=2, jobs=jobs)
    assert job() == _refusal(_earlier("1"))


def test_two_unconfirmed_earlier_attempts_refuse_naming_both(monkeypatch):
    """Mutation: name only the newest."""
    jobs = [
        _A1,
        _save(1, "failure"),
        _apply(2, started_at="2026-11-17T19:49:00Z"),
        _save(2, "failure"),
        _apply(3, NOT_STARTED, conclusion="failure"),
        _save(3, None),
    ]
    job = _Job(monkeypatch, state="not-applied attempt=3", attempt=3, jobs=jobs)
    assert job() == _refusal(_earlier("1, 2"))


@pytest.mark.parametrize(
    "state",
    [
        "",
        "garbage",
        "ended",
        "ended attempt=3",
        "ended attempt=02",
        "Ended attempt=2",
        "ended attempt=2 ",
        "none attempt=2",
        "missing attempt=2",
        f"{'0' * 64} attempt=2",
    ],
)
def test_an_unknown_value_after_an_own_apply_refuses(monkeypatch, state):
    """Attempt 2 ran its own `apply`, which started `Apply the cell`. Mutations: read an
    empty value as `not-applied`; accept a value naming a later attempt; accept any word before
    `attempt=`."""
    jobs = [_A1, _save(1, "success"), _apply(2), _save(2, None)]
    job = _Job(monkeypatch, state=state, attempt=2, jobs=jobs)
    assert (job(), job.calls) == (_refusal(_unknown(state)), LISTED)


def test_a_rerun_cell_cancelled_while_pending_passes(monkeypatch):
    """Attempt 1 applied and was confirmed; attempt 2's own `apply` was cancelled before it
    started, so it lists no steps under a new start. Mutation: refuse every empty value."""
    pending = {**_apply(2, [], conclusion="cancelled"), "runner_id": 0}
    jobs = [_A1, _save(1, "success"), pending, _save(2, None)]
    job = _Job(monkeypatch, state="", attempt=2, jobs=jobs)
    assert (job(), job.calls) == (0, LISTED)


@pytest.mark.parametrize(
    "script", ["state-confirm", "apply-comment", "apply-detect", "post-merge-detect"]
)
def test_the_section_a_script_names_is_a_heading(script):
    """Mutations: reword the heading in `docs/troubleshooting.md`; reword the section name in one
    of the scripts."""
    name = "The apply step ran and its state is not confirmed"
    page = (ENGINE / "docs" / "troubleshooting.md").read_text(encoding="utf-8")
    assert f"### {name}" in page.splitlines()
    tree = ast.parse((ENGINE / "scripts" / script).read_text(encoding="utf-8"))
    texts = [n.value for n in ast.walk(tree) if isinstance(n, ast.Constant)]
    assert any(name in t for t in texts if isinstance(t, str))


def test_the_action_runs_the_script_with_its_inputs():
    """Mutations: `continue-on-error: true` on the step; `STATE` from `inputs.stack`; make
    `job-id` optional."""
    action = action_yaml("state-confirm")
    required = {k: v["required"] for k, v in action["inputs"].items()}
    assert required == dict.fromkeys(("stack", "environment", "state", "job-id"), True)
    assert action["runs"] == {
        "using": "composite",
        "steps": [
            {
                "name": "Confirm the state",
                "shell": "bash",
                "env": {
                    "GH_TOKEN": "${{ github.token }}",
                    "STACK": "${{ inputs.stack }}",
                    "ENV_NAME": "${{ inputs.environment }}",
                    "STATE": "${{ inputs.state }}",
                    "JOB_ID": "${{ inputs.job-id }}",
                },
                "run": 'python3 "$GITHUB_ACTION_PATH/../../scripts/state-confirm"',
            }
        ],
    }
