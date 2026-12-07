import json
import pathlib
from types import SimpleNamespace
from urllib.parse import unquote

import _shipmate
import pytest
from _loader import load_script

arc = load_script("apply-run-check")

_SHA = "a" * 40
_URL = "https://github.com/acme/demo/actions/runs/99"
_LIST = (
    [
        "gh",
        "api",
        "--paginate",
        (
            f"repos/acme/demo/commits/{_SHA}/check-runs"
            "?filter=all&per_page=100&check_name=shipmate%20%2F%20apply%20run"
        ),
        "--jq",
        ".check_runs[] | {id, name, status, details_url, app: {id: .app.id}}",
    ],
    None,
)
_CREATE = {
    "name": "shipmate / apply run",
    "head_sha": _SHA,
    "status": "in_progress",
    "details_url": _URL,
    "output": {
        "title": "Apply running",
        "summary": "[The apply run](https://github.com/acme/demo/actions/runs/99) is running. "
        "This check ends when the run posts its result on the pull request.",
    },
}
_POST = (["gh", "api", "-X", "POST", "repos/acme/demo/check-runs", "--input", "-"], _CREATE)
_FINISH = {
    "status": "completed",
    "conclusion": "neutral",
    "details_url": _URL,
    "output": {
        "title": "Apply ended",
        "summary": "[The apply run](https://github.com/acme/demo/actions/runs/99) ended. "
        "Its result is on the pull request.",
    },
}
_SWEEP = {
    "status": "completed",
    "conclusion": "neutral",
    "output": {
        "title": "Apply ended",
        "summary": "The linked apply run ended without ending this check. "
        "[A later apply run](https://github.com/acme/demo/actions/runs/99) ended it.",
    },
}
_SLEEP = ("sleep", 10)
_USAGE = (
    "::error::usage: apply-run-check start|finish <sha> [--kind apply|plan] "
    "[--conclusion success|failure|cancelled|neutral] [--superseded true|false] "
    "[--unpublished true|false] [--unposted true|false]"
)
_PLAN_LIST = (
    [
        "gh",
        "api",
        "--paginate",
        (
            f"repos/acme/demo/commits/{_SHA}/check-runs"
            "?filter=all&per_page=100&check_name=shipmate%20%2F%20plan%20run"
        ),
        "--jq",
        ".check_runs[] | {id, name, status, details_url, app: {id: .app.id}}",
    ],
    None,
)
#: A plan start's read of this run attempt's jobs: run 99, attempt 2.
_JOBS = (["gh", "api", "repos/acme/demo/actions/runs/99/attempts/2/jobs?per_page=100&page=1"], None)
_PLAN_POST = (
    ["gh", "api", "-X", "POST", "repos/acme/demo/check-runs", "--input", "-"],
    {
        "name": "shipmate / plan run",
        "head_sha": _SHA,
        "status": "in_progress",
        "details_url": _URL,
        "output": {
            "title": "Plan running",
            "summary": "[The plan run](https://github.com/acme/demo/actions/runs/99) is running. "
            "This check ends when the run posts its plan comment.",
        },
    },
)


_PLAN = "shipmate / plan run"


def _plan_sweep(conclusion):
    return {
        "status": "completed",
        "conclusion": conclusion,
        "output": {
            "title": "Plan ended",
            "summary": "The linked plan run ended without ending this check. "
            "[A later plan run](https://github.com/acme/demo/actions/runs/99) ended it.",
        },
    }


#: A full re-run's sweep of its earlier attempt's check: this run ended it, not a later one.
_OWN_SWEEP = {
    "status": "completed",
    "conclusion": "neutral",
    "output": {
        "title": "Plan ended",
        "summary": "[This plan run](https://github.com/acme/demo/actions/runs/99) ran again and "
        "ended its earlier attempt's check.",
    },
}


def _plan_finish(
    conclusion, title="Plan ended", ending="ended. Its result is on the pull request."
):
    return {
        "status": "completed",
        "conclusion": conclusion,
        "details_url": _URL,
        "output": {
            "title": title,
            "summary": f"[The plan run](https://github.com/acme/demo/actions/runs/99) {ending}",
        },
    }


#: A plan start's completion of the check it created after `shipmate / plan / summary` ended.
_LATE = {
    "status": "completed",
    "conclusion": "neutral",
    "output": {
        "title": "Plan ended",
        "summary": "[The plan run](https://github.com/acme/demo/actions/runs/99) ended before "
        "this check was created; its run page has the result.",
    },
}


def _patch(cid, body):
    return (["gh", "api", "-X", "PATCH", f"repos/acme/demo/check-runs/{cid}", "--input", "-"], body)


def _read(run_id):
    return (["gh", "api", f"repos/acme/demo/actions/runs/{run_id}"], None)


def _check(cid, status, url, app=42, name="shipmate / apply run"):
    return {
        "id": cid,
        "name": name,
        "status": status,
        "details_url": url,
        "app": {"id": app},
    }


def _run_url(run_id):
    return f"https://github.com/acme/demo/actions/runs/{run_id}"


_NOT_FOUND = "gh: Not Found (HTTP 404)"


def _failed(args):
    return SystemExit(f"command failed (1): {' '.join(args)}\n{_NOT_FOUND}")


def _listing(state, args):
    name = unquote(args[3].rsplit("check_name=", 1)[1])
    listing = state.listings.pop(0)
    if listing is None:
        raise _failed(args)
    return "".join(json.dumps(c) + "\n" for c in listing if c["name"] == name)


def _write(state, args):
    if args[3] == "POST" and state.post is not None:
        raise SystemExit(state.post)
    if args[3] == "PATCH" and args[4].rsplit("/", 1)[1] in state.fail:
        raise _failed(args)
    return json.dumps(state.created) if args[3] == "POST" else "{}"


def _read_answer(state, args):
    if "/attempts/" in args[2]:
        jobs = state.job_reads.pop(0) if state.job_reads else state.jobs
        if jobs is None:
            raise _failed(args)
        return json.dumps({"jobs": jobs, "total_count": len(jobs)})
    status = state.runs[args[2].rsplit("/", 1)[1]]
    if status is None:
        raise _failed(args)
    status, conclusion = status if isinstance(status, tuple) else (status, None)
    return json.dumps({"status": status, "conclusion": conclusion})


@pytest.fixture
def gh(monkeypatch, tmp_path):
    """`apply-run-check` in run 99 of acme/demo, App 42. `calls` records each call as
    `(argv, parsed stdin)` and each relist sleep as `("sleep", seconds)`; `listings` answers the
    listings in turn, each filtered by the `check_name` it asks for as GitHub does; `runs` maps
    a run id to the status its read answers, or to `(status, conclusion)`, None for a 404;
    `fail` holds the check ids whose PATCH fails; a `post` other than None is the code the
    POST's `SystemExit` carries; `created` is the POST's reply; `output` is the
    `GITHUB_OUTPUT` file; `job_reads` answers the run attempt's jobs reads in turn, then `jobs`
    each read, None for a 404; a
    listing given as None fails with a 404."""
    monkeypatch.setenv("GITHUB_SERVER_URL", "https://github.com")
    monkeypatch.setenv("GITHUB_REPOSITORY", "acme/demo")
    monkeypatch.setenv("GITHUB_RUN_ID", "99")
    monkeypatch.setenv("GITHUB_RUN_ATTEMPT", "2")
    monkeypatch.setenv("SHIPMATE_APP_ID", "42")
    output = tmp_path / "output"
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    state = SimpleNamespace(
        calls=[],
        listings=[],
        runs={},
        fail=set(),
        post=None,
        created={"id": 500},
        output=output,
        jobs=[{"name": "shipmate / plan / summary", "status": "queued"}],
        job_reads=[],
    )

    def run(args, secrets=(), stdin=None, *, env=None):
        state.calls.append((args, None if stdin is None else json.loads(stdin)))
        if args[2] == "--paginate":
            return _listing(state, args)
        if args[2] == "-X":
            return _write(state, args)
        return _read_answer(state, args)

    monkeypatch.setattr(_shipmate, "run", run)
    monkeypatch.setattr(arc, "run", run)
    monkeypatch.setattr(arc, "_sleep", lambda s: state.calls.append(("sleep", s)))
    return state


def test_the_check_name_is_one_literal():
    """Mutation: `RUN_CHECK = "apply / run"`."""
    assert _shipmate.RUN_CHECK == "shipmate / apply run"


def test_the_plan_check_name_is_one_literal():
    """Mutations: `PLAN_RUN_CHECK = "plan / run"`; drop either name from `RUN_CHECKS`."""
    assert _shipmate.PLAN_RUN_CHECK == "shipmate / plan run"
    assert _shipmate.RUN_CHECKS == ("shipmate / apply run", "shipmate / plan run")


def test_finish_completes_only_this_runs_open_app_check(gh, capsys):
    """One listing, filtered by name, then one PATCH. Mutations: drop `name=RUN_CHECK` -> the
    listing argv; match `details_url` with `startswith` -> run 999's check 3 is PATCHed too;
    drop the `status` filter -> completed check 2 is PATCHed; iterate `parse_jsonl` output
    instead of `app_runs` -> App 7's check 4 is PATCHed."""
    gh.listings = [
        [
            _check(1, "in_progress", _URL),
            _check(2, "completed", _URL),
            _check(3, "in_progress", _run_url(999)),
            _check(4, "in_progress", _URL, app=7),
        ]
    ]
    arc.main(["finish", _SHA])
    assert gh.calls == [_LIST, _patch(1, _FINISH)]
    assert capsys.readouterr() == ("", "")


def test_start_creates_then_completes_checks_of_ended_runs(gh):
    """Mutations: PATCH without the run read -> PATCH 12 and no reads; take the id with
    `rsplit("/")` -> the other repository's check 13 reads run 5 and is PATCHed; sweep this run's
    own check 14 -> a read of run 99; list before the POST -> the order."""
    gh.listings = [
        [
            _check(11, "in_progress", _run_url(7)),
            _check(12, "in_progress", _run_url(8)),
            _check(13, "in_progress", "https://github.com/other/repo/actions/runs/5"),
            _check(14, "in_progress", _URL),
        ]
    ]
    gh.runs = {"7": "completed", "8": "in_progress", "5": "completed", "99": "in_progress"}
    arc.main(["start", _SHA])
    assert gh.calls == [_POST, _LIST, _read(7), _read(8), _patch(11, _SWEEP)]


def test_an_apply_sweep_stays_neutral_whatever_the_linked_run_concluded(gh):
    """Mutation: the plan conclusion mapping for both kinds -- check 11 completes `cancelled`."""
    gh.listings = [[_check(11, "in_progress", _run_url(7))]]
    gh.runs = {"7": ("completed", "cancelled")}
    arc.main(["start", _SHA])
    assert gh.calls == [_POST, _LIST, _read(7), _patch(11, _SWEEP)]


def test_plan_start_sweeps_then_creates_the_plan_check(gh, capsys):
    """Mutations: apply's texts or name for plan -- the POST body; POST before the sweep -- the
    order; list by the apply name for both kinds -- the listing argv."""
    gh.listings = [[]]
    arc.main(["start", _SHA, "--kind", "plan"])
    assert gh.calls == [_JOBS, _PLAN_LIST, _PLAN_POST, _JOBS]
    assert capsys.readouterr() == ("", "")


@pytest.mark.parametrize(
    "jobs",
    [
        [{"name": "shipmate / plan / summary", "status": "completed"}],
        [
            {"name": "shipmate / plan / progress", "status": "in_progress"},
            {"name": "shipmate / plan / summary", "status": "completed"},
        ],
    ],
)
def test_a_late_plan_start_sweeps_and_creates_no_check(gh, capsys, jobs):
    """A start picked up after this attempt's summary ended, or a re-run of the start alone,
    would leave a check no finish ends. Mutations: drop the late read -- the POST is sent; read
    any job named `summary` -- none (pinned by the next test); return before the sweep -- no
    listing."""
    gh.jobs = jobs
    gh.listings = [[_check(12, "in_progress", _run_url(8), name=_PLAN)]]
    gh.runs = {"8": "completed"}
    arc.main(["start", _SHA, "--kind", "plan"])
    assert gh.calls == [_JOBS, _PLAN_LIST, _read(8), _patch(12, _plan_sweep("neutral"))]
    notice = (
        "::notice::this run's summary job already ended, so no shipmate / plan run check is "
        "created\n"
    )
    assert capsys.readouterr() == (notice, "")


@pytest.mark.parametrize(
    "jobs",
    [
        [{"name": "shipmate / plan / summary", "status": "queued"}],
        [{"name": "summary", "status": "completed"}],
        [],
        [
            {
                "name": "shipmate / plan / summary",
                "status": "in_progress",
                "steps": [{"name": "End the plan run check", "status": "completed"}],
            }
        ],
    ],
)
def test_a_plan_start_before_summary_ends_creates_the_check(gh, jobs):
    """No shape here re-reads after the create. Mutations: any status counts as ended -- the
    first and last cases; match the name without the caller prefix -- the second; re-read on any
    `in_progress` summary -- the last."""
    gh.jobs = jobs
    gh.listings = [[]]
    arc.main(["start", _SHA, "--kind", "plan"])
    assert gh.calls == [_JOBS, _PLAN_LIST, _PLAN_POST, _JOBS]


#: A plan start's read of the check it created, check 500.
_CHECK_READ = (["gh", "api", "repos/acme/demo/check-runs/500"], None)


@pytest.mark.parametrize(
    ("status", "tail"),
    [("in_progress", [_CHECK_READ, _patch(500, _LATE)]), ("completed", [_CHECK_READ])],
)
def test_a_summary_that_ends_while_the_check_is_created_completes_it(gh, status, tail):
    """The summary's finish may have listed before the check existed; one that found it has
    completed it, and that ending stands. Mutations: drop the recheck -- no read or PATCH; drop
    the status read -- the second case PATCHes check 500."""
    gh.job_reads = [
        [{"name": "shipmate / plan / summary", "status": "in_progress"}],
        [{"name": "shipmate / plan / summary", "status": "completed"}],
    ]
    gh.runs = {"500": status}
    gh.listings = [[]]
    arc.main(["start", _SHA, "--kind", "plan"])
    assert gh.calls == [_JOBS, _PLAN_LIST, _PLAN_POST, _JOBS, *tail]


#: The late end of a check whose summary job ended `failure` or `cancelled`: `gate-hold`'s ending.
_LATE_FAILURE = {
    "status": "completed",
    "conclusion": "failure",
    "output": {
        "title": "Plan ended",
        "summary": "[The plan run](https://github.com/acme/demo/actions/runs/99) ended before it "
        "finished publishing its result. Comment shipmate plan to plan again.",
    },
}


@pytest.mark.parametrize(
    ("conclusion", "body"),
    [("failure", _LATE_FAILURE), ("cancelled", _LATE_FAILURE), ("success", _LATE)],
)
def test_a_late_end_takes_the_summary_jobs_conclusion(gh, conclusion, body):
    """Mutations: a fixed `neutral` -- the first two cases; map only `failure` -- the second;
    `failure` for any conclusion -- the third."""
    gh.job_reads = [
        [{"name": "shipmate / plan / summary", "status": "in_progress"}],
        [{"name": "shipmate / plan / summary", "status": "completed", "conclusion": conclusion}],
    ]
    gh.runs = {"500": "in_progress"}
    gh.listings = [[]]
    arc.main(["start", _SHA, "--kind", "plan"])
    assert gh.calls == [_JOBS, _PLAN_LIST, _PLAN_POST, _JOBS, _CHECK_READ, _patch(500, body)]


@pytest.mark.parametrize(
    ("conclusion", "tail"),
    [("success", [_CHECK_READ, _patch(500, _LATE)]), ("skipped", []), ("failure", [])],
)
def test_a_succeeded_finisher_step_counts_while_its_job_runs_post_steps(gh, conclusion, tail):
    """The summary job reads `in_progress` through its post-steps after its finisher step ended;
    a skipped or failed finisher leaves the check to `gate-hold`. Mutations: read the job status
    only -- the first case; count any completed finisher -- the last two."""
    summary = {"name": "shipmate / plan / summary", "status": "in_progress"}
    step = {"name": "End the plan run check", "status": "completed", "conclusion": conclusion}
    gh.job_reads = [
        [{**summary, "steps": [{"name": "End the plan run check", "status": "queued"}]}],
        [{**summary, "steps": [step]}],
    ]
    gh.runs = {"500": "in_progress"}
    gh.listings = [[]]
    arc.main(["start", _SHA, "--kind", "plan"])
    assert gh.calls == [_JOBS, _PLAN_LIST, _PLAN_POST, _JOBS, *tail]


@pytest.mark.parametrize("status", ["queued", "waiting"])
def test_a_runnerless_cancelled_summary_has_ended(gh, capsys, status):
    """A summary cancelled before a runner took it lists `queued` or `waiting` with conclusion
    `cancelled` and `runner_id` null (`apply-gate.ended`). Mutation: restore
    `job["status"] == "completed"` in `_summary_end` -- the POST is sent."""
    gh.jobs = [
        {
            "name": "shipmate / plan / summary",
            "status": status,
            "conclusion": "cancelled",
            "runner_id": None,
            "steps": [],
        }
    ]
    gh.listings = [[]]
    arc.main(["start", _SHA, "--kind", "plan"])
    assert gh.calls == [_JOBS, _PLAN_LIST]
    assert capsys.readouterr().out.startswith("::notice::this run's summary job already ended")


def _summary_with_finisher(status, conclusion=None):
    step = {"name": "End the plan run check", "status": status, "conclusion": conclusion}
    return [{"name": "shipmate / plan / summary", "status": "in_progress", "steps": [step]}]


def test_a_summary_in_an_earlier_step_is_read_once_more(gh):
    """An earlier step can read stale too, so its state does not decide the re-read: one sleep
    and one more read, never a loop. Mutation: require every earlier step `completed` in
    `_lagging` -- no sleep or third read."""
    early = {"name": "Run summary", "status": "in_progress"}
    finisher = {"name": "End the plan run check", "status": "pending"}
    gh.jobs = [
        {"name": "shipmate / plan / summary", "status": "in_progress", "steps": [early, finisher]}
    ]
    gh.listings = [[]]
    arc.main(["start", _SHA, "--kind", "plan"])
    assert gh.calls == [_JOBS, _PLAN_LIST, _PLAN_POST, _JOBS, ("sleep", 2), _JOBS]


@pytest.mark.parametrize(
    "steps",
    [None, [], [{"name": "Run summary", "status": "in_progress"}]],
    ids=["unlisted", "none", "earlier"],
)
def test_a_summary_listing_no_finisher_row_yet_is_read_once_more(gh, steps):
    """The jobs API can list a running job before its later steps. Mutation: require a
    `FINISH_STEP` row in `_lagging` -- no sleep or third read."""
    summary = {"name": "shipmate / plan / summary", "status": "in_progress"}
    gh.jobs = [summary if steps is None else {**summary, "steps": steps}]
    gh.listings = [[]]
    arc.main(["start", _SHA, "--kind", "plan"])
    assert gh.calls == [_JOBS, _PLAN_LIST, _PLAN_POST, _JOBS, ("sleep", 2), _JOBS]


def test_a_finisher_listed_pending_is_read_once_more(gh):
    """The jobs API lists a finished step `completed` about 1 s after it ends. Mutation: drop
    the re-read -- no sleep, third read or PATCH."""
    gh.job_reads = [
        _summary_with_finisher("pending"),
        _summary_with_finisher("pending"),
        _summary_with_finisher("completed", "success"),
    ]
    gh.runs = {"500": "in_progress"}
    gh.listings = [[]]
    arc.main(["start", _SHA, "--kind", "plan"])
    assert gh.calls == [
        _JOBS,
        _PLAN_LIST,
        _PLAN_POST,
        _JOBS,
        ("sleep", 2),
        _JOBS,
        _CHECK_READ,
        _patch(500, _LATE),
    ]


def test_a_finisher_still_pending_after_the_re_read_leaves_the_check(gh):
    """One re-read, never a loop. Mutation: re-read while the finisher is listed pending (a
    `while` for the `if`) -- a fourth read."""
    gh.job_reads = [_summary_with_finisher("pending")] * 3
    gh.listings = [[]]
    arc.main(["start", _SHA, "--kind", "plan"])
    assert gh.calls == [_JOBS, _PLAN_LIST, _PLAN_POST, _JOBS, ("sleep", 2), _JOBS]


def test_a_failed_re_read_warns_and_leaves_the_check(gh, capsys):
    """Mutation: exit on the failed re-read -- SystemExit."""
    gh.job_reads = [_summary_with_finisher("pending"), _summary_with_finisher("pending"), None]
    gh.listings = [[]]
    arc.main(["start", _SHA, "--kind", "plan"])
    assert gh.calls == [_JOBS, _PLAN_LIST, _PLAN_POST, _JOBS, ("sleep", 2), _JOBS]
    assert capsys.readouterr().err.endswith(
        "::warning::could not read the jobs of run 99 attempt 2; the check stays open\n"
    )


#: Raw: `gh api` of `repos/ship-iac/repo-example-stacks/actions/runs/47722290560/attempts/2/`
#: `jobs?per_page=100` (gh 2.93.0) saved to a file (not a TTY) on 2026-12-07, after a re-run
#: of that run's failed jobs. Its `facts`, `defer` and `detect` were carried: attempt-1
#: `started_at` and runner, `completed`.
_RERUN = json.loads(
    (
        pathlib.Path(__file__).parent
        / "fixtures"
        / "jobs-router-rerun-failed-attempt2-47722290560.json"
    ).read_text(encoding="utf-8")
)["jobs"]
_SUMMARY = next(j for j in _RERUN if j["name"] == "shipmate / plan / summary")
#: Derived from `_RERUN`: its summary carried as a re-run of `progress` alone carries it, with
#: attempt 1's times. Carried rows list `completed` at the new attempt
#: (probe runs 47656542583, 47656553192 and 47656563514, 2026-12-06).
_CARRIED = [
    {**j, "started_at": "2026-12-07T00:26:17Z", "completed_at": "2026-12-07T00:26:40Z"}
    if j is _SUMMARY
    else j
    for j in _RERUN
]


@pytest.mark.parametrize("jobs", [_RERUN, _CARRIED], ids=["raw", "derived-carried"])
def test_a_re_run_of_progress_alone_creates_no_check(gh, capsys, jobs):
    """A failed-jobs re-run lists the jobs it carried `completed` at the new attempt, so a
    re-run `progress` reads the carried summary ended. Mutation: drop the rows that started
    before attempt 2 (`started_at` before `2026-12-07T00:38:16Z`) in `_summary_ended` -- the
    derived case POSTs."""
    gh.jobs = jobs
    gh.listings = [[]]
    arc.main(["start", _SHA, "--kind", "plan"])
    assert gh.calls == [_JOBS, _PLAN_LIST]
    assert capsys.readouterr().out.startswith("::notice::this run's summary job already ended")


def test_the_finisher_step_name_is_the_plan_workflows():
    """`test_plan_run_check_wiring` pins the step's name in `plan.yml`. Mutation: rename
    `FINISH_STEP` -- red."""
    assert arc.FINISH_STEP == "End the plan run check"


def test_a_failed_jobs_read_warns_and_creates_the_check(gh, capsys):
    """Mutation: exit on the failed read -- SystemExit and no POST."""
    gh.jobs = None
    gh.listings = [[]]
    arc.main(["start", _SHA, "--kind", "plan"])
    assert gh.calls == [_JOBS, _PLAN_LIST, _PLAN_POST, _JOBS]
    err = capsys.readouterr().err
    assert "::warning::could not read the jobs of run 99 attempt 2; the check is created\n" in err
    assert err.endswith(
        "::warning::could not read the jobs of run 99 attempt 2; the check stays open\n"
    )


@pytest.mark.parametrize(
    ("argv", "calls"),
    [
        (["start", _SHA], [_POST, _LIST, _read(7), _patch(11, _SWEEP)]),
        (
            ["start", _SHA, "--kind", "plan"],
            [_JOBS, _PLAN_LIST, _read(8), _patch(12, _plan_sweep("neutral")), _PLAN_POST, _JOBS],
        ),
    ],
)
def test_a_sweep_completes_only_checks_of_its_own_kind(gh, argv, calls):
    """Both checks of ended runs are open on the head; each kind sweeps only its own. Mutation:
    list by the apply name for both kinds -- the plan start sweeps apply check 11."""
    gh.listings = [
        [_check(11, "in_progress", _run_url(7)), _check(12, "in_progress", _run_url(8), name=_PLAN)]
    ]
    gh.runs = {"7": "completed", "8": "completed"}
    arc.main(argv)
    assert gh.calls == calls


def test_a_failed_plan_sweep_listing_warns_and_creates_the_check(gh, capsys):
    """Mutation: let the listing failure exit -- SystemExit and no POST."""
    gh.listings = [None]
    arc.main(["start", _SHA, "--kind", "plan"])
    assert gh.calls == [_JOBS, _PLAN_LIST, _PLAN_POST, _JOBS]
    err = capsys.readouterr().err
    assert err.splitlines()[-1].startswith(
        "::warning::could not sweep the open shipmate / plan run checks: "
    )


def test_a_plan_sweep_takes_the_linked_runs_conclusion_never_success(gh):
    """Mutations: a fixed `neutral` -- checks 11 and 12; pass `success` through -- check 13."""
    gh.listings = [
        [_check(i, "in_progress", _run_url(i - 4), name=_PLAN) for i in (11, 12, 13, 14)]
    ]
    gh.runs = {
        "7": ("completed", "cancelled"),
        "8": ("completed", "failure"),
        "9": ("completed", "success"),
        "10": ("completed", "timed_out"),
    }
    arc.main(["start", _SHA, "--kind", "plan"])
    assert gh.calls == [
        _JOBS,
        _PLAN_LIST,
        _read(7),
        _read(8),
        _read(9),
        _read(10),
        _patch(11, _plan_sweep("cancelled")),
        _patch(12, _plan_sweep("failure")),
        _patch(13, _plan_sweep("neutral")),
        _patch(14, _plan_sweep("neutral")),
        _PLAN_POST,
        _JOBS,
    ]


def test_a_plan_rerun_completes_its_own_earlier_checks_before_creating_one(gh):
    """Checks 400 and 401 are earlier attempts' of this run, open before this start creates its
    own. Mutations: exclude this run's checks as apply does -- no PATCH; the later-run summary on
    its own earlier check -- the PATCH bodies."""
    gh.listings = [
        [_check(400, "in_progress", _URL, name=_PLAN), _check(401, "queued", _URL, name=_PLAN)]
    ]
    arc.main(["start", _SHA, "--kind", "plan"])
    assert gh.calls == [
        _JOBS,
        _PLAN_LIST,
        _patch(400, _OWN_SWEEP),
        _patch(401, _OWN_SWEEP),
        _PLAN_POST,
        _JOBS,
    ]


def test_plan_finish_completes_this_runs_open_checks(gh):
    """A failed-jobs re-run keeps the first attempt's check, so the finish matches the run, not
    the attempt. Mutations: match `startswith` -- run 999's check 4 is PATCHed; drop the
    `status` filter -- completed check 3 is PATCHed; list by the apply name -- the listing
    argv."""
    gh.listings = [
        [
            _check(1, "in_progress", _URL, name=_PLAN),
            _check(2, "queued", _URL, name=_PLAN),
            _check(3, "completed", _URL, name=_PLAN),
            _check(4, "in_progress", _run_url(999), name=_PLAN),
        ]
    ]
    arc.main(["finish", _SHA, "--kind", "plan"])
    assert gh.calls == [
        _PLAN_LIST,
        _patch(1, _plan_finish("neutral")),
        _patch(2, _plan_finish("neutral")),
    ]


def test_plan_finish_lists_once(gh):
    """A plan finish runs inside `summary`, which holds the gate group; its start's recheck ends
    a check created after this listing. Mutation: re-list for the plan kind too -- a sleep and a
    second listing."""
    gh.listings = [[], [_check(1, "in_progress", _URL, name=_PLAN)]]
    arc.main(["finish", _SHA, "--kind", "plan"])
    assert gh.calls == [_PLAN_LIST]


@pytest.mark.parametrize(
    ("args", "body"),
    [
        (["--conclusion", "failure"], _plan_finish("failure")),
        (["--conclusion", "cancelled"], _plan_finish("cancelled")),
        (["--conclusion", "success"], _plan_finish("success")),
        (
            ["--conclusion", "neutral", "--superseded", "true"],
            _plan_finish(
                "neutral",
                "Plan superseded",
                "stopped publishing: the pull request moved on, or a newer plan run of it started.",
            ),
        ),
        (["--superseded", "false"], _plan_finish("neutral")),
        (
            ["--conclusion", "failure", "--unpublished", "true"],
            _plan_finish(
                "failure",
                ending="ended before it finished publishing its result. "
                "Comment shipmate plan to plan again.",
            ),
        ),
        (["--conclusion", "failure", "--unpublished", "false"], _plan_finish("failure")),
        (
            ["--conclusion", "failure", "--unposted", "true"],
            _plan_finish(
                "failure",
                ending="ended. Its plan comment could not be written; `shipmate / gate` on the "
                "head commit carries its result.",
            ),
        ),
        (["--conclusion", "failure", "--unposted", "false"], _plan_finish("failure")),
        (
            ["--conclusion", "failure", "--unpublished", "true", "--unposted", "true"],
            _plan_finish(
                "failure",
                ending="ended before it finished publishing its result. "
                "Comment shipmate plan to plan again.",
            ),
        ),
        (
            ["--superseded", "true", "--unposted", "true"],
            _plan_finish(
                "neutral",
                "Plan superseded",
                "stopped publishing: the pull request moved on, or a newer plan run of it started.",
            ),
        ),
    ],
)
def test_plan_finish_body_is_whole(gh, args, body):
    """Mutations: a fixed `neutral` -- the first three; drop the superseded title or text -- the
    fourth; `--superseded` set by any value -- the fifth; drop the unpublished text -- the
    sixth; `--unpublished` set by any value -- the seventh; drop the unposted text -- the
    eighth; `--unposted` set by any value -- the ninth; test unposted first -- the last two."""
    gh.listings = [[_check(77, "in_progress", _URL, name=_PLAN)]]
    arc.main(["finish", _SHA, "--kind", "plan", *args])
    assert gh.calls == [_PLAN_LIST, _patch(77, body)]


def test_an_unreadable_run_warns_and_the_sweep_goes_on(gh, capsys):
    """Mutations: exit on the read failure -> SystemExit and no read of run 8; PATCH the check of
    the unreadable run -> PATCH 11."""
    gh.listings = [[_check(11, "in_progress", _run_url(7)), _check(12, "in_progress", _run_url(8))]]
    gh.runs = {"7": None, "8": "completed"}
    arc.main(["start", _SHA])
    assert gh.calls == [_POST, _LIST, _read(7), _read(8), _patch(12, _SWEEP)]
    assert capsys.readouterr() == (
        "",
        (
            "::warning::check run 11 left open: command failed (1): gh api "
            "repos/acme/demo/actions/runs/7\n"
        ),
    )


def test_a_failed_patch_warns_and_the_sweep_goes_on(gh, capsys):
    """Mutation: exit on the PATCH failure -> SystemExit and no PATCH 12."""
    gh.listings = [[_check(11, "in_progress", _run_url(7)), _check(12, "in_progress", _run_url(8))]]
    gh.runs = {"7": "completed", "8": "completed"}
    gh.fail = {"11"}
    arc.main(["start", _SHA])
    assert gh.calls == [_POST, _LIST, _read(7), _read(8), _patch(11, _SWEEP), _patch(12, _SWEEP)]
    assert capsys.readouterr() == (
        "",
        (
            "::warning::check run 11 left open: command failed (1): gh api -X PATCH "
            "repos/acme/demo/check-runs/11 --input -\n"
        ),
    )


def test_finish_lists_again_after_the_delay_when_it_finds_none(gh):
    """Another run's open check does not count as found. Mutations: no re-list -> no sleep,
    second listing or PATCH; re-list only when the whole listing is empty -> the same."""
    gh.listings = [[_check(3, "in_progress", _run_url(999))], [_check(1, "in_progress", _URL)]]
    arc.main(["finish", _SHA])
    assert gh.calls == [_LIST, _SLEEP, _LIST, _patch(1, _FINISH)]


def test_finish_with_no_check_after_the_re_list_does_nothing(gh, capsys):
    """Mutation: no re-list -> no sleep or second listing."""
    gh.listings = [[], []]
    arc.main(["finish", _SHA])
    assert gh.calls == [_LIST, _SLEEP, _LIST]
    assert capsys.readouterr() == ("", "")


def test_finish_that_finds_its_check_does_not_list_again(gh):
    """Mutation: re-list after a found check too -> a sleep and a second listing."""
    gh.listings = [[_check(1, "in_progress", _URL)], [_check(1, "in_progress", _URL)]]
    arc.main(["finish", _SHA])
    assert gh.calls == [_LIST, _patch(1, _FINISH)]


@pytest.mark.parametrize(
    ("argv", "app_id", "refusal"),
    [
        (["stop", _SHA], "42", _USAGE),
        (["finish", _SHA, "--conclusion", "skipped"], "42", _USAGE),
        (["finish", _SHA, "--kind", "deploy"], "42", _USAGE),
        (["finish", _SHA, "--check-id", "7"], "42", _USAGE),
        (["finish", _SHA, "--unpublished", "yes"], "42", _USAGE),
        (["finish", _SHA, "--unposted", "yes"], "42", _USAGE),
        (["finish", _SHA, "--colour", "red"], "42", _USAGE),
        (["finish", _SHA, "--superseded", "yes"], "42", _USAGE),
        (["finish", _SHA, "--superseded", ""], "42", _USAGE),
        (
            ["start", _SHA[:39]],
            "42",
            f"::error::head SHA must be a 40-char lowercase hex SHA (got: {_SHA[:39]!r})",
        ),
        (
            ["start", _SHA],
            "",
            (
                "::error::SHIPMATE_APP_ID is empty; set the SHIPMATE_APP_ID repo/org "
                "variable to the shipmate App id (see docs/github-app.md)."
            ),
        ),
    ],
)
def test_a_malformed_call_refuses_before_any_call(gh, monkeypatch, argv, app_id, refusal):
    """Mutations: validate the SHA after the POST -> the POST is sent; read the App id only at the
    listing -> the POST is sent; drop the conclusion or kind check -> its case does not refuse with
    the usage line; accept any `--superseded` -- its two cases."""
    monkeypatch.setenv("SHIPMATE_APP_ID", app_id)
    with pytest.raises(SystemExit) as exc:
        arc.main(argv)
    assert exc.value.code == refusal
    assert gh.calls == []


@pytest.mark.parametrize("attempt", ["", "2x"])
def test_a_plan_start_refuses_an_unreadable_attempt_before_any_call(gh, monkeypatch, attempt):
    """The late read names this attempt. Mutation: drop the check -- the jobs read is sent."""
    monkeypatch.setenv("GITHUB_RUN_ATTEMPT", attempt)
    with pytest.raises(SystemExit) as exc:
        arc.main(["start", _SHA, "--kind", "plan"])
    assert exc.value.code == (
        f"::error::GITHUB_RUN_ID and GITHUB_RUN_ATTEMPT must be decimal (got: '99', {attempt!r})"
    )
    assert gh.calls == []


@pytest.mark.parametrize(
    ("code", "annotation"),
    [
        (
            "command failed (1): gh api -X POST repos/acme/demo/check-runs --input -\nHTTP 500",
            (
                "::error::command failed (1): gh api -X POST repos/acme/demo/check-runs "
                "--input -%0AHTTP 500\n"
            ),
        ),
        (1, "::error::gh failed\n"),
    ],
)
def test_a_failed_post_exits_1_before_any_listing(gh, capsys, code, annotation):
    """Mutations: swallow the POST failure -> no exit and the listing runs; `exc.code` in place
    of `exit_text(exc)` -> `::error::1`."""
    gh.post = code
    with pytest.raises(SystemExit) as exc:
        _shipmate.run_annotated(arc.main, ["start", _SHA])
    assert exc.value.code == 1
    assert gh.calls == [_POST]
    assert capsys.readouterr() == ("", annotation)


def test_finish_on_a_non_sha_exits_quietly(gh, capsys):
    """Mutation: `validate_head_sha` under `finish` -> SystemExit."""
    assert arc.main(["finish", _SHA[:39]]) is None
    assert gh.calls == []
    assert capsys.readouterr() == ("", "")
