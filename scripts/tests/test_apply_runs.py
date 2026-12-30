"""`_shipmate.apply_runs` and `_shipmate.run_jobs` against a recorded `gh api`, each result
compared whole."""

import json
import threading
import urllib.parse
from functools import partial

import _shipmate
import pytest

_SHA = "df148592137074dd47f043a225f9ff859175ed6b"
_OLD = "0" * 40
_RUNS = "repos/o/r/actions/workflows/shipmate.yml/runs"
_BOT = {"login": "shipmate-iac[bot]"}


def _run(id_, title, *, actor=_BOT, event="workflow_dispatch", status="pending"):
    return {"id": id_, "display_title": title, "event": event, "actor": actor, "status": status}


def _apply(id_, pr="7", ref=_SHA, **kw):
    return _run(id_, f"shipmate · apply pr={pr} ref={ref} comment=11", **kw)


class _Gh:
    """A `run` serving `pages` ({path: body}); a path in `fail` exits non-transiently and a
    path not in `pages` lists nothing. `calls` holds each path read, in order."""

    def __init__(self, pages, fail=()):
        self.pages, self.fail, self.calls = pages, fail, []

    def __call__(self, argv):
        assert argv[:2] == ["gh", "api"]
        self.calls.append(argv[2])
        if argv[2] in self.fail:
            raise SystemExit(f"::error::command failed (1): gh api {argv[2]}\nHTTP 404")
        return json.dumps(self.pages.get(argv[2], {"workflow_runs": [], "jobs": []}))


_CUT = "2026-12-01T11%3A45%3A00Z"
_STATUSES = ("requested", "pending", "queued", "waiting", "in_progress")


def _recent(page=1):
    return f"{_RUNS}?event=workflow_dispatch&created=%3E%3D{_CUT}&per_page=100&page={page}"


def _listing(status, page=1):
    """The listing of the runs older than the recent ones, in `status`."""
    return (
        f"{_RUNS}?event=workflow_dispatch&status={status}&created=%3C%3D{_CUT}"
        f"&per_page=100&page={page}"
    )


_LISTINGS = (_recent(), *map(_listing, _STATUSES))


def _call(pages, fail=()):
    return _shipmate.apply_runs("o/r", "7", "shipmate-iac", run=_Gh(pages, fail))


def _row(id_, ref=_SHA, verb="apply", status="pending", by_app=True, comment="11"):
    return {
        "id": id_,
        "ref": ref,
        "verb": verb,
        "status": status,
        "by_app": by_app,
        "comment": comment,
    }


def test_every_page_of_every_listing_is_read():
    """Mutations: stop after the first page -- red (runs 1100 and 2100 lost); drop `waiting` from
    `LIVE_RUN_STATUSES` -- red; drop `requested` -- red (the call list differs); drop the
    `event=workflow_dispatch` filter -- red; list a file other than `shipmate.yml` -- red."""
    first = [_apply(1000 + i, pr="8") for i in range(99)] + [_apply(5)]
    recent = [_apply(2000 + i, pr="8") for i in range(100)]
    run = _Gh(
        {
            _recent(): {"workflow_runs": recent},
            _recent(2): {"workflow_runs": [_apply(2100)]},
            _listing("pending"): {"workflow_runs": first},
            _listing("pending", 2): {"workflow_runs": [_apply(1100, ref=_OLD)]},
            _listing("waiting"): {"workflow_runs": [_apply(6, status="waiting")]},
        }
    )
    got = _shipmate.apply_runs("o/r", "7", "shipmate-iac", run=run)
    assert got == ([_row(5), _row(6, status="waiting"), _row(1100, ref=_OLD), _row(2100)], True)
    assert run.calls == [
        _recent(),
        _recent(2),
        _listing("requested"),
        _listing("pending"),
        _listing("pending", 2),
        _listing("queued"),
        _listing("waiting"),
        _listing("in_progress"),
    ]


@pytest.mark.parametrize("listing", [_recent, *(partial(_listing, s) for s in _STATUSES)])
def test_a_failed_second_page_makes_the_listing_incomplete_and_keeps_page_one(listing):
    """Mutations: `continue` past a page that returns None without clearing `complete` -- red; drop
    the rows of an incomplete listing -- red."""
    first = [_apply(1000 + i, pr="8") for i in range(99)] + [_apply(5)]
    got = _call({listing(): {"workflow_runs": first}}, fail={listing(page=2)})
    assert got == ([_row(5)], False)


@pytest.mark.parametrize("failed", _LISTINGS)
def test_one_failed_listing_makes_the_answer_incomplete(failed):
    """The runs the others return are kept. Mutation: ignore the result of one listing -- red for
    that one."""
    kept = _LISTINGS[0] if failed != _LISTINGS[0] else _LISTINGS[1]
    assert _call({kept: {"workflow_runs": [_apply(5)]}}, fail={failed}) == ([_row(5)], False)


@pytest.mark.parametrize("short", _LISTINGS)
def test_a_counted_listing_short_of_its_total_count_is_incomplete(short):
    """The run it does return is kept. Uncounted, the same listing is complete: `apply-queue` reads
    it so. Mutations: drop the rows of an incomplete listing -- red; drop `counted=counted` -- red;
    pass `counted=True` always -- red; count all but one listing -- red for that one."""
    pages = {path: {"total_count": 0, "workflow_runs": []} for path in _LISTINGS}
    pages[short] = {"total_count": 2, "workflow_runs": [_apply(5)]}
    counted = _shipmate.apply_runs("o/r", "7", "shipmate-iac", run=_Gh(pages), counted=True)
    assert (counted, _call(pages)) == (([_row(5)], False), ([_row(5)], True))


def test_an_int_pull_request_number_raises_before_any_read():
    """A title's number is a str, so an int would match no run and read as none live. Mutation:
    drop the `_pr_number_str` call -- red."""
    run = _Gh({})
    with pytest.raises(ValueError, match=r"^pull request number 7 is not a decimal str$"):
        _shipmate.apply_runs("o/r", 7, "shipmate-iac", run=run)
    assert run.calls == []


def test_a_malformed_page_makes_the_listing_incomplete_and_adds_nothing():
    """Mutations: keep the rows of a malformed page -- red; drop the `isinstance(got, list)`
    check -- red (TypeError); drop the `all(isinstance(i, dict) ...)` check -- red
    (AttributeError)."""
    assert _call({_listing("queued"): {"workflow_runs": 5}}) == ([], False)
    assert _call({_listing("queued"): {"workflow_runs": [_apply(5), 7]}}) == ([], False)


def test_another_dispatcher_is_listed_not_by_app_and_other_titles_are_ignored():
    """A human or `GITHUB_TOKEN` dispatch, a push run carrying the App's actor, another pull
    request, and a `plan` and an `unlock` of this one.

    Mutations: compare only `endswith('[bot]')` -- red (github-actions[bot] trusted); drop the
    event check -- red; keep `plan` titles -- red."""
    runs = [
        _apply(1, actor={"login": "kp"}),
        _apply(2, actor={"login": "github-actions[bot]"}),
        _apply(3, event="push"),
        _apply(4, pr="70"),
        _run(5, "shipmate · plan pr=7 ref= comment=11"),
        _run(6, f"shipmate · unlock pr= ref={_SHA} comment=11"),
        _run(8, "shipmate · push pr= ref= comment=", event="push"),
    ]
    got = _call({_listing("queued"): {"workflow_runs": runs}})
    assert got == ([_row(1, by_app=False), _row(2, by_app=False), _row(3, by_app=False)], True)


def test_an_unparseable_title_on_an_app_dispatched_run_makes_the_listing_incomplete():
    """Its run is unknown, never absent. Mutation: `continue` on a None parse without touching
    `complete` -- red. An untrusted run with the same title leaves the listing complete."""
    bad = _run(9, f"shipmate · apply pr=7 ref={_SHA}")
    assert _call({_listing("queued"): {"workflow_runs": [bad]}}) == ([], False)
    human = _run(9, f"shipmate · apply pr=7 ref={_SHA}", actor={"login": "kp"})
    assert _call({_listing("queued"): {"workflow_runs": [human]}}) == ([], True)


def test_an_empty_slug_marks_no_run_by_app():
    """Mutation: build the bot login without the empty-slug check -- red (`[bot]` trusted)."""
    run = _Gh({_listing("queued"): {"workflow_runs": [_apply(1, actor={"login": "[bot]"})]}})
    got = _shipmate.apply_runs("o/r", "7", "", run=run)
    assert got == ([_row(1, status="pending", by_app=False)], True)


def test_the_current_run_is_listed_for_the_caller_to_exclude():
    """`apply_runs` does not read `GITHUB_RUN_ID`; `apply-queue` drops its own run
    (`test_this_run_is_neither_named_nor_cancelled`). Pins the row shape for a live run."""
    got = _call({_listing("in_progress"): {"workflow_runs": [_apply(42, status="in_progress")]}})
    assert got == ([_row(42, status="in_progress")], True)


def test_each_row_carries_its_titles_comment_and_an_auto_row_none():
    """Mutations: drop the `comment` key -- red; read `ref` into `comment` -- red; hard-code
    `comment` as `""` -- red (run 1)."""
    runs = [
        _run(1, f"shipmate · apply pr=7 ref={_SHA} comment=6902658567"),
        _run(2, f"shipmate · auto pr=7 ref={_SHA} comment="),
    ]
    got = _call({_listing("queued"): {"workflow_runs": runs}})
    assert got == ([_row(1, comment="6902658567"), _row(2, verb="auto", comment="")], True)


_JOBS = "repos/o/r/actions/runs/5/jobs?filter=latest"


def _jobs(page):
    return f"{_JOBS}&per_page=100&page={page}"


def test_run_jobs_reads_every_page():
    """Mutation: stop after the first page -- red (the `in_progress` job lost)."""
    first = [{"id": i, "name": f"j{i}", "status": "completed"} for i in range(100)]
    second = [
        {
            "id": 100,
            "name": "apply / run / waves / L0-W0 / dev / app / apply",
            "status": "in_progress",
        }
    ]
    pages = {
        _jobs(1): {"total_count": 101, "jobs": first},
        _jobs(2): {"total_count": 101, "jobs": second},
    }
    assert _shipmate.run_jobs("o/r", 5, run=_Gh(pages)) == (first + second, True)


def test_run_jobs_with_a_listing_short_of_its_count_is_incomplete():
    """A listing that returns fewer jobs than its `total_count` hides a job, which may be the
    one that keeps a run from reading idle. Mutation: `listed_jobs` without `counted` -- red."""
    jobs = [{"name": "apply / run / review", "status": "completed"}]
    run = _Gh({_jobs(1): {"total_count": 2, "jobs": jobs}})
    assert _shipmate.run_jobs("o/r", 5, run=run) == ([], False)


def test_run_jobs_with_a_failed_second_page_is_incomplete():
    """Mutation: return the first page's jobs as complete on a failed page -- red."""
    first = [{"name": f"j{i}", "status": "completed"} for i in range(100)]
    run = _Gh({_jobs(1): {"jobs": first}}, fail={_jobs(2)})
    assert _shipmate.run_jobs("o/r", 5, run=run) == ([], False)


def test_run_jobs_with_no_job_is_incomplete():
    """A live run that lists no job is not idle. Mutation: drop `not jobs` -- red."""
    assert _shipmate.run_jobs("o/r", 5, run=_Gh({_jobs(1): {"jobs": []}})) == ([], False)


def test_run_jobs_with_a_job_without_status_is_incomplete():
    """Mutations: drop the status check -- red; return the partial list -- red."""
    run = _Gh({_jobs(1): {"jobs": [{"name": "x", "status": "pending"}, {"name": "y"}]}})
    assert _shipmate.run_jobs("o/r", 5, run=run) == ([], False)


def test_run_jobs_with_a_job_without_name_is_incomplete():
    """`apply-queue` keys on the name. Mutation: drop the name check -- red."""
    run = _Gh({_jobs(1): {"jobs": [{"status": "pending"}]}})
    assert _shipmate.run_jobs("o/r", 5, run=run) == ([], False)


def test_the_live_statuses_are_pinned_whole():
    """`apply_runs` and `holder_dispatch_runs` both list these, in the order a run moves through
    them, so an older run moving forward between two listings is in the later one. Mutations: drop
    `requested` -- red; restore the order queued, in_progress, waiting, pending, requested --
    red; swap `queued` and `waiting` -- red."""
    assert _shipmate.LIVE_RUN_STATUSES == (
        "requested",
        "pending",
        "queued",
        "waiting",
        "in_progress",
    )


class _GitHub:
    """A `run` over one run, of title `title`, created at `created`, which a listing holds when its
    `created` and `status` filters admit the run as it stands at that read. A read of a listing
    in `moves` then sets the run's status to `to`."""

    def __init__(self, title, created, status, *, moves=(), to=None):
        self.run, self.created = _run(5, title, status=status), created
        self.moves, self.to = moves, to

    def __call__(self, argv):
        query = dict(urllib.parse.parse_qsl(argv[2].partition("?")[2]))
        side, cut = query["created"][:2], query["created"][2:]
        inside = {">=": self.created >= cut, "<=": self.created <= cut}[side]
        rows = [self.run] if inside and query.get("status") in (None, self.run["status"]) else []
        body = json.dumps({"total_count": len(rows), "workflow_runs": rows})
        if query.get("status") in self.moves:
            self.run["status"] = self.to
        return body


#: One reader per title filter, as `(title, read)`: the ids it finds live, and `complete`.
_READERS = {
    "plans": (
        "shipmate · plan pr=7 ref= comment=11",
        lambda run: _shipmate.live_plan_runs("o/r", "7", run=run, counted=True),
    ),
    "holders": (
        f"shipmate · apply pr=7 ref={_SHA} comment=11",
        lambda run: _shipmate.holder_dispatch_runs("o/r", {7}, run=run),
    ),
    "applies": (
        f"shipmate · apply pr=7 ref={_SHA} comment=11",
        lambda run: _shipmate.apply_runs("o/r", "7", "shipmate-iac", run=run, counted=True),
    ),
}


def _found(reader, *args, **kw):
    title, read = _READERS[reader]
    runs, complete = read(_GitHub(title, *args, **kw))
    return [r["id"] for r in runs], complete


@pytest.mark.parametrize("reader", _READERS)
@pytest.mark.parametrize("status", [*_STATUSES, "paused", None])
def test_a_recent_run_is_live_whatever_its_status(reader, status):
    """Mutation: a `status` filter on the recent runs' listing -- red for each other status."""
    assert _found(reader, "2026-12-01T11:50:00Z", status) == ([5], True)


@pytest.mark.parametrize("reader", _READERS)
@pytest.mark.parametrize(("early", "late"), list(zip(_STATUSES, _STATUSES[1:], strict=False)))
def test_an_older_run_that_moves_forward_between_two_listings_is_found(reader, early, late):
    """The run moves on once either listing has answered. Mutation: read the `late` listing before
    the `early` one has answered -- red (the run is in neither)."""
    got = _found(reader, "2026-12-01T11:00:00Z", early, moves=(early, late), to=late)
    assert got == ([5], True)


@pytest.mark.parametrize("reader", _READERS)
def test_a_recent_run_that_ends_while_the_older_ones_are_listed_is_live(reader):
    """Mutation: list the recent runs last -- red."""
    got = _found(
        reader, "2026-12-01T11:50:00Z", "in_progress", moves=("requested",), to="completed"
    )
    assert got == ([5], True)


@pytest.mark.parametrize("reader", _READERS)
def test_a_run_created_in_the_second_of_the_cut_is_kept_once(reader):
    """Both sides list it. Mutation: collect the runs in a list, not by id -- red."""
    assert _found(reader, "2026-12-01T11:45:00Z", "queued") == ([5], True)


@pytest.mark.parametrize("reader", _READERS)
def test_a_run_listed_completed_is_live_for_no_reader(reader):
    """Mutation: drop the `completed` filter in `_live_dispatch_runs` -- red."""
    assert _found(reader, "2026-12-01T11:50:00Z", "completed") == ([], True)


def test_the_listings_are_never_read_at_once():
    """Each read waits up to 0.1 s for a second one to start before it answers. Mutation: read
    `waiting` and `in_progress` in two threads -- red."""
    busy, met = threading.Lock(), threading.Event()

    def run(argv):
        if not busy.acquire(blocking=False):
            met.set()
            return json.dumps({"total_count": 0, "workflow_runs": []})
        try:
            met.wait(0.1)
            return json.dumps({"total_count": 0, "workflow_runs": []})
        finally:
            busy.release()

    assert _shipmate.live_plan_runs("o/r", "7", run=run, counted=True) == ([], True)
    assert not met.is_set()


def test_the_listings_carry_one_timestamp_and_include_its_second(monkeypatch):
    """The clock moves two seconds per read. No run is live: six empty listings are complete.
    Mutations: read the clock per listing -- red; `<` for `<=` or `>` for `>=` -- red; list the
    recent runs last -- red; a window of another length -- red."""
    ticks = iter(range(1796126400, 1796126500, 2))
    monkeypatch.setattr(_shipmate, "_wall_clock", lambda: next(ticks) + 0.9)
    run = _Gh({path: {"total_count": 0, "workflow_runs": []} for path in _LISTINGS})
    assert _shipmate.live_plan_runs("o/r", "7", run=run, counted=True) == ([], True)
    assert run.calls == list(_LISTINGS)


@pytest.mark.parametrize("title", ["release the kraken", None])
def test_an_ended_run_with_a_bad_title_leaves_the_listing_complete(title):
    """The recent runs' listing returns the App's ended runs. Mutations: drop the `completed`
    filter -- red; check the row's fields before it -- red for the null title."""
    pages = {_recent(): {"workflow_runs": [_run(9, title, status="completed")]}}
    assert _call(pages) == ([], True)


def _holders(pages, fail=()):
    """`holder_dispatch_runs` over `pages`, each page and each empty listing advertising the runs it
    returns unless it names a `total_count`."""
    empty = {path: {"workflow_runs": []} for path in _LISTINGS}
    counted = {
        path: {"total_count": len(page["workflow_runs"]), **page}
        for path, page in {**empty, **pages}.items()
    }
    return _shipmate.holder_dispatch_runs("o/r", {12, 9}, run=_Gh(counted, fail))


def test_holder_dispatch_runs_keeps_a_holders_apply_and_auto_runs_and_unparseable_titles():
    """Any actor counts, a run in two listings is kept once, and a status that is not
    `completed` (a non-string one included) is live.

    Mutations: compare the title's `pr` string with the int holder -- red (no holder run kept);
    keep a run listed `completed` -- red; read a non-string status as ended -- red; drop the
    unparseable-title branch -- red; keep `plan` and `unlock` titles -- red."""
    rows = [
        _apply(1, pr="12", actor={"login": "kp"}),
        _run(2, "shipmate · auto pr=9 ref=" + _SHA + " comment="),
        _apply(3, pr="7"),
        _run(4, "shipmate · plan pr=12 ref= comment=11"),
        _run(5, f"shipmate · unlock pr= ref={_SHA} comment=11"),
        _run(6, "release the kraken", actor={"login": "kp"}),
        _apply(7, pr="12", status="completed"),
        _apply(8, pr="12", status=None),
    ]
    got = _holders(
        {
            _listing("queued"): {"workflow_runs": rows},
            _listing("in_progress"): {"workflow_runs": [_apply(1, pr="12", status="in_progress")]},
        }
    )
    assert got == (
        [
            {"id": 1, "verb": "apply", "holder": 12},
            {"id": 2, "verb": "auto", "holder": 9},
            {"id": 6, "verb": None, "holder": None},
            {"id": 8, "verb": "apply", "holder": 12},
        ],
        True,
    )


def test_holder_dispatch_runs_with_a_failed_page_or_a_malformed_run_is_incomplete():
    """Mutations: ignore a failed listing in `_live_dispatch_runs` -- red; keep a run without
    an int `id` -- red."""
    assert _holders({}, fail={_listing("waiting")}) == ([], False)
    bad = {"id": "1", "display_title": "x", "event": "workflow_dispatch", "status": "queued"}
    assert _holders({_listing("queued"): {"workflow_runs": [bad]}}) == ([], False)


def test_holder_dispatch_runs_with_a_listing_short_of_its_count_is_incomplete():
    """GitHub can count a run it does not return. Mutation: drop `counted=True` -- red."""
    short = {_listing("in_progress"): {"total_count": 1, "workflow_runs": []}}
    assert _holders(short) == ([], False)


def test_listed_jobs_answers_an_empty_listing_as_no_jobs():
    """`run_jobs` reads it as incomplete; `listed_jobs` tells it from a failure. Mutation:
    `listed_jobs` returns None for an empty listing -- red."""
    assert _shipmate.listed_jobs("o/r", 5, run=_Gh({_jobs(1): {"jobs": []}})) == []
    assert _shipmate.listed_jobs("o/r", 5, run=_Gh({}, fail={_jobs(1)})) is None


def test_listed_jobs_warns_of_a_job_with_no_string_name(capsys):
    """A malformed job makes the listing None and says why. Mutation: drop the warning -- red."""
    jobs = {"jobs": [{"status": "completed", "name": None}]}
    assert _shipmate.listed_jobs("o/r", 5, run=_Gh({_jobs(1): jobs})) is None
    assert capsys.readouterr().err == (
        "::warning::run 5 lists a job with no string status or name\n"
    )


def _full_jobs(pages):
    return {
        _jobs(p): {"jobs": [{"name": f"j{p}-{i}", "status": "completed"} for i in range(100)]}
        for p in range(1, pages + 1)
    }


def test_listed_jobs_reads_up_to_seventy_eight_pages():
    """77 full pages and a short 78th are 7,799 jobs. The bound: the worst apply-run attempt,
    from the workflow files' job lists, is 2 x 256 cell jobs + 2 x 256 stage jobs + 8 fixed apply
    jobs + the consumer's 6 other route jobs = 1,038, and `filter=all` lists every attempt, so 78
    pages cover 7 attempts (7,266). Mutation: `JOB_PAGES = 77` -- red."""
    pages = _full_jobs(77)
    pages[_jobs(78)] = {"jobs": [{"name": f"j78-{i}", "status": "completed"} for i in range(99)]}
    got = _shipmate.listed_jobs("o/r", 5, run=_Gh(pages))
    assert got == [job for p in range(1, 79) for job in pages[_jobs(p)]["jobs"]]
    assert len(got) == 7799


def test_listed_jobs_past_seventy_eight_full_pages_is_none():
    """A 79th page may hold more jobs. Mutations: return after the last full page -- red;
    `JOB_PAGES = 79` -- red."""
    run = _Gh(_full_jobs(78))
    assert _shipmate.listed_jobs("o/r", 5, run=run) is None
    assert run.calls == [_jobs(p) for p in range(1, 79)]


def test_a_runs_listing_past_ten_full_pages_is_incomplete():
    """Only job listings read 78 pages. Mutation: pass `JOB_PAGES` to every `_pages` call --
    red."""
    pages = {
        _listing("pending", p): {"workflow_runs": [_apply(p * 100 + i, pr="8") for i in range(100)]}
        for p in range(1, 11)
    }
    pages[_listing("pending", 10)]["workflow_runs"][99] = _apply(1099)
    pages[_listing("pending", 11)] = {"workflow_runs": [_apply(5000)]}
    assert _call(pages) == ([_row(1099)], False)


@pytest.mark.parametrize("bad", [True, -5, "123"], ids=["bool", "negative", "string"])
def test_a_run_id_unfit_for_a_link_makes_the_dispatch_listing_incomplete(bad):
    """A run id is bound into a link. A bool fails both checks of `_listed_run` (`str(True)` is
    not digits). Mutations: drop its `type(rid) is int` -- red (string); drop its `is_run_id`
    -- red (negative)."""
    row = {"id": bad, "display_title": "x", "event": "workflow_dispatch", "status": "queued"}
    assert _holders({_listing("queued"): {"workflow_runs": [row]}}) == ([], False)
