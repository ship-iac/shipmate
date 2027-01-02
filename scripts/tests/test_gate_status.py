"""`scripts/gate-status`: the one reader and writer of the `shipmate / gate` commit status.

The gate is a commit status, not a check-run: a check-run binds to a check-suite, and an
imperatively created one lands in an arbitrary suite when a commit carries two plan runs (draft
to ready, or a rapid re-push), where the merge evaluator never finds it and blocks the pull
request forever. Every write goes through `post`, and `test_post_and_hold_send_this_whole_argv`
and the refresh tests pin its whole argv, the statuses endpoint included.

The CLI runs for real through `_loader.write_python3_shim` and a bash `gh` keyed on the whole
argv of every call it accepts.
"""

import functools
import json
import os
import pathlib
import subprocess
from types import SimpleNamespace
from typing import Any

import _shipmate
import pytest
from _detect_fixtures import (
    autoplans_read,
    dispatched_plan,
    listed_autoplan,
    plan_listing_urls,
)
from _loader import (
    API_VERSION_ARGS,
    GATE_USER,
    SCRIPTS,
    bash_only,
    load_script,
    run_with_gate_gh,
    status_argv,
)

gs = load_script("gate-status")

SHA = "a" * 40
APP_ID = "4242"
RUN_URL = "https://example.invalid/acme/demo/actions/runs/999"
#: The App's bot user id the gh fakes answer, unlike `APP_ID`, so an App-id comparison reddens.
BOT_ID = 306306466
ENV = {
    **os.environ,
    "GH_TOKEN": "x",
    "GITHUB_REPOSITORY": "acme/demo",
    "GITHUB_SERVER_URL": "https://example.invalid",
    "GITHUB_RUN_ID": "999",
    # A different SHA, so posting to the merge commit instead of the head reddens.
    "GITHUB_SHA": "b" * 40,
    "SHIPMATE_APP_ID": APP_ID,
    "SHIPMATE_APP_SLUG": "shipmate-test",
}
NO_SLUG = {k: v for k, v in ENV.items() if k != "SHIPMATE_APP_SLUG"}
#: `gate-state`'s final `pending` description, hand-written.
_FINAL = "one or more stacks are waiting to be applied; merge is blocked until applies complete"
#: A newer run's hold, which `refresh` refuses on without reading it again.
NEWER_RUN_URL = "https://example.invalid/acme/demo/actions/runs/1000"
HELD = (
    f"shipmate / gate is held for {SHA}; its status description on the pull request "
    "names the cause. A hold clears only when a new plan run rewrites the gate: comment "
    "shipmate plan, or push.\n"
)


@pytest.fixture(autouse=True)
def _fresh_app_user():
    """`app_user` caches for the process, which every in-process test here shares."""
    gs.app_user.cache_clear()


_status_argv = functools.partial(status_argv, SHA, RUN_URL)


#: `refresh`'s counted check-run listing: one page, read whole, as the script names it and as
#: `gh` receives it.
_CHECKS_READ = [
    "api",
    f"repos/acme/demo/commits/{SHA}/check-runs?filter=all&app_id={APP_ID}&per_page=100&page=1",
]
CHECKS_ARGV = [*_CHECKS_READ, *API_VERSION_ARGS]
_STATUSES_READ = [
    "api",
    "--paginate",
    f"repos/acme/demo/commits/{SHA}/statuses?per_page=100",
    "--jq",
    ".[] | {context, state, description, target_url, id, creator: .creator.id}",
]
STATUSES_ARGV = [*_STATUSES_READ, *API_VERSION_ARGS]
#: The App bot user lookup, hand-written: `[` and `]` percent-encoded in the path.
USER_ARGV = ["api", "users/shipmate-test%5Bbot%5D", *API_VERSION_ARGS]


def _called(sent):
    """The argv the script hands `run`: `sent`, what `gh` receives, less the version header."""
    assert sent[-2:] == API_VERSION_ARGS
    return ["gh", *sent[:-2]]


GREEN = _status_argv("success", "all applies complete, nothing left to apply")


def _check(cid, status, conclusion=None, name="shipmate / apply / dev / a"):
    return json.dumps(
        {"name": name, "status": status, "conclusion": conclusion, "id": cid, "app": {"id": 4242}}
    )


def _status(context, state, url=RUN_URL, creator=BOT_ID, status_id=1, description=""):
    keys = {"context": context, "state": state, "description": description, "target_url": url}
    return json.dumps(keys | {"id": status_id, "creator": creator})


def _hold_text(run):
    """The publish hold's description naming `run`, hand-written: a text read back from the
    script passes whatever the script says."""
    return (
        f"Plan run {run} holds this while it publishes; if that run has ended, re-plan (comment "
        "shipmate plan or push)"
    )


def _lines(*items):
    return "".join(f"{i}\n" for i in items)


DONE = _lines(
    _check(1, "completed", "success"), _check(2, "completed", "neutral", "shipmate / apply / x / b")
)


def _run(tmp_path, *args, env=ENV, **fakes):
    cmd = " ".join(f"'{a}'" for a in args)
    return run_with_gate_gh(
        tmp_path, f'python3 "{(SCRIPTS / "gate-status").as_posix()}" {cmd}', env, sha=SHA, **fakes
    )


@bash_only
def test_refresh_greens_a_pending_gate_once_every_check_is_done(tmp_path):
    """Mutation: post to `GITHUB_SHA` instead of the head -> the POST argv differs."""
    proc, calls = _run(
        tmp_path, "refresh", SHA, checks=DONE, page1=_lines(_status("shipmate / gate", "pending"))
    )
    assert proc.returncode == 0, f"stdout={proc.stdout!r} stderr={proc.stderr!r}"
    assert calls == [CHECKS_ARGV, USER_ARGV, STATUSES_ARGV, GREEN]


@bash_only
def test_refresh_refuses_to_green_a_held_gate(tmp_path):
    """The hold prints unannotated and exits `HELD`, so each caller decides whether it fails.
    Mutations: test `pending` instead of `failure` in `refresh` -> the hold is greened; prefix the
    text with `::error::` -> stdout differs; exit 1 -> the exit code differs."""
    page1 = _lines(_status("shipmate / gate", "failure", NEWER_RUN_URL))
    proc, calls = _run(tmp_path, "refresh", SHA, checks=DONE, page1=page1)
    assert (proc.returncode, proc.stdout, proc.stderr) == (3, HELD, "")
    assert calls == [CHECKS_ARGV, USER_ARGV, STATUSES_ARGV]


@bash_only
def test_refresh_leaves_the_gate_while_a_check_is_open(tmp_path):
    """Mutations: ignore the verdict (`if False:`) -> the statuses are read and the gate greened;
    call `app_user()` at `refresh`'s entry -> a lookup precedes the listing."""
    checks = DONE + _lines(_check(3, "queued", name="shipmate / apply / dev / c"))
    proc, calls = _run(tmp_path, "refresh", SHA, checks=checks)
    assert proc.returncode == 0, f"stdout={proc.stdout!r} stderr={proc.stderr!r}"
    assert calls == [CHECKS_ARGV]
    assert (
        proc.stdout
        == f"apply checks on {SHA} are not all done (1 open); the gate is left as it is\n"
    )


@bash_only
def test_refresh_finds_a_hold_past_the_first_statuses_page(tmp_path):
    """Mutation: drop `--paginate` from the statuses listing -> the stub answers page 1 alone,
    which holds no gate, and the hold on page 2 is greened."""
    proc, calls = _run(
        tmp_path,
        "refresh",
        SHA,
        checks=DONE,
        page1=_lines(_status("ci / test", "success"), _status("ci / lint", "failure")),
        page2=_lines(_status("shipmate / gate", "failure", NEWER_RUN_URL)),
    )
    assert (proc.returncode, proc.stdout, proc.stderr) == (3, HELD, "")
    assert calls == [CHECKS_ARGV, USER_ARGV, STATUSES_ARGV]


@bash_only
def test_refresh_fails_when_the_check_listing_fails(tmp_path):
    """Mutation: swallow the check-runs listing's failure and exit 0 -> the run reads green over
    a gate nobody refreshed."""
    proc, calls = _run(tmp_path, "refresh", SHA, checks=DONE, checks_rc=1)
    assert (proc.returncode, proc.stdout, proc.stderr, calls) == (
        1,
        "",
        (
            f"::warning::command failed (1): gh {' '.join(_CHECKS_READ)}\n"
            f"::error::the check-run listing on {SHA} is incomplete\n"
        ),
        [CHECKS_ARGV],
    )


_SHORT = (
    f"repos/acme/demo/commits/{SHA}/check-runs?filter=all&app_id={APP_ID} "
    "advertised [3] entries and returned 2"
)


@bash_only
def test_refresh_refuses_a_short_check_listing_and_writes_nothing(tmp_path):
    """Every listed check is done, but the page counts one more: the missing one may be an open
    apply check, so the refresh exits 1 before any gate read or write.

    Mutation: list through the uncounted `check_runs` projection -> the gate is greened."""
    proc, calls = _run(tmp_path, "refresh", SHA, checks=DONE, checks_total=3)
    assert (proc.returncode, proc.stdout, proc.stderr, calls) == (
        1,
        "",
        (
            f"::notice::{_SHORT}; reading it again\n" * 2 + f"::warning::{_SHORT}\n"
            f"::error::the check-run listing on {SHA} is incomplete\n"
        ),
        [CHECKS_ARGV] * 3,
    )


_COUNTED = f"repos/acme/demo/commits/{SHA}/check-runs?filter=all&app_id={APP_ID}&per_page=100"


def _app_rows(first, count):
    """`count` done App apply checks, ids from `first`, each named for its id."""
    return [
        {
            "name": f"shipmate / apply / dev / s{i}",
            "status": "completed",
            "conclusion": "success",
            "id": i,
            "app": {"id": int(APP_ID)},
        }
        for i in range(first, first + count)
    ]


def _paged_refresh(monkeypatch, reads):
    """`gs.refresh` over check-run listings: `reads` is one list per read of `(rows, total)`
    pages, served in order; statuses read empty and the POST succeeds. Returns the listing
    calls and the other calls."""
    pages = [page for read in reads for page in read]
    listed, other = [], []

    def listing(args):
        listed.append(args[2])
        rows, total = pages.pop(0)
        return json.dumps({"total_count": total, "check_runs": rows})

    def rest(args):
        other.append(args)
        return GATE_USER if args == _USER else ""

    monkeypatch.setenv("SHIPMATE_APP_ID", APP_ID)
    monkeypatch.setattr(gs, "run", listing)
    monkeypatch.setattr(gs, "_run", rest)
    return listed, other


def _page_paths(*pages):
    return [f"{_COUNTED}&page={p}" for p in pages]


def test_refresh_reads_again_a_listing_whose_count_grew_between_pages(in_process, monkeypatch):
    """A check created between page 1 and page 2 moves the count; the second read is whole and
    greens. Mutation: `rereads=0` in `refresh` -- the first read refuses."""
    full, extra = _app_rows(1, 100), _app_rows(101, 1)
    listed, other = _paged_refresh(
        monkeypatch, [[(full, 100), (extra, 101)], [(full, 101), (extra, 101)]]
    )
    gs.refresh(SHA)
    assert (listed, other) == (_page_paths(1, 2, 1, 2), [_USER, _READ, _called(GREEN)])


def test_refresh_reads_again_a_one_page_listing_short_of_its_count(in_process, monkeypatch):
    """A page that omits a check it counts; the second read is whole and greens. Mutation: read
    again only when the pages advertise different counts, in `_shipmate._read_pages` -- the
    first read refuses."""
    rows = _app_rows(1, 2)
    listed, other = _paged_refresh(monkeypatch, [[(rows[:1], 2)], [(rows, 2)]])
    gs.refresh(SHA)
    assert (listed, other) == (_page_paths(1, 1), [_USER, _READ, _called(GREEN)])


def test_refresh_refuses_a_listing_still_moving_after_two_more_reads(in_process, monkeypatch):
    """Three reads whose counts move each time: exit 1, no gate read or write. Mutation:
    `APP_CHECK_REREADS = 3` -- a fourth read (the fake runs out of pages, so it raises)."""
    full, extra = _app_rows(1, 100), _app_rows(101, 1)
    moving = [(full, 100), (extra, 101)]
    listed, other = _paged_refresh(monkeypatch, [moving, moving, moving])
    with pytest.raises(SystemExit) as exc:
        gs.refresh(SHA)
    assert (exc.value.code, listed, other) == (
        f"::error::the check-run listing on {SHA} is incomplete",
        _page_paths(1, 2, 1, 2, 1, 2),
        [],
    )


@pytest.mark.parametrize("tail", ["repeat", "no-id"])
def test_refresh_refuses_a_listing_that_repeats_a_row_or_omits_an_id(in_process, monkeypatch, tail):
    """Page 2 repeats page 1's done check 1 where a queued check belongs, so the count matches
    while the open check is missing, on every read; a row with no id cannot be told apart from
    one, and is not read again. Exit 1, no gate read or write. Mutation: drop the id checks from
    `_shipmate._read_pages` -- both green the gate."""
    full = _app_rows(1, 100)
    second = (
        full[0]
        if tail == "repeat"
        else {k: v for k, v in _app_rows(101, 1)[0].items() if k != "id"}
    )
    reads = 3 if tail == "repeat" else 1
    listed, other = _paged_refresh(monkeypatch, [[(full, 101), ([second], 101)]] * reads)
    with pytest.raises(SystemExit) as exc:
        gs.refresh(SHA)
    assert (exc.value.code, listed, other) == (
        f"::error::the check-run listing on {SHA} is incomplete",
        _page_paths(*[1, 2] * reads),
        [],
    )


def test_refresh_reads_again_a_listing_that_repeated_a_row(in_process, monkeypatch):
    """A row repeated across pages is the listing shifting under a write; the re-read is whole
    and greens. Mutation: return `moved=False` for a repeated id in `_shipmate._read_pages` --
    the first read refuses."""
    full, last = _app_rows(1, 100), _app_rows(101, 1)
    listed, other = _paged_refresh(
        monkeypatch, [[(full, 101), ([full[0]], 101)], [(full, 101), (last, 101)]]
    )
    gs.refresh(SHA)
    assert (listed, other) == (_page_paths(1, 2, 1, 2), [_USER, _READ, _called(GREEN)])


def test_refresh_reads_past_ten_pages_of_app_checks(in_process, monkeypatch):
    """1,050 App check runs, all done, over 11 pages, read whole. Mutation: drop
    `max_pages=APP_CHECK_PAGES` from `app_check_runs` -- the default 10 pages refuse."""
    rows = _app_rows(1, 1050)
    read = [(rows[i : i + 100], 1050) for i in range(0, 1050, 100)]
    listed, other = _paged_refresh(monkeypatch, [read])
    gs.refresh(SHA)
    assert (listed, other) == (_page_paths(*range(1, 12)), [_USER, _READ, _called(GREEN)])


@pytest.mark.parametrize("app_id", ["", "42a", "0"])
def test_refresh_refuses_an_app_id_that_is_no_decimal_id_before_any_call(
    in_process, monkeypatch, app_id
):
    """An empty `app_id` query would list every check run. Mutation: drop the check -- the
    listing is read."""
    listed, other = _paged_refresh(monkeypatch, [])
    monkeypatch.setenv("SHIPMATE_APP_ID", app_id)
    with pytest.raises(SystemExit) as exc:
        gs.refresh(SHA)
    assert (exc.value.code, listed, other) == (
        (
            f"::error::SHIPMATE_APP_ID must be the shipmate App's decimal id (got: {app_id!r}); "
            "see docs/github-app.md"
        ),
        [],
        [],
    )


@pytest.mark.parametrize(("count", "pages"), [(4999, 50), (5000, 51)])
def test_refresh_reads_4999_app_checks_and_refuses_5000(in_process, monkeypatch, count, pages):
    """A listing that fills the 50th page runs past `APP_CHECK_PAGES`. Mutations:
    `APP_CHECK_PAGES = 51` -- 5,000 greens; the default 10 pages -- 4,999 refuses."""
    rows = _app_rows(1, count)
    read = [(rows[i : i + 100], count) for i in range(0, pages * 100, 100)]
    listed, other = _paged_refresh(monkeypatch, [read])
    if count == 4999:
        gs.refresh(SHA)
        assert (listed, other) == (_page_paths(*range(1, 51)), [_USER, _READ, _called(GREEN)])
        return
    with pytest.raises(SystemExit) as exc:
        gs.refresh(SHA)
    assert (exc.value.code, listed, other) == (
        f"::error::the check-run listing on {SHA} is incomplete",
        _page_paths(*range(1, 51)),
        [],
    )


_DONE_S1 = _app_rows(1, 1)[0]
_QUEUED_S1 = {**_DONE_S1, "status": "queued", "conclusion": None, "id": 2}


@pytest.mark.parametrize(
    "newest",
    [
        pytest.param({k: v for k, v in _QUEUED_S1.items() if k != "app"}, id="no-app"),
        pytest.param({**_QUEUED_S1, "app": {"id": 15368}}, id="other-app"),
        pytest.param({**_QUEUED_S1, "name": ""}, id="empty-name"),
        pytest.param({**_QUEUED_S1, "name": " \t"}, id="blank-name"),
        pytest.param({**_QUEUED_S1, "status": None}, id="status-null"),
        pytest.param({**_QUEUED_S1, "status": "completed", "conclusion": 1}, id="conclusion-int"),
    ],
)
def test_refresh_refuses_a_row_it_cannot_attribute_or_read(in_process, monkeypatch, newest):
    """A newer row beside s1's done check: exit 1, no gate read or write. Mutations in
    `_shipmate.app_check_runs`, each run: drop the App id check -- no-app and other-app green
    the gate; accept any str name -- empty-name and blank-name green it; drop the status check
    -- status-null reads open and exits 0; drop the conclusion check -- conclusion-int reads
    open and exits 0."""
    listed, other = _paged_refresh(monkeypatch, [[([_DONE_S1, newest], 2)]])
    with pytest.raises(SystemExit) as exc:
        gs.refresh(SHA)
    refusal = (
        f"::error::the check-run listing on {SHA} holds a row that is not the shipmate App's or "
        "has no valid id, name, status or conclusion"
    )
    assert (exc.value.code, listed, other) == (refusal, _page_paths(1), [])


@bash_only
@pytest.mark.parametrize(
    ("page1", "printed"),
    [
        (_lines(_status("shipmate / gate", "failure")), "failure 999\n"),
        (
            _lines(
                _status("ci", "success", "https://example.invalid/acme/demo/actions/runs/7"),
                _status(
                    "shipmate / gate", "failure", "https://example.invalid/a/b/actions/runs/42"
                ),
                _status(
                    "shipmate / gate", "pending", "https://example.invalid/a/b/actions/runs/41"
                ),
            ),
            "failure 42\n",
        ),
        # A host holding digits and no run id: the run id is the URL's suffix or nothing.
        (
            _lines(_status("shipmate / gate", "pending", "https://host1.invalid/a/b/pull/7")),
            "pending -\n",
        ),
        (_lines(_status("ci", "success")), ""),
        ("", ""),
    ],
)
def test_newest_prints_the_newest_gate_state_and_run_id(tmp_path, page1, printed):
    """Mutation: take the first digits anywhere in `target_url` -> `pending 1`."""
    proc, calls = _run(tmp_path, "newest", SHA, page1=page1)
    assert proc.returncode == 0, f"stdout={proc.stdout!r} stderr={proc.stderr!r}"
    assert (proc.stdout, calls) == (printed, [USER_ARGV, STATUSES_ARGV])


@bash_only
@pytest.mark.parametrize(
    ("args", "argv"),
    [
        (("post", SHA, "pending", "waiting"), _status_argv("pending", "waiting")),
        (("hold", SHA, "re-plan"), _status_argv("failure", "re-plan")),
        (("publishing", SHA), _status_argv("pending", _hold_text(999))),
        (("post", SHA, "success", "x" * 150), _status_argv("success", "x" * 140)),
    ],
)
def test_post_and_hold_send_this_whole_argv(tmp_path, args, argv):
    """A write that succeeds first time reads no gate, so it makes no bot user lookup.
    Mutations: change `GATE_CONTEXT`; drop the `[:140]`; post `pending` in `hold`; post `failure`
    in `publishing`; drop `{run}` from `PUBLISH_HOLD`; call `app_user()` at the `post` command's
    entry -> a lookup precedes the POST."""
    proc, calls = _run(tmp_path, *args)
    assert proc.returncode == 0, f"stdout={proc.stdout!r} stderr={proc.stderr!r}"
    assert calls == [argv]


@bash_only
@pytest.mark.parametrize(
    ("args", "error"),
    [
        (
            ("hold", "A" * 40, "x"),
            f"::error::head SHA must be a 40-char lowercase hex SHA (got: {'A' * 40!r})\n",
        ),
        (
            ("refresh", SHA[:39]),
            f"::error::head SHA must be a 40-char lowercase hex SHA (got: {SHA[:39]!r})\n",
        ),
    ],
)
def test_a_bad_sha_is_refused_before_any_call(tmp_path, args, error):
    """Mutation: drop the `validate_head_sha` call in `main` -> the stub records a call."""
    proc, calls = _run(tmp_path, *args)
    assert (proc.returncode, proc.stderr, calls) == (1, error, [])


def _run_url(run):
    return f"https://example.invalid/acme/demo/actions/runs/{run}"


def _newer(run):
    return (
        f"::error::plan run {run} holds the gate of {SHA} and is newer than this run (999); this "
        "run stops without writing its final gate. Re-plan this pull request (comment shipmate "
        "plan or push) if that run did not finish.\n"
    )


@bash_only
@pytest.mark.parametrize(
    ("page1", "page2", "newer"),
    [
        # This run's own hold (999, the retry after a failed read) on top of a newer run's earlier
        # hold on page 2.
        (
            _lines(_status("shipmate / gate", "failure")),
            _lines(_status("shipmate / gate", "failure", _run_url(1000))),
            1000,
        ),
        # The highest newer hold wins, wherever it sits; a newer `pending` or `success` is no hold.
        (
            _lines(
                _status("shipmate / gate", "success", _run_url(5000)),
                _status("shipmate / gate", "failure", _run_url(1001)),
                _status("ci", "failure", _run_url(9000)),
                _status("shipmate / gate", "failure", _run_url(1200)),
            ),
            "",
            1200,
        ),
        # Run ids of different lengths: 1000 is newer than 999 only as an integer.
        (
            _lines(
                _status("shipmate / gate", "failure", _run_url(1000)),
                _status("shipmate / gate", "failure", _run_url(99)),
            ),
            "",
            1000,
        ),
        (
            _lines(
                _status("shipmate / gate", "failure", _run_url(998)),
                _status("shipmate / gate", "failure", "https://host1.invalid/a/b/pull/7000"),
                _status("shipmate / gate", "pending", _run_url(1000)),
            ),
            "",
            None,
        ),
        # A newer run's final `pending` over its own publish hold: the history still holds.
        (
            _lines(
                _status(
                    "shipmate / gate",
                    "pending",
                    _run_url(1000),
                    status_id=6,
                    description="its final gate",
                ),
                _status(
                    "shipmate / gate",
                    "pending",
                    _run_url(1000),
                    status_id=5,
                    description=_hold_text(1000),
                ),
            ),
            "",
            1000,
        ),
        (
            _lines(_status("shipmate / gate", "pending", _run_url(1000), description=_FINAL)),
            "",
            None,
        ),
        ("", "", None),
    ],
    ids=[
        "behind-own-hold",
        "highest-hold",
        "integer-compare",
        "none-newer",
        "newer-publish-hold",
        "newer-final-pending",
        "no-statuses",
    ],
)
def test_refuse_newer_names_the_newest_hold_written_after_this_run(tmp_path, page1, page2, newer):
    """A newer hold exits `NEWER` with the whole refusal on stderr; none exits 0 silently.

    Mutations: read only the newest gate (`_gates(sha)[:1]`) -> the first case exits 0; compare
    run ids as strings -> the third case exits 0 (`"1000" > "999"` is false); drop the
    `is_hold` filter -> the second case names 5000 and `newer-final-pending` names 1000; count
    `failure` only -> `newer-publish-hold` exits 0; `max` -> `min` -> 1001; exit 1
    instead of `NEWER` -> the exit code differs; print the refusal to stdout -> stdout and stderr
    differ."""
    proc, calls = _run(tmp_path, "refuse-newer", SHA, page1=page1, page2=page2)
    expected = (4, "", _newer(newer)) if newer else (0, "", "")
    assert (proc.returncode, proc.stdout, proc.stderr) == expected
    assert calls == [USER_ARGV, STATUSES_ARGV]


@bash_only
def test_refuse_newer_fails_when_the_statuses_listing_fails(tmp_path):
    """Mutations: answer an empty listing on a failed read -> exit 0 and the caller writes; read
    the statuses through the unprefixed `run` -> stderr loses its `::error::`."""
    proc, calls = _run(
        tmp_path,
        "refuse-newer",
        SHA,
        page1=_lines(_status("shipmate / gate", "failure", _run_url(1000))),
        statuses_rc=1,
    )
    assert (proc.returncode, proc.stdout, proc.stderr, calls) == (
        1,
        "",
        f"::error::command failed (1): gh {' '.join(_STATUSES_READ)}\n",
        [USER_ARGV, STATUSES_ARGV],
    )


def _checks_argv(jq):
    return [
        "api",
        "--paginate",
        f"repos/acme/demo/commits/{SHA}/check-runs?filter=all&per_page=100",
        "--jq",
        jq,
        *API_VERSION_ARGS,
    ]


@bash_only
def test_checks_writes_the_listing_bytes_as_utf8_with_lf(tmp_path):
    """Bash sites redirect this stdout into a file they parse, and check names are
    consumer-controlled, so stdout must be UTF-8 with LF line ends and nothing appended.

    Mutations: write with `print(out, end="")` -> red on Windows only, where `\n` becomes `\r\n`
    and the code page re-encodes (on Linux the bytes match); append a `print()` -> a trailing
    newline."""
    listing = _lines(
        json.dumps({"name": "shipmate / apply / dev / é — x"}, ensure_ascii=False),
        json.dumps({"name": "b"}),
    )
    proc, calls = _run(
        tmp_path,
        "checks",
        SHA,
        ".check_runs[]",
        checks=listing,
        checks_jq=".check_runs[]",
        text=False,
    )
    assert (proc.returncode, proc.stdout) == (0, listing.encode("utf-8")), proc.stderr
    assert calls == [_checks_argv(".check_runs[]")]


@bash_only
def test_checks_sends_the_projection_it_is_given(tmp_path):
    """Mutation: ignore the argument and send `.check_runs[]` -> the stub refuses the call."""
    jq = ".check_runs[] | {name, status}"
    proc, calls = _run(tmp_path, "checks", SHA, jq, checks="{}\n", checks_jq=jq)
    assert (proc.returncode, proc.stdout) == (0, "{}\n"), proc.stderr
    assert calls == [_checks_argv(jq)]


@bash_only
def test_checks_fails_unannotated_when_the_listing_fails(tmp_path):
    """Degrading sites warn and continue, so the listing's failure must not add a warning or error
    annotation to their green step. Mutations: catch the `SystemExit` and return -> exit 0; call
    `check_runs` without `run=run` -> the default `_run` prefixes `::error::`."""
    proc, calls = _run(
        tmp_path,
        "checks",
        SHA,
        ".check_runs[]",
        checks="{}\n",
        checks_rc=1,
        checks_jq=".check_runs[]",
    )
    assert (proc.returncode, proc.stdout) == (1, "")
    assert proc.stderr.startswith("command failed (1): gh api --paginate ")
    assert not [ln for ln in proc.stderr.splitlines() if ln.startswith("::error::")]
    assert calls == [_checks_argv(".check_runs[]")]


@bash_only
@pytest.mark.parametrize(
    "args", [("checks", "A" * 40, ".check_runs[]"), ("app-checks", "A" * 40)], ids=lambda a: a[0]
)
def test_checks_refuses_a_malformed_sha_unannotated(tmp_path, args):
    """A degrading site's warning must stay the only annotation on its passing step, a malformed
    head included. Mutation: drop `checks` or `app-checks` from the unannotated set in `main` ->
    that case gets `validate_head_sha`'s `::error::` line."""
    proc, calls = _run(tmp_path, *args, checks_jq=".check_runs[]")
    assert (proc.returncode, proc.stdout, proc.stderr, calls) == (
        1,
        "",
        f"head SHA must be a 40-char lowercase hex SHA (got: {'A' * 40!r})\n",
        [],
    )


@bash_only
def test_app_checks_writes_the_app_listing_as_utf8_lines(tmp_path):
    """The bytes are the counted App listing's rows, one JSON object a line, LF-ended, as
    `checks --counted` wrote them. Mutation: list through `check_runs(..., counted=True)` without
    `app_id` -> the call list holds the unfiltered page."""
    proc, calls = _run(tmp_path, "app-checks", SHA, checks=DONE, text=False)
    assert (proc.returncode, proc.stdout, calls) == (0, DONE.encode("utf-8"), [CHECKS_ARGV])


@bash_only
def test_app_checks_refuses_a_short_listing_and_writes_nothing(tmp_path):
    """The page counts one more row than it returns: the missing one may be a cell's apply check.
    Mutation: list through the uncounted `check_runs` projection -> the rows are on stdout."""
    proc, calls = _run(
        tmp_path, "app-checks", SHA, checks=DONE, checks_total=3, checks_jq=".check_runs[]"
    )
    assert (proc.returncode, proc.stdout, proc.stderr, calls) == (
        1,
        "",
        (
            f"::notice::{_SHORT}; reading it again\n" * 2 + f"::warning::{_SHORT}\n"
            f"::error::the check-run listing on {SHA} is incomplete\n"
        ),
        [CHECKS_ARGV] * 3,
    )


@bash_only
def test_app_checks_refuses_an_extra_argument(tmp_path):
    """Mutation: give `app-checks` one argument after the sha in `_COMMANDS` -> it lists."""
    proc, calls = _run(tmp_path, "app-checks", SHA, ".check_runs[]", checks=DONE)
    assert (proc.returncode, proc.stdout, calls) == (1, "", [])
    assert proc.stderr.startswith("::error::usage: gate-status "), proc.stderr


@bash_only
def test_the_retired_deploy_command_is_a_usage_error(tmp_path):
    """The post-merge verdict's last valid argument list. Mutation: restore `deploy` in
    `_COMMANDS` -> it lists the check runs and writes the gate."""
    args = ("deploy", SHA, "success", "success", "[]", "0")
    proc, calls = _run(tmp_path, *args, checks=DONE)
    assert (proc.returncode, proc.stdout, proc.stderr, calls) == (
        1,
        "",
        (
            "::error::usage: gate-status newest|refuse-newer|checks|app-checks|moved|replan|"
            f"published|post|hold|publishing|end|refresh|settle <sha> ... "
            f"(got {list(args)})\n"
        ),
        [],
    )


@bash_only
def test_a_multi_line_failure_prints_as_one_escaped_annotation(tmp_path):
    """A failed `gh` call's stderr sits on the lines under the `::error::` line; printed raw, the
    runner annotates only the first. The stub answers another head, so the statuses read fails
    with its `unexpected gh call` line. Mutation: revert the `__main__` block to
    `main(sys.argv[1:])` -- two raw lines."""
    cmd = f'python3 "{(SCRIPTS / "gate-status").as_posix()}" refuse-newer {SHA}'
    proc, calls = run_with_gate_gh(tmp_path, cmd, ENV, sha="b" * 40)
    argv = " ".join(_STATUSES_READ)
    sent = " ".join(STATUSES_ARGV)
    assert (proc.returncode, proc.stdout, proc.stderr, calls) == (
        1,
        "",
        f"::error::command failed (1): gh {argv}%0Aunexpected gh call: {sent}\n",
        [USER_ARGV, STATUSES_ARGV],
    )


_BAD_GATEWAY = "command failed (1): gh api x\ngh: Bad Gateway (HTTP 502)"
_RETRY_NOTICE = "::notice::command failed (1): gh api x%0Agh: Bad Gateway (HTTP 502)\n"


@pytest.fixture
def in_process(monkeypatch):
    """`gate-status` called in this process: its env set and every retry sleep recorded."""
    for name in ("GITHUB_REPOSITORY", "GITHUB_SERVER_URL", "GITHUB_RUN_ID", "SHIPMATE_APP_SLUG"):
        monkeypatch.setenv(name, ENV[name])
    slept = []
    monkeypatch.setattr(_shipmate, "_sleep", slept.append)
    return slept


def test_checks_keeps_a_retry_notice_off_its_stdout(in_process, monkeypatch, capsys):
    """Stdout is the JSONL listing `apply-gate.parse_jsonl` reads, so a stray line fails it.
    Mutation: write `note_retry`'s line to stdout -> the notice leads the listing."""
    calls = []

    def run(args):
        calls.append(args)
        if len(calls) == 1:
            raise SystemExit(_BAD_GATEWAY)
        return "{}\n"

    monkeypatch.setattr(gs, "run", run)
    gs.main(["checks", SHA, ".check_runs[]"])
    assert capsys.readouterr() == ("{}\n", _RETRY_NOTICE)
    assert (len(calls), in_process) == (2, [2])


def test_checks_counted_lists_through_the_counted_pages(in_process, monkeypatch, capsys):
    """Mutations: drop the `--counted` branch in `main` -> the usage refusal; pass
    `counted=False` from it -> the `--paginate` argv is sent."""
    calls = []

    def run(args):
        calls.append(args)
        return json.dumps({"total_count": 1, "check_runs": [{"id": 7}]})

    monkeypatch.setattr(gs, "run", run)
    gs.main(["checks", SHA, ".check_runs[]", "--counted"])
    assert capsys.readouterr() == ('{"id": 7}\n', "")
    assert calls == [
        ["gh", "api", f"repos/acme/demo/commits/{SHA}/check-runs?filter=all&per_page=100&page=1"]
    ]


_POST = _called(_status_argv("pending", "the reason"))
_READ = _called(STATUSES_ARGV)
_USER = _called(USER_ARGV)


def _flaky_run(monkeypatch, statuses):
    """`gs._run` answering the bot user lookup, failing the first call of each other argv with a
    502 and answering a statuses read with the next of `statuses`, each a gate `(state, run id)`.
    Returns the calls."""
    calls = []

    def run(args):
        calls.append(args)
        if args == _USER:
            return GATE_USER
        if calls.count(args) == 1:
            raise SystemExit(f"::error::{_BAD_GATEWAY}")
        if args == _READ:
            state, run_id = statuses.pop(0)
            return _lines(_status("shipmate / gate", state, _run_url(run_id)))
        return "{}"

    monkeypatch.setattr(gs, "_run", run)
    return calls


def test_post_retries_a_transient_failure(in_process, monkeypatch, capsys):
    """Mutation: `_run(args)` without `retried` in `post` -> the 502 raises."""
    calls = _flaky_run(monkeypatch, [])
    gs.post(SHA, "pending", "the reason")
    assert (calls, in_process, capsys.readouterr()) == ([_POST, _POST], [2], ("", _RETRY_NOTICE))


def test_gates_retries_a_transient_failure(in_process, monkeypatch):
    """Mutation: `_run(args)` without `retried` in `_gates` -> the 502 raises."""
    calls = _flaky_run(monkeypatch, [("failure", "42")])
    assert (gs.newest_gate(SHA), calls, in_process) == (
        ("failure", "42", 1, ""),
        [_USER, _READ, _READ],
        [2],
    )


def test_refresh_stops_when_a_hold_lands_while_its_write_retries(in_process, monkeypatch, capsys):
    """Read pending, the green POST 502s, the re-read finds a hold. Mutation: drop `refresh`'s
    `before_retry` -> the second POST greens over the hold."""
    monkeypatch.setenv("SHIPMATE_APP_ID", APP_ID)
    monkeypatch.setattr(gs, "app_check_runs", lambda *_, **__: (DONE.splitlines(), APP_ID))
    calls = []

    def run(args):
        calls.append(args)
        if args == _USER:
            return GATE_USER
        if args == _READ:
            state = "pending" if calls.count(_READ) == 1 else "failure"
            return _lines(_status("shipmate / gate", state, _run_url(42)))
        if calls.count(args) == 1:
            raise SystemExit(f"::error::{_BAD_GATEWAY}")
        return "{}"

    monkeypatch.setattr(gs, "_run", run)
    green = _called(GREEN)
    with pytest.raises(SystemExit) as exc:
        gs.refresh(SHA)
    assert (exc.value.code, calls, in_process, capsys.readouterr()) == (
        gs.HELD,
        [_USER, _READ, green, *[_READ] * 4],
        [2, 2, 2, 2],
        (HELD, _RETRY_NOTICE),
    )


def _gate_reads(monkeypatch, gates):
    """`gs._run` answering the bot user lookup and each statuses read with the next of `gates`,
    each `(state, run id, status id)` or `(state, run id, status id, description)`; run id `-`
    gives a `target_url` naming no run. Returns the calls."""
    calls = []

    def run(args):
        calls.append(args)
        if args == _USER:
            return GATE_USER
        assert args == _READ
        state, run_id, status_id, *rest = gates.pop(0)
        url = "https://example.invalid/acme/demo" if run_id == "-" else _run_url(run_id)
        description = rest[0] if rest else ""
        return _lines(
            _status("shipmate / gate", state, url, status_id=status_id, description=description)
        )

    monkeypatch.setattr(gs, "_run", run)
    return calls


def _refuse_held(sha=SHA):
    """`HELD`, or None when `_refuse_held` returns."""
    try:
        gs._refuse_held(sha)
    except SystemExit as exc:
        return exc.code
    return None


@pytest.mark.parametrize("run_id", ["999", "42"], ids=["own", "older"])
def test_a_hold_a_lagging_read_returned_is_read_again(in_process, monkeypatch, capsys, run_id):
    """A statuses read right after this run's `pending` write can return a `failure` this run
    wrote before it, or an older run's hold under it. Mutations: no re-read (`HOLD_REREADS = 0`)
    -> `HELD`; re-read only for this run's id (`==` for `<=` in `_may_lag`) -> the older case
    is `HELD`."""
    calls = _gate_reads(monkeypatch, [("failure", run_id, 5), ("pending", "999", 6)])
    assert (_refuse_held(), calls, in_process, capsys.readouterr().out) == (
        None,
        [_USER, _READ, _READ],
        [2],
        "",
    )


@pytest.mark.parametrize("run_id", ["999", "42"], ids=["own", "older"])
def test_a_hold_on_every_read_refuses_after_three_rereads(in_process, monkeypatch, capsys, run_id):
    """Mutation: return after the re-reads without refusing (`return` after the loop) -> None."""
    calls = _gate_reads(monkeypatch, [("failure", run_id, 5)] * 4)
    assert (_refuse_held(), calls, in_process, capsys.readouterr().out) == (
        gs.HELD,
        [_USER, *[_READ] * 4],
        [2, 2, 2],
        HELD,
    )


@pytest.mark.parametrize("run_id", ["1000", "-"], ids=["newer", "no-run"])
def test_a_newer_or_runless_hold_refuses_with_no_reread(in_process, monkeypatch, capsys, run_id):
    """Mutations: re-read for any run (`_may_lag` returns True for every `failure`) -> four
    reads; `int(gate[1])` on `-` (drop the `-` clause) -> ValueError."""
    calls = _gate_reads(monkeypatch, [("failure", run_id, 5)])
    assert (_refuse_held(), calls, in_process, capsys.readouterr().out) == (
        gs.HELD,
        [_USER, _READ],
        [],
        HELD,
    )


def test_an_older_status_under_a_hold_does_not_clear_it(in_process, monkeypatch, capsys):
    """A hold with status id 5, then a stale `pending` with id 4, refuses after every re-read.
    Mutation: clear on any non-`failure` re-read (drop `newest[2] > highest`) -> None."""
    monkeypatch.setenv("GITHUB_RUN_ID", "1000")
    calls = _gate_reads(monkeypatch, [("failure", "900", 5), *[("pending", "899", 4)] * 3])
    assert (_refuse_held(), calls, in_process, capsys.readouterr().out) == (
        gs.HELD,
        [_USER, *[_READ] * 4],
        [2, 2, 2],
        HELD,
    )


def test_a_newer_status_write_clears_the_hold(in_process, monkeypatch, capsys):
    """Mutation: never clear on a re-read (delete the `hold = None` branch) -> `HELD`."""
    monkeypatch.setenv("GITHUB_RUN_ID", "1000")
    calls = _gate_reads(monkeypatch, [("failure", "899", 5), ("pending", "1000", 8)])
    assert (_refuse_held(), calls, in_process, capsys.readouterr().out) == (
        None,
        [_USER, _READ, _READ],
        [2],
        "",
    )


def test_each_reread_is_judged_anew(in_process, monkeypatch, capsys):
    """Own `failure`, then a newer run's on the re-read, refuses at once. Mutation: judge only the
    first read (compute `_may_lag` once, before the loop) -> four reads."""
    calls = _gate_reads(monkeypatch, [("failure", "999", 5), ("failure", "1000", 6)])
    assert (_refuse_held(), calls, in_process, capsys.readouterr().out) == (
        gs.HELD,
        [_USER, _READ, _READ],
        [2],
        HELD,
    )


def test_a_status_older_than_a_reread_hold_does_not_clear_it(in_process, monkeypatch, capsys):
    """A re-run attempt writes under its run's id, so only the status id orders its writes: a
    `pending` (id 6) older than the re-read hold (id 7) is stale. Mutation: compare against the
    first hold's id only (drop the `highest = max(...)` update) -> None."""
    gates = [("failure", "999", 5), ("failure", "999", 7), *[("pending", "999", 6)] * 2]
    calls = _gate_reads(monkeypatch, gates)
    assert (_refuse_held(), calls, in_process, capsys.readouterr().out) == (
        gs.HELD,
        [_USER, *[_READ] * 4],
        [2, 2, 2],
        HELD,
    )


def test_an_unset_run_id_reads_a_pending_gate(in_process, monkeypatch):
    """Mutation: validate `GITHUB_RUN_ID` before the first read -> the error."""
    monkeypatch.delenv("GITHUB_RUN_ID")
    calls = _gate_reads(monkeypatch, [("pending", "42", 1)])
    assert (_refuse_held(), calls) == (None, [_USER, _READ])


@pytest.mark.parametrize("value", [None, "", "abc"], ids=["unset", "empty", "not-decimal"])
def test_a_missing_run_id_over_a_hold_is_a_configuration_error(in_process, monkeypatch, value):
    """Actions always sets `GITHUB_RUN_ID`, so a missing one is not a hold. Mutation: read a
    missing one as 0 (`int(os.environ.get("GITHUB_RUN_ID") or 0)`) -> `HELD` after one read."""
    if value is None:
        monkeypatch.delenv("GITHUB_RUN_ID")
    else:
        monkeypatch.setenv("GITHUB_RUN_ID", value)
    _gate_reads(monkeypatch, [("failure", "42", 1)])
    with pytest.raises(SystemExit) as exc:
        gs._refuse_held(SHA)
    assert exc.value.code == (
        f"::error::GITHUB_RUN_ID must be a decimal run id (got: {value or ''!r})"
    )


@pytest.mark.parametrize("run_id", ["42", "999"], ids=["older", "own"])
def test_a_publish_hold_on_every_read_refuses_after_three_rereads(
    in_process, monkeypatch, capsys, run_id
):
    """Mutation: `is_hold` counts `failure` only -> None after one read, and `refresh` greens."""
    calls = _gate_reads(monkeypatch, [("pending", run_id, 5, _hold_text(run_id))] * 4)
    assert (_refuse_held(), calls, in_process, capsys.readouterr().out) == (
        gs.HELD,
        [_USER, *[_READ] * 4],
        [2, 2, 2],
        HELD,
    )


def test_a_duplicate_publish_hold_on_a_reread_does_not_clear_it(in_process, monkeypatch, capsys):
    """A retried `publishing` POST can land twice: this run's publish hold (id 5), then a copy (id
    7) on every re-read. Mutation: judge a re-read by `newest[0] == "failure"` while the first
    read uses `is_hold` -> the copy clears the hold, None after two reads."""
    hold = _hold_text(999)
    calls = _gate_reads(
        monkeypatch, [("pending", "999", 5, hold), *[("pending", "999", 7, hold)] * 3]
    )
    assert (_refuse_held(), calls, in_process, capsys.readouterr().out) == (
        gs.HELD,
        [_USER, *[_READ] * 4],
        [2, 2, 2],
        HELD,
    )


@pytest.mark.parametrize(
    "gates",
    [
        [("pending", "999", 5, _hold_text(999)), ("pending", "999", 6, _FINAL)],
        [("pending", "42", 5, _hold_text(42)), ("pending", "500", 6, _FINAL)],
    ],
    ids=["own-hold-then-own-final", "older-hold-then-newer-final"],
)
def test_a_final_pending_newer_than_a_lagging_publish_hold_clears_it(
    in_process, monkeypatch, capsys, gates
):
    """A lagging read returns a publish hold this run or an older one wrote; the re-read returns a
    final `pending` with a higher status id. Mutation: `_may_lag` checks `failure` only ->
    `HELD` after one read."""
    calls = _gate_reads(monkeypatch, gates)
    assert (_refuse_held(), calls, in_process, capsys.readouterr().out) == (
        None,
        [_USER, _READ, _READ],
        [2],
        "",
    )


@bash_only
@pytest.mark.parametrize(
    "line",
    [
        _status("shipmate / gate", "pending", _run_url(42), description=_FINAL),
        json.dumps(
            {
                "context": "shipmate / gate",
                "state": "pending",
                "target_url": _run_url(42),
                "id": 1,
                "creator": BOT_ID,
            }
        ),
        _status("shipmate / gate", "pending", _run_url(42), description=None),
        _status("shipmate / gate", "pending", _run_url(42), description=_hold_text(42) + "."),
        _status("shipmate / gate", "pending", _run_url(42), description=_hold_text(999)),
    ],
    ids=["final", "no-description", "null-description", "longer-text", "other-run-text"],
)
def test_refresh_greens_over_a_final_pending_gate_of_an_older_run(tmp_path, line):
    """A `pending` gate is a publish hold only by its whole description naming its own run.
    Mutations: `is_hold` treats every `pending` as a hold -> each case is `HELD`; match the
    description by prefix -> `longer-text` is `HELD`; build the text from `GITHUB_RUN_ID`, not the
    gate's run -> `other-run-text` is `HELD`; read `status["description"]` -> `no-description`
    exits 1."""
    proc, calls = _run(tmp_path, "refresh", SHA, checks=DONE, page1=_lines(line))
    assert (proc.returncode, proc.stdout, proc.stderr) == (0, "", "")
    assert calls == [CHECKS_ARGV, USER_ARGV, STATUSES_ARGV, GREEN]


def test_post_flattens_a_multi_line_description(in_process, monkeypatch):
    """Every line after the argv reads as gh's stderr to `is_transient`, so a description line
    reading `HTTP 503` would retry a 4xx. Mutation: post `description[:140]` -> the argv keeps
    the newline."""
    calls = []
    monkeypatch.setattr(gs, "_run", lambda args: calls.append(args) or "{}")
    gs.post(SHA, "failure", "held:\nHTTP 503  twice")
    assert calls == [_called(_status_argv("failure", "held: HTTP 503 twice"))]


def test_the_post_command_stops_when_a_newer_run_holds_before_its_retry(in_process, monkeypatch):
    """The summary's `post` runs after `refuse-newer`; a newer run's hold can land while the write
    retries. Mutation: map `post` to `post` with no `before_retry` -> the second POST lands."""
    calls = _flaky_run(monkeypatch, [("failure", "1000")])
    with pytest.raises(SystemExit) as exc:
        gs.main(["post", SHA, "pending", "the reason"])
    assert (exc.value.code, calls) == (gs.NEWER, [_POST, _USER, _READ, _READ])


def test_the_post_command_writes_again_when_no_newer_run_holds(in_process, monkeypatch):
    """An older run's hold is no newer hold. Mutation: map `post`'s `before_retry` to one that
    exits `NEWER` on any `failure` gate -> no second POST."""
    calls = _flaky_run(monkeypatch, [("failure", "1")])
    gs.main(["post", SHA, "pending", "the reason"])
    assert calls == [_POST, _USER, _READ, _READ, _POST]


#: The pull request's live head, and the whole argv of its one read.
_LIVE = "b" * 40
_PULL_READ = ["gh", "api", "repos/acme/demo/pulls/7"]
_RUNS_READ = autoplans_read("acme/demo", _LIVE)
_PULL_FAILED = "command failed (1): gh api repos/acme/demo/pulls/7 | HTTP 502 | ::add-mask::x"
_DRAFT_LOG = f"pull request #7 moved to {_LIVE}, a draft; nothing dispatched\n"


def _pull(sha=_LIVE, draft=False, state="open"):
    return json.dumps(
        {"head": {"sha": sha}, "draft": draft, "state": state, "base": {"ref": "main"}}
    )


#: The live `workflow_dispatch` listings, the recent runs' first.
_DISPATCH_READS = [["gh", "api", url] for url in plan_listing_urls("acme/demo")]


def _jobs_read(run_id):
    return [
        "gh",
        "api",
        f"repos/acme/demo/actions/runs/{run_id}/jobs?filter=latest&per_page=100&page=1",
    ]


def _captured_jobs(kind):
    """`fixtures/jobs-<kind>.json`: the bytes of `gh api
    'repos/ship-iac/repo-example-stacks/actions/runs/<id>/jobs?filter=latest&per_page=100'`
    saved to a file on 2026-11-16, for a zero-cell autoplan (run 43782335507). `deferred` is
    hand-built (`_detect_fixtures.deferred_jobs`). `zero-cell-router` is synthetic, no router
    capture of this shape: the zero-cell capture with the `shipmate / ` segment added to every
    job name. `test_router_captures.py` records the provenance of each `router-<kind>-<run id>`
    capture."""
    return (pathlib.Path(__file__).parent / "fixtures" / f"jobs-{kind}.json").read_text(
        encoding="utf-8"
    )


def _dispatch(run_id, title, status="queued", actor="shipmate-test[bot]"):
    """One live `workflow_dispatch` run as the runs listing returns it."""
    return {
        "id": run_id,
        "display_title": title,
        "event": "workflow_dispatch",
        "status": status,
        "actor": {"login": actor},
    }


def _live_head(
    monkeypatch,
    pull=None,
    runs="",
    pull_fails=False,
    runs_fail=False,
    jobs=None,
    dispatched=(),
    dispatched_later=(),
    dispatched_fail=False,
):
    """`gs.run` answering the pulls read with the text `pull` (default: `_LIVE`, not a draft) and
    the live head's autoplan listing with `runs`; a list of either answers each item in turn,
    the last repeating, raising one that is a `SystemExit`. Each read fails with a multi-line gh
    error on request (`runs_fail` is the HTTP status). The recent runs' listing answers with
    `dispatched`, plus `dispatched_later` from its second read on, the older ones with no run, and
    each fails on request; a jobs read of run `i` answers `_jobs_answer(jobs[i])`. Returns the
    calls."""
    calls = []

    pull_failure = SystemExit(
        "command failed (1): gh api repos/acme/demo/pulls/7\nHTTP 502\r::add-mask::x"
    )

    def pull_read():
        return _raised(pull_failure if pull_fails else _pull() if pull is None else _next(pull))

    def runs_read():
        if runs_fail:
            raise SystemExit(f"command failed (1): gh api --paginate x\nHTTP {runs_fail}")
        return _raised(_next(runs))

    def dispatch_read(args):
        if dispatched_fail:
            raise SystemExit("command failed (1): gh api x\nHTTP 404")
        later = dispatched_later if calls.count(_DISPATCH_READS[0]) > 1 else ()
        listed = [*dispatched, *later] if args == _DISPATCH_READS[0] else []
        return json.dumps({"workflow_runs": listed})

    answers = {
        json.dumps(_PULL_READ): lambda _: pull_read(),
        json.dumps(_RUNS_READ): lambda _: runs_read(),
        **{json.dumps(read): dispatch_read for read in _DISPATCH_READS},
        **{
            json.dumps(_jobs_read(i)): lambda _, b=body: _jobs_answer(b)
            for i, body in (jobs or {}).items()
        },
    }

    def run(args):
        calls.append(args)
        answer = answers.get(json.dumps(args))
        if answer is None:
            raise AssertionError(f"unexpected gh call: {args}")
        return answer(args)

    monkeypatch.setattr(gs, "run", run)
    return calls


def _raised(item):
    """`item`, or raised when it is a `SystemExit`."""
    if isinstance(item, SystemExit):
        raise item
    return item


def _next(answers):
    """`answers` itself, or, for a list, its next item, the last repeating."""
    if not isinstance(answers, list):
        return answers
    return answers.pop(0) if len(answers) > 1 else answers[0]


def _jobs_answer(body):
    """A jobs read's answer: the capture of run kind `body` (or of the next of a list of them),
    else `body` itself, raised when it is a `SystemExit`."""
    body = _next(body)
    kinds = (_DRAFT_SKIPPED, _ZERO_CELL, _CLOSED)
    return _captured_jobs(body) if body in kinds else _raised(body)


def _cli(*argv):
    """`gate-status argv` as its `__main__` block runs it: 0, or the `SystemExit` code, which for
    a non-refusal is the message the interpreter prints as the one stderr line before exit 1."""
    try:
        _shipmate.run_annotated(gs.main, list(argv))
    except SystemExit as exc:
        return exc.code
    return 0


def _row(run_id, status, conclusion, attempt=1):
    """One listing line of an autoplan run of the live head, at run attempt `attempt`."""
    keys = {"status": status, "conclusion": conclusion, "run_attempt": attempt}
    return json.dumps(listed_autoplan(run_id, _LIVE, **keys)) + "\n"


def _rows(*runs):
    """Listing lines for `(status, conclusion)` pairs; a None status omits both keys."""
    return "".join(
        json.dumps(
            listed_autoplan(9, _LIVE, run_attempt=1)
            | ({} if status is None else {"status": status, "conclusion": conclusion})
        )
        + "\n"
        for status, conclusion in runs
    )


@pytest.mark.parametrize(
    ("sha", "stdout"), [(SHA, f"{_LIVE}\n"), (_LIVE, "")], ids=["moved", "same"]
)
def test_moved_prints_the_live_head_only_when_it_is_not_the_sha(
    in_process, monkeypatch, capsys, sha, stdout
):
    """Mutation: compare `==` for `!=` in `_moved` -- both cases red."""
    calls = _live_head(monkeypatch)
    assert _cli("moved", sha, "7") == 0
    assert (capsys.readouterr(), calls) == ((stdout, ""), [_PULL_READ])


@pytest.mark.parametrize("cmd", ["moved", "replan"])
def test_a_failed_head_read_exits_1_on_one_unannotated_line(in_process, monkeypatch, capsys, cmd):
    """gh's CR-led `::add-mask::` stays inside the one line, after the retries' notices.
    Mutation: re-raise `run`'s `SystemExit` raw in `pr_head` -- two lines."""
    calls = _live_head(monkeypatch, pull_fails=True)
    notice = "::notice::command failed (1): gh api repos/acme/demo/pulls/7%0AHTTP 502\n"
    assert (_cli(cmd, SHA, "7"), capsys.readouterr(), calls, in_process) == (
        _PULL_FAILED,
        ("", 2 * notice),
        [_PULL_READ] * 3,
        [2, 5],
    )


@pytest.mark.parametrize(
    ("pull", "message"),
    [
        pytest.param(
            _pull(None), "pull request #7 has head SHA None and draft False", id="null-sha"
        ),
        pytest.param(
            _pull(draft="false"),
            f"pull request #7 has head SHA '{_LIVE}' and draft 'false'",
            id="str-draft",
        ),
        pytest.param(
            '{"draft": false}', "unreadable pull request #7: KeyError('head')", id="no-head"
        ),
        pytest.param(
            json.dumps({"head": {"sha": _LIVE}, "draft": False}),
            "unreadable pull request #7: KeyError('state')",
            id="no-state",
        ),
        pytest.param(_pull(state=None), "pull request #7 has state None", id="null-state"),
        pytest.param(
            "null",
            "unreadable pull request #7: TypeError(\"'NoneType' object is not subscriptable\")",
            id="null-pull",
        ),
        pytest.param(
            "<html>",
            "unreadable pull request #7: JSONDecodeError('Expecting value: line 1 column 1 "
            "(char 0)')",
            id="not-json",
        ),
    ],
)
@pytest.mark.parametrize("cmd", ["moved", "replan"])
def test_a_head_read_without_a_sha_and_draft_flag_exits_1(
    in_process, monkeypatch, capsys, cmd, pull, message
):
    """Mutations: return `pr_head`'s answer unchecked (drop the `is_head_sha` or the `isinstance`
    clause) -- null-sha or str-draft prints or lists; drop the state `isinstance` check --
    null-state prints or lists; read `pull.get("state")` -- no-state prints or lists; drop
    `TypeError` from the caught classes -- null-pull is a traceback."""
    calls = _live_head(monkeypatch, pull=pull)
    assert (_cli(cmd, SHA, "7"), capsys.readouterr(), calls) == (message, ("", ""), [_PULL_READ])


@pytest.mark.parametrize("cmd", ["moved", "replan", "published"])
def test_a_pr_that_is_not_a_number_is_refused_annotated_before_any_call(
    in_process, monkeypatch, capsys, cmd
):
    """It is bound into the pulls path. Mutation: drop the `is_pr_number` check -- a pulls call."""
    calls = _live_head(monkeypatch)
    assert (_cli(cmd, SHA, "1/../x"), capsys.readouterr(), calls) == (
        1,
        ("", "::error::<pr> must be a pull request number (got: '1/../x')\n"),
        [],
    )


@pytest.mark.parametrize("cmd", ["moved", "replan", "published"])
def test_a_malformed_sha_is_refused_unannotated_before_any_call(
    in_process, monkeypatch, capsys, cmd
):
    """The step that runs it degrades with its own warning. Mutation: leave
    `annotate=cmd != "checks"` -- an `::error::` line."""
    calls = _live_head(monkeypatch)
    assert (_cli(cmd, "A" * 40, "7"), capsys.readouterr(), calls) == (
        f"head SHA must be a 40-char lowercase hex SHA (got: {'A' * 40!r})",
        ("", ""),
        [],
    )


#: `_ZERO_CELL` is synthetic, no router capture of this shape; the others are raw.
_DRAFT_SKIPPED = "router-draft-skipped-47722205710"
_ZERO_CELL = "zero-cell-router"
_CLOSED = "router-release-47722005990"


def _relisted(first, *later):
    """The calls of a replan that found nothing blocking in `first` (the calls after the pull
    read) and re-listed the autoplans three times (`later`, each the calls of one re-list),
    then re-read the pull request and the live plan runs."""
    calls = [_PULL_READ, *first]
    for one in later or ([_RUNS_READ],) * 3:
        calls += one
    return [*calls, _PULL_READ, *_DISPATCH_READS]


@pytest.mark.parametrize(
    ("runs", "jobs", "first"),
    [
        pytest.param("", {}, [_RUNS_READ, *_DISPATCH_READS], id="no-run"),
        pytest.param(
            _row(9, "completed", "cancelled"), {}, [_RUNS_READ, *_DISPATCH_READS], id="cancelled"
        ),
        pytest.param(
            _row(9, "completed", "failure"), {}, [_RUNS_READ, *_DISPATCH_READS], id="failure"
        ),
        pytest.param(
            _row(9, "completed", "success"),
            {9: _DRAFT_SKIPPED},
            [_RUNS_READ, *_DISPATCH_READS, _jobs_read(9)],
            id="draft-skipped",
        ),
        pytest.param(
            _row(9, "completed", "success"),
            {9: _CLOSED},
            [_RUNS_READ, *_DISPATCH_READS, _jobs_read(9)],
            id="closed",
        ),
    ],
)
def test_replan_prints_a_moved_head_no_run_planned_after_waiting_for_the_push(
    in_process, monkeypatch, capsys, runs, jobs, first
):
    """A run that did not plan the live head blocks nothing: a cancelled or failed one, a
    draft-skipped one (its `shipmate / plan / detect` listed `skipped`) and a `closed`-event run (no
    `shipmate / plan / detect`), each read from jobs listings captured raw. The autoplans are
    re-listed three times, 5 s apart, then the live plan runs once more. A cancelled or failed run's
    jobs are not read.

    Mutations: treat any listed run as blocking -- cancelled and failure print nothing; block a
    `success` run without reading its jobs, as the replan did before -- draft-skipped and closed
    print nothing; count a run with no detect job as planned -- closed prints nothing; read jobs
    for every completed run -- cancelled and failure read jobs; no re-list -- the calls and
    sleeps differ; list the live plan runs only after the wait -- the calls differ; drop the
    post-wait re-read -- the calls differ; re-list only on an empty listing -- the
    draft-skipped and closed calls differ."""
    calls = _live_head(monkeypatch, runs=runs, jobs=jobs)
    assert _cli("replan", SHA, "7") == 0
    assert (capsys.readouterr(), calls, in_process) == (
        (f"{_LIVE}\n", ""),
        _relisted(first),
        [5, 5, 5],
    )


@pytest.mark.parametrize("status", ["queued", "in_progress", "requested", "waiting", "pending"])
def test_replan_an_unfinished_autoplan_blocks(in_process, monkeypatch, capsys, status):
    """Any status but `completed` is unfinished: after one read of its jobs, which route to the
    plan path, it blocks before any other read, and the log names the lowest unfinished id.
    Mutations: block only `queued` and `in_progress` -- waiting red; name the highest id; block
    every live run unread -- the calls differ."""
    runs = _row(12, status, None) + _row(9, status, None) + _row(5, "completed", "failure")
    calls = _live_head(monkeypatch, runs=runs, jobs={9: _ZERO_CELL})
    assert _cli("replan", SHA, "7") == 0
    assert (capsys.readouterr(), calls, in_process) == (
        (
            "",
            (
                f"pull request #7 moved to {_LIVE}, which has an autoplan run 9 in progress; "
                "nothing dispatched\n"
            ),
        ),
        [_PULL_READ, _RUNS_READ, _jobs_read(9)],
        [],
    )


def _route_jobs(name):
    """`fixtures/jobs-<name>.json`, a raw jobs listing (provenance in `test_apply_gate._ROUTES`)."""
    return _captured_jobs(name)


@pytest.mark.parametrize(
    ("jobs", "blocks", "reads", "slept"),
    [
        pytest.param("router-edit-48511812657", False, 1, [], id="edit"),
        pytest.param("router-closed-live-48513459892", False, 1, [], id="closed-live"),
        pytest.param("router-ready-waiting-48511841960", True, 1, [], id="ready-waiting"),
        pytest.param(
            "router-edit-first-read-48511574029", True, 5, [5, 5, 5, 5], id="no-route-row"
        ),
        pytest.param(None, True, 5, [5, 5, 5, 5], id="no-job"),
        pytest.param(
            SystemExit("command failed (1): gh api x\nHTTP 404"),
            True,
            5,
            [5, 5, 5, 5],
            id="unread",
        ),
    ],
)
def test_unfinished_reads_past_a_live_run_that_routed_nowhere(
    in_process, monkeypatch, jobs, blocks, reads, slept
):
    """A live edit or `closed` run plans nothing and a plan-routed one blocks, each on one read;
    an undetermined listing, an empty or unreadable one included, is read 5 times 5 s apart and
    blocks, which returns, not exits. Mutations: block every live run (edit and closed-live
    block); read an undetermined listing as False (no-route-row, no-job and unread pass); one
    read only (no-route-row, no-job and unread read once); exit on an unreadable listing
    (unread raises)."""
    if jobs is None:
        body = json.dumps({"total_count": 0, "jobs": []})
    elif isinstance(jobs, str):
        body = _route_jobs(jobs)
    else:
        body = jobs
    calls = _live_head(monkeypatch, jobs={12: body})
    reason = gs._unfinished(
        [{"id": 12, "status": "in_progress"}], gs.clock() + gs.ROUTE_DEADLINE, set()
    )
    assert (reason, calls, in_process) == (
        ", which has an autoplan run 12 in progress" if blocks else None,
        [_jobs_read(12)] * reads,
        slept,
    )


def test_replan_dispatches_when_a_second_read_shows_a_live_run_not_plan_routed(
    in_process, monkeypatch, capsys
):
    """Live run 12 lists no route row on its first jobs read and an edit route on the second, so
    the two reads come back to back before the live plan runs are read. Mutation: read run 12's
    jobs once in `_unfinished` (nothing prints and the log names run 12 in progress)."""
    first = _route_jobs("router-edit-first-read-48511574029")
    edit = _route_jobs("router-edit-48511812657")
    calls = _live_head(monkeypatch, runs=_row(12, "in_progress", None), jobs={12: [first, edit]})
    assert _cli("replan", SHA, "7") == 0
    assert (capsys.readouterr(), calls, in_process) == (
        (f"{_LIVE}\n", ""),
        _relisted([_RUNS_READ, _jobs_read(12), _jobs_read(12), *_DISPATCH_READS]),
        [5, 5, 5, 5],
    )


def test_replan_ends_a_stalled_jobs_read_of_a_live_run_at_the_route_deadline(
    in_process, monkeypatch, capsys
):
    """Live run 12's jobs read stalls to whatever timeout the real `_shipmate.run` gives it, the
    clock advancing by that timeout and by each sleep. The one jobs call ends at the 120 s route
    deadline with no retry and no re-read, and the run blocks. Mutations: drop the `gh_deadline`
    wrap in `_unfinished` (the call is retried and re-read, each attempt given 120 s); drop
    `_routed`'s deadline skip (four more `not sent` reads and sleeps [5, 5, 5, 5])."""
    now, timeouts, slept = [0], [], []
    monkeypatch.setattr(_shipmate, "_clock", lambda: now[0])

    def sleep(seconds):
        slept.append(seconds)
        now[0] += seconds

    answers = {
        json.dumps(_shipmate.api_argv(_PULL_READ)): _pull(),
        json.dumps(_shipmate.api_argv(_RUNS_READ)): _row(12, "in_progress", None),
    }

    def child(args, capture_output=False, input=None, env=None, timeout=None):
        if "/jobs?" in args[2]:
            assert timeout is not None
            timeouts.append(timeout)
            now[0] += timeout
            raise subprocess.TimeoutExpired(args, timeout)
        return subprocess.CompletedProcess(args, 0, answers[json.dumps(args)].encode(), b"")

    monkeypatch.setattr(_shipmate, "_sleep", sleep)
    monkeypatch.setattr(subprocess, "run", child)
    assert _cli("replan", SHA, "7") == 0
    assert (capsys.readouterr(), now[0], timeouts, slept) == (
        (
            "",
            (
                "::warning::gh did not answer within 120 s: gh api "
                "repos/acme/demo/actions/runs/12/jobs?filter=latest&per_page=100&page=1\n"
                f"pull request #7 moved to {_LIVE}, which has an autoplan run 12 in progress; "
                "nothing dispatched\n"
            ),
        ),
        120,
        [120],
        [],
    )


@pytest.mark.parametrize("kind", ["router-edit-48511812657", "router-closed-48513459892"])
def test_succeeded_reads_an_ended_edit_or_closed_run_as_planning_nothing(
    in_process, monkeypatch, kind
):
    """`_succeeded` and `_planned` are unchanged: an edit or `closed` run lists no `detect`
    job. Mutation: `planned` returns True on no `detect` job (the run blocks)."""
    calls = _live_head(monkeypatch, jobs={12: _route_jobs(kind)})
    row = {"id": 12, "status": "completed", "conclusion": "success", "run_attempt": 1}
    assert (gs._succeeded([row], {}, True), calls) == (None, [_jobs_read(12)])


def test_replan_prints_a_moved_head_whose_only_live_autoplan_is_an_edit_run(
    in_process, monkeypatch, capsys
):
    """Edit run 12 is live on every listing and its jobs are read on the first only. Mutation:
    block every live run again (the log names run 12 and nothing prints)."""
    edit = _route_jobs("router-edit-48511812657")
    calls = _live_head(monkeypatch, runs=_row(12, "in_progress", None), jobs={12: edit})
    assert _cli("replan", SHA, "7") == 0
    assert (capsys.readouterr(), calls, in_process) == (
        (f"{_LIVE}\n", ""),
        _relisted([_RUNS_READ, _jobs_read(12), *_DISPATCH_READS]),
        [5, 5, 5],
    )


def test_replan_keeps_live_edit_runs_read_once_past_the_route_deadline(
    in_process, monkeypatch, capsys
):
    """Live edit runs 12 and 14 read False on the first listing; the clock moves 120 s per
    sleep, so the route deadline is spent from the first re-list on. Neither run is read again
    or blocks, and the replan dispatches. Mutations: do not add a run read False to `skipped`,
    or do not consult it -- the log names run 12 in progress and nothing prints; skip only the
    deadline check for a run in `skipped` and read it again -- the calls differ."""
    edit = _route_jobs("router-edit-48511812657")
    monkeypatch.setattr(_shipmate, "_clock", lambda: 120 * len(in_process))
    runs = _row(12, "in_progress", None) + _row(14, "in_progress", None)
    calls = _live_head(monkeypatch, runs=runs, jobs={12: edit, 14: edit})
    assert _cli("replan", SHA, "7") == 0
    assert (capsys.readouterr(), calls, in_process) == (
        (f"{_LIVE}\n", ""),
        [
            _PULL_READ,
            _RUNS_READ,
            _jobs_read(12),
            _jobs_read(14),
            *_DISPATCH_READS,
            _RUNS_READ,
            _RUNS_READ,
            _RUNS_READ,
            _PULL_READ,
            *_DISPATCH_READS,
        ],
        [5, 5, 5],
    )


def test_replan_a_succeeded_autoplan_that_planned_blocks(in_process, monkeypatch, capsys):
    """A zero-cell autoplan planned: its `shipmate / plan / detect` succeeded (raw capture). A
    duplicate plan would write newer plan records under a waiting auto apply. The log names the
    lowest such id, and jobs reads stop at it. Mutations: require a plan cell job -- the zero-cell
    run dispatches; drop the jobs read and never block a completed run -- prints the head; change a
    word of the text."""
    runs = _row(11, "completed", "success") + _row(9, "completed", "success")
    calls = _live_head(monkeypatch, runs=runs, jobs={9: _ZERO_CELL, 11: _ZERO_CELL})
    assert _cli("replan", SHA, "7") == 0
    assert (capsys.readouterr(), calls, in_process) == (
        (
            "",
            (
                f"pull request #7 moved to {_LIVE}, whose autoplan run 9 succeeded; "
                "nothing dispatched\n"
            ),
        ),
        [_PULL_READ, _RUNS_READ, *_DISPATCH_READS, _jobs_read(9)],
        [],
    )


def test_replan_an_earlier_autoplan_that_planned_blocks_under_a_deferred_ready_run(
    in_process, monkeypatch, capsys
):
    """Push run 9 planned (zero-cell capture); ready run 11 deferred to it (`shipmate / plan /
    detect` skipped). The log names run 9. Mutation: `_succeeded` reads only the greatest-id run (11
    did not plan, so the replan waits and prints the head)."""
    runs = _row(9, "completed", "success") + _row(11, "completed", "success")
    calls = _live_head(monkeypatch, runs=runs, jobs={9: _ZERO_CELL, 11: _captured_jobs("deferred")})
    assert _cli("replan", SHA, "7") == 0
    assert (capsys.readouterr(), calls, in_process) == (
        (
            "",
            (
                f"pull request #7 moved to {_LIVE}, whose autoplan run 9 succeeded; "
                "nothing dispatched\n"
            ),
        ),
        [_PULL_READ, _RUNS_READ, *_DISPATCH_READS, _jobs_read(9)],
        [],
    )


def _with_detect(drop=(), attempt=1, **detect):
    """The zero-cell capture with its `shipmate / plan / detect` job's fields replaced by
    `detect` and the keys in `drop` removed, every job at run attempt `attempt`."""
    body = json.loads(_captured_jobs(_ZERO_CELL))
    detects = [j for j in body["jobs"] if j["name"] == "shipmate / plan / detect"]
    assert len(detects) == 1
    for job in body["jobs"]:
        job["run_attempt"] = attempt
    for key in drop:
        del detects[0][key]
    detects[0].update(detect)
    return json.dumps(body)


def _two_detects():
    body = json.loads(_captured_jobs(_ZERO_CELL))
    detects = [j for j in body["jobs"] if j["name"] == "shipmate / plan / detect"]
    assert len(detects) == 1
    body["jobs"] += [{**detects[0], "id": detects[0]["id"] + 1}]
    body["total_count"] = len(body["jobs"])
    return json.dumps(body)


_JOBS_CAUSE = "autoplan run 9: job shipmate / plan / detect has status 'completed' and conclusion "


@pytest.mark.parametrize(
    ("runs", "jobs", "message", "reads"),
    [
        pytest.param(
            _row(9, None, None),
            {},
            "autoplan run 9 has status None and conclusion None",
            [],
            id="null-status",
        ),
        pytest.param(
            _row(9, "completed", None),
            {},
            "autoplan run 9 has status 'completed' and conclusion None",
            [],
            id="null-conclusion",
        ),
        pytest.param(
            _row(9, "completed", "failure", attempt=None),
            {},
            "autoplan run 9 has run attempt None",
            [],
            id="null-attempt",
        ),
        pytest.param(
            _row(9, "completed", "success"),
            {9: SystemExit("command failed (1): gh api x\nHTTP 404")},
            "the jobs of autoplan run 9 could not be listed",
            [*_DISPATCH_READS, _jobs_read(9)],
            id="jobs-failed",
        ),
        pytest.param(
            _row(9, "completed", "success"),
            {9: '{"total_count": 0, "jobs": []}'},
            "the jobs of autoplan run 9 could not be listed",
            [*_DISPATCH_READS, _jobs_read(9)],
            id="no-jobs",
        ),
        pytest.param(
            _row(9, "completed", "success"),
            {9: _with_detect(conclusion=None)},
            _JOBS_CAUSE + "None",
            [*_DISPATCH_READS, _jobs_read(9)],
            id="detect-null-conclusion",
        ),
        pytest.param(
            _row(9, "completed", "success"),
            {9: _with_detect(drop=("conclusion",))},
            _JOBS_CAUSE + "None",
            [*_DISPATCH_READS, _jobs_read(9)],
            id="detect-missing-conclusion",
        ),
        pytest.param(
            _row(9, "completed", "success"),
            {9: _with_detect(conclusion=0)},
            _JOBS_CAUSE + "0",
            [*_DISPATCH_READS, _jobs_read(9)],
            id="detect-int-conclusion",
        ),
        pytest.param(
            _row(9, "completed", "success"),
            {9: _with_detect(status="in_progress", conclusion=None)},
            "autoplan run 9: job shipmate / plan / detect is 'in_progress' in a run that has ended",
            [*_DISPATCH_READS, _jobs_read(9)],
            id="detect-unfinished",
        ),
        pytest.param(
            _row(9, "completed", "success"),
            {9: _two_detects()},
            "autoplan run 9: 2 jobs are named shipmate / plan / detect",
            [*_DISPATCH_READS, _jobs_read(9)],
            id="two-detects",
        ),
        pytest.param(
            _row(9, "completed", "success"),
            {9: _captured_jobs("zero-cell")},
            "autoplan run 9: the run's jobs are not named under the `shipmate` entry job: "
            "`shipmate.yml` is not the published file (another caller job, or a job beside it): "
            "move any other job to its own workflow file, take the published file with "
            "`scripts/repin <consumer> <tag> --write-fence`, land it on the default "
            "branch, then push a commit to the pull request",
            [*_DISPATCH_READS, _jobs_read(9)],
            id="outside-entry",
        ),
    ],
)
def test_replan_an_unreadable_run_or_job_exits_1_and_prints_no_head(
    in_process, monkeypatch, capsys, runs, jobs, message, reads
):
    """Each unreadable answer dispatches nothing: the caller warns. Mutations: treat each as not
    planned or not unfinished (the head prints after the wait)."""
    calls = _live_head(monkeypatch, runs=runs, jobs=jobs)
    code = _cli("replan", SHA, "7")
    out, err = capsys.readouterr()
    assert (code, out, calls) == (message, "", [_PULL_READ, _RUNS_READ, *reads])
    failed = isinstance(jobs.get(9), SystemExit)
    assert err == ("::warning::command failed (1): gh api x | HTTP 404\n" if failed else "")


_PLAN_7 = "shipmate \u00b7 plan pr=7 ref= comment="


def test_replan_a_short_jobs_listing_exits_1_and_prints_no_head(in_process, monkeypatch, capsys):
    """A succeeded autoplan's jobs listing advertises one job more than it returns, the missing
    one its `shipmate / plan / detect`: the listing cannot tell whether the run planned, so nothing
    is dispatched and the caller warns.

    Mutation: list the jobs without `counted` -- the run reads as not planned and the head
    prints, red."""
    body = json.loads(_captured_jobs(_ZERO_CELL))
    body["jobs"] = [j for j in body["jobs"] if j["name"] != "shipmate / plan / detect"]
    total = body["total_count"]
    calls = _live_head(
        monkeypatch, runs=_row(9, "completed", "success"), jobs={9: json.dumps(body)}
    )
    code = _cli("replan", SHA, "7")
    out, err = capsys.readouterr()
    assert (code, out, calls) == (
        "the jobs of autoplan run 9 could not be listed",
        "",
        [_PULL_READ, _RUNS_READ, *_DISPATCH_READS, _jobs_read(9)],
    )
    assert err == (
        "::warning::repos/acme/demo/actions/runs/9/jobs?filter=latest advertised "
        f"[{total}] entries and returned {total - 1}\n"
    )


@pytest.mark.parametrize(
    ("dispatched", "logged"),
    [
        pytest.param([_dispatch(30, _PLAN_7)], (30, "queued"), id="app"),
        pytest.param([_dispatch(30, _PLAN_7, actor="dev")], (30, "queued"), id="human"),
        pytest.param(
            [_dispatch(30, _PLAN_7, status="in_progress")], (30, "in progress"), id="in-progress"
        ),
        pytest.param(
            [_dispatch(31, _PLAN_7, status="waiting"), _dispatch(30, _PLAN_7)],
            (30, "queued"),
            id="lowest-id",
        ),
        pytest.param(
            [_dispatch(30, "shipmate \u00b7 plan pr=7 ref=x comment=")],
            (30, "queued"),
            id="unparsed-plan-of-this-pr",
        ),
    ],
)
def test_replan_a_live_dispatched_plan_blocks_before_any_wait(
    in_process, monkeypatch, capsys, dispatched, logged
):
    """A live `shipmate plan` run of this pull request, by the App or a human, has not yet read
    its head (it queues behind this run in `plan-<pr>`), so it plans the live head. It blocks
    before any jobs read or sleep. A title that starts `shipmate · plan pr=7 ` and does not
    parse counts too. Mutations: filter by actor -- human prints the head; hard-code
    `in progress` -- app reddens; ignore prefix-matching unparsed titles -- the unparsed row
    prints the head; list the live plan runs only after the wait -- sleeps are counted."""
    run_id, status = logged
    calls = _live_head(
        monkeypatch,
        runs=_row(9, "completed", "success"),
        jobs={9: _ZERO_CELL},
        dispatched=dispatched,
    )
    assert _cli("replan", SHA, "7") == 0
    assert (capsys.readouterr(), calls, in_process) == (
        (
            "",
            (
                f"pull request #7 moved to {_LIVE}; its shipmate plan run {run_id} is {status} and "
                "plans the live head; nothing dispatched\n"
            ),
        ),
        [_PULL_READ, _RUNS_READ, *_DISPATCH_READS],
        [],
    )


@pytest.mark.parametrize(
    "dispatched",
    [
        pytest.param([_dispatch(30, "shipmate \u00b7 plan pr=8 ref= comment=")], id="other-pr"),
        pytest.param([_dispatch(999, _PLAN_7)], id="own-run"),
        pytest.param([_dispatch(30, "shipmate \u00b7 plan pr=70 ref=x comment=")], id="pr-70"),
        pytest.param(
            [_dispatch(30, "shipmate \u00b7 plan pr=8 ref=x comment=")], id="other-unparsed"
        ),
        pytest.param(
            [_dispatch(30, "shipmate \u00b7 apply pr=7 ref=x comment=")], id="unparsed-apply"
        ),
        pytest.param([_dispatch(30, "hand-run")], id="foreign-title"),
    ],
)
def test_replan_a_dispatched_run_that_does_not_plan_this_pull_request_blocks_nothing(
    in_process, monkeypatch, capsys, dispatched
):
    """Another pull request's plan, this run itself (`GITHUB_RUN_ID` 999, a dispatched plan's
    own summary) and an unparsed title of another verb or pull request neither block nor raise.
    Mutations: drop the pr filter -- other-pr blocks; drop the own-run exclusion -- own-run
    blocks; match the prefix without its trailing space -- pr-70 blocks; raise on every unparsed
    title -- the unparsed rows exit 1."""
    calls = _live_head(monkeypatch, dispatched=dispatched)
    assert _cli("replan", SHA, "7") == 0
    assert (capsys.readouterr(), calls) == (
        (f"{_LIVE}\n", ""),
        _relisted([_RUNS_READ, *_DISPATCH_READS]),
    )


def test_replan_a_dispatched_plan_listed_completed_blocks_nothing(in_process, monkeypatch, capsys):
    """The recent runs' listing returns ended runs too. Mutation: drop the `completed` filter in
    `_live_dispatch_runs` -- the run blocks."""
    calls = _live_head(
        monkeypatch,
        dispatched=[_dispatch(30, _PLAN_7, status="completed")],
    )
    assert _cli("replan", SHA, "7") == 0
    assert capsys.readouterr() == (f"{_LIVE}\n", "")
    assert calls == _relisted([_RUNS_READ, *_DISPATCH_READS])


def test_replan_an_incomplete_live_plan_listing_exits_1(in_process, monkeypatch, capsys):
    """Mutation: ignore `complete` -- the head prints."""
    calls = _live_head(monkeypatch, dispatched_fail=True)
    assert (
        _cli("replan", SHA, "7")
        == "the live shipmate plan runs of pull request #7 could not be listed"
    )
    assert capsys.readouterr().out == ""
    assert calls == [_PULL_READ, _RUNS_READ, *_DISPATCH_READS]


def test_replan_a_dispatched_plan_listed_only_after_the_wait_blocks(
    in_process, monkeypatch, capsys
):
    """Mutation: drop the post-wait re-read -- the head prints."""
    calls = _live_head(monkeypatch, dispatched_later=[_dispatch(30, _PLAN_7)])
    assert _cli("replan", SHA, "7") == 0
    assert capsys.readouterr() == (
        "",
        (
            f"pull request #7 moved to {_LIVE}; its shipmate plan run 30 is queued and plans the "
            "live head; nothing dispatched\n"
        ),
    )
    assert (calls, in_process) == (_relisted([_RUNS_READ, *_DISPATCH_READS]), [5, 5, 5])


@pytest.mark.parametrize(
    ("first", "second", "log", "reads"),
    [
        pytest.param(
            "",
            _row(12, "in_progress", None),
            "which has an autoplan run 12 in progress",
            [_jobs_read(12)],
            id="empty-then-unfinished",
        ),
        pytest.param(
            _row(9, "completed", "success"),
            _row(9, "completed", "success") + _row(12, "completed", "success"),
            "whose autoplan run 12 succeeded",
            [_jobs_read(12)],
            id="draft-skipped-then-planned",
        ),
    ],
)
def test_replan_an_autoplan_listed_on_a_re_list_blocks(
    in_process, monkeypatch, capsys, first, second, log, reads
):
    """The push that moved the head can take seconds to list its autoplan run; a run first
    listed on a re-list is judged as on the first listing, and a run judged already is not
    read again. Mutations: no re-list; re-list only on an empty listing -- the draft-skipped row
    dispatches."""
    calls = _live_head(monkeypatch, runs=[first, second], jobs={9: _DRAFT_SKIPPED, 12: _ZERO_CELL})
    assert _cli("replan", SHA, "7") == 0
    assert capsys.readouterr() == (
        "",
        f"pull request #7 moved to {_LIVE}, {log}; nothing dispatched\n",
    )
    first_reads = [_RUNS_READ, *_DISPATCH_READS] + ([_jobs_read(9)] if first else [])
    assert (calls, in_process) == ([_PULL_READ, *first_reads, _RUNS_READ, *reads], [5])


def test_replan_a_re_run_listed_again_unfinished_blocks(in_process, monkeypatch, capsys):
    """A re-run keeps its run id: a run listed failed, then queued on a re-list, plans the live
    head. Each re-list judges every listed run. Mutation: judge only ids not listed before --
    the head prints."""
    runs = [_row(9, "completed", "failure"), _row(9, "queued", None, attempt=2)]
    calls = _live_head(monkeypatch, runs=runs, jobs={9: _ZERO_CELL})
    assert _cli("replan", SHA, "7") == 0
    assert capsys.readouterr() == (
        "",
        (
            f"pull request #7 moved to {_LIVE}, which has an autoplan run 9 in progress; "
            "nothing dispatched\n"
        ),
    )
    assert (calls, in_process) == (
        [_PULL_READ, _RUNS_READ, *_DISPATCH_READS, _RUNS_READ, _jobs_read(9)],
        [5],
    )


def test_replan_reads_a_run_attempt_s_jobs_once(in_process, monkeypatch, capsys):
    """A run's jobs evidence is kept per run attempt: the same attempt listed again is not read
    again, and a re-run's new attempt is. Here attempt 1 skipped as a draft and attempt 2
    planned. Mutations: key the evidence by run id alone -- the head prints; keep no evidence
    -- attempt 1's jobs are read on every re-list."""
    first = _row(9, "completed", "success")
    runs = [first, first, _row(9, "completed", "success", attempt=2)]
    jobs = {9: [_DRAFT_SKIPPED, _with_detect(attempt=2)]}
    calls = _live_head(monkeypatch, runs=runs, jobs=jobs)
    assert _cli("replan", SHA, "7") == 0
    assert capsys.readouterr() == (
        "",
        f"pull request #7 moved to {_LIVE}, whose autoplan run 9 succeeded; nothing dispatched\n",
    )
    assert (calls, in_process) == (
        [
            _PULL_READ,
            _RUNS_READ,
            *_DISPATCH_READS,
            _jobs_read(9),
            _RUNS_READ,
            _RUNS_READ,
            _jobs_read(9),
        ],
        [5, 5],
    )


def test_replan_jobs_of_another_attempt_are_never_kept(in_process, monkeypatch, capsys):
    """Jobs listed at another attempt than the run (a re-run started between the two reads) say
    nothing about the listed attempt: they are read again on each re-list, and the last re-list
    exits 1. Mutations: keep the evidence whatever the jobs' attempt -- one jobs read, and the
    head prints; never refuse on the last re-list -- the head prints."""
    calls = _live_head(
        monkeypatch, runs=_row(9, "completed", "success", attempt=2), jobs={9: _DRAFT_SKIPPED}
    )
    assert _cli("replan", SHA, "7") == (
        "autoplan run 9 is listed at run attempt 2 and its jobs at [1]"
    )
    assert capsys.readouterr().out == ""
    assert (calls, in_process) == (
        [
            _PULL_READ,
            _RUNS_READ,
            *_DISPATCH_READS,
            _jobs_read(9),
            *[_RUNS_READ, _jobs_read(9)] * 3,
        ],
        [5, 5, 5],
    )


def test_replan_judges_no_job_of_another_attempt(in_process, monkeypatch, capsys):
    """Run 9 listed at attempt 1 while its jobs answer at attempt 2, with `shipmate / plan / detect`
    still running: the attempt check comes first, so the jobs are read again on the next listing (at
    attempt 1, draft-skipped) instead of failing on the unfinished detect. Mutation: call
    `ag.planned` before the attempt check -- exit 1 on the first listing."""
    unfinished = _with_detect(attempt=2, status="in_progress", conclusion=None)
    calls = _live_head(
        monkeypatch,
        runs=_row(9, "completed", "success"),
        jobs={9: [unfinished, _DRAFT_SKIPPED]},
    )
    assert _cli("replan", SHA, "7") == 0
    assert capsys.readouterr() == (f"{_LIVE}\n", "")
    assert calls.count(_jobs_read(9)) == 2


def test_replan_with_no_re_list_judges_its_one_listing_as_the_last(in_process, monkeypatch, capsys):
    """With no re-list, the first listing is the last: an attempt mismatch exits 1 there.
    Mutation: pass `last=False` to the first judgement -- the head prints."""
    monkeypatch.setattr(gs, "REPLAN_WAIT", 0)
    _live_head(
        monkeypatch, runs=_row(9, "completed", "success", attempt=2), jobs={9: _DRAFT_SKIPPED}
    )
    assert _cli("replan", SHA, "7") == (
        "autoplan run 9 is listed at run attempt 2 and its jobs at [1]"
    )
    assert capsys.readouterr().out == ""


def test_replan_a_blocking_run_wins_over_an_attempt_mismatch(in_process, monkeypatch, capsys):
    """On the last listing an attempt mismatch refuses only once every run is judged: run 11,
    listed there and planned, blocks. Mutation: refuse at the mismatch -- exit 1."""
    nine = _row(9, "completed", "success", attempt=2)
    runs = [nine, nine, nine, nine + _row(11, "completed", "success")]
    _live_head(monkeypatch, runs=runs, jobs={9: _DRAFT_SKIPPED, 11: _ZERO_CELL})
    assert _cli("replan", SHA, "7") == 0
    assert capsys.readouterr() == (
        "",
        f"pull request #7 moved to {_LIVE}, whose autoplan run 11 succeeded; nothing dispatched\n",
    )


def test_replan_a_job_without_an_int_run_attempt_exits_1(in_process, monkeypatch, capsys):
    """Mutation: drop the jobs' `run_attempt` type check -- the mismatch path answers instead."""
    body = json.loads(_captured_jobs(_ZERO_CELL))
    body["jobs"][0]["run_attempt"] = "1"
    _live_head(monkeypatch, runs=_row(9, "completed", "success"), jobs={9: json.dumps(body)})
    assert _cli("replan", SHA, "7") == "the jobs of autoplan run 9 carry run attempts [1, '1']"
    assert capsys.readouterr().out == ""


def test_replan_jobs_of_another_attempt_are_read_again(in_process, monkeypatch, capsys):
    """Attempt 2 listed, its jobs first read at attempt 1, then at 2, where it planned.
    Mutation: keep the first read's evidence -- the head prints."""
    calls = _live_head(
        monkeypatch,
        runs=_row(9, "completed", "success", attempt=2),
        jobs={9: [_DRAFT_SKIPPED, _with_detect(attempt=2)]},
    )
    assert _cli("replan", SHA, "7") == 0
    assert capsys.readouterr() == (
        "",
        f"pull request #7 moved to {_LIVE}, whose autoplan run 9 succeeded; nothing dispatched\n",
    )
    assert calls[-2:] == [_RUNS_READ, _jobs_read(9)]


@pytest.mark.parametrize("code", [None, 1], ids=["none", "int"])
def test_replan_a_listing_exit_without_text_names_a_fixed_cause(
    in_process, monkeypatch, capsys, code
):
    """A `SystemExit` with no text prints `gh failed`, not `None` or `1`. Mutation: print
    `str(exc.code)`."""
    _live_head(monkeypatch, runs=[SystemExit(code)])
    assert _cli("replan", SHA, "7") == "gh failed"


_OTHER = "c" * 40


@pytest.mark.parametrize(
    ("after", "log"),
    [
        pytest.param(
            _pull(_OTHER),
            f"pull request #7 moved from {_LIVE} to {_OTHER} while this run waited; "
            "nothing dispatched\n",
            id="moved-again",
        ),
        pytest.param(
            _pull(state="closed"), "pull request #7 is closed; nothing dispatched\n", id="closed"
        ),
        pytest.param(
            _pull(draft=True),
            f"pull request #7 moved to {_LIVE}, a draft; nothing dispatched\n",
            id="draft",
        ),
    ],
)
def test_replan_re_reads_the_pull_request_after_the_wait(
    in_process, monkeypatch, capsys, after, log
):
    """The pull request can move again, close or turn draft while the run waits; the head the
    wait judged is then not the one to plan. Mutation: drop the re-read -- each row prints the
    head."""
    calls = _live_head(monkeypatch, pull=[_pull(), after])
    assert _cli("replan", SHA, "7") == 0
    assert capsys.readouterr() == ("", log)
    assert calls == _relisted([_RUNS_READ, *_DISPATCH_READS])[: -len(_DISPATCH_READS)]


def test_replan_the_re_list_is_bounded(in_process, monkeypatch, capsys):
    """Three re-lists, then a dispatch. Mutation: re-list forever (the test runs under a
    timeout; the stub's listing never blocks)."""
    calls = _live_head(monkeypatch)
    assert _cli("replan", SHA, "7") == 0
    assert capsys.readouterr() == (f"{_LIVE}\n", "")
    assert (calls.count(_RUNS_READ), in_process) == (4, [5, 5, 5])


@pytest.mark.parametrize(
    ("name", "planned"),
    [
        ("shipmate / plan / detect", True),
        ("shipmate / x / detect", False),
        ("shipmate / plan / detect-extra", False),
        ("shipmate / plan / x / detect", False),
        ("shipmate / detect", False),
    ],
)
def test_planned_counts_only_the_job_named_shipmate_plan_detect(name, planned):
    """A job of the entry job outside its `plan` call makes no run count. Mutations: match on a
    suffix (`endswith("/ detect")`) -- shipmate / x / detect counts; match on a substring --
    detect-extra counts."""
    jobs = json.loads(_with_detect(name=name))["jobs"]
    assert gs.ag.planned(jobs) is planned


def test_replan_retries_a_transient_listing_failure(in_process, monkeypatch, capsys):
    """Mutation: list without `retried` in `autoplan_runs` (`listing = run(args)`) -- the 502
    exits 1, red."""
    transient = SystemExit("command failed (1): gh api --paginate x\nHTTP 502")
    calls = _live_head(monkeypatch, runs=[transient, _rows()])
    assert _cli("replan", SHA, "7") == 0
    assert (capsys.readouterr(), calls, in_process) == (
        (f"{_LIVE}\n", "::notice::command failed (1): gh api --paginate x%0AHTTP 502\n"),
        _relisted([_RUNS_READ, _RUNS_READ, *_DISPATCH_READS]),
        [2, 5, 5, 5],
    )


def test_replan_retries_a_transient_jobs_read(in_process, monkeypatch, capsys):
    """Mutation: pass `retry=False` at `_pages`' `gh_json` call -- the 502 cannot judge the run."""
    transient = SystemExit("command failed (1): gh api x\nHTTP 502")
    calls = _live_head(
        monkeypatch, runs=_row(9, "completed", "success"), jobs={9: [transient, _ZERO_CELL]}
    )
    assert _cli("replan", SHA, "7") == 0
    assert (capsys.readouterr(), calls, in_process) == (
        (
            "",
            (
                "::notice::command failed (1): gh api x%0AHTTP 502\n"
                f"pull request #7 moved to {_LIVE}, whose autoplan run 9 succeeded; nothing "
                "dispatched\n"
            ),
        ),
        [_PULL_READ, _RUNS_READ, *_DISPATCH_READS, _jobs_read(9), _jobs_read(9)],
        [2],
    )


def test_replan_retries_a_transient_live_plan_read(in_process, monkeypatch, capsys):
    """Mutation: pass `retry=False` at `_pages`' `gh_json` call -- the 502 makes the listing
    incomplete."""
    calls = _live_head(monkeypatch, dispatched=[_dispatch(30, _PLAN_7)])
    listed = gs.run
    failed = []

    def run(args):
        if args == _DISPATCH_READS[0] and not failed:
            failed.append(args)
            calls.append(args)
            raise SystemExit("command failed (1): gh api x\nHTTP 502")
        return listed(args)

    monkeypatch.setattr(gs, "run", run)
    assert _cli("replan", SHA, "7") == 0
    assert (capsys.readouterr(), calls, in_process) == (
        (
            "",
            (
                "::notice::command failed (1): gh api x%0AHTTP 502\n"
                f"pull request #7 moved to {_LIVE}; its shipmate plan run 30 is queued and plans "
                "the live head; nothing dispatched\n"
            ),
        ),
        [_PULL_READ, _RUNS_READ, _DISPATCH_READS[0], *_DISPATCH_READS],
        [2],
    )


def test_replan_spends_three_listing_reads_on_a_persistent_5xx(in_process, monkeypatch, capsys):
    """The listing retries inside `autoplan_runs` only. Mutation: call it through
    `retried(lambda: ag.autoplan_runs(...))` again -- nine listing calls."""
    calls = _live_head(monkeypatch, runs_fail=502)
    notice = "::notice::command failed (1): gh api --paginate x%0AHTTP 502\n"
    assert (_cli("replan", SHA, "7"), capsys.readouterr(), calls, in_process) == (
        "command failed (1): gh api --paginate x | HTTP 502",
        ("", notice * 2),
        [_PULL_READ] + [_RUNS_READ] * 3,
        [2, 5],
    )


def test_replan_prints_nothing_for_a_draft_and_lists_no_run(in_process, monkeypatch, capsys):
    """Mutation: skip the draft check -- the listing is read and the head printed."""
    calls = _live_head(monkeypatch, pull=_pull(draft=True))
    assert _cli("replan", SHA, "7") == 0
    assert (capsys.readouterr(), calls) == (("", _DRAFT_LOG), [_PULL_READ])


def test_replan_prints_nothing_for_a_closed_pull_request_and_lists_no_run(
    in_process, monkeypatch, capsys
):
    """A merged or closed pull request needs no plan. Mutation: drop the state check -- the
    listing is read and the head printed."""
    calls = _live_head(monkeypatch, pull=_pull(state="closed"))
    assert _cli("replan", SHA, "7") == 0
    assert (capsys.readouterr(), calls) == (
        ("", "pull request #7 is closed; nothing dispatched\n"),
        [_PULL_READ],
    )


def test_replan_prints_nothing_when_the_head_did_not_move(in_process, monkeypatch, capsys):
    """Mutation: drop the unmoved return -- the listing is read and the head printed."""
    calls = _live_head(monkeypatch)
    assert _cli("replan", _LIVE, "7") == 0
    assert (capsys.readouterr(), calls) == (("", ""), [_PULL_READ])


@pytest.mark.parametrize(
    ("fakes", "message"),
    [
        pytest.param(
            {"runs": json.dumps(listed_autoplan("9", _LIVE, status="queued")) + "\n"},
            "run id is '9'",
            id="str-id",
        ),
        pytest.param(
            {"runs_fail": 404}, "command failed (1): gh api --paginate x | HTTP 404", id="failed"
        ),
    ],
)
def test_replan_exits_1_on_one_unannotated_line_when_the_listing_fails(
    in_process, monkeypatch, capsys, fakes, message
):
    """Mutations: catch only `SystemExit` -- str-id escapes as a `ValueError` traceback; re-raise
    the listing's `SystemExit` raw -- failed prints two lines."""
    calls = _live_head(monkeypatch, **fakes)
    assert (_cli("replan", SHA, "7"), capsys.readouterr(), calls) == (
        message,
        ("", ""),
        [_PULL_READ, _RUNS_READ],
    )


_GATE = "shipmate / gate"
#: Each gate-reading command's argv after the sha, its whole call list when it reads a head with
#: no App hold (`refresh` over done checks), and its stdout.
_READS_NO_HOLD = {
    "newest": ([USER_ARGV, STATUSES_ARGV], ""),
    "refuse-newer": ([USER_ARGV, STATUSES_ARGV], ""),
    "refresh": ([CHECKS_ARGV, USER_ARGV, STATUSES_ARGV, GREEN], ""),
}


@bash_only
@pytest.mark.parametrize("creator", [4242, None], ids=["app-id", "null"])
@pytest.mark.parametrize("cmd", list(_READS_NO_HOLD))
def test_a_gate_status_another_identity_created_is_no_hold(tmp_path, cmd, creator):
    """A `failure` gate by a newer run, created by an id that is not the App's bot user (the App
    id itself, or none): `newest` prints nothing, `refuse-newer` exits 0, `refresh` greens.
    Mutation: drop the creator filter in `_gates` -> `failure 1000`, exit `NEWER`, exit `HELD`."""
    page1 = _lines(_status(_GATE, "failure", _run_url(1000), creator=creator))
    proc, calls = _run(tmp_path, cmd, SHA, checks=DONE, page1=page1)
    expected_calls, stdout = _READS_NO_HOLD[cmd]
    assert (proc.returncode, proc.stdout, proc.stderr, calls) == (0, stdout, "", expected_calls)


@bash_only
def test_newest_ignores_a_gate_another_user_created(tmp_path):
    """The parametrized case above, written out. Mutation: drop the creator filter in `_gates` ->
    `failure 1000`."""
    page1 = (
        '{"context": "shipmate / gate", "state": "failure", "target_url": '
        '"https://example.invalid/acme/demo/actions/runs/1000", "creator": 7}\n'
    )
    proc, calls = _run(tmp_path, "newest", SHA, page1=page1)
    assert (proc.returncode, proc.stdout, proc.stderr, calls) == (
        0,
        "",
        "",
        [USER_ARGV, STATUSES_ARGV],
    )


_FOREIGN_GREEN_OVER_HOLD = _lines(
    _status(_GATE, "success", _run_url(1000), creator=7), _status(_GATE, "failure")
)


@bash_only
def test_a_foreign_green_does_not_hide_the_apps_hold_from_newest(tmp_path):
    """Mutation: drop the creator filter in `_gates` -> `success 1000`."""
    proc, calls = _run(tmp_path, "newest", SHA, page1=_FOREIGN_GREEN_OVER_HOLD)
    assert (proc.returncode, proc.stdout, calls) == (0, "failure 999\n", [USER_ARGV, STATUSES_ARGV])


@bash_only
def test_a_foreign_green_does_not_hide_the_apps_hold_from_refresh(tmp_path):
    """Mutation: drop the creator filter in `_gates` -> the hold is greened."""
    env = {**ENV, "PYTHON3_SHIM_NO_SLEEP": "1"}
    proc, calls = _run(
        tmp_path, "refresh", SHA, env=env, checks=DONE, page1=_FOREIGN_GREEN_OVER_HOLD
    )
    assert (proc.returncode, proc.stdout, proc.stderr) == (3, HELD, "")
    assert calls == [CHECKS_ARGV, USER_ARGV, *[STATUSES_ARGV] * 4]


@bash_only
def test_a_foreign_newer_hold_does_not_refuse(tmp_path):
    """A newer run id on a status another identity created, over the App's older hold.
    Mutation: drop the creator filter in `_gates` -> exit `NEWER` naming run 1000."""
    page1 = _lines(
        _status(_GATE, "failure", _run_url(1000), creator=7),
        _status(_GATE, "failure", _run_url(998)),
    )
    proc, calls = _run(tmp_path, "refuse-newer", SHA, page1=page1)
    assert (proc.returncode, proc.stdout, proc.stderr, calls) == (
        0,
        "",
        "",
        [USER_ARGV, STATUSES_ARGV],
    )


_SLUG_ERROR = (
    "::error::SHIPMATE_APP_SLUG is empty; gate-status reads only the gate statuses the shipmate "
    "App created and cannot tell which those are\n"
)
_OPEN = DONE + _lines(_check(3, "queued", name="shipmate / apply / dev / c"))


@bash_only
@pytest.mark.parametrize("env", [NO_SLUG, {**ENV, "SHIPMATE_APP_SLUG": ""}], ids=["unset", "empty"])
@pytest.mark.parametrize(
    ("args", "checks"),
    [
        (("newest", SHA), ""),
        (("refuse-newer", SHA), ""),
        (("post", SHA, "pending", "waiting"), ""),
        (("refresh", SHA), DONE),
        (("refresh", SHA), _OPEN),
    ],
    ids=["newest", "refuse-newer", "post", "refresh-done", "refresh-open"],
)
def test_a_gate_reader_without_the_slug_refuses_before_any_call(tmp_path, env, args, checks):
    """`refresh` and `post` check the slug at entry, because an API call (the check-run listing,
    the POST) comes before their first gate read. `newest` and `refuse-newer` make no call before
    `app_user`, which checks it before its lookup.

    Mutations: drop `_require_slug()` from `refresh` -> `refresh-open` exits 0 after listing the
    check runs, `refresh-done` lists them; drop it from `_post` -> `post` writes; move
    `app_user()` below the listing in `_gates` -> `newest` and `refuse-newer` list the statuses."""
    proc, calls = _run(tmp_path, *args, env=env, checks=checks)
    assert (proc.returncode, proc.stdout, proc.stderr, calls) == (1, "", _SLUG_ERROR, [])


@bash_only
@pytest.mark.parametrize(
    ("args", "checks", "argvs"),
    [
        (("hold", SHA, "re-plan"), "", [_status_argv("failure", "re-plan")]),
        (("publishing", SHA), "", [_status_argv("pending", _hold_text(999))]),
        (("checks", SHA, ".check_runs[]"), "{}\n", [_checks_argv(".check_runs[]")]),
    ],
    ids=["hold", "publishing", "checks"],
)
def test_a_command_that_reads_no_gate_needs_no_slug(tmp_path, args, checks, argvs):
    """Mutation: call `_require_slug()` in `main` for every subcommand -> each exits 1."""
    proc, calls = _run(tmp_path, *args, env=NO_SLUG, checks=checks, checks_jq=".check_runs[]")
    assert (proc.returncode, proc.stderr, calls) == (0, "", argvs)


_ENDED = "re-plan this pull request (comment shipmate plan or push): its plan summary failed"


def _left(newest):
    return (
        f"the newest gate of {SHA} is not plan run 999's publish hold (newest: {newest}); the "
        "gate is left as it is\n"
    )


@bash_only
@pytest.mark.parametrize(
    ("page1", "kwargs", "expected", "calls"),
    [
        pytest.param(
            _lines(_status(_GATE, "pending", description=_hold_text(999))),
            {},
            (0, "", ""),
            [USER_ARGV, STATUSES_ARGV, _status_argv("failure", _ENDED)],
            id="own-publish-hold",
        ),
        pytest.param(
            _lines(_status(_GATE, "pending", description=_FINAL)),
            {},
            (0, _left("pending from run 999"), ""),
            [USER_ARGV, STATUSES_ARGV],
            id="own-final-pending",
        ),
        pytest.param(
            _lines(_status(_GATE, "success", description="all applies complete")),
            {},
            (0, _left("success from run 999"), ""),
            [USER_ARGV, STATUSES_ARGV],
            id="own-final-success",
        ),
        pytest.param(
            _lines(_status(_GATE, "failure", description="its plan run ended")),
            {},
            (0, _left("failure from run 999"), ""),
            [USER_ARGV, STATUSES_ARGV],
            id="own-final-failure",
        ),
        pytest.param(
            _lines(_status(_GATE, "pending", _run_url(1000), description=_hold_text(1000))),
            {},
            (0, _left("pending from run 1000"), ""),
            [USER_ARGV, STATUSES_ARGV],
            id="newer-publish-hold",
        ),
        pytest.param(
            _lines(_status(_GATE, "pending", _run_url(42), description=_hold_text(42))),
            {},
            (0, _left("pending from run 42"), ""),
            [USER_ARGV, STATUSES_ARGV],
            id="older-publish-hold",
        ),
        pytest.param(
            _lines(
                _status(
                    _GATE,
                    "pending",
                    "https://host1.invalid/a/b/pull/7",
                    description=_hold_text("-"),
                )
            ),
            {},
            (0, _left("pending from run -"), ""),
            [USER_ARGV, STATUSES_ARGV],
            id="no-run",
        ),
        pytest.param("", {}, (0, _left("none"), ""), [USER_ARGV, STATUSES_ARGV], id="no-gate"),
        pytest.param(
            _lines(_status(_GATE, "pending", description=_hold_text(999))),
            {"statuses_rc": 1},
            (1, "", f"::error::command failed (1): gh {' '.join(_STATUSES_READ)}\n"),
            [USER_ARGV, STATUSES_ARGV],
            id="failed-read",
        ),
        pytest.param(
            _lines(_status(_GATE, "pending", description=_hold_text(999))),
            {"env": {**ENV, "SHIPMATE_APP_SLUG": ""}},
            (1, "", _SLUG_ERROR),
            [],
            id="empty-slug",
        ),
    ],
)
def test_end_turns_only_this_runs_own_publish_hold_failure(
    tmp_path, page1, kwargs, expected, calls
):
    """`end` writes `failure` over this run's (999) publish hold and over nothing else, printing
    why. Mutations: compare the run only, not the description -> the `own-final-*` cases POST;
    drop the run comparison -> `newer-publish-hold` and `older-publish-hold` POST; write when no
    gate exists -> `no-gate` POSTs; treat a failed read as no gate -> `failed-read` exits 0."""
    proc, recorded = _run(tmp_path, "end", SHA, _ENDED, page1=page1, **kwargs)
    assert (proc.returncode, proc.stdout, proc.stderr) == expected
    assert recorded == calls


@pytest.mark.parametrize("cmd", ["moved", "replan"])
def test_a_pull_request_read_needs_no_slug(in_process, monkeypatch, capsys, cmd):
    """Mutation: call `_require_slug()` in `main` for every subcommand -> each exits 1."""
    monkeypatch.delenv("SHIPMATE_APP_SLUG")
    calls = _live_head(monkeypatch)
    assert _cli(cmd, SHA, "7") == 0
    assert (capsys.readouterr().out, calls) == (
        f"{_LIVE}\n",
        [_PULL_READ] if cmd == "moved" else _relisted([_RUNS_READ, *_DISPATCH_READS]),
    )


_LOOKUP_404 = (
    "::error::could not read the shipmate App's bot user shipmate-test[bot]: command failed (1): "
    "gh api users/shipmate-test%255Bbot%255D | gh: Not Found (HTTP 404)\n"
)


@bash_only
@pytest.mark.parametrize(
    ("cmd", "expected_calls"),
    [
        ("newest", [USER_ARGV]),
        ("refuse-newer", [USER_ARGV]),
        ("refresh", [CHECKS_ARGV, USER_ARGV]),
    ],
)
def test_a_failed_bot_user_lookup_refuses_before_the_statuses_read(tmp_path, cmd, expected_calls):
    """gh's cause stays on the one `::error::` line, `%` escaped as `run_annotated` prints it.
    Mutation: return None from `app_user` on a failed read -> exit 0 and a statuses read."""
    proc, calls = _run(
        tmp_path,
        cmd,
        SHA,
        checks=DONE,
        page1=_lines(_status(_GATE, "failure")),
        user='{"message": "Not Found"}',
        user_rc=1,
        user_stderr="gh: Not Found (HTTP 404)\n",
    )
    assert (proc.returncode, proc.stdout, proc.stderr, calls) == (
        1,
        "",
        _LOOKUP_404,
        expected_calls,
    )


@pytest.mark.parametrize(
    ("user", "cause"),
    [
        ('{"id": null}', "its id is null"),
        ('{"id": "306306466"}', 'its id is "306306466"'),
        ('{"id": true}', "its id is true"),
        ("{}", "its id is null"),
        ("<html>", "Expecting value: line 1 column 1 (char 0)"),
        ("", "Expecting value: line 1 column 1 (char 0)"),
    ],
    ids=["null", "str", "bool", "missing", "html", "empty"],
)
@pytest.mark.parametrize("cmd", ["newest", "refuse-newer", "refresh"])
def test_a_bot_user_answer_without_an_integer_id_refuses(
    in_process, monkeypatch, capsys, cmd, user, cause
):
    """Mutations: accept any `id` (drop the `type(uid) is not int` refusal) -> a statuses read
    and exit 0 or `HELD`; test `isinstance(uid, int)` -> `bool` reads the statuses; drop the
    `ValueError` arm -> `html` and `empty` raise `JSONDecodeError`, not the refusal."""
    monkeypatch.setenv("SHIPMATE_APP_ID", APP_ID)
    monkeypatch.setattr(gs, "app_check_runs", lambda *_, **__: (DONE.splitlines(), APP_ID))
    calls = []

    def run(args):
        calls.append(args)
        if args == _USER:
            return user
        return _lines(_status(_GATE, "failure"))

    monkeypatch.setattr(gs, "_run", run)
    lead = "::error::could not read the shipmate App's bot user shipmate-test[bot]"
    assert (_cli(cmd, SHA), capsys.readouterr(), calls) == (
        1,
        ("", f"{lead}: {cause}\n"),
        [_USER],
    )


def test_the_post_command_looks_the_bot_user_up_once_across_retries(in_process, monkeypatch):
    """The write 502s twice; each retry re-reads the gates under `refuse-newer`, which finds only
    an older run's hold. Mutation: `functools.cache` -> `functools.lru_cache(maxsize=0)` (no
    caching) -> a second lookup before the second read."""
    calls = []

    def run(args):
        calls.append(args)
        if args == _USER:
            return GATE_USER
        if args == _READ:
            return _lines(_status(_GATE, "failure", _run_url(1)))
        if calls.count(args) <= 2:
            raise SystemExit(f"::error::{_BAD_GATEWAY}")
        return "{}"

    monkeypatch.setattr(gs, "_run", run)
    gs.main(["post", SHA, "pending", "the reason"])
    assert (calls, in_process) == ([_POST, _USER, _READ, _POST, _READ, _POST], [2, 5])


def test_the_post_command_stops_when_the_bot_user_lookup_fails_before_its_retry(
    in_process, monkeypatch
):
    """The write 502s once; the lookup under `refuse-newer` 502s on each of its own three
    attempts, and its refusal ends the command before a second POST. Mutations: `retry=False` on
    the lookup's `gh_json` -> one lookup and one sleep; return None from `app_user`'s `except` ->
    the statuses are read and the second POST lands."""
    calls = []

    def run(args):
        calls.append(args)
        if args == _USER or (args == _POST and calls.count(_POST) == 1):
            raise SystemExit(f"::error::{_BAD_GATEWAY}")
        if args == _READ:
            return _lines(_status(_GATE, "failure", _run_url(1)))
        return "{}"

    monkeypatch.setattr(gs, "_run", run)
    with pytest.raises(SystemExit) as exc:
        gs.main(["post", SHA, "pending", "the reason"])
    refusal = (
        "::error::could not read the shipmate App's bot user shipmate-test[bot]: command failed "
        "(1): gh api x | gh: Bad Gateway (HTTP 502)"
    )
    assert (exc.value.code, calls, in_process) == (
        refusal,
        [_POST, _USER, _USER, _USER],
        [2, 2, 5],
    )


#: Not captured: gh's `gh: <message> (HTTP <code>)` form around the probed API message.
_SECONDARY = (
    "command failed (1): gh api x\ngh: You have exceeded a secondary rate limit. (HTTP 403)"
)


_HOLD = _called(_status_argv("failure", "the reason"))
_PUBLISHING = _called(_status_argv("pending", _hold_text(999)))


@pytest.mark.parametrize(
    ("command", "expected"),
    [
        (["post", SHA, "pending", "the reason"], [_POST, _USER, _READ, _POST]),
        (["hold", SHA, "the reason"], [_HOLD, _HOLD]),
        (["publishing", SHA], [_PUBLISHING, _PUBLISHING]),
    ],
    ids=["post", "hold", "publishing"],
)
def test_a_gate_write_waits_out_a_secondary_rate_limit(in_process, monkeypatch, command, expected):
    """The first write hits the secondary limit; `post` re-runs `refuse-newer` before its retry,
    `hold` and `publishing` re-check nothing. Mutations, each run: `post` writes
    through `retried` instead of `write_retried` -> the 403 raises; drop `before_retry=` from
    `post`'s `write_retried` -> the `post` case loses its reads."""
    calls = []

    def run(args):
        calls.append(args)
        if args == _USER:
            return GATE_USER
        if args == _READ:
            return ""
        if len(calls) == 1:
            raise SystemExit(f"::error::{_SECONDARY}")
        return "{}"

    monkeypatch.setattr(gs, "_run", run)
    gs.main(command)
    assert (calls, in_process) == (expected, [60])


def test_refresh_stops_when_a_hold_lands_while_it_waits_out_a_rate_limit(
    in_process, monkeypatch, capsys
):
    """Read pending, the green POST hits the secondary limit, the re-read after the wait finds a
    hold. Mutation: drop `before_retry=` from `post`'s `write_retried` -> the second POST greens
    over the hold."""
    monkeypatch.setenv("SHIPMATE_APP_ID", APP_ID)
    monkeypatch.setattr(gs, "app_check_runs", lambda *_, **__: (DONE.splitlines(), APP_ID))
    calls = []

    def run(args):
        calls.append(args)
        if args == _USER:
            return GATE_USER
        if args == _READ:
            state = "pending" if calls.count(_READ) == 1 else "failure"
            return _lines(_status("shipmate / gate", state, _run_url(42)))
        if calls.count(args) == 1:
            raise SystemExit(f"::error::{_SECONDARY}")
        return "{}"

    monkeypatch.setattr(gs, "_run", run)
    with pytest.raises(SystemExit) as exc:
        gs.refresh(SHA)
    assert (exc.value.code, calls, in_process) == (
        gs.HELD,
        [_USER, _READ, _called(GREEN), *[_READ] * 4],
        [60, 2, 2, 2],
    )
    assert capsys.readouterr().out == HELD


def test_a_rate_limited_refuse_newer_read_is_not_waited_out_as_the_write(in_process, monkeypatch):
    """The gate POST fails transiently; the `refuse-newer` statuses read before its retry hits
    the secondary limit. That read fails the write at once instead of a 60 s wait and a re-post.
    Mutation: `write_retried` wraps `retried` inside the rate-limit wait
    (`create_retried(lambda: retried(fn, before_retry), before_retry=before_retry)`) -> a 60 s
    sleep and a second POST."""
    calls = []
    limited = (
        f"::error::command failed (1): gh {' '.join(_STATUSES_READ)}\n" + _SECONDARY.split("\n")[1]
    )

    def run(args):
        calls.append(args)
        if args == _USER:
            return GATE_USER
        if args == _READ and calls.count(_READ) == 1:
            raise SystemExit(limited)
        if calls.count(args) == 1:
            raise SystemExit(f"::error::{_BAD_GATEWAY}")
        return "{}"

    monkeypatch.setattr(gs, "_run", run)
    with pytest.raises(SystemExit) as exc:
        gs.main(["post", SHA, "pending", "the reason"])
    assert (exc.value.code, calls, in_process) == (limited, [_POST, _USER, _READ], [2])


_E = "41"
#: Before both captures' `shipmate / plan / summary` completed (00:45:31 draft-skipped, 00:46:58
#: zero-cell).
_BEFORE = "2026-11-16T00:45:00Z"
_PUB_RUNS_READ = autoplans_read("acme/demo", SHA)
_OWN_READ = ["gh", "api", "repos/acme/demo/actions/runs/999"]
_COMMENTS_JQ = '.[] | {login: .user.login, lines: ((.body // "") | split("\\n")[0:4])}'


def _comments_read(pr="7"):
    return [
        "gh",
        "api",
        "--paginate",
        "--jq",
        _COMMENTS_JQ,
        f"repos/acme/demo/issues/{pr}/comments?per_page=100",
    ]


def _plan_comment(run_id, login="shipmate-test[bot]"):
    """One projected comment line: a plan comment's first four lines, hand-written in the shape a
    zero-cell plan comment carries, naming run `run_id`."""
    verdict = (
        f"⚪ nothing planned at [{SHA[:7]}](https://example.invalid/acme/demo/commit/{SHA}) "
        f"in [run #1789](https://example.invalid/acme/demo/actions/runs/{run_id})"
    )
    lines = ["<!-- shipmate:summary -->", "### shipmate plan", "", verdict]
    return json.dumps({"login": login, "lines": lines}) + "\n"


def _published_row(run_id, conclusion="success", attempt=1):
    keys = {"status": "completed", "conclusion": conclusion, "run_attempt": attempt}
    return json.dumps(listed_autoplan(int(run_id), SHA, **keys)) + "\n"


def _own(created):
    return json.dumps({"id": 999, "created_at": created})


#: A job that published: ended after `_BEFORE`.
PUBLISHED = {
    "status": "completed",
    "conclusion": "success",
    "completed_at": "2026-11-16T00:46:58Z",
}
SKIPPED = {"status": "completed", "conclusion": "skipped"}
#: An end no newer than `_BEFORE`, which prints nothing when it is the one read.
_EARLY = "2026-11-16T00:44:00Z"


def _with_summary(drop=(), **summary):
    """The zero-cell capture with its `shipmate / plan / summary` job's fields replaced by `summary`
    and the keys in `drop` removed."""
    body = json.loads(_captured_jobs(_ZERO_CELL))
    for job in body["jobs"]:
        if job["name"] == "shipmate / plan / summary":
            job.update(summary)
            for key in drop:
                del job[key]
    return json.dumps(body)


def _with_publish(summary, *publish):
    """The zero-cell capture with its `shipmate / plan / summary` job updated by `summary` and one
    `shipmate / plan / publish` job, a copy of the captured one, per mapping in `publish`."""
    body = json.loads(_with_summary(**summary))
    (captured,) = [j for j in body["jobs"] if j["name"] == "shipmate / plan / summary"]
    name = "shipmate / plan / publish"
    body["jobs"] += [
        {**captured, "id": i, "name": name, **PUBLISHED, **p} for i, p in enumerate(publish, 1)
    ]
    body["total_count"] += len(publish)
    return json.dumps(body)


def _publish_gh(
    monkeypatch,
    gate=("pending", _E),
    statuses=None,
    runs=None,
    jobs=_ZERO_CELL,
    own=None,
    comments=None,
):
    """`gs._run` and `gs.run` answering a head on which every rule holds by default: a `pending`
    gate by run `_E`, `_E` listed completed success with zero-cell jobs (any run's jobs read
    answers `jobs`), `_E`'s plan comment on pull request 7, and this run created at `_BEFORE`.
    `gate` is `(state, run id)` or `(state, run id, description)`; `statuses` and `own` override
    the statuses and own-run answers, `comments` maps a pull
    request to its answer; a `SystemExit` answer is raised. Returns the calls."""
    calls = []
    gates = (
        ""
        if gate is None
        else _lines(_status(_GATE, gate[0], _run_url(gate[1]), BOT_ID, 1, *gate[2:]))
    )
    answers = {
        json.dumps(_USER): GATE_USER,
        json.dumps(_READ): gates if statuses is None else statuses,
        json.dumps(_PUB_RUNS_READ): _published_row(_E) if runs is None else runs,
        json.dumps(_OWN_READ): _own(_BEFORE) if own is None else own,
        **{
            json.dumps(_comments_read(pr)): body
            for pr, body in ({"7": _plan_comment(_E)} if comments is None else comments).items()
        },
    }

    def fake(args):
        calls.append(args)
        if "/jobs?" in args[-1]:
            return _jobs_answer(jobs)
        answer = answers.get(json.dumps(args))
        if answer is None:
            raise AssertionError(f"unexpected gh call: {args}")
        return _raised(answer)

    monkeypatch.setattr(gs, "_run", fake)
    monkeypatch.setattr(gs, "run", fake)
    return calls


_GATE_READS = [_USER, _READ]
_ALL_READS = [*_GATE_READS, _PUB_RUNS_READ, _jobs_read(41), _comments_read(), _OWN_READ]


@pytest.mark.parametrize("state", ["pending", "success"], ids=["a-pending", "b-success"])
def test_published_prints_the_earlier_run_that_planned_and_published(
    in_process, monkeypatch, capsys, state
):
    """(a) a `pending` gate by E, (b) a `success` one, each over a zero-cell plan (raw capture):
    every rule holds, E prints, `unread` since the capture's engine had no auto apply steps.
    Mutations: return before printing -- both red; require `pending` -- (b) red."""
    calls = _publish_gh(monkeypatch, gate=(state, _E))
    assert (_cli("published", SHA, "7"), capsys.readouterr(), calls) == (
        0,
        ("41 unread\n", ""),
        _ALL_READS,
    )


def _step(name, conclusion):
    return {"name": name, "status": "completed", "conclusion": conclusion}


_SUMMARY_STEP = _step("Run ship-iac/shipmate/actions/summary@abc", "success")


@pytest.mark.parametrize(
    ("steps", "state"),
    [
        pytest.param(
            [
                _step("An auto environment changed", "success"),
                _step("No auto environment changed", "skipped"),
            ],
            "yes",
            id="yes",
        ),
        pytest.param(
            [
                _step("An auto environment changed", "skipped"),
                _step("No auto environment changed", "success"),
            ],
            "no",
            id="no",
        ),
        pytest.param([], "unread", id="neither"),
        pytest.param(
            [
                _step("An auto environment changed", "success"),
                _step("No auto environment changed", "success"),
            ],
            "unread",
            id="both-success",
        ),
        pytest.param(
            [
                _step("An auto environment changed", "skipped"),
                _step("No auto environment changed", "skipped"),
            ],
            "unread",
            id="both-skipped",
        ),
        pytest.param(
            [_step("An auto environment changed", "skipped")], "unread", id="yes-skipped-alone"
        ),
        pytest.param(
            [
                _step("An auto environment changed", "failure"),
                _step("No auto environment changed", "skipped"),
            ],
            "unread",
            id="yes-failed",
        ),
        pytest.param(
            [
                _step("An auto environment changed", "success"),
                _step("An auto environment changed", "success"),
            ],
            "unread",
            id="yes-listed-twice",
        ),
        pytest.param(
            [
                _step("An auto environment changed", "skipped"),
                _step("No auto environment changed", "success"),
                _step("No auto environment changed", "success"),
            ],
            "unread",
            id="no-listed-twice",
        ),
        pytest.param(
            [
                _step("An auto environment changed (old)", "success"),
                _step("No auto environment changed", "skipped"),
            ],
            "unread",
            id="old-step",
        ),
        pytest.param(None, "unread", id="steps-missing"),
        pytest.param("steps", "unread", id="steps-not-a-list"),
    ],
)
def test_published_prints_whether_an_auto_environment_changed(
    in_process, monkeypatch, capsys, steps, state
):
    """The second word is read from the conclusions of the `shipmate / plan / summary` job's two
    steps, and anything but one `success` among them reads `unread`, which starts `defer-auto`.
    Mutations: read the yes step's `skipped` as `no` -- (yes-skipped-alone) and
    (both-skipped) red; accept any conclusion for the yes step -- (yes-failed) red; match the
    name with `startswith` -- (old-step) red; take the first of two same-named steps --
    (yes-listed-twice), (no-listed-twice) red; print `no` for every state but `yes` --
    (neither) red."""
    if steps is None:
        jobs = _with_summary(drop=("steps",))
    else:
        listed = [_SUMMARY_STEP, *steps] if isinstance(steps, list) else steps
        jobs = _with_summary(steps=listed)
    calls = _publish_gh(monkeypatch, jobs=jobs)
    assert (_cli("published", SHA, "7"), capsys.readouterr(), calls) == (
        0,
        (f"41 {state}\n", ""),
        _ALL_READS,
    )


_YES_STEPS = [
    _step("An auto environment changed", "success"),
    _step("No auto environment changed", "skipped"),
]
_NO_STEPS = [
    _step("An auto environment changed", "skipped"),
    _step("No auto environment changed", "success"),
]


@pytest.mark.parametrize(
    ("summary", "publish", "printed"),
    [
        pytest.param(
            {**SKIPPED, "completed_at": _EARLY, "steps": _NO_STEPS},
            {"steps": _YES_STEPS},
            "41 yes\n",
            id="publish-published",
        ),
        pytest.param(
            {**SKIPPED, "steps": _NO_STEPS},
            {"completed_at": _EARLY, "steps": _YES_STEPS},
            "",
            id="publish-published-too-early",
        ),
        pytest.param(
            {"steps": _NO_STEPS},
            {"completed_at": _EARLY, "steps": _YES_STEPS},
            "41 no\n",
            id="summary-after-an-early-stop",
        ),
        pytest.param(
            {"steps": _NO_STEPS},
            {"conclusion": "failure", "completed_at": _EARLY, "steps": _YES_STEPS},
            "41 no\n",
            id="summary-after-a-failed-publish",
        ),
    ],
)
def test_published_reads_the_end_and_the_steps_of_the_job_that_published(
    in_process, monkeypatch, capsys, summary, publish, printed
):
    """The two jobs carry conflicting end times and steps. Mutations: read either from `summary`
    whatever published -- (publish-published) red; read either from `publish` first --
    (summary-after-an-early-stop) red."""
    calls = _publish_gh(monkeypatch, jobs=_with_publish(summary, publish))
    assert (_cli("published", SHA, "7"), capsys.readouterr(), calls) == (
        0,
        (printed, ""),
        _ALL_READS,
    )


@pytest.mark.parametrize(
    ("fakes", "pr", "reads"),
    [
        pytest.param({"gate": ("failure", _E)}, "7", _GATE_READS, id="c-failure-gate"),
        pytest.param({"gate": ("error", _E)}, "7", _GATE_READS, id="c-error-gate"),
        pytest.param(
            {"gate": ("pending", _E, _hold_text(_E))}, "7", _GATE_READS, id="r-publish-hold"
        ),
        pytest.param(
            {
                "gate": ("pending", "999"),
                "runs": _published_row("999"),
                "comments": {"7": _plan_comment("999")},
            },
            "7",
            _GATE_READS,
            id="d-own-run",
        ),
        pytest.param(
            {"gate": ("pending", "77"), "comments": {"7": _plan_comment("77")}},
            "7",
            [*_GATE_READS, _PUB_RUNS_READ],
            id="e-not-listed",
        ),
        pytest.param(
            {"runs": _published_row(_E, "failure")},
            "7",
            [*_GATE_READS, _PUB_RUNS_READ],
            id="f-failed-run",
        ),
        pytest.param(
            {"jobs": _DRAFT_SKIPPED},
            "7",
            [*_GATE_READS, _PUB_RUNS_READ, _jobs_read(41)],
            id="g-draft-skipped",
        ),
        pytest.param(
            {"jobs": _route_jobs("router-edit-48511812657")},
            "7",
            [*_GATE_READS, _PUB_RUNS_READ, _jobs_read(41)],
            id="g-edit-run",
        ),
        pytest.param(
            {"jobs": _with_detect(attempt=2)},
            "7",
            [*_GATE_READS, _PUB_RUNS_READ, _jobs_read(41)],
            id="i-other-attempt",
        ),
        pytest.param({"gate": None}, "7", _GATE_READS, id="j-no-gate"),
        pytest.param(
            {"comments": {"7": _plan_comment(_E), "8": ""}},
            "8",
            [*_ALL_READS[:4], _comments_read("8")],
            id="l-other-pull-request",
        ),
        pytest.param(
            {"comments": {"7": _plan_comment(_E), "8": ""}, "own": _own("2026-11-16T09:00:00Z")},
            "8",
            [*_ALL_READS[:4], _comments_read("8")],
            id="m-closed-then-ready",
        ),
        pytest.param(
            {"comments": {"7": _plan_comment(_E) + _plan_comment("50")}},
            "7",
            _ALL_READS[:5],
            id="n-newer-comment",
        ),
        pytest.param(
            {"comments": {"7": _plan_comment(_E, login="other-app[bot]")}},
            "7",
            _ALL_READS[:5],
            id="o-other-bot",
        ),
        pytest.param(
            {"own": _own("2026-11-16T00:48:00Z")}, "7", _ALL_READS, id="p-published-earlier"
        ),
        pytest.param({"own": _own("2026-11-16T00:46:58Z")}, "7", _ALL_READS, id="q-same-second"),
    ],
)
def test_published_prints_nothing_when_a_rule_fails(
    in_process, monkeypatch, capsys, fakes, pr, reads
):
    """Every other read answers as if its rule held, so each mutation prints the run.

    Mutations: drop the state check -- (c-error) prints 41, and (c) too once the `is_hold` exclusion
    goes as well; drop the `is_hold` exclusion -- (r) prints 41; drop the own-run check -- (d)
    prints 999; pick any listed run, not `G`'s -- (e) prints 77; drop the conclusion check -- (f)
    prints 41; drop `_planned` -- (g) and (g-edit-run) print 41; drop the attempt check -- (i)
    prints 41; exit 1 on an empty statuses answer -- (j) red; drop rule 5 -- (l) prints 41, (m)
    still prints nothing, since rule 6 holds (red only by its extra own-run read), and dropping
    rule 6 too prints 41; keep the first App plan comment, not the newest -- (n) prints 41; match
    any `[bot]` login -- (o) prints 41; drop rule 6 -- (p) and (q) print 41; compare with `>=` --
    (q) prints 41."""
    calls = _publish_gh(monkeypatch, **fakes)
    assert (_cli("published", SHA, pr), capsys.readouterr(), calls) == (0, ("", ""), reads)


_FAILED = SystemExit("command failed (1): gh api x\nHTTP 404")
_FAILED_LINE = "command failed (1): gh api x | HTTP 404"


@pytest.mark.parametrize(
    ("fakes", "message", "reads"),
    [
        pytest.param(
            {"jobs": _with_summary(conclusion="failure")},
            "autoplan run 41 succeeded with summary jobs [('completed', 'failure')] "
            "and publish jobs []",
            _ALL_READS[:4],
            id="h-summary-failed",
        ),
        pytest.param(
            {"jobs": _with_publish(SKIPPED)},
            "autoplan run 41 succeeded with summary jobs [('completed', 'skipped')] "
            "and publish jobs []",
            _ALL_READS[:4],
            id="publish-missing",
        ),
        pytest.param(
            {"jobs": _with_publish(SKIPPED, {"conclusion": "failure"})},
            "autoplan run 41 succeeded with summary jobs [('completed', 'skipped')] "
            "and publish jobs [('completed', 'failure')]",
            _ALL_READS[:4],
            id="publish-failed",
        ),
        pytest.param(
            {"jobs": _with_publish(SKIPPED, {}, {})},
            "autoplan run 41 succeeded with summary jobs [('completed', 'skipped')] "
            "and publish jobs [('completed', 'success'), ('completed', 'success')]",
            _ALL_READS[:4],
            id="publish-listed-twice",
        ),
        pytest.param(
            {"jobs": _with_publish({"conclusion": "failure"}, {})},
            "autoplan run 41 succeeded with summary jobs [('completed', 'failure')] "
            "and publish jobs [('completed', 'success')]",
            _ALL_READS[:4],
            id="summary-failed-beside-publish",
        ),
        pytest.param(
            {"jobs": _with_publish(SKIPPED, {"completed_at": None})},
            "autoplan run 41's publish completed at None",
            _ALL_READS[:4],
            id="publish-no-completed-at",
        ),
        pytest.param(
            {"statuses": SystemExit(f"::error::{_FAILED.code}")},
            _FAILED_LINE,
            _GATE_READS,
            id="statuses-failed",
        ),
        pytest.param(
            {"statuses": _lines(json.dumps({"context": _GATE, "state": "pending"}))},
            f"a statuses row of {SHA} has no 'creator'",
            _GATE_READS,
            id="no-creator",
        ),
        pytest.param(
            {"runs": _FAILED}, _FAILED_LINE, [*_GATE_READS, _PUB_RUNS_READ], id="listing-failed"
        ),
        pytest.param(
            {"jobs": '{"total_count": 0, "jobs": []}'},
            "the jobs of autoplan run 41 could not be listed",
            _ALL_READS[:4],
            id="jobs-incomplete",
        ),
        pytest.param(
            {"jobs": _with_summary(drop=("completed_at",))},
            "autoplan run 41's summary completed at None",
            _ALL_READS[:4],
            id="no-completed-at",
        ),
        pytest.param(
            {"comments": {"7": _FAILED}}, _FAILED_LINE, _ALL_READS[:5], id="comments-failed"
        ),
        pytest.param({"own": _FAILED}, _FAILED_LINE, _ALL_READS, id="own-run-failed"),
        pytest.param(
            {"own": json.dumps({"id": 999})},
            "run 999 was created at None",
            _ALL_READS,
            id="no-created-at",
        ),
    ],
)
def test_published_an_unreadable_answer_exits_1_on_one_unannotated_line(
    in_process, monkeypatch, capsys, fakes, message, reads
):
    """The caller warns and the ready run plans. Mutations: drop the job check -- (h) prints 41;
    accept any skipped `summary` -- publish-missing, publish-failed and publish-listed-twice red;
    accept a `publish` beside any `summary` -- summary-failed-beside-publish
    red; let `newest_gate`'s `KeyError` escape -- no-creator is a traceback; return from
    `_published_gate`'s `SystemExit` handler -- statuses-failed exits 0 printing nothing;
    re-raise a read's `SystemExit` raw -- two lines or `::error::`."""
    calls = _publish_gh(monkeypatch, **fakes)
    assert (_cli("published", SHA, "7"), capsys.readouterr(), calls) == (message, ("", ""), reads)


def test_published_without_the_slug_exits_1_unannotated_before_any_call(
    in_process, monkeypatch, capsys
):
    """Mutation: re-raise `_require_slug`'s exit raw from `_published_gate` -- an `::error::`
    line."""
    monkeypatch.setenv("SHIPMATE_APP_SLUG", "")
    calls = _publish_gh(monkeypatch)
    assert (_cli("published", SHA, "7"), capsys.readouterr(), calls) == (
        _SLUG_ERROR.removeprefix("::error::").removesuffix("\n"),
        ("", ""),
        [],
    )


def test_the_publishing_job_refuses_a_run_with_a_job_outside_the_entry_job():
    """The raw zero-cell capture lists `plan / summary`, no `shipmate / plan / summary`.
    Mutation: `CALLER_PREFIX = "plan / "` -- the job is returned, red."""
    jobs = json.loads(_captured_jobs("zero-cell"))["jobs"]
    with pytest.raises(SystemExit) as exc:
        gs._publisher("9", jobs)
    assert exc.value.code == ("autoplan run 9 succeeded with summary jobs [] and publish jobs []")


#: `settle`'s three writes, hand-written: the text is at most the 140 characters GitHub keeps.
_LIVE_TEXT = (
    "All applies are done. Plan run {} was still running. If it ended and this is still pending, "
    "comment shipmate plan"
)
_GREEN = _called(GREEN)
_UNREAD_POST = _called(
    _status_argv(
        "pending",
        "All applies are done, but the plan runs of this commit could not be read. Comment "
        "shipmate plan",
    )
)
_AUTO_LIST = "the automatic plan runs of the commit"
_PLAN_LIST = "the `shipmate plan` runs of pull request #7"
_AUTO_READ = [
    "gh",
    "api",
    (
        "repos/acme/demo/actions/workflows/shipmate.yml/runs?event=pull_request_target"
        f"&head_sha={SHA}&per_page=100&page=1"
    ),
]
#: The calls of `settle` by name; any other call fails the test. The commanded plans take
#: six listings: the recent runs', then the older ones' of each live status.
_OLDER = ["requested", "pending", "queued", "waiting", "in_progress"]
_PLANS = ["plans", *(f"older {status}" for status in _OLDER)]
_SETTLE_READS = {
    json.dumps(_called(CHECKS_ARGV)): "checks",
    json.dumps(_USER): "user",
    json.dumps(_READ): "gate",
    json.dumps(_AUTO_READ): "auto",
    **{json.dumps(read): name for read, name in zip(_DISPATCH_READS, _PLANS, strict=True)},
    **{json.dumps(_jobs_read(i)): f"jobs {i}" for i in (41, 42, 100, 200)},
}
_PENDING = ("pending", "42", 1, _FINAL)
_TO_LOOK = ["checks", "user", "gate"]
_LOOK = [*_PLANS, "auto"]
_UNAVAILABLE = SystemExit(f"::error::{_BAD_GATEWAY}")
_LIMITED = SystemExit(
    "::error::command failed (1): gh api x\ngh: You have exceeded a secondary rate limit"
)
_NOT_FOUND = SystemExit("command failed (1): gh api x\nHTTP 404")


def _live_post(run):
    return _called(_status_argv("pending", _LIVE_TEXT.format(run)))


#: The run attempt of a row that holds no `run_attempt` key; None is a null one.
_ABSENT = object()


def _with_attempt(row, attempt):
    return row if attempt is _ABSENT else {**row, "run_attempt": attempt}


def _job(name, conclusion="success", attempt=1, status="completed"):
    row = {"name": f"shipmate / plan / {name}", "status": status, "conclusion": conclusion}
    return _with_attempt(row, attempt)


def _job_list(*jobs, total=None):
    rows = [{"id": i, **j} for i, j in enumerate(jobs, 1)]
    return json.dumps({"total_count": len(rows) if total is None else total, "jobs": rows})


_DETECTING = _job_list(_job("detect", None, status="in_progress"))
_BY_SUMMARY = _job_list(_job("detect"), _job("summary"))
_BY_PUBLISH = _job_list(_job("detect"), _job("publish"), _job("summary", "skipped"))


def _auto(run_id=41, status="in_progress", attempt=1, **keys):
    return _with_attempt(listed_autoplan(run_id, SHA, status=status, **keys), attempt)


def _without(row, key):
    return {k: v for k, v in row.items() if k != key}


def _runs_body(item):
    """A run list's page: the rows `item`, or `(rows, total_count)`."""
    rows, total = item if isinstance(item, tuple) else (item, len(item))
    return json.dumps({"total_count": total, "workflow_runs": rows})


def _gate_body(gates):
    """A statuses listing: one gate `(state, run id, status id, description)`, a list of them
    newest first, or None."""
    return _lines(
        *(
            _status("shipmate / gate", state, _run_url(run), status_id=i, description=text)
            for state, run, i, text in (
                gates if isinstance(gates, list) else [gates] if gates else []
            )
        )
    )


def _checks_body(item):
    rows, total = item if isinstance(item, tuple) else (item, len(item))
    return json.dumps({"total_count": total, "check_runs": rows})


def _settle_gh(
    monkeypatch,
    *,
    gates=None,
    auto=None,
    plans=None,
    older=None,
    jobs=None,
    posts=None,
    checks=None,
):
    """Every `gh` call of `settle`, each keyword a list of answers taken in turn, the last
    repeating: a value, a `SystemExit` to raise, or a function giving either. `older` maps a live
    status to the rows of its listing, `jobs` a run id to its list or one body. A `sleep` moves
    the clock. Returns the named calls, each write as its whole argv; `deadlined` those made under
    a deadline; `slept`; and `clock`, a one-item list."""
    monkeypatch.setenv("SHIPMATE_APP_ID", APP_ID)
    seen = SimpleNamespace(calls=[], deadlined=[], slept=[], clock=[0.0])
    sources: dict[str, Any] = {
        "user": [str, [GATE_USER]],
        "checks": [_checks_body, checks or [_app_rows(1, 2)]],
        "gate": [_gate_body, gates or [_PENDING]],
        "auto": [_runs_body, auto or [[]]],
        "plans": [_runs_body, plans or [[]]],
        **{f"older {status}": [_runs_body, [(older or {}).get(status, [])]] for status in _OLDER},
        "post": [str, posts or ["{}"]],
        **{f"jobs {i}": [str, b if isinstance(b, list) else [b]] for i, b in (jobs or {}).items()},
    }

    def run(args):
        limit = _shipmate.gh_timeout(args)
        if limit <= 0:
            raise SystemExit("not sent: no time left before the deadline: gh api x")
        write = args[2].startswith("repos/acme/demo/statuses/")
        name = "post" if write else _SETTLE_READS[json.dumps(args)]
        seen.calls.append(args if write else name)
        if _shipmate._deadline is not None:
            seen.deadlined.append(seen.calls[-1])
        body, answers = sources[name]
        answer = _next(answers)
        return body(_raised(answer(limit) if callable(answer) else answer))

    def sleep(seconds):
        seen.slept.append(seconds)
        seen.clock[0] += seconds

    for name in ("run", "_run"):
        monkeypatch.setattr(gs, name, run)
    monkeypatch.setattr(_shipmate, "_sleep", sleep)
    monkeypatch.setattr(_shipmate, "_clock", lambda: seen.clock[0])
    return seen


def _hang(seen):
    """An answer that never comes: the call ends at its timeout."""

    def answer(limit):
        seen.clock[0] += limit
        return _shipmate.GhTimeout("gh did not answer within 60 s: gh api x")

    return answer


def _unread_error(*lists):
    return (
        f"::error::could not read {' and '.join(lists)}; the gate of {SHA} is pending. Comment "
        "shipmate plan"
    )


def _look_line(*runs, seconds="0.0"):
    return f"looked for a live plan run for {seconds} s: {'; '.join(runs) or 'none'}"


_WRITE_ANYWAY = [*_TO_LOOK, *_LOOK, "gate", _GREEN]
_DEV = {"login": "dev"}


@pytest.mark.parametrize(
    ("auto", "plans"),
    [
        ([_auto()], []),
        ([], [dispatched_plan(41, "7")]),
        ([], [dispatched_plan(41, "7", actor=_DEV, triggering_actor=_DEV)]),
    ],
    ids=["automatic", "commanded", "by-hand"],
)
def test_settle_writes_pending_while_a_plan_is_live(in_process, monkeypatch, capsys, auto, plans):
    """Mutations: skip the look -> all green; leave out the `shipmate plan` runs -> commanded and
    by-hand green; keep only the runs a bot started -> by-hand green."""
    seen = _settle_gh(monkeypatch, auto=[auto], plans=[plans], jobs={41: _DETECTING})
    assert (_cli("settle", SHA, "7"), seen.calls, capsys.readouterr()) == (
        0,
        [*_TO_LOOK, *_LOOK, "jobs 41", "gate", _live_post(41)],
        ("", f"{_look_line('run 41 attempt 1: live')}\n::notice::{_LIVE_TEXT.format(41)}\n"),
    )


@pytest.mark.parametrize(("pr", "write"), [("7", _GREEN), ("8", _live_post(41))])
def test_settle_reads_the_plans_of_its_own_pull_request(in_process, monkeypatch, pr, write):
    """One live `shipmate plan` of pull request 8. Mutation: match any plan title -> 7 red. The
    paths of both lists are hand-written, so another workflow, event or SHA is an unknown call."""
    seen = _settle_gh(monkeypatch, plans=[[dispatched_plan(41, "8")]], jobs={41: _DETECTING})
    jobs = ["jobs 41"] if pr == "8" else []
    assert (_cli("settle", SHA, pr), seen.calls) == (0, [*_TO_LOOK, *_LOOK, *jobs, "gate", write])


@bash_only
@pytest.mark.parametrize("kind", ["autoplans", "dispatched"])
def test_settle_runs_from_its_command_line(tmp_path, kind):
    """Mutation: drop `settle` from `_COMMANDS` -> the usage refusal."""
    row = _auto() if kind == "autoplans" else dispatched_plan(41, "7")
    page1 = _lines(_status("shipmate / gate", "pending"))
    fakes = {kind: [row], "jobs": {41: _DETECTING}, "checks": DONE, "page1": page1}
    proc, calls = _run(tmp_path, "settle", SHA, "7", **fakes)
    notice = f"::notice::{_LIVE_TEXT.format(41)}"
    assert (proc.returncode, proc.stdout, proc.stderr.splitlines()[-1]) == (0, "", notice)
    assert calls[-1] == _status_argv("pending", _LIVE_TEXT.format(41))


_PLAN_ROW_WAITING = {**_job("x"), "name": "shipmate / comment", "conclusion": "skipped"}


@pytest.mark.parametrize(
    "jobs",
    [
        pytest.param(_job_list(), id="no-job"),
        pytest.param(_job_list(_PLAN_ROW_WAITING), id="no-route-row"),
        pytest.param(_DETECTING, id="detect-running"),
        pytest.param(_job_list(_job("detect"), _job("publish")), id="publish-alone"),
        pytest.param(
            _job_list(_job("publish"), _job("summary", None, status="queued")),
            id="summary-unfinished",
        ),
        pytest.param(
            _job_list(_job("publish", "failure"), _job("summary", "skipped")), id="publish-failed"
        ),
        pytest.param(_job_list(_job("summary", "failure")), id="summary-failed"),
        pytest.param(_NOT_FOUND, id="jobs-failed"),
        pytest.param(_job_list(_job("summary"), total=2), id="jobs-short"),
        pytest.param(
            _job_list(_job("defer"), _job("defer"), _job("summary")), id="deferred-raises"
        ),
    ],
)
def test_settle_waits_for_a_run_whose_jobs_do_not_show_it_ended(in_process, monkeypatch, jobs):
    """Mutations in `_verdict`: read an undetermined route as False -> no-job and no-route-row
    red; leave a run out once `detect` is listed -> detect-running red; accept `publish` alone ->
    publish-alone and summary-unfinished red; accept a skipped `summary` alone -> publish-failed
    red; take an unreadable listing as ended -> jobs-failed red; read the jobs uncounted ->
    jobs-short red; go on past the `ValueError` -> deferred-raises red."""
    seen = _settle_gh(monkeypatch, auto=[[_auto()]], jobs={41: jobs})
    assert (_cli("settle", SHA, "7"), seen.calls[-1]) == (0, _live_post(41))


_TITLE_EDIT = _route_jobs("router-edit-48511812657")


@pytest.mark.parametrize(
    ("jobs", "verdict"),
    [
        pytest.param(_TITLE_EDIT, "title edit or closed event", id="title-edit"),
        pytest.param(
            _job_list(_job("defer"), _job("detect", "skipped")), "deferred", id="deferred"
        ),
        pytest.param(_BY_SUMMARY, "published by summary", id="summary"),
        pytest.param(_BY_PUBLISH, "published by publish", id="publish"),
    ],
)
def test_settle_greens_past_a_run_that_publishes_nothing_more(
    in_process, monkeypatch, capsys, jobs, verdict
):
    """The run is still in progress. Mutations: drop each answer of `_verdict` in turn -> its case
    red; swap the two publishing verdicts -> summary and publish red."""
    seen = _settle_gh(monkeypatch, auto=[[_auto()]], jobs={41: jobs})
    assert (_cli("settle", SHA, "7"), seen.calls, capsys.readouterr()) == (
        0,
        [*_TO_LOOK, *_LOOK, "jobs 41", "gate", _GREEN],
        ("", _look_line(f"run 41 attempt 1: {verdict}") + "\n"),
    )


def _pair(first, second):
    """The two jobs that show each answer, at run attempts `first` and `second`."""
    return {
        "publish": _job_list(
            _job("publish", attempt=first), _job("summary", "skipped", attempt=second)
        ),
        "deferred": _job_list(
            _job("defer", attempt=first), _job("detect", "skipped", attempt=second)
        ),
    }


@pytest.mark.parametrize(
    ("attempt", "jobs"),
    [
        pytest.param(2, _BY_SUMMARY, id="summary-old"),
        *[
            pytest.param(run, _pair(*jobs)[kind], id=f"{kind}-{name}")
            for kind in ("publish", "deferred")
            for name, run, jobs in (
                ("both-old", 2, (1, 1)),
                ("first-old", 2, (1, 2)),
                ("second-old", 2, (2, 1)),
                ("first-null", 1, (None, 1)),
                ("second-null", 1, (1, None)),
                ("first-absent", 1, (_ABSENT, 1)),
                ("second-absent", 1, (1, _ABSENT)),
                ("first-true", 1, (True, 1)),
                ("second-true", 1, (1, True)),
                ("run-null", None, (None, None)),
                ("run-absent", _ABSENT, (_ABSENT, _ABSENT)),
                ("run-true", True, (1, 1)),
            )
        ],
        pytest.param(1, _job_list(_job("summary", attempt=True)), id="summary-true"),
        pytest.param(True, _BY_SUMMARY, id="summary-run-true"),
        pytest.param(None, _job_list(_job("summary", attempt=None)), id="summary-run-null"),
        pytest.param(_ABSENT, _job_list(_job("summary", attempt=_ABSENT)), id="summary-run-absent"),
    ],
)
def test_settle_waits_for_a_run_whose_jobs_are_of_another_attempt(
    in_process, monkeypatch, attempt, jobs
):
    """Mutations: drop the `_at` test of the publishing jobs, and of the deferred pair -> their
    cases red; drop one name of a pair -> its one-sided cases red; compare with `==` alone in
    `_at` -> the true, run-null and run-absent cases red; read the key with `[]` -> the absent
    cases red."""
    seen = _settle_gh(monkeypatch, auto=[[_auto(attempt=attempt)]], jobs={41: jobs})
    assert (_cli("settle", SHA, "7"), seen.calls[-1]) == (0, _live_post(41))


def test_settle_keeps_the_row_of_the_highest_attempt(in_process, monkeypatch, capsys):
    """A re-run lists live at attempt 2, then a lagging read shows attempt 1 ended. Mutation: keep
    the last row read -> success."""
    lists = [([_auto(attempt=2)], 2), [_auto(status="completed", attempt=1)]]
    seen = _settle_gh(monkeypatch, auto=lists, jobs={41: _BY_SUMMARY})
    assert (_cli("settle", SHA, "7"), seen.calls[-1]) == (0, _live_post(41))
    assert (
        _look_line("run 41 attempt 2: live", seconds="2.0") in capsys.readouterr().err.splitlines()
    )


@pytest.mark.parametrize("attempt", [None, True, "2"])
def test_settle_ranks_an_unreadable_attempt_above_every_int(in_process, monkeypatch, attempt):
    """The later row's attempt matches the jobs, but the run may be at another one. Mutation: rank
    an attempt that is no int lowest -> success."""
    lists = [([_auto(attempt=attempt)], 2), [_auto()]]
    seen = _settle_gh(monkeypatch, auto=lists, jobs={41: _BY_SUMMARY})
    assert (_cli("settle", SHA, "7"), seen.calls[-1]) == (0, _live_post(41))


@pytest.mark.parametrize("ended_first", [True, False], ids=["ended-first", "live-first"])
def test_settle_keeps_a_live_row_over_an_ended_one_with_no_attempt(
    in_process, monkeypatch, ended_first
):
    """Mutation: rank every attempt that is no int above every int -> success."""
    rows = [_auto(status="completed", attempt=None), _auto(attempt=2)]
    first, second = rows if ended_first else reversed(rows)
    seen = _settle_gh(monkeypatch, auto=[([first], 2), [second]], jobs={41: _DETECTING})
    assert (_cli("settle", SHA, "7"), seen.calls[-1]) == (0, _live_post(41))


@pytest.mark.parametrize("ended_first", [True, False], ids=["ended-first", "live-first"])
@pytest.mark.parametrize(
    ("jobs", "write"), [(_job_list(), _live_post(41)), (_BY_SUMMARY, _GREEN)], ids=["none", "ended"]
)
def test_settle_keeps_the_live_row_of_equal_attempts(
    in_process, monkeypatch, ended_first, jobs, write
):
    """A run started again reads `queued` at its old attempt for seconds; its jobs decide.
    Mutation: rank by the attempt alone -> live-first red, no jobs read."""
    rows = [_auto(status="completed"), _auto(status="queued")]
    first, second = rows if ended_first else reversed(rows)
    seen = _settle_gh(monkeypatch, auto=[([first], 2), [second]], jobs={41: jobs})
    assert (_cli("settle", SHA, "7"), seen.calls[-3:]) == (0, ["jobs 41", "gate", write])


_SHORT_LIST = ([], 1)
_NO_STATUS = {"status": None}


@pytest.mark.parametrize(
    ("auto", "plans", "lists"),
    [
        pytest.param([_NOT_FOUND], None, [_AUTO_LIST], id="auto-fails"),
        pytest.param([_SHORT_LIST], None, [_AUTO_LIST], id="auto-short"),
        pytest.param([[_without(_auto(), "status")]], None, [_AUTO_LIST], id="auto-no-status"),
        pytest.param([[{**_auto(), "id": "41"}]], None, [_AUTO_LIST], id="auto-no-id"),
        pytest.param(None, [_NOT_FOUND], [_PLAN_LIST], id="plans-fail"),
        pytest.param(None, [_SHORT_LIST], [_PLAN_LIST], id="plans-short"),
        pytest.param(
            None, [[dispatched_plan(41, "7", **_NO_STATUS)]], [_PLAN_LIST], id="plans-no-status"
        ),
        pytest.param([_NOT_FOUND], [_NOT_FOUND], [_AUTO_LIST, _PLAN_LIST], id="both"),
    ],
)
def test_settle_writes_pending_over_a_run_list_it_cannot_read(
    in_process, monkeypatch, capsys, auto, plans, lists
):
    """No jobs are read. Mutations: answer none on an unread list -> success; return after the
    write -> exit 0; raise before it -> no write; drop the row test -> the no-status cases red."""
    seen = _settle_gh(monkeypatch, auto=auto, plans=plans)
    assert (_cli("settle", SHA, "7"), seen.calls[-2:]) == (1, ["gate", _UNREAD_POST])
    out, err = capsys.readouterr()
    assert (out, err.splitlines()[-1]) == ("", _unread_error(*lists))
    assert not [c for c in seen.calls if str(c).startswith("jobs")]


def test_settle_ignores_an_unreadable_row_of_another_pull_request(in_process, monkeypatch):
    """Mutation: judge every row of the commanded listing -> the unread row."""
    plans = [[dispatched_plan(41, "8", **_NO_STATUS)]]
    seen = _settle_gh(monkeypatch, plans=plans)
    assert (_cli("settle", SHA, "7"), seen.calls) == (0, _WRITE_ANYWAY)


@pytest.mark.parametrize(
    ("fakes", "reads"),
    [
        ({"auto": [_SHORT_LIST, _SHORT_LIST, []]}, [*_PLANS, *["auto"] * 3]),
        ({"plans": [_SHORT_LIST, _SHORT_LIST, []]}, [*_PLANS * 3, "auto"]),
    ],
    ids=["automatic", "commanded"],
)
def test_settle_reads_a_short_run_list_twice_more(in_process, monkeypatch, fakes, reads):
    """Mutations: `LOOK_REREADS = 1` -> the unread row; drop the pause -> no sleep."""
    seen = _settle_gh(monkeypatch, **fakes)
    assert (_cli("settle", SHA, "7"), seen.calls, seen.slept) == (
        0,
        [*_TO_LOOK, *reads, "gate", _GREEN],
        [2, 2],
    )


@pytest.mark.parametrize(
    ("auto", "plans"),
    [
        ([[_auto(42, status=None), _auto()]], None),
        (None, [[dispatched_plan(41, "7"), dispatched_plan(42, "7", **_NO_STATUS)]]),
        ([[_auto()]], [_NOT_FOUND]),
        ([_NOT_FOUND], [[dispatched_plan(41, "7")]]),
    ],
    ids=["auto-bad-row", "plans-bad-row", "plans-unread", "auto-unread"],
)
def test_a_live_run_wins_over_an_unread_list(in_process, monkeypatch, auto, plans):
    """Mutations: drop the valid rows of an unread list, and answer unread before a live run ->
    the unread row, exit 1."""
    seen = _settle_gh(monkeypatch, auto=auto, plans=plans, jobs={41: _DETECTING})
    assert (_cli("settle", SHA, "7"), seen.calls[-1]) == (0, _live_post(41))


@pytest.mark.parametrize(
    ("jobs", "write"), [(_DETECTING, _live_post(41)), (_BY_SUMMARY, _GREEN)], ids=["live", "ended"]
)
@pytest.mark.parametrize("name", ["auto", "plans"])
def test_settle_judges_a_run_a_later_read_omits(in_process, monkeypatch, name, jobs, write):
    """Mutations: keep the last read of a list only -> live red; count an omitted run as live
    without its jobs -> ended red."""
    row = _auto() if name == "auto" else dispatched_plan(41, "7")
    seen = _settle_gh(monkeypatch, **{name: [([row], 2), []]}, jobs={41: jobs})
    assert (_cli("settle", SHA, "7"), seen.calls[-3:]) == (0, ["jobs 41", "gate", write])


def test_settle_reads_no_jobs_of_a_completed_run(in_process, monkeypatch):
    """Mutation: judge every listed run -> its jobs are read."""
    seen = _settle_gh(monkeypatch, auto=[[_auto(status="completed")]])
    assert (_cli("settle", SHA, "7"), seen.calls) == (0, _WRITE_ANYWAY)


@pytest.mark.parametrize(("auto", "plan"), [(200, 100), (100, 200)])
def test_settle_names_the_newest_live_run(in_process, monkeypatch, auto, plan):
    """Mutations: take the first live run, and the last, in the order read -> one case red each."""
    jobs = {100: _DETECTING, 200: _DETECTING}
    seen = _settle_gh(
        monkeypatch, auto=[[_auto(auto)]], plans=[[dispatched_plan(plan, "7")]], jobs=jobs
    )
    assert (_cli("settle", SHA, "7"), seen.calls[-1]) == (0, _live_post(200))


def test_settle_finds_a_plan_only_an_older_listing_shows(in_process, monkeypatch):
    """Mutation: `LIVE_RUN_STATUSES = ()` -> success."""
    older = {"waiting": [dispatched_plan(41, "7", status="waiting")]}
    seen = _settle_gh(monkeypatch, older=older, jobs={41: _DETECTING})
    assert (_cli("settle", SHA, "7"), seen.calls) == (
        0,
        [*_TO_LOOK, *_LOOK, "jobs 41", "gate", _live_post(41)],
    )


def test_settle_names_the_live_run_below_a_published_one(in_process, monkeypatch, capsys):
    """Mutation: name the highest candidate when any is live -> 200."""
    jobs = {100: _DETECTING, 200: _BY_SUMMARY}
    seen = _settle_gh(monkeypatch, auto=[[_auto(100), _auto(200)]], jobs=jobs)
    assert (_cli("settle", SHA, "7"), seen.calls[-1]) == (0, _live_post(100))
    line = _look_line("run 100 attempt 1: live", "run 200 attempt 1: published by summary")
    assert capsys.readouterr().err.splitlines()[0] == line


@pytest.mark.parametrize(
    ("holder", "verdict"),
    [("200", "superseded"), ("50", "live"), ("100", "live")],
    ids=["newer", "older", "own"],
)
@pytest.mark.parametrize("kind", ["publish", "failure"])
def test_settle_does_not_wait_for_a_run_older_than_a_hold(
    in_process, monkeypatch, capsys, kind, holder, verdict
):
    """Run 100 runs again under a hold in the gate's history, which a plain pending replaced.
    Mutations: drop the rule -> newer red; let any hold count -> older and own red; compare with
    `<=` -> own red."""
    hold = ("pending", holder, 5, _hold_text(holder))
    if kind == "failure":
        hold = ("failure", holder, 5, "")
    seen = _settle_gh(
        monkeypatch,
        gates=[[("pending", "200", 7, _FINAL), hold]],
        auto=[[_auto(100, attempt=2)]],
        jobs={100: _DETECTING},
    )
    jobs, write = ([], _GREEN) if verdict == "superseded" else (["jobs 100"], _live_post(100))
    assert (_cli("settle", SHA, "7"), seen.calls) == (0, [*_TO_LOOK, *_LOOK, *jobs, "gate", write])
    line = _look_line(f"run 100 attempt 2: {verdict}")
    assert capsys.readouterr().err.splitlines()[0] == line


_IS_GREEN = ("success", "42", 5, "")
_NEW_HOLD = ("failure", "1000", 9, "")


@pytest.mark.parametrize(
    "posts", [["{}"], [_UNAVAILABLE, _UNAVAILABLE, "{}"]], ids=["one", "retry"]
)
def test_settle_rewrites_a_green_gate_without_a_look(in_process, monkeypatch, posts):
    """Mutations: look whatever the gate reads, and look before a retry only -> a run list is
    read."""
    tries = len(posts)
    seen = _settle_gh(monkeypatch, gates=[_IS_GREEN], auto=[[_auto()]], posts=posts)
    assert (_cli("settle", SHA, "7"), seen.calls) == (
        0,
        [*_TO_LOOK, *["gate", _GREEN] * tries],
    )


@pytest.mark.parametrize(
    "hold",
    [("failure", "42", 5, ""), ("pending", "42", 5, _hold_text(42)), _NEW_HOLD],
    ids=["failure", "publish", "newer-run"],
)
@pytest.mark.parametrize("later", [_PENDING, None], ids=["older", "none"])
def test_settle_keeps_a_hold_a_later_read_does_not_show(
    in_process, monkeypatch, capsys, hold, later
):
    """Mutation: call `_refuse_held` without the gate read first -> success."""
    seen = _settle_gh(monkeypatch, gates=[hold, later])
    assert (_cli("settle", SHA, "7"), capsys.readouterr().out) == (gs.HELD, HELD)
    assert set(map(str, seen.calls)) == {*_TO_LOOK, *_LOOK}


def test_settle_clears_a_hold_under_a_newer_status(in_process, monkeypatch):
    """Mutation: keep a first hold whatever the next read shows -> `HELD`."""
    gates = [("failure", "42", 5, ""), ("pending", "42", 6, _FINAL)]
    seen = _settle_gh(monkeypatch, gates=gates)
    assert (_cli("settle", SHA, "7"), seen.calls) == (0, _WRITE_ANYWAY)


@pytest.mark.parametrize("live", [False, True], ids=["none", "live"])
def test_settle_stops_on_a_hold_that_lands_during_the_look(in_process, monkeypatch, capsys, live):
    """Mutations: check the hold before the look only -> a write; print the live plan's notice
    before the write -> a second stderr line."""
    auto = [[_auto()]] if live else None
    seen = _settle_gh(monkeypatch, gates=[_PENDING, _NEW_HOLD], auto=auto, jobs={41: _DETECTING})
    jobs, shown = (["jobs 41"], ["run 41 attempt 1: live"]) if live else ([], [])
    assert (_cli("settle", SHA, "7"), seen.calls, capsys.readouterr()) == (
        gs.HELD,
        [*_TO_LOOK, *_LOOK, *jobs, "gate"],
        (HELD, _look_line(*shown) + "\n"),
    )


@pytest.mark.parametrize("failure", [_UNAVAILABLE, _LIMITED], ids=["transient", "rate-limit"])
@pytest.mark.parametrize("gate", [_PENDING, _IS_GREEN], ids=["pending", "own-green"])
def test_settle_looks_again_before_it_retries_success(in_process, monkeypatch, failure, gate):
    """A plan goes live between the two tries, also when the first `success` landed unanswered.
    Mutations: retry with the hold check only -> a second success; skip the look when the gate
    reads green at the retry -> own-green red."""
    seen = _settle_gh(
        monkeypatch,
        gates=[_PENDING, _PENDING, gate],
        auto=[[], [_auto()]],
        jobs={41: _DETECTING},
        posts=[failure, "{}"],
    )
    assert (_cli("settle", SHA, "7"), seen.calls) == (
        0,
        [*_WRITE_ANYWAY, *_LOOK, "jobs 41", "gate", _live_post(41)],
    )


@pytest.mark.parametrize("failure", [_UNAVAILABLE, _LIMITED], ids=["transient", "rate-limit"])
def test_settle_looks_before_every_retry_of_success(in_process, monkeypatch, failure):
    """The plan goes live before the second retry. Mutation: look on the first retry only -> a
    third success."""
    seen = _settle_gh(
        monkeypatch,
        auto=[[], [], [_auto()]],
        jobs={41: _DETECTING},
        posts=[failure, failure, "{}"],
    )
    retry = [*_LOOK, "gate", _GREEN]
    assert (_cli("settle", SHA, "7"), seen.calls) == (
        0,
        [*_WRITE_ANYWAY, *retry, *_LOOK, "jobs 41", "gate", _live_post(41)],
    )


@pytest.mark.parametrize(
    "hold",
    [("failure", "42", 9, ""), ("pending", "42", 9, _hold_text(42))],
    ids=["failure", "publish"],
)
@pytest.mark.parametrize(
    ("command", "auto", "write"),
    [
        (("settle", SHA, "7"), [], _GREEN),
        (("settle", SHA, "7"), [_auto()], _live_post(41)),
        (("refresh", SHA), [], _GREEN),
    ],
    ids=["settle-success", "settle-pending", "refresh"],
)
def test_a_hold_stands_when_its_reread_fails(
    in_process, monkeypatch, capsys, command, auto, write, hold
):
    """A hold lands before the retry of a rate-limited write, its re-read fails for good, and the
    next read would show the older status. Mutation: let the re-read's error out of
    `_standing_hold` -> the outer retry writes again."""
    before = [_PENDING] if command[0] == "refresh" else [_PENDING, _PENDING]
    seen = _settle_gh(
        monkeypatch,
        gates=[*before, hold, *[_UNAVAILABLE] * 3, _PENDING],
        auto=[auto],
        jobs={41: _DETECTING},
        posts=[_LIMITED, "{}"],
    )
    assert (_cli(*command), capsys.readouterr().out) == (gs.HELD, HELD)
    assert [c for c in seen.calls if isinstance(c, list)] == [write]
    assert seen.calls[-4:] == ["gate"] * 4


def test_settle_keeps_the_answer_of_a_look_whose_hold_check_failed(in_process, monkeypatch):
    """The rate-limited try's look finds a plan, its gate read fails for good, and the outer retry
    runs while no plan is listed. Mutation: look again at each retry -> success."""
    gates = [_PENDING, _PENDING, _UNAVAILABLE, _UNAVAILABLE, _UNAVAILABLE, _PENDING]
    seen = _settle_gh(
        monkeypatch,
        gates=gates,
        auto=[[], [_auto()], []],
        jobs={41: _DETECTING},
        posts=[_LIMITED, "{}"],
    )
    assert (_cli("settle", SHA, "7"), seen.calls) == (
        0,
        [*_WRITE_ANYWAY, *_LOOK, "jobs 41", *["gate"] * 4, _live_post(41)],
    )


def test_settle_replaces_a_retried_success_by_the_unread_row(in_process, monkeypatch, capsys):
    """Mutation: keep `success` when only a list is unread at the retry -> success twice."""
    seen = _settle_gh(monkeypatch, auto=[[], _NOT_FOUND], posts=[_UNAVAILABLE, "{}"])
    assert (_cli("settle", SHA, "7"), seen.calls) == (
        1,
        [*_WRITE_ANYWAY, *_LOOK, "auto", "auto", "gate", _UNREAD_POST],
    )
    assert capsys.readouterr().err.splitlines()[-1] == _unread_error(_AUTO_LIST)


@pytest.mark.parametrize(
    ("auto", "write"),
    [([_auto()], _live_post(41)), (_NOT_FOUND, _UNREAD_POST)],
    ids=["live", "unread"],
)
def test_settle_checks_for_a_hold_before_it_retries_pending(
    in_process, monkeypatch, capsys, auto, write
):
    """Mutation: drop `before_retry` from either `pending` write -> a second write."""
    seen = _settle_gh(
        monkeypatch,
        gates=[_PENDING, _PENDING, _NEW_HOLD],
        auto=[auto],
        jobs={41: _DETECTING},
        posts=[_UNAVAILABLE, "{}"],
    )
    assert (_cli("settle", SHA, "7"), capsys.readouterr().out) == (gs.HELD, HELD)
    assert seen.calls[-3:] == ["gate", write, "gate"]


def test_settle_gives_a_look_that_hangs_60_seconds(in_process, monkeypatch, capsys):
    """Mutation: drop `gh_deadline` -> the automatic list is still read."""
    plans = [None]
    seen = _settle_gh(monkeypatch, plans=plans)
    plans[0] = _hang(seen)
    assert (_cli("settle", SHA, "7"), seen.calls, seen.slept, seen.clock) == (
        1,
        [*_TO_LOOK, "plans", "gate", _UNREAD_POST],
        [],
        [60.0],
    )
    err = capsys.readouterr().err.splitlines()
    assert _look_line(seconds="60.0") in err
    assert err[-1] == _unread_error(_AUTO_LIST, _PLAN_LIST)


def test_settle_names_a_run_whose_jobs_outlast_the_look(in_process, monkeypatch):
    """Mutation: answer unread when the deadline passes -> the unread row."""
    jobs = {41: [None]}
    seen = _settle_gh(monkeypatch, auto=[[_auto()]], jobs=jobs)
    jobs[41][0] = _hang(seen)
    assert (_cli("settle", SHA, "7"), seen.calls[-1], seen.clock) == (0, _live_post(41), [60.0])


def test_settle_does_not_pause_past_the_look(in_process, monkeypatch):
    """The first listing is short after 59 s. Mutation: drop the `_past_deadline` test -> a 2 s
    sleep."""
    plans = [None]
    seen = _settle_gh(monkeypatch, plans=plans)

    def slow(_):
        seen.clock[0] += 59
        return _SHORT_LIST

    plans[0] = slow
    assert (_cli("settle", SHA, "7"), seen.slept) == (1, [])


@pytest.mark.parametrize("auto", [[], [_auto()]], ids=["success", "pending"])
def test_only_the_look_runs_under_its_deadline(in_process, monkeypatch, auto):
    """Mutation: write, or check for a hold, inside `gh_deadline` -> that call is listed."""
    seen = _settle_gh(monkeypatch, auto=[auto], jobs={41: _DETECTING})
    assert _cli("settle", SHA, "7") == 0
    assert seen.deadlined == [*_LOOK, *(["jobs 41"] if auto else [])]


@pytest.mark.parametrize(
    ("rows", "count"),
    [([*_app_rows(1, 1), {**_app_rows(1, 1)[0], "id": 2, "status": "queued"}], 1), ([], 0)],
    ids=["newest-open", "no-check"],
)
def test_settle_stops_while_an_apply_check_is_open(in_process, monkeypatch, capsys, rows, count):
    """Mutations: judge the oldest run of a check -> newest-open red; judge with `all(...)` ->
    no-check red."""
    seen = _settle_gh(monkeypatch, checks=[rows])
    text = f"apply checks on {SHA} are not all done ({count} open); the gate is left as it is\n"
    assert (_cli("settle", SHA, "7"), seen.calls, capsys.readouterr()) == (
        0,
        ["checks"],
        (text, ""),
    )


@pytest.mark.parametrize(
    ("checks", "reads"),
    [((_app_rows(1, 2), 3), 3), ([{**_app_rows(1, 1)[0], "status": None}], 1)],
    ids=["short", "malformed"],
)
def test_settle_refuses_apply_checks_it_cannot_read(in_process, monkeypatch, checks, reads):
    """Mutations: list them uncounted -> short red; drop the row test of `app_check_runs` ->
    malformed red."""
    seen = _settle_gh(monkeypatch, checks=[checks])
    assert (_cli("settle", SHA, "7"), seen.calls) == (1, ["checks"] * reads)


@pytest.mark.parametrize(
    ("pr", "env", "error"),
    [
        ("07", {}, "<pr> must be a pull request number (got: '07')"),
        ("7", {"SHIPMATE_APP_SLUG": ""}, _SLUG_ERROR.removeprefix("::error::").rstrip("\n")),
        (
            "7",
            {"SHIPMATE_APP_ID": "0"},
            (
                "SHIPMATE_APP_ID must be the shipmate App's decimal id (got: '0'); see "
                "docs/github-app.md"
            ),
        ),
    ],
    ids=["pr", "slug", "app-id"],
)
def test_settle_refuses_a_bad_input_before_any_call(
    in_process, monkeypatch, capsys, pr, env, error
):
    """Mutation: drop each test in turn -> a call."""
    seen = _settle_gh(monkeypatch)
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    assert (_cli("settle", SHA, pr), seen.calls, capsys.readouterr()) == (
        1,
        [],
        ("", f"::error::{error}\n"),
    )


def test_the_live_plan_text_fits_a_status_with_the_longest_run_id():
    """Mutation: make the text 141 characters long with that id -> red."""
    text = gs.PLAN_LIVE.format(run="9" * 20)
    assert (text, len(text) <= 140) == (_LIVE_TEXT.format("9" * 20), True)


def test_refresh_reads_no_run_list(in_process, monkeypatch):
    """Mutation: call `_live_plan` from `refresh` -> the lists are read."""
    seen = _settle_gh(monkeypatch, auto=[[_auto()]], jobs={41: _DETECTING})
    assert (_cli("refresh", SHA), seen.calls) == (0, [*_TO_LOOK, _GREEN])
