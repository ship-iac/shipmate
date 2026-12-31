"""Tests for `scripts/wait-release`. The gh double replaces `subprocess.run` under
`_shipmate.run`, answers the one job list the script may ask for and drives one fake clock with
`_shipmate._sleep`. Its script of answers repeats the last one."""

import json
import subprocess

import _shipmate
import pytest
from _loader import load_script

wr = load_script("wait-release")

JOBS = "repos/acme/demo/actions/runs/123/attempts/2/jobs?per_page=100&page=1"
WAVES = "shipmate / apply / run / waves"
STAGE = f"{WAVES} / lane 0 of 2 / L0-W1"
BESIDE = f"{STAGE} / entry-beside"
OWN = 77
REMEDY = (
    "Other cells may have applied. Comment the same command again; after an automatic apply, "
    "comment `shipmate apply`, which can also apply other environments' pending cells."
)
LATE = "the stage was not released within 600 s"
#: gh's text for a 404, which no read retries.
E404 = ("fail", "", "gh: Not Found (HTTP 404)")
HANG = ("hang", "", "")


def step(name="Release the stage", status="completed", conclusion="success"):
    return {"name": name, "status": status, "conclusion": conclusion}


def row(name, steps=(), status="in_progress", conclusion=None, **more):
    job = {"name": name, "status": status, "conclusion": conclusion, "runner_id": 5}
    return {**job, "run_attempt": 2, "steps": list(steps), **more}


def listing(*rows, stack="stacks/app", own=None, total=None):
    """The job list of `rows` beside this cell's own job."""
    own = own or f"{STAGE} / dev-eu / {stack} / apply"
    jobs = [{**row(own), "id": OWN}, *({"id": 100 + i, **r} for i, r in enumerate(rows))]
    count = len(jobs) if total is None else total
    return ("ok", json.dumps({"total_count": count, "jobs": jobs}), "")


RELEASED = listing(row(BESIDE, [step()]))
WAITING = listing(row(BESIDE, [step(status="in_progress", conclusion=None)]))


class Run:
    """The waiting cell: environment, fake clock and gh. Times count from the wait's start."""

    def __init__(self, monkeypatch, capsys):
        self.capsys = capsys
        self.now = 0.0
        self.asked, self.slept = [], []
        self.answers = [RELEASED]
        self.cost = 0.0
        env = {
            "GH_TOKEN": "token",
            "GITHUB_REPOSITORY": "acme/demo",
            "GITHUB_RUN_ID": "123",
            "GITHUB_RUN_ATTEMPT": "2",
            "JOB_ID": str(OWN),
            "ENV_NAME": "dev-eu",
            "STACK": "stacks/app",
        }
        for key, value in env.items():
            monkeypatch.setenv(key, value)
        monkeypatch.setattr(_shipmate.subprocess, "run", self.gh)
        monkeypatch.setattr(_shipmate, "_sleep", self.sleep)
        monkeypatch.setattr(_shipmate, "_clock", lambda: self.now)

    def sleep(self, seconds):
        self.slept.append(seconds)
        if len(self.slept) > 1000:
            raise AssertionError("more than 1000 sleeps: the wait does not stop")
        self.now += seconds

    def gh(self, args, *, capture_output, input, env, timeout):
        assert args[:3] == ["gh", "api", JOBS]
        self.asked.append(self.now)
        kind, stdout, stderr = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        if kind == "hang":
            self.now += timeout
            raise subprocess.TimeoutExpired(args, timeout)
        self.now += self.cost
        code = 0 if kind == "ok" else 1
        return subprocess.CompletedProcess(args, code, stdout.encode(), stderr.encode())

    def go(self):
        try:
            _shipmate.run_annotated(wr.main)
            code = 0
        except SystemExit as exc:
            code = exc.code
        out = self.capsys.readouterr()
        self.out, self.err = out.out, out.err
        return code

    def assert_refused(self, reason, stack="stacks/app"):
        """Exit 1 with one error line, whole; a failed read's warnings may stand before it."""
        assert self.go() == 1
        errors = [x for x in self.err.splitlines() if not x.startswith(("::warning::", "::notice"))]
        assert errors == [f"::error::{reason}, so dev-eu / {stack} did not apply. {REMEDY}"]


@pytest.fixture
def gh(monkeypatch, capsys):
    return Run(monkeypatch, capsys)


def test_the_steps_success_ends_the_wait_while_the_job_still_runs(gh):
    """Mutation: wait for the job's end."""
    gh.answers = [listing(), WAITING, RELEASED]
    gh.cost = 0.25
    assert gh.go() == 0
    assert (gh.slept, gh.err) == ([0.5, 0.5], "")
    assert gh.out == "wait-release: waited 1.8 s, 3 reads\n"


def test_a_job_an_earlier_attempt_ran_releases_the_cell(gh):
    """Mutation: skip a row of another `run_attempt`."""
    gh.answers = [listing(row(BESIDE, [step()], "completed", "success", run_attempt=1))]
    assert gh.go() == 0


@pytest.mark.parametrize("conclusion", ["failure", "cancelled"])
def test_the_steps_success_counts_in_a_job_that_ended_badly(gh, conclusion):
    """Mutation: refuse an ended job before reading its step."""
    gh.answers = [listing(row(BESIDE, [step(), step("later")], "completed", conclusion))]
    assert gh.go() == 0


@pytest.mark.parametrize(
    "rows",
    [
        pytest.param([row(BESIDE, [step("Release the stage's locks")])], id="longer-step"),
        pytest.param([row(BESIDE, [step("Post Release the stage")])], id="post-step"),
        pytest.param([row(BESIDE, [step("Guard the earlier stages")])], id="other-step"),
        pytest.param([row(f"{STAGE} / entry", [step()])], id="entry"),
        pytest.param([row(f"{WAVES} / lane 1 of 2 / L0-W1 / entry-beside", [step()])], id="lane"),
        pytest.param([row(f"{WAVES} / lane 0 of 2 / L0-W0 / entry-beside", [step()])], id="stage"),
        pytest.param([row(f"other / {BESIDE}", [step()])], id="longer-prefix"),
        pytest.param([row(f"{BESIDE} / x", [step()])], id="longer-job"),
        pytest.param([row(BESIDE, [step(status="in_progress", conclusion=None)])], id="running"),
        pytest.param([row(BESIDE, [step(status="queued", conclusion=None)])], id="pending"),
        pytest.param([row(BESIDE, [step(status="in_progress")])], id="success-while-running"),
        pytest.param([row(BESIDE, [step(status=None)])], id="success-null-status"),
        pytest.param(
            [row(BESIDE, [{"name": "Release the stage", "conclusion": "success"}])],
            id="success-without-status",
        ),
        pytest.param([row(BESIDE, status="queued", runner_id=0)], id="queued-job"),
        pytest.param([row(BESIDE)], id="no-steps"),
        pytest.param([row(BESIDE, steps=[None, "x"])], id="odd-steps"),
        pytest.param([{**row(BESIDE), "steps": None}], id="null-steps"),
        pytest.param([], id="no-job"),
    ],
)
def test_anything_but_this_stages_release_waits(gh, rows):
    """Mutations: match the step by prefix or by substring; compare the stage key without its
    lane; compare the lane without the stage; match the job by suffix or by prefix; read a step
    with no conclusion as an end; accept a step that is completed or has `success`; read `steps`
    unchecked."""
    gh.answers = [listing(*rows)] * 3 + [RELEASED]
    assert gh.go() == 0
    assert len(gh.asked) == 4


def test_a_list_without_this_job_waits(gh):
    """Mutation: refuse when the own job is not listed."""
    jobs = [{**row(BESIDE, [step()]), "id": 100}]
    gh.answers = [("ok", json.dumps({"total_count": 1, "jobs": jobs}), ""), RELEASED]
    assert gh.go() == 0
    assert len(gh.asked) == 2


@pytest.mark.parametrize("conclusion", ["failure", "cancelled", "skipped", "timed_out", None])
def test_a_step_that_ended_otherwise_refuses_at_once(gh, conclusion):
    """Mutations: accept any end; accept `skipped`; wait on."""
    gh.answers = [listing(row(BESIDE, [step(conclusion=conclusion)]))]
    gh.assert_refused(f"the step 'Release the stage' of {BESIDE} ended with {conclusion!r}")
    assert len(gh.asked) == 1


RUNNING_STEP = step(status="in_progress", conclusion=None)


@pytest.mark.parametrize(
    "beside",
    [
        pytest.param(row(BESIDE, [step("mark")], "completed", "success"), id="success"),
        pytest.param(row(BESIDE, [step("mark")], "completed", "failure"), id="failure"),
        pytest.param(row(BESIDE, [], "completed", "skipped", runner_id=None), id="skipped"),
        pytest.param(row(BESIDE, [RUNNING_STEP], "completed", "cancelled"), id="lost-runner"),
        pytest.param(row(BESIDE, [], "queued", "cancelled", runner_id=0), id="never-ran"),
    ],
)
def test_a_job_that_ended_without_the_release_refuses_at_once(gh, beside):
    """Mutations: accept the job's `success`; read `status == "completed"` for
    `apply-gate.ended` -- `never-ran` waits on; read an unfinished step before the job's end."""
    gh.answers = [listing(beside)]
    gh.assert_refused(f"the job {BESIDE} ended without releasing the stage")
    assert len(gh.asked) == 1


@pytest.mark.parametrize(
    ("rows", "reason"),
    [
        ([row(BESIDE, [step()])] * 2, f"the job {BESIDE} is listed twice"),
        (
            [row(BESIDE, [step(), step()])],
            f"the job {BESIDE} lists the step 'Release the stage' twice",
        ),
    ],
    ids=["job", "step"],
)
def test_a_doubled_release_refuses(gh, rows, reason):
    """Mutations: read the first of two jobs; read the first of two steps."""
    gh.answers = [listing(*rows)]
    gh.assert_refused(reason)


@pytest.mark.parametrize("stack", ["stacks/a / x", "stacks/a / L1-W1", "a / L0-W0 / b / apply"])
def test_a_stack_path_that_holds_the_separator_finds_its_stage(gh, monkeypatch, stack):
    """Mutation: take the stage from `apply-gate.level_of`."""
    monkeypatch.setenv("STACK", stack)
    gh.answers = [listing(row(BESIDE, [step()]), stack=stack)]
    assert gh.go() == 0
    assert len(gh.asked) == 1


@pytest.mark.parametrize(
    "own",
    [
        f"{STAGE} / dev-eu / stacks/app / save",
        f"{STAGE} / dev-us / stacks/app / apply",
        f"{STAGE} / x-dev-eu / stacks/app / apply",
        f"{WAVES} / dev-eu / stacks/app / apply",
        "L0-W1 / dev-eu / stacks/app / apply",
        STAGE,
        "apply",
    ],
)
def test_an_own_job_of_another_name_refuses(gh, own):
    """Mutations: drop the check of the stage segment; drop the check of the cell's name; match
    the cell without the ` / ` before it."""
    gh.answers = [listing(row(BESIDE, [step()]), own=own)]
    gh.assert_refused(f"this job is listed as {own!r}, which is no cell of a stage")
    assert len(gh.asked) == 1


@pytest.mark.parametrize(
    "bad",
    [
        pytest.param(E404, id="failed"),
        pytest.param(listing(row(BESIDE, [step()]), total=3), id="short"),
        pytest.param(("ok", "<html>", ""), id="not-json"),
    ],
)
def test_four_failed_reads_go_on_and_five_refuse(gh, bad):
    """The short list shows the release. Mutations: `counted=False`; `MAX_ERRORS` 4 or 6; count
    the failed reads in total; pause 0.5 s after a failed read."""
    gh.answers = [bad] * 4 + [WAITING] + [bad] * 4 + [RELEASED]
    assert gh.go() == 0
    assert len(gh.asked) == 10
    assert gh.slept == [2] * 4 + [0.8] + [2] * 4
    gh.asked.clear()
    gh.answers = [bad] * 5 + [RELEASED]
    gh.assert_refused("the run's jobs could not be read 5 times in a row")
    assert len(gh.asked) == 5


def test_the_pause_grows_to_a_tenth_of_the_wait_and_leaves_a_last_read(gh):
    """Mutations: pause 0.5 s each time; divide by 20; drop the cap, so the last pause passes the
    limit; cap at `LIMIT`, so no read follows the last pause."""
    gh.answers = [WAITING]
    gh.assert_refused(LATE)
    assert gh.slept[:11] == [0.5] * 11
    grown = zip(gh.asked[11:], gh.slept[11:-1], strict=False)
    assert all(pause == pytest.approx(at / 10) for at, pause in grown)
    assert gh.asked[-1] == gh.now == pytest.approx(595)
    assert 50 < len(gh.asked) < 70
    assert gh.out == f"wait-release: waited 595.0 s, {len(gh.asked)} reads\n"


def test_a_last_read_that_hangs_ends_at_the_limit(gh):
    """Mutation: drop `gh_deadline`."""
    gh.answers = [WAITING] * 61 + [HANG]
    gh.assert_refused(LATE)
    assert gh.asked[-1] == pytest.approx(595)
    assert gh.now == pytest.approx(600)


def test_a_call_that_hangs_is_killed_and_asked_again(gh):
    """Mutation: drop the timeout of a call, so the release is seen after 122 s."""
    gh.answers = [HANG, RELEASED]
    assert gh.go() == 0
    assert gh.now == 17


def test_calls_that_all_hang_end_the_wait_before_the_limit(gh):
    """Three calls a read. Mutation: drop the timeout of a call."""
    gh.answers = [HANG]
    gh.assert_refused("the run's jobs could not be read 5 times in a row")
    assert len(gh.asked) == 15
    assert gh.now < 330


@pytest.mark.parametrize(
    ("key", "value", "named"),
    [
        ("GH_TOKEN", "", "GH_TOKEN"),
        ("GITHUB_REPOSITORY", "", "GITHUB_REPOSITORY"),
        ("GITHUB_RUN_ID", "1/x", "a numeric GITHUB_RUN_ID"),
        ("GITHUB_RUN_ATTEMPT", "", "a numeric GITHUB_RUN_ATTEMPT"),
        ("JOB_ID", "", "a numeric JOB_ID"),
    ],
)
def test_a_bad_environment_refuses_before_any_read(gh, monkeypatch, key, value, named):
    """Mutations: drop `unset`; drop a name from `ids`."""
    monkeypatch.setenv(key, value)
    gh.assert_refused(f"wait-release needs {named}")
    assert gh.asked == []


def test_a_stack_path_cannot_start_a_second_error(gh, monkeypatch):
    """Mutation: drop `one_line`."""
    gh.answers = [listing(own="x")]
    monkeypatch.setenv("STACK", "a\n::error::b")
    gh.assert_refused("this job is listed as 'x', which is no cell of a stage", "a | ::error::b")


def test_the_names_the_wait_reads():
    """Mutation: rename `RELEASE_STEP` or `BESIDE_JOB` in `apply-gate`."""
    assert (wr.ag.RELEASE_STEP, wr.ag.BESIDE_JOB) == ("Release the stage", "entry-beside")
