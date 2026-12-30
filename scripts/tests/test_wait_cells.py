"""Tests for `scripts/wait-cells`. The gh double replaces `subprocess.run` under `_shipmate.run`,
answers by request path and drives one fake clock with `_shipmate._sleep`. Each path has a script
of answers whose last one repeats."""

import json
import os
import pathlib
import subprocess
import sys

import _shipmate
import pytest
from _loader import ENGINE, bash_only, load_script, write_stub

wc = load_script("wait-cells")

ARTIFACTS = "repos/acme/demo/actions/runs/123/artifacts?per_page=100"
JOBS = "repos/acme/demo/actions/runs/123/attempts/1/jobs?per_page=100"
CELLS = [
    {"stack": "stacks/app", "environment": "dev-eu", "slug": "stacks-app"},
    {"stack": "stacks/dns", "environment": "dev-us", "slug": "stacks-dns"},
]
APP = "shipmate / plan / dev-eu / stacks/app"
DNS = "shipmate / plan / dev-us / stacks/dns"
UPLOADS = ["cell-summary.dev-eu.stacks-app", "cell-summary.dev-us.stacks-dns"]
E502 = ("fail", "", "gh: HTTP 502")
#: The failure text of an `E502` read of the artifacts, before any ETag is known.
E502_TEXT = f"command failed (1): gh api -i {ARTIFACTS} | gh: HTTP 502"


def raw(status, body="", etag=None, left=4000):
    """What `gh api -i` prints: the status line ends in LF, each header in CRLF."""
    headers = f"X-Ratelimit-Remaining: {left}\r\n" + (f"Etag: {etag}\r\n" if etag else "")
    return f"HTTP/2.0 {status}\n{headers}\r\n{body}"


def ok(field, rows, etag='W/"1"', left=4000, total=None):
    body = json.dumps({"total_count": len(rows) if total is None else total, field: rows})
    return ("ok", raw("200 OK", body, etag, left), "")


def uploads(*names, **kw):
    return ok("artifacts", [{"name": name} for name in names], **kw)


def job(name, status="completed", conclusion="success", attempt=1):
    return {"name": name, "status": status, "conclusion": conclusion, "run_attempt": attempt}


def jobs(*rows, **kw):
    return ok("jobs", list(rows), **kw)


def unchanged(left=4000):
    """gh exits 1 on a 304 and leaves the headers on stdout."""
    return ("fail", raw("304 Not Modified", etag='W/"1"', left=left), "gh: HTTP 304")


RUNNING = jobs(job(APP, "in_progress", None), job(DNS, "in_progress", None))
ENDED = jobs(job(APP), job(DNS))


class Run:
    """One plan run: environment, fake clock and gh."""

    def __init__(self, monkeypatch, capsys):
        self.capsys = capsys
        self.now = 1000.0
        self.calls, self.slept = [], []
        self.answers = {ARTIFACTS: [uploads()], JOBS: [RUNNING]}
        self.cost = 0.0
        env = {
            "GH_TOKEN": "token",
            "GITHUB_REPOSITORY": "acme/demo",
            "GITHUB_RUN_ID": "123",
            "GITHUB_RUN_ATTEMPT": "2",
            "SHIPMATE_CELLS": json.dumps(CELLS),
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
        path = args[3]
        self.calls.append({"at": self.now - 1000, "path": path, "args": args, "timeout": timeout})
        script = self.answers[path]
        kind, stdout, stderr = script.pop(0) if len(script) > 1 else script[0]
        if kind == "hang" or self.cost >= timeout:
            self.now += timeout
            raise subprocess.TimeoutExpired(args, timeout)
        self.now += self.cost
        code = 0 if kind == "ok" else 1
        return subprocess.CompletedProcess(args, code, stdout.encode(), stderr.encode())

    def go(self, *argv):
        try:
            _shipmate.run_annotated(wc.main, argv)
            code = 0
        except SystemExit as exc:
            code = exc.code
        out = self.capsys.readouterr()
        self.out, self.err = out.out, out.err
        return code

    def asked(self, path):
        return [call for call in self.calls if call["path"] == path]

    def assert_stopped(self, mode, reason):
        assert self.go(mode) == 3
        assert self.err == f"::notice::{reason}\n"


@pytest.fixture
def gh(monkeypatch, capsys):
    return Run(monkeypatch, capsys)


def test_uploaded_ends_once_every_planned_summary_is_listed(gh):
    """The second list has as many summaries as the plan, one of them another cell's. Mutation:
    compare the number of summaries with the number of cells."""
    gh.answers[ARTIFACTS] = [
        uploads(UPLOADS[0], "plan.dev-us.stacks-dns"),
        uploads(UPLOADS[0], "cell-summary.dev-us.stacks-old"),
        uploads("plan.dev-eu.stacks-app", *UPLOADS),
    ]
    assert gh.go("uploaded") == 0
    assert [call["path"] for call in gh.calls] == [ARTIFACTS, JOBS, ARTIFACTS, ARTIFACTS]
    assert gh.slept == [1, 1]
    assert gh.err == ""
    assert gh.out == "artifacts: 3 reads, 0 unchanged (304)\njobs: 1 reads, 0 unchanged (304)\n"


def test_uploaded_reads_the_jobs_on_the_first_and_then_every_fourth_round(gh):
    """Mutations: `JOBS_EVERY = 3`; start with the fourth round."""
    gh.answers[ARTIFACTS] = [uploads()] * 9 + [uploads(*UPLOADS)]
    assert gh.go("uploaded") == 0
    assert [call["at"] for call in gh.asked(ARTIFACTS)] == list(range(10))
    assert [call["at"] for call in gh.asked(JOBS)] == [0, 4, 8]


def test_ended_jobs_do_not_end_the_wait_for_the_summaries(gh):
    """Mutation: return on `ended` in either mode."""
    gh.answers[JOBS] = [ENDED]
    gh.answers[ARTIFACTS] = [uploads(UPLOADS[0]), uploads(*UPLOADS)]
    assert gh.go("uploaded") == 0
    assert [call["path"] for call in gh.calls] == [ARTIFACTS, JOBS, ARTIFACTS]


def test_ended_reads_only_the_jobs_and_every_round(gh):
    """Mutation: read the jobs every fourth round."""
    gh.answers[JOBS] = [RUNNING, RUNNING, ENDED]
    assert gh.go("ended") == 0
    assert [(call["at"], call["path"]) for call in gh.calls] == [(0, JOBS), (1, JOBS), (2, JOBS)]
    assert gh.err == ""


def test_an_uploaded_error_stops_the_wait(gh):
    """All summaries are listed beside it. Mutation: drop the `cell-error.` rule."""
    gh.answers[ARTIFACTS] = [uploads(*UPLOADS, "cell-error.dev-eu.stacks-app")]
    gh.assert_stopped("uploaded", "a plan cell failed: cell-error.dev-eu.stacks-app")


@pytest.mark.parametrize("mode", ["uploaded", "ended"])
@pytest.mark.parametrize(
    ("rows", "reason"),
    [
        pytest.param(
            [job(APP), job(DNS, conclusion="failure")],
            f"{DNS} did not end with success",
            id="failure",
        ),
        pytest.param(
            [job(APP), job(DNS, conclusion="cancelled")],
            f"{DNS} did not end with success",
            id="cancelled",
        ),
        pytest.param(
            [job(APP), job(DNS, conclusion="skipped")],
            f"{DNS} did not end with success",
            id="skipped",
        ),
        pytest.param(
            [job(APP), job(DNS, conclusion="timed_out")],
            f"{DNS} did not end with success",
            id="timed-out",
        ),
        pytest.param(
            [job(APP), job(DNS, conclusion=None)],
            f"{DNS} did not end with success",
            id="no-conclusion",
        ),
        pytest.param([job(APP), job(APP), job(DNS)], f"{APP} is listed twice", id="doubled"),
        pytest.param(
            [job(APP, conclusion="failure"), job(DNS, conclusion="failure")],
            f"{APP} did not end with success; {DNS} did not end with success",
            id="both",
        ),
    ],
)
def test_a_job_that_cannot_end_well_stops_both_waits_at_once(gh, mode, rows, reason):
    """Mutations: drop the rule for a doubled job; drop the rule for another conclusion;
    refuse only `failure`, `cancelled` and none; count finished rows instead of names."""
    gh.answers[JOBS] = [jobs(*rows)]
    gh.assert_stopped(mode, reason)
    assert len(gh.asked(JOBS)) == 1


@pytest.mark.parametrize("mode", ["uploaded", "ended"])
@pytest.mark.parametrize(
    "rows",
    [
        pytest.param([job(APP)], id="missing"),
        pytest.param([job(APP), job("shipmate / plan / detect")], id="another-job"),
        pytest.param([job(APP), job(DNS, attempt=2)], id="another-attempt"),
        pytest.param([job(APP), job(DNS, attempt=2, conclusion="failure")], id="failed-elsewhere"),
        pytest.param([job(APP), job(DNS, "queued", None)], id="queued"),
        pytest.param([job(APP), job(DNS, "waiting", None)], id="waiting"),
    ],
)
def test_a_job_that_has_not_started_after_the_limit_stops_the_wait(gh, mode, rows):
    """The first jobs read after 45 s is at 46 s in `ended` and at 48 s in `uploaded`. Mutations:
    drop the rule; `START_LIMIT = 44`; count finished rows instead of names; ignore
    `run_attempt`."""
    gh.answers[JOBS] = [jobs(*rows)]
    gh.assert_stopped(mode, f"{DNS} has not started after 45 s")
    assert gh.calls[-1]["at"] == {"uploaded": 48, "ended": 46}[mode]


def test_a_started_job_outlasts_the_start_limit(gh):
    """Mutation: stop on any job that has not ended after `START_LIMIT`."""
    gh.answers[JOBS] = [RUNNING] * 60 + [ENDED]
    assert gh.go("ended") == 0
    assert gh.now - 1000 == 60


def test_a_row_of_another_attempt_does_not_double_a_job(gh):
    """Mutation: ignore `run_attempt`."""
    gh.answers[JOBS] = [jobs(job(APP, attempt=2, conclusion="failure"), job(APP), job(DNS))]
    assert gh.go("ended") == 0


@pytest.mark.parametrize(
    ("mode", "reason", "last"),
    [
        ("uploaded", "the plan cells have not all uploaded within 600 s", 600),
        ("ended", "the plan cells have not all ended within 120 s", 120),
    ],
)
def test_no_call_or_sleep_passes_the_deadline(gh, mode, reason, last):
    """Each call costs 0.7 s. Mutations: drop the stop before a sleep; drop `gh_deadline`; swap
    the two deadlines; `READ_TIMEOUT = 16`."""
    gh.cost = 0.7
    gh.assert_stopped(mode, reason)
    assert last - 11 < gh.now - 1000 <= last
    assert all(call["at"] + call["timeout"] <= last + 0.001 for call in gh.calls)
    assert {call["timeout"] for call in gh.calls[:20]} == {15}


def test_the_pause_grows_to_a_sixtieth_of_the_time_waited(gh):
    """Mutation: sleep 1 s each time."""
    gh.assert_stopped("uploaded", "the plan cells have not all uploaded within 600 s")
    assert gh.slept[:61] == [1] * 61
    assert gh.slept[61] == pytest.approx(61 / 60)
    assert gh.slept[-1] == pytest.approx(9.8, abs=0.2)


def test_a_call_that_hangs_at_the_deadline_is_killed_there(gh):
    """The calls hang from about 82 s on. Mutation: drop `gh_deadline`."""
    gh.answers[JOBS] = [RUNNING] * 81 + [("hang", "", "")]
    gh.assert_stopped("ended", "the plan cells have not all ended within 120 s")
    assert gh.now - 1000 == pytest.approx(120)


BAD_READS = {
    "failed-call": E502,
    "failed-call-with-a-whole-list": ("fail", uploads(*UPLOADS)[1], "gh: HTTP 502"),
    "timed-out-call": ("hang", "", ""),
    "no-status-line": ("ok", uploads(*UPLOADS)[1].partition("\n")[2], ""),
    "another-status": ("ok", uploads(*UPLOADS)[1].replace("200 OK", "202 Accepted"), ""),
    "not-json": ("ok", raw("200 OK", "<html>", 'W/"bad"'), ""),
    "not-an-object": ("ok", raw("200 OK", "[]", 'W/"bad"'), ""),
    "no-rows": ("ok", raw("200 OK", '{"total_count": 0}', 'W/"bad"'), ""),
    "row-not-an-object": ok("artifacts", ["x"], etag='W/"bad"'),
    "row-without-a-name": ok("artifacts", [{"id": 1}], etag='W/"bad"'),
    "count-too-high": uploads(*UPLOADS, total=3, etag='W/"bad"'),
    "count-too-low": uploads(*UPLOADS, total=1, etag='W/"bad"'),
    "count-not-a-number": uploads(UPLOADS[0], total=True, etag='W/"bad"'),
    "304-before-any-list": unchanged(),
}


@pytest.mark.parametrize("bad", BAD_READS.values(), ids=BAD_READS.keys())
def test_four_failed_reads_go_on_and_five_stop(gh, bad):
    """Mutations: accept the answer the id names; `MAX_ERRORS` 4 or 6; count the failed reads in
    total rather than in a row."""
    gh.answers[ARTIFACTS] = [bad] * 4 + [uploads(UPLOADS[0])] + [bad] * 4 + [uploads(*UPLOADS)]
    assert gh.go("uploaded") == 0
    assert len(gh.asked(ARTIFACTS)) == 10
    gh.calls.clear()
    gh.answers[ARTIFACTS] = [bad] * 5 + [uploads(*UPLOADS)]
    assert gh.go("uploaded") == 3
    assert gh.err.startswith("::notice::the run's artifacts could not be read 5 times in a row: ")
    assert len(gh.err.splitlines()) == 1
    assert len(gh.asked(ARTIFACTS)) == 5


@pytest.mark.parametrize(
    "bad", [{"status": None}, {"run_attempt": "1"}, {"run_attempt": True}, {"name": None}]
)
def test_a_malformed_job_row_fails_the_read(gh, bad):
    """Mutations: check the rows' names only; accept a bool as an int."""
    gh.answers[JOBS] = [jobs(job(APP), {**job(DNS), **bad})]
    gh.assert_stopped(
        "ended",
        "the run's jobs could not be read 5 times in a row: HTTP 200 with no complete list",
    )


def test_the_stop_names_the_last_failure_on_one_line(gh):
    """gh's stderr is a second line of the failure. Mutation: drop `one_line`."""
    gh.answers[ARTIFACTS] = [E502]
    gh.assert_stopped(
        "uploaded", f"the run's artifacts could not be read 5 times in a row: {E502_TEXT}"
    )


def test_each_list_counts_its_own_failures(gh):
    """The artifacts fail four times, the jobs once among them. Mutation: share the count."""
    gh.answers[ARTIFACTS] = [E502] * 4 + [uploads(*UPLOADS)]
    gh.answers[JOBS] = [E502, RUNNING]
    assert gh.go("uploaded") == 0


def test_a_304_repeats_the_last_rows_and_ends_a_row_of_failures(gh):
    """After the first read, which misses one job, no answer carries a list. Mutations: return no
    rows on a 304; keep the error count; count no 304."""
    gh.answers[JOBS] = [jobs(job(APP)), *([E502] * 4), unchanged(), *([E502] * 4), unchanged()]
    gh.assert_stopped("ended", f"{DNS} has not started after 45 s")
    assert gh.out == "artifacts: 0 reads, 0 unchanged (304)\njobs: 47 reads, 38 unchanged (304)\n"


def test_each_list_sends_back_its_own_last_etag(gh):
    """The malformed 200 carries an ETag of its own. Mutations: drop the header; take the ETag of
    a malformed answer."""
    gh.answers[ARTIFACTS] = [
        uploads(etag='W/"a1"'),
        uploads(UPLOADS[0], total=7, etag='W/"bad"'),
        unchanged(),
        uploads(UPLOADS[0], etag='W/"a2"'),
        unchanged(),
        uploads(*UPLOADS),
    ]
    gh.answers[JOBS] = [jobs(job(APP, "in_progress", None), etag='W/"j1"')]
    assert gh.go("uploaded") == 0

    def argv(path, etag=None):
        sent = ["-H", f"If-None-Match: {etag}"] if etag else []
        return ["gh", "api", "-i", path, *sent, "-H", "X-GitHub-Api-Version: 2026-03-10"]

    assert [call["args"] for call in gh.asked(ARTIFACTS)] == [
        argv(ARTIFACTS),
        argv(ARTIFACTS, 'W/"a1"'),
        argv(ARTIFACTS, 'W/"a1"'),
        argv(ARTIFACTS, 'W/"a1"'),
        argv(ARTIFACTS, 'W/"a2"'),
        argv(ARTIFACTS, 'W/"a2"'),
    ]
    assert [call["args"] for call in gh.asked(JOBS)] == [argv(JOBS), argv(JOBS, 'W/"j1"')]


def test_a_malformed_answer_does_not_replace_the_rows(gh):
    """Only the malformed answer shows both jobs ended. Mutation: keep its rows."""
    gh.answers[JOBS] = [RUNNING, jobs(job(APP), job(DNS), total=3), unchanged()]
    gh.assert_stopped("ended", "the plan cells have not all ended within 120 s")


@pytest.mark.parametrize(
    "answer",
    [
        pytest.param(lambda left: jobs(job(APP), job(DNS), left=left), id="200"),
        pytest.param(lambda left: unchanged(left=left), id="304"),
        pytest.param(
            lambda left: ("fail", raw("403 Forbidden", "{}", left=left), "gh: HTTP 403"), id="403"
        ),
    ],
)
def test_an_answer_leaving_too_few_requests_stops_the_wait(gh, answer):
    """Mutations: drop the rule; read it after the 304 has returned; `REQUEST_FLOOR = 501`."""
    gh.answers[JOBS] = [RUNNING, answer(499)]
    gh.assert_stopped("ended", "only 499 API requests are left in this hour")
    assert len(gh.calls) == 2
    gh.answers[JOBS] = [RUNNING, answer(500), ENDED]
    assert gh.go("ended") == 0


def test_a_reason_cannot_start_a_workflow_command(gh):
    """The artifact's name comes from a job. Mutation: print the reason unescaped."""
    gh.answers[ARTIFACTS] = [uploads("cell-error.x\n::error::y%0A")]
    gh.assert_stopped("uploaded", "a plan cell failed: cell-error.x | ::error::y%250A")


def summary(directory, env, stack):
    directory.mkdir(parents=True, exist_ok=True)
    cell = {"stack": stack, "environment": env, "changed": True}
    (directory / "cell.json").write_text(json.dumps(cell), encoding="utf-8")


@pytest.fixture
def download(gh, monkeypatch, tmp_path):
    """`cells-1` in the working directory, holding both planned cells' summaries."""
    monkeypatch.chdir(tmp_path)
    source = tmp_path / "cells-1"
    summary(source / UPLOADS[0], "dev-eu", "stacks/app")
    summary(source / UPLOADS[1], "dev-us", "stacks/dns")
    return source


def tree(root):
    return sorted(p.relative_to(root).as_posix() for p in root.rglob("*"))


def assert_refused(gh, tmp_path, reason):
    before = tree(tmp_path)
    assert gh.go("accept", "cells-1", "cells") == 3
    assert gh.err == f"::notice::{reason}\n"
    assert tree(tmp_path) == before


def test_accept_renames_a_complete_download_without_a_request(gh, download, tmp_path, monkeypatch):
    """Mutation: check the waits' environment for `accept` too."""
    for key in ("GH_TOKEN", "GITHUB_REPOSITORY", "GITHUB_RUN_ID"):
        monkeypatch.delenv(key)
    before = tree(download)
    assert gh.go("accept", "cells-1", "cells") == 0
    assert not download.exists()
    assert tree(tmp_path / "cells") == before
    assert gh.calls == []


def test_accept_takes_the_flat_layout_of_a_single_cell(gh, monkeypatch, tmp_path):
    """`download-artifact` drops the artifact's directory when one matches. Mutation: look for
    `cell.json` one level down only."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("SHIPMATE_CELLS", json.dumps(CELLS[:1]))
    summary(tmp_path / "cells-1", "dev-eu", "stacks/app")
    assert gh.go("accept", "cells-1", "cells") == 0
    assert tree(tmp_path / "cells") == ["cell.json"]


def test_accept_refuses_a_doubled_summary_with_the_right_total(gh, download, tmp_path):
    """Mutations: compare counts; rename before comparing."""
    summary(download / UPLOADS[1], "dev-eu", "stacks/app")
    assert_refused(gh, tmp_path, "cells-1 holds 2 cell summaries, not the 2 planned, each once")


def test_accept_refuses_a_doubled_summary_beside_all_planned(gh, download, tmp_path):
    """Mutation: compare sets."""
    summary(download / "again", "dev-eu", "stacks/app")
    assert_refused(gh, tmp_path, "cells-1 holds 3 cell summaries, not the 2 planned, each once")


def test_accept_refuses_a_short_download(gh, download, tmp_path):
    """Mutation: accept a part of the plan."""
    (download / UPLOADS[1] / "cell.json").unlink()
    assert_refused(gh, tmp_path, "cells-1 holds 1 cell summaries, not the 2 planned, each once")


def test_accept_refuses_a_missing_download(gh, monkeypatch, tmp_path):
    """Mutation: accept a part of the plan."""
    monkeypatch.chdir(tmp_path)
    assert_refused(gh, tmp_path, "cells-1 holds 0 cell summaries, not the 2 planned, each once")


@pytest.mark.parametrize(
    "content",
    [
        b"{",
        b"null",
        b"[]",
        b'{"stack": "stacks/app"}',
        b'{"stack": 1, "environment": "dev-eu", "changed": true}',
        b"[" * 200_000,
        b"\xff",
        None,
    ],
    ids=["cut", "null", "list", "keys", "type", "deep", "bytes", "directory"],
)
def test_accept_refuses_a_malformed_summary(gh, download, tmp_path, content):
    """Mutations: catch only `SystemExit`; drop `OSError` or `RecursionError`."""
    path = download / UPLOADS[0] / "cell.json"
    path.unlink()
    if content is None:
        path.mkdir()
    else:
        path.write_bytes(content)
    before = tree(tmp_path)
    assert gh.go("accept", "cells-1", "cells") == 3
    assert gh.err.startswith("::notice::a cell summary under cells-1 cannot be read: ")
    assert len(gh.err.splitlines()) == 1
    assert tree(tmp_path) == before


@pytest.mark.parametrize("empty", [True, False])
def test_accept_refuses_an_existing_target(gh, download, tmp_path, empty):
    """`os.rename` replaces an empty directory. Mutation: drop the check."""
    (tmp_path / "cells").mkdir()
    if not empty:
        summary(tmp_path / "cells", "dev-eu", "stacks/app")
    assert_refused(gh, tmp_path, "cells already exists")


@pytest.mark.parametrize(
    "argv",
    [(), ("other",), ("uploaded", "x"), ("accept",), ("accept", "a"), ("accept", "a", "b", "c")],
)
def test_another_command_line_exits_1(gh, argv):
    """Mutation: drop the usage check."""
    assert gh.go(*argv) == 1
    assert gh.err == "::error::usage: wait-cells uploaded | ended | accept <from> <to>\n"
    assert gh.calls == []


@pytest.mark.parametrize("cells", ["", "x", "{}", "[]", '[{"stack": "a"}]'])
@pytest.mark.parametrize("argv", [("uploaded",), ("ended",), ("accept", "a", "b")])
def test_a_plan_without_cells_exits_1(gh, monkeypatch, argv, cells):
    """An empty list would end every wait at once. Mutation: refuse only None."""
    monkeypatch.setenv("SHIPMATE_CELLS", cells)
    assert gh.go(*argv) == 1
    assert gh.err == "::error::SHIPMATE_CELLS must be a non-empty JSON list of planned cells\n"
    assert gh.calls == []


@pytest.mark.parametrize(
    ("key", "value", "named"),
    [
        ("GH_TOKEN", "", "GH_TOKEN"),
        ("GITHUB_REPOSITORY", "", "GITHUB_REPOSITORY"),
        ("GITHUB_RUN_ID", "", "a numeric GITHUB_RUN_ID"),
        ("GITHUB_RUN_ID", "1/x", "a numeric GITHUB_RUN_ID"),
    ],
)
def test_a_bad_environment_exits_1(gh, monkeypatch, key, value, named):
    """Mutations: drop `unset` from the check; drop `is_run_id` from it."""
    monkeypatch.setenv(key, value)
    assert gh.go("ended") == 1
    assert gh.err == f"::error::wait-cells needs {named}\n"
    assert gh.calls == []


@bash_only
def test_the_process_exits_3_on_a_stop(tmp_path):
    """The script as a step runs it, with a `gh` that lists a failed job. Mutation: return
    `STOPPED` instead of raising it."""
    answer = tmp_path / "answer"
    answer.write_bytes(jobs(job(APP, conclusion="failure"))[1].encode())
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    write_stub(bin_dir, "gh", f'cat "{answer.as_posix()}"\n')
    env = {
        **os.environ,
        "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
        "GH_TOKEN": "token",
        "GITHUB_REPOSITORY": "acme/demo",
        "GITHUB_RUN_ID": "123",
        "SHIPMATE_CELLS": json.dumps(CELLS),
    }
    script = pathlib.Path(ENGINE, "scripts", "wait-cells")
    proc = subprocess.run(
        [sys.executable, str(script), "ended"], env=env, capture_output=True, text=True, timeout=20
    )
    assert (proc.returncode, proc.stderr) == (3, f"::notice::{APP} did not end with success\n")
