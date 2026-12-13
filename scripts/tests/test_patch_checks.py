import io
import json
from typing import Any

import _shipmate
import pytest
from _loader import load_script

pc = load_script("patch-checks")

_REPO = "acme/demo"
_BAD_GATEWAY = "gh: Bad Gateway (HTTP 502)"
_SUCCESS = {"status": "completed", "conclusion": "success"}
_PLAN_TITLE = "+1 ~0 -0"
_SUMMARY = "```diff\n+ a\n```"


def _argv(cid):
    return ["gh", "api", "-X", "PATCH", f"repos/{_REPO}/check-runs/{cid}", "--input", "-"]


def _check(record_title=_PLAN_TITLE, title=_PLAN_TITLE):
    record = {"plan_run": "1"} if record_title is None else {"plan_run": "1", "title": record_title}
    return {
        "status": "queued",
        "external_id": json.dumps(record),
        "output": {"title": title, "summary": _SUMMARY},
    }


@pytest.fixture
def calls(monkeypatch):
    """`patch-checks` in this process with every retry sleep skipped, on attempt 1 of a
    pre-merge run with no pull request read. Returns `(recorded, fail, reads)`: `recorded` holds
    each PATCH's `(args, stdin)`, `fail` maps an id to the stderr its PATCH fails with, and
    `reads` maps a GET path to its JSON (a string is the stderr the GET fails with, bytes the
    raw text it answers), each GET appended to `reads["calls"]`. A PATCH updates the check
    stored at its path, so a later GET sees it."""
    monkeypatch.setenv("GITHUB_REPOSITORY", _REPO)
    monkeypatch.setenv("GITHUB_RUN_ATTEMPT", "1")
    monkeypatch.delenv("SHIPMATE_DEPLOY", raising=False)
    monkeypatch.delenv("SHIPMATE_PR_NUMBER", raising=False)
    monkeypatch.delenv("SHIPMATE_REPAIR", raising=False)
    monkeypatch.delenv("SHIPMATE_SOFT_WRITE", raising=False)
    monkeypatch.setattr(_shipmate, "_sleep", lambda _s: None)
    recorded = []
    fail = {}
    reads: dict[str, Any] = {"calls": []}

    def run(args, secrets=(), stdin=None):
        if args[:2] == ["gh", "api"] and len(args) == 3:
            reads["calls"].append(args[2])
            value = reads[args[2]]
            if isinstance(value, str):
                raise SystemExit(f"command failed (1): {' '.join(args)}\n{value}")
            if isinstance(value, bytes):
                return value.decode()
            return json.dumps(value)
        recorded.append((args, stdin))
        cid = args[4].rsplit("/", 1)[1]
        if cid in fail:
            raise SystemExit(f"command failed (1): {' '.join(args)}\n{fail[cid]}")
        stored = reads.get(args[4])
        if isinstance(stored, dict):
            assert stdin is not None
            body = json.loads(stdin)
            reads[args[4]] = {**stored, **body}
        return "{}"

    monkeypatch.setattr(pc, "run", run)
    return recorded, fail, reads


def _main(monkeypatch, entries):
    lines = "".join(json.dumps(e) + "\n" if isinstance(e, dict) else f"{e}\n" for e in entries)
    monkeypatch.setattr(pc.sys, "stdin", io.StringIO(lines))
    pc.main()


def _entry(cid, body=None, **extra):
    return {"id": cid, "body": body or _SUCCESS, **extra}


def test_each_entry_is_patched_with_its_body_on_stdin(monkeypatch, capsys, calls):
    """Blank lines are skipped, and an entry with no `title` reads nothing. Mutations: write the
    body to a temp file and pass `--input <path>` -> the args no longer end `--input -` and
    `stdin` is None; GET every check -> `reads["calls"]` is not empty."""
    recorded, _, reads = calls
    flip = {"status": "in_progress", "details_url": "https://example.test/run"}
    _main(monkeypatch, [_entry(7, flip), "", _entry(9)])
    assert [a for a, _ in recorded] == [_argv("7"), _argv("9")]
    assert [json.loads(s) for _, s in recorded] == [flip, _SUCCESS]
    assert reads["calls"] == []
    assert capsys.readouterr() == ("7\n9\n", "")


def test_a_title_writes_it_with_the_current_summary(monkeypatch, calls):
    """Mutations: send `output` without reading the check -> no GET and no summary; take the
    title from the check as read instead of the entry -> the plan title."""
    recorded, _, reads = calls
    reads[f"repos/{_REPO}/check-runs/4"] = _check()
    _main(monkeypatch, [_entry(4, {"status": "queued"}, title="Failed: boom")])
    assert reads["calls"] == [f"repos/{_REPO}/check-runs/4"]
    assert [json.loads(s) for _, s in recorded] == [
        {"status": "queued", "output": {"title": "Failed: boom", "summary": _SUMMARY}}
    ]


def test_fail_then_success_ends_with_the_record_title_and_the_same_summary(monkeypatch, calls):
    """A re-applied cell loses its `Failed:` title. Mutations: a null `title` keeps the check's
    current title -> it ends `Failed: boom`; drop `output` from success -> the same."""
    recorded, _, reads = calls
    path = f"repos/{_REPO}/check-runs/4"
    reads[path] = _check()
    _main(monkeypatch, [_entry(4, {"status": "queued"}, title="Failed: boom")])
    assert reads[path]["output"]["title"] == "Failed: boom"
    _main(monkeypatch, [_entry(4, title=None)])
    assert reads[path]["status"] == "completed"
    assert reads[path]["conclusion"] == "success"
    assert reads[path]["output"] == {"title": _PLAN_TITLE, "summary": _SUMMARY}


def test_a_missing_record_title_sends_no_output(monkeypatch, calls):
    """A check created before the record carried a title keeps its own. Mutation: fall back to
    the check's current title -> `output` is sent."""
    recorded, _, reads = calls
    reads[f"repos/{_REPO}/check-runs/4"] = _check(record_title=None, title="Failed: boom")
    _main(monkeypatch, [_entry(4, title=None)])
    assert [json.loads(s) for _, s in recorded] == [_SUCCESS]


def test_a_failed_check_read_writes_nothing(monkeypatch, calls):
    """Mutation: treat a failed GET as a missing summary -> the PATCH is sent."""
    recorded, _, reads = calls
    reads[f"repos/{_REPO}/check-runs/4"] = "gh: Not Found (HTTP 404)"
    with pytest.raises(SystemExit):
        _main(monkeypatch, [_entry(4, title="Not run")])
    assert recorded == []


@pytest.mark.parametrize("deploy", [None, "false"])
def test_a_pre_merge_re_run_writes_only_its_successes(monkeypatch, calls, capsys, deploy):
    """A re-run of a completion job can complete a cell an earlier listing missed, but never
    reopens a check, and reads no pull request. Mutations: drop the attempt check -> 2 is
    written; return before any write on a re-run -> 1 is not written."""
    recorded, _, reads = calls
    monkeypatch.setenv("GITHUB_RUN_ATTEMPT", "2")
    monkeypatch.setenv("SHIPMATE_PR_NUMBER", "31")
    if deploy is not None:
        monkeypatch.setenv("SHIPMATE_DEPLOY", deploy)
    reads[f"repos/{_REPO}/check-runs/2"] = _check()
    _main(monkeypatch, [_entry(1), _entry(2, {"status": "queued"}, title="Not run")])
    assert ([a for a, _ in recorded], reads["calls"]) == ([_argv("1")], [])
    assert capsys.readouterr() == (
        "1\n",
        "::notice::run attempt 2 of a pre-merge apply writes only its successes and held checks\n",
    )


_HELD = {"status": "in_progress", "details_url": "https://github.com/acme/demo/actions/runs/7"}
_HELD_OUTPUT = {**_HELD, "output": {"title": "State not saved", "summary": _SUMMARY}}


def _held(cid, **extra):
    return _entry(cid, _HELD, title="State not saved", **extra)


def test_a_pre_merge_re_run_writes_its_held_checks(monkeypatch, calls):
    """A held check names a state loss; a re-run keeps it. Only the `held` key marks it, not the
    body. Mutations: filter held entries through `_succeeds` -> 3 is not written; match held
    entries by body or title -> 4 is written."""
    recorded, _, reads = calls
    monkeypatch.setenv("GITHUB_RUN_ATTEMPT", "2")
    reads[f"repos/{_REPO}/check-runs/3"] = _check()
    _main(monkeypatch, [_entry(1), _held(3, held=True), _held(4)])
    assert [a for a, _ in recorded] == [_argv("1"), _argv("3")]
    assert json.loads(recorded[1][1]) == _HELD_OUTPUT


def test_a_merged_pull_request_gets_its_held_writes(monkeypatch, calls):
    """The merge deploy must refuse over a held check, and the result comment reads its title.
    Mutation: drop the held exception in the merged branch -> 3 is not written."""
    recorded, _, reads = calls
    monkeypatch.setenv("SHIPMATE_PR_NUMBER", "31")
    reads[f"repos/{_REPO}/pulls/31"] = _pr(True)
    reads[f"repos/{_REPO}/check-runs/3"] = _check()
    _main(monkeypatch, [_entry(1), _held(3, held=True)])
    assert [a for a, _ in recorded] == [_argv("1"), _argv("3")]
    assert json.loads(recorded[1][1]) == _HELD_OUTPUT


def test_a_held_entry_never_reopens_a_completed_check(monkeypatch, calls, capsys):
    """Mutation: exempt held entries from the completed-check skip -> 4 is written."""
    recorded, _, reads = calls
    reads[f"repos/{_REPO}/check-runs/4"] = {**_check(), "status": "completed"}
    _main(monkeypatch, [_held(4, held=True)])
    assert recorded == []
    assert capsys.readouterr() == (
        "",
        "::notice::apply check 4 is already completed; left as it is\n",
    )


def test_a_completed_check_is_never_reopened(monkeypatch, calls, capsys):
    """Another writer, such as a merge deploy after a gate-bypassing merge, completed it.
    Mutation: drop the completed check -> 4 is written `queued`."""
    recorded, _, reads = calls
    reads[f"repos/{_REPO}/check-runs/4"] = {**_check(), "status": "completed"}
    reads[f"repos/{_REPO}/check-runs/5"] = _check()
    _main(
        monkeypatch,
        [
            _entry(4, {"status": "queued"}, title="Not run"),
            _entry(5, {"status": "queued"}, title="Not run"),
        ],
    )
    assert [a for a, _ in recorded] == [_argv("5")]
    assert capsys.readouterr() == (
        "5\n",
        "::notice::apply check 4 is already completed; left as it is\n",
    )


def test_a_success_rewrites_a_completed_check(monkeypatch, calls):
    """`complete` repeats a completion job's success write. Mutation: skip every write over a
    completed check -> nothing is written."""
    recorded, _, reads = calls
    reads[f"repos/{_REPO}/check-runs/4"] = {**_check(), "status": "completed"}
    _main(monkeypatch, [_entry(4, title=None)])
    assert [a for a, _ in recorded] == [_argv("4")]


@pytest.mark.parametrize("value", ["", "True", "1"])
def test_a_deploy_flag_that_is_not_true_or_false_refuses_before_a_read(monkeypatch, calls, value):
    """Mutation: compare `SHIPMATE_DEPLOY.lower() != "true"` -> each value runs as pre-merge."""
    recorded, _, reads = calls
    monkeypatch.setenv("SHIPMATE_DEPLOY", value)
    with pytest.raises(SystemExit) as exc:
        _main(monkeypatch, [_entry(1)])
    assert exc.value.code == f"::error::SHIPMATE_DEPLOY must be true or false (got: {value!r})"
    assert (recorded, reads["calls"]) == ([], [])


def test_a_merge_deploy_re_run_still_writes(monkeypatch, calls):
    """Mutation: apply the attempt check to the deploy too -> nothing is written."""
    recorded, _, _ = calls
    monkeypatch.setenv("GITHUB_RUN_ATTEMPT", "2")
    monkeypatch.setenv("SHIPMATE_DEPLOY", "true")
    monkeypatch.setenv("SHIPMATE_PR_NUMBER", "31")
    _main(monkeypatch, [_entry(1)])
    assert [a for a, _ in recorded] == [_argv("1")]


def _pr(merged, state="closed"):
    return {"number": 31, "state": state, "merged": merged}


def _pr_case(monkeypatch, calls, pr):
    recorded, _, reads = calls
    monkeypatch.setenv("SHIPMATE_PR_NUMBER", "31")
    reads[f"repos/{_REPO}/pulls/31"] = pr
    reads[f"repos/{_REPO}/check-runs/2"] = _check()
    _main(monkeypatch, [_entry(1), _entry(2, {"status": "queued"}, title="Not run")])
    return [a for a, _ in recorded], reads["calls"]


def test_a_merged_pull_request_gets_only_its_success_writes(monkeypatch, calls):
    """The merge deploy owns the rest. Mutation: skip the pull request read -> 2 is written."""
    patched, gets = _pr_case(monkeypatch, calls, _pr(True))
    assert (patched, gets) == ([_argv("1")], [f"repos/{_REPO}/pulls/31"])


@pytest.mark.parametrize("pr", [_pr(False), _pr(False, "open")], ids=["closed", "open"])
def test_an_unmerged_pull_request_gets_every_write(monkeypatch, calls, pr):
    """Mutation: drop success writes when the pull request is not open -> 2 is missing."""
    patched, gets = _pr_case(monkeypatch, calls, pr)
    assert patched == [_argv("1"), _argv("2")]
    assert gets == [f"repos/{_REPO}/pulls/31", f"repos/{_REPO}/check-runs/2"]


def test_a_failed_pull_request_read_writes_nothing_and_fails(monkeypatch, calls):
    """Mutation: treat a failed read as not merged -> both are written."""
    recorded, _, reads = calls
    monkeypatch.setenv("SHIPMATE_PR_NUMBER", "31")
    reads[f"repos/{_REPO}/pulls/31"] = "gh: Not Found (HTTP 404)"
    with pytest.raises(SystemExit) as exc:
        _main(monkeypatch, [_entry(1)])
    assert exc.value.code == (
        "::error::command failed (1): gh api repos/acme/demo/pulls/31\ngh: Not Found (HTTP 404)"
    )
    assert recorded == []


def test_a_deploy_never_reads_the_pull_request(monkeypatch, calls):
    """Mutation: read the pull request whatever `SHIPMATE_DEPLOY` says -> a GET is made."""
    recorded, _, reads = calls
    monkeypatch.setenv("SHIPMATE_DEPLOY", "true")
    monkeypatch.setenv("SHIPMATE_PR_NUMBER", "31")
    _main(monkeypatch, [_entry(1)])
    assert reads["calls"] == []
    assert [a for a, _ in recorded] == [_argv("1")]


def test_an_exhausted_write_fails(monkeypatch, capsys, calls):
    """Mutations: degrade like a warning -> `main` returns instead of raising; restore "after
    retries" to the message -> it differs."""
    _, fail, _ = calls
    fail["1"] = _BAD_GATEWAY
    with pytest.raises(SystemExit) as exc:
        _main(monkeypatch, [_entry(1), _entry(2)])
    assert exc.value.code == (
        "::error::failed to write apply check 1\n"
        "command failed (1): gh api -X PATCH repos/acme/demo/check-runs/1 --input -\n"
        "gh: Bad Gateway (HTTP 502)"
    )


def test_a_permanent_failure_is_not_retried(monkeypatch, calls):
    """Mutation: retry every failure (catch any `SystemExit` in the loop and call again) -> three
    calls."""
    recorded, fail, _ = calls
    fail["1"] = "gh: Validation Failed (HTTP 422)"
    with pytest.raises(SystemExit):
        _main(monkeypatch, [_entry(1)])
    assert len(recorded) == 1


def test_stdout_holds_only_the_ids_acknowledged_before_a_failure(monkeypatch, capsys, calls):
    """Mutation: print every input id up front -> stdout holds ids 1, 2 and 3."""
    _, fail, _ = calls
    fail["2"] = _BAD_GATEWAY
    with pytest.raises(SystemExit):
        _main(monkeypatch, [_entry(1), _entry(2), _entry(3)])
    assert capsys.readouterr().out == "1\n"


#: Not captured: gh's `gh: <message> (HTTP <code>)` form around the probed API message.
_SECONDARY = "gh: You have exceeded a secondary rate limit. (HTTP 403)"


def test_a_secondary_rate_limit_waits_60_s_and_completes(monkeypatch, capsys, calls):
    """Mutation: PATCH through `retried` instead of `write_retried` -> the 403 fails the loop."""
    recorded, fail, _ = calls
    slept = []
    fail["1"] = _SECONDARY

    def clear(_delay):
        slept.append(_delay)
        fail.pop("1")

    monkeypatch.setattr(_shipmate, "_sleep", clear)
    _main(monkeypatch, [_entry(1), _entry(2)])
    assert ([a for a, _ in recorded], slept) == ([_argv("1"), _argv("1"), _argv("2")], [60])
    assert capsys.readouterr().out == "1\n2\n"


def test_a_rate_limited_read_waits_60_s_and_writes(monkeypatch, capsys, calls):
    """The summary read sits between writes, so it draws the same limit. Mutation: read through
    `gh_json` (transient retries only) instead of `write_retried` -> the 403 fails the loop."""
    recorded, _, reads = calls
    path = f"repos/{_REPO}/check-runs/4"
    reads[path] = _SECONDARY
    slept = []

    def clear(_delay):
        slept.append(_delay)
        reads[path] = _check()

    monkeypatch.setattr(_shipmate, "_sleep", clear)
    _main(monkeypatch, [_entry(4, {"status": "queued"}, title="Not run")])
    assert (reads["calls"], slept) == ([path, path], [60])
    assert [json.loads(s) for _, s in recorded] == [
        {"status": "queued", "output": {"title": "Not run", "summary": _SUMMARY}}
    ]


def test_a_malformed_pr_number_refuses_before_any_read_or_write(monkeypatch, calls):
    """Mutation: read `pulls/{os.environ['SHIPMATE_PR_NUMBER']}` in `_merged` instead of
    `env_pr_number()` -- red (the pull request is read)."""
    recorded, _, reads = calls
    monkeypatch.setenv("SHIPMATE_PR_NUMBER", "012")
    with pytest.raises(SystemExit) as exc:
        _main(monkeypatch, [_entry(1)])
    assert exc.value.code == (
        "::error::SHIPMATE_PR_NUMBER must be a pull request number (got: '012')"
    )
    assert (recorded, reads["calls"]) == ([], [])


def test_a_re_run_skips_the_pr_number_check(monkeypatch, calls, capsys):
    """Mutation: check the number in `write` before the attempt test (`pr = env_pr_number() if
    os.environ.get("SHIPMATE_PR_NUMBER") else ""`) -- red (the re-run refuses)."""
    recorded, _, reads = calls
    monkeypatch.setenv("GITHUB_RUN_ATTEMPT", "2")
    monkeypatch.setenv("SHIPMATE_PR_NUMBER", "012")
    reads[f"repos/{_REPO}/check-runs/2"] = _check()
    _main(monkeypatch, [_entry(1), _entry(2, {"status": "queued"}, title="Not run")])
    assert ([(a, json.loads(s)) for a, s in recorded], reads["calls"]) == (
        [(_argv("1"), _SUCCESS)],
        [],
    )
    assert capsys.readouterr() == (
        "1\n",
        "::notice::run attempt 2 of a pre-merge apply writes only its successes and held checks\n",
    )


def test_a_deploy_skips_the_pr_number_check(monkeypatch, calls, capsys):
    """Mutation: check the number in `write` before `deploy_mode()` -- red (the deploy
    refuses)."""
    recorded, _, reads = calls
    monkeypatch.setenv("SHIPMATE_DEPLOY", "true")
    monkeypatch.setenv("SHIPMATE_PR_NUMBER", "012")
    _main(monkeypatch, [_entry(1)])
    assert ([(a, json.loads(s)) for a, s in recorded], reads["calls"]) == (
        [(_argv("1"), _SUCCESS)],
        [],
    )
    assert capsys.readouterr() == ("1\n", "")


_SERVER = "https://github.com"
_RUN_URL = f"{_SERVER}/{_REPO}/actions/runs/77"
_OTHER_URL = f"{_SERVER}/{_REPO}/actions/runs/76"
_INVALID = "gh: Validation Failed (HTTP 422)"


def _path(cid):
    return f"repos/{_REPO}/check-runs/{cid}"


def _open(url=_RUN_URL, status="in_progress"):
    """A check as read: `in_progress` under this run's page unless told otherwise."""
    return {**_check(), "status": status, "details_url": url}


def _patched(recorded):
    return [a[4].rsplit("/", 1)[1] for a, _ in recorded]


_JOB_URL = f"{_RUN_URL}/job/5"


def _left(*cids):
    return "::notice::apply checks not in progress under this run, left as they are: " + ", ".join(
        map(str, cids)
    )


def _maybe(*cids):
    return (
        "::notice::apply checks that may already be written (a write failed, then a re-read "
        "found the check no longer in progress under this run): " + ", ".join(map(str, cids))
    )


def _retry(cid):
    return f"::notice::command failed (1): {_patch_call(cid)}%0A{_BAD_GATEWAY}"


def _failed(cid, call, cause):
    return f"::error::failed to write apply check {cid}%0Acommand failed (1): {call}%0A{cause}"


def _patch_call(cid):
    return f"gh api -X PATCH {_path(cid)} --input -"


@pytest.fixture
def repair(monkeypatch, calls):
    """`calls` in repair mode, this run's page `_RUN_URL`."""
    monkeypatch.setenv("SHIPMATE_REPAIR", "true")
    monkeypatch.setenv("GITHUB_SERVER_URL", _SERVER)
    monkeypatch.setenv("GITHUB_RUN_ID", "77")
    return calls


def test_repair_writes_only_checks_in_progress_under_this_run(monkeypatch, capsys, repair):
    """1 is completed under this run's page, 2 is `in_progress` under another run's, 3 is
    `in_progress` under this run's. An untitled entry still reads its check, once. Mutations:
    drop the `in_progress` test -> 1 is written; drop the owner comparison -> 2 is written; skip
    every entry -> 3 is not written; read only titled entries -> 1 and 2 are written unread;
    print a notice per check -> two notice lines."""
    recorded, _, reads = repair
    reads[_path(1)] = _open(status="completed")
    reads[_path(2)] = _open(_OTHER_URL)
    reads[_path(3)] = _open()
    _main(monkeypatch, [_entry(1), _entry(2), _entry(3, title=None)])
    assert reads["calls"] == [_path(1), _path(2), _path(3)]
    assert _patched(recorded) == ["3"]
    assert json.loads(recorded[0][1]) == {
        **_SUCCESS,
        "output": {"title": _PLAN_TITLE, "summary": _SUMMARY},
    }
    assert capsys.readouterr() == ("3\n", f"{_left(1, 2)}\n")


def test_repair_writes_every_kind_of_entry(monkeypatch, repair):
    """A red cell's check is `in_progress` under this run since its release. Mutation: restrict
    repair mode to `success` entries -> neither is written."""
    recorded, _, reads = repair
    reads[_path(1)] = _open()
    reads[_path(2)] = _open()
    _main(monkeypatch, [_entry(1, {"status": "queued"}, title="Failed: boom"), _held(2, held=True)])
    assert _patched(recorded) == ["1", "2"]


def test_repair_continues_past_a_failed_write_and_fails_at_the_end(monkeypatch, capsys, repair):
    """Mutation: re-raise at the first failure -> 2 and 3 are not written."""
    recorded, fail, reads = repair
    for cid in (1, 2, 3):
        reads[_path(cid)] = _open()
    fail["1"] = _INVALID
    with pytest.raises(SystemExit) as exc:
        _main(monkeypatch, [_entry(1), _entry(2), _entry(3)])
    assert exc.value.code == "::error::failed to write apply checks 1"
    assert _patched(recorded) == ["1", "2", "3"]
    assert capsys.readouterr() == ("2\n3\n", _failed(1, _patch_call(1), _INVALID) + "\n")


def test_repair_exits_1_at_the_command_line(monkeypatch, capsys, repair):
    """Mutation: return after the loop without raising -> exit 0."""
    _, fail, reads = repair
    reads[_path(1)] = _open()
    fail["1"] = _INVALID
    monkeypatch.setattr(pc.sys, "argv", ["patch-checks"])
    monkeypatch.setattr(pc.sys, "stdin", io.StringIO(json.dumps(_entry(1)) + "\n"))
    with pytest.raises(SystemExit) as exc:
        _shipmate.run_annotated(pc.main, usage="patch-checks")
    assert exc.value.code == 1
    assert capsys.readouterr().err.splitlines()[-1] == "::error::failed to write apply checks 1"


def test_repair_counts_a_failed_read_as_a_failed_id(monkeypatch, capsys, repair):
    """Mutation: treat a failed read as "not open, skip" -> no failure is raised."""
    recorded, _, reads = repair
    reads[_path(1)] = _open()
    reads[_path(2)] = "gh: Not Found (HTTP 404)"
    reads[_path(3)] = _open()
    with pytest.raises(SystemExit) as exc:
        _main(monkeypatch, [_entry(1), _entry(2), _entry(3)])
    assert exc.value.code == "::error::failed to write apply checks 2"
    assert _patched(recorded) == ["1", "3"]
    assert capsys.readouterr() == (
        "1\n3\n",
        _failed(2, f"gh api {_path(2)}", "gh: Not Found (HTTP 404)") + "\n",
    )


@pytest.mark.parametrize(
    "answer",
    [b"<html>bad gateway</html>", {"status": "in_progress"}, [_open()]],
    ids=["not-json", "no-details-url", "not-an-object"],
)
def test_repair_counts_a_malformed_read_as_a_failed_id(monkeypatch, repair, answer):
    """Mutations: catch only `SystemExit` around the read -> not-json escapes as `ValueError`;
    compare with `.get` -> no-details-url reads as another run's check and is skipped; drop the
    `isinstance(check, dict)` test -> not-an-object raises `AttributeError`."""
    recorded, _, reads = repair
    reads[_path(1)] = _open()
    reads[_path(2)] = answer
    reads[_path(3)] = _open()
    with pytest.raises(SystemExit) as exc:
        _main(monkeypatch, [_entry(1), _entry(2), _entry(3)])
    assert exc.value.code == "::error::failed to write apply checks 2"
    assert _patched(recorded) == ["1", "3"]


_JOB_SUCCESS = {**_SUCCESS, "details_url": _JOB_URL}


def _reread(monkeypatch, capsys, repair, entry, now):
    """Repair `entry` 1, read open here, whose first PATCH fails transiently and whose re-read
    answers `now`; return the ids PATCHed and the captured `(stdout, stderr)`."""
    recorded, fail, reads = repair
    reads[_path(1)] = _open()
    fail["1"] = _BAD_GATEWAY

    def change(_delay):
        reads[_path(1)] = now

    monkeypatch.setattr(_shipmate, "_sleep", change)
    _main(monkeypatch, [entry])
    return _patched(recorded), capsys.readouterr()


@pytest.mark.parametrize(
    ("entry", "now", "notice"),
    [
        (_entry(1, _JOB_SUCCESS), {**_open(_JOB_URL, "completed"), **_SUCCESS}, _maybe(1)),
        (_entry(1, {"status": "queued"}), _open(status="queued"), _maybe(1)),
        (_entry(1), _open(_OTHER_URL), _left(1)),
    ],
    ids=["completed", "queued", "other-run"],
)
def test_repair_rereads_before_a_patch_retry(monkeypatch, capsys, repair, entry, now, notice):
    """The PATCH may have landed and reported failure, or another run took the check. A body
    with no `details_url` matches on status alone. Mutations: pass no `before_retry` -> a second
    PATCH; print the per-check "not in progress under this run; left as it is" notice for every
    case -> each stderr differs."""
    patched, captured = _reread(monkeypatch, capsys, repair, entry, now)
    assert (patched, captured) == (["1"], ("", f"{_retry(1)}\n{notice}\n"))


def test_repair_held_entry_taken_by_another_run_is_left(monkeypatch, capsys, repair):
    """A held entry targets `in_progress` under this run, so a re-read not open here is left,
    even `in_progress` under another run. Mutation: compare `status` alone -> 1 may already be
    written."""
    held = {"status": "in_progress", "details_url": _RUN_URL}
    entry = _entry(1, held, title="State not saved", held=True)
    patched, captured = _reread(monkeypatch, capsys, repair, entry, _open(_OTHER_URL))
    assert (patched, captured) == (["1"], ("", f"{_retry(1)}\n{_left(1)}\n"))


def test_repair_success_completed_with_another_link_is_left(monkeypatch, capsys, repair):
    """Another job completed the check. Mutation: drop `details_url` from the comparison -> 1
    may already be written."""
    now = {**_open(f"{_RUN_URL}/job/6", "completed"), **_SUCCESS}
    patched, captured = _reread(monkeypatch, capsys, repair, _entry(1, _JOB_SUCCESS), now)
    assert (patched, captured) == (["1"], ("", f"{_retry(1)}\n{_left(1)}\n"))


def test_repair_success_completed_with_another_conclusion_is_left(monkeypatch, capsys, repair):
    """Mutation: drop `conclusion` from the comparison -> 1 may already be written."""
    now = {**_open(_JOB_URL, "completed"), "conclusion": "failure"}
    patched, captured = _reread(monkeypatch, capsys, repair, _entry(1, _JOB_SUCCESS), now)
    assert (patched, captured) == (["1"], ("", f"{_retry(1)}\n{_left(1)}\n"))


def test_repair_prints_one_notice_for_every_check_left(monkeypatch, capsys, repair):
    """Mutation: print a notice per check -> five lines."""
    recorded, _, reads = repair
    for cid in range(1, 6):
        reads[_path(cid)] = _open(_OTHER_URL)
    _main(monkeypatch, [_entry(cid) for cid in range(1, 6)])
    assert (recorded, capsys.readouterr()) == ([], ("", f"{_left(1, 2, 3, 4, 5)}\n"))


def test_repair_notices_precede_the_failure(monkeypatch, capsys, repair):
    """A deploy, so no pre-merge notice: 1 is left, 2 may already be written, 3 fails.
    Mutation: print the summary notices after the raise -> they vanish."""
    recorded, fail, reads = repair
    monkeypatch.setenv("SHIPMATE_DEPLOY", "true")
    reads[_path(1)] = _open(_OTHER_URL)
    reads[_path(2)] = _open()
    reads[_path(3)] = _open()
    fail["2"] = _BAD_GATEWAY
    fail["3"] = _INVALID

    def change(_delay):
        reads[_path(2)] = {**_open(_JOB_URL, "completed"), **_SUCCESS}

    monkeypatch.setattr(_shipmate, "_sleep", change)
    with pytest.raises(SystemExit) as exc:
        _main(monkeypatch, [_entry(1), _entry(2, _JOB_SUCCESS), _entry(3)])
    assert exc.value.code == "::error::failed to write apply checks 3"
    assert _patched(recorded) == ["2", "3"]
    assert capsys.readouterr() == (
        "",
        f"{_retry(2)}\n{_failed(3, _patch_call(3), _INVALID)}\n{_left(1)}\n{_maybe(2)}\n",
    )


@pytest.mark.parametrize(
    "now", ["gh: Not Found (HTTP 404)", b"<html>bad gateway</html>"], ids=["failed", "not-json"]
)
def test_repair_counts_a_failed_reread_before_a_retry_as_a_failed_id(monkeypatch, repair, now):
    """Mutation: catch `_Unwritten` with `_LeftAsItIs` around the PATCH -> 1 is left, no
    failure."""
    recorded, fail, reads = repair
    reads[_path(1)] = _open()
    fail["1"] = _BAD_GATEWAY

    def change(_delay):
        reads[_path(1)] = now

    monkeypatch.setattr(_shipmate, "_sleep", change)
    with pytest.raises(SystemExit) as exc:
        _main(monkeypatch, [_entry(1)])
    assert exc.value.code == "::error::failed to write apply checks 1"
    assert _patched(recorded) == ["1"]


def test_repair_and_soft_together_refuse_before_a_read(monkeypatch, calls):
    """Mutation: drop the refusal -> the pull request is read and 1 is written."""
    recorded, _, reads = calls
    monkeypatch.setenv("SHIPMATE_REPAIR", "true")
    monkeypatch.setenv("SHIPMATE_SOFT_WRITE", "true")
    monkeypatch.setenv("SHIPMATE_PR_NUMBER", "31")
    reads[f"repos/{_REPO}/pulls/31"] = _pr(False)
    with pytest.raises(SystemExit) as exc:
        _main(monkeypatch, [_entry(1)])
    assert exc.value.code == "::error::SHIPMATE_REPAIR and SHIPMATE_SOFT_WRITE cannot both be true"
    assert (recorded, reads["calls"]) == ([], [])


@pytest.mark.parametrize("name", ["SHIPMATE_REPAIR", "SHIPMATE_SOFT_WRITE"])
@pytest.mark.parametrize("value", ["", "True", "1"])
def test_a_mode_flag_that_is_not_true_or_false_refuses_before_a_read(
    monkeypatch, calls, name, value
):
    """Mutation: compare `.lower()` in `env_flag` -> `True` runs."""
    recorded, _, reads = calls
    monkeypatch.setenv(name, value)
    monkeypatch.setenv("SHIPMATE_PR_NUMBER", "31")
    reads[f"repos/{_REPO}/pulls/31"] = _pr(False)
    with pytest.raises(SystemExit) as exc:
        _main(monkeypatch, [_entry(1)])
    assert exc.value.code == f"::error::{name} must be true or false (got: {value!r})"
    assert (recorded, reads["calls"]) == ([], [])


_UNWRITTEN_LINE = "unwritten=shipmate-check-write-failed\n"


@pytest.fixture
def soft(monkeypatch, tmp_path, calls):
    """`calls` in soft mode; also returns the `GITHUB_OUTPUT` file, empty."""
    out = tmp_path / "github-output"
    out.write_text("", encoding="utf-8")
    monkeypatch.setenv("SHIPMATE_SOFT_WRITE", "true")
    monkeypatch.setenv("GITHUB_OUTPUT", str(out))
    return (*calls, out)


def test_a_soft_failed_write_flags_and_stops(monkeypatch, capsys, soft):
    """Mutations: re-raise -> `main` raises; write another literal -> the line differs; continue
    the loop -> 12 is written."""
    recorded, fail, _, out = soft
    fail["11"] = _INVALID
    _main(monkeypatch, [_entry(11), _entry(12)])
    assert out.read_text(encoding="utf-8") == _UNWRITTEN_LINE
    assert _patched(recorded) == ["11"]
    assert capsys.readouterr() == ("", _failed(11, _patch_call(11), _INVALID) + "\n")


def test_a_soft_failed_read_flags_and_stops(monkeypatch, capsys, soft):
    """Mutation: wrap only the PATCH -> `main` raises."""
    recorded, _, reads, out = soft
    reads[_path(11)] = "gh: Not Found (HTTP 404)"
    _main(monkeypatch, [_entry(11, title=None), _entry(12)])
    assert out.read_text(encoding="utf-8") == _UNWRITTEN_LINE
    assert recorded == []
    assert capsys.readouterr() == (
        "",
        _failed(11, f"gh api {_path(11)}", "gh: Not Found (HTTP 404)") + "\n",
    )


@pytest.mark.parametrize(
    "answer",
    [
        b"<html>bad gateway</html>",
        [_check()],
        None,
        {},
        {**_check(), "output": "x"},
        {**_check(), "external_id": 1},
    ],
    ids=[
        "not-json",
        "not-an-object",
        "null",
        "empty-object",
        "non-object-output",
        "non-string-external-id",
    ],
)
def test_a_soft_unreadable_check_flags_and_stops(monkeypatch, capsys, soft, answer):
    """Mutations: catch only `SystemExit` around the read -> not-json escapes as `ValueError`;
    drop the object test -> not-an-object and null raise `AttributeError` in `_body`; drop the
    `status` test -> empty-object is PATCHed; drop the `output` test -> non-object-output raises
    `AttributeError`; drop the `external_id` test -> non-string-external-id raises
    `TypeError`."""
    recorded, _, reads, out = soft
    reads[_path(11)] = answer
    _main(monkeypatch, [_entry(11, title=None), _entry(12)])
    assert out.read_text(encoding="utf-8") == _UNWRITTEN_LINE
    assert recorded == []
    assert capsys.readouterr() == (
        "",
        f"::error::failed to write apply check 11%0Agh api {_path(11)} answered no check object\n",
    )


@pytest.mark.parametrize("case", ["pull-request-read", "deploy-flag"])
def test_a_soft_refusal_before_the_writes_fails_without_the_flag(monkeypatch, soft, case):
    """Mutation: wrap the whole of `write` in the soft catch -> `main` returns, flagged."""
    recorded, _, reads, out = soft
    if case == "deploy-flag":
        monkeypatch.setenv("SHIPMATE_DEPLOY", "x")
    else:
        monkeypatch.setenv("SHIPMATE_PR_NUMBER", "31")
        reads[f"repos/{_REPO}/pulls/31"] = "gh: Not Found (HTTP 404)"
    with pytest.raises(SystemExit):
        _main(monkeypatch, [_entry(11)])
    assert (out.read_text(encoding="utf-8"), recorded) == ("", [])


def test_a_soft_run_that_writes_everything_writes_no_flag(monkeypatch, soft):
    """Mutation: write the flag unconditionally -> the file holds it."""
    recorded, _, _, out = soft
    _main(monkeypatch, [_entry(11), _entry(12)])
    assert (out.read_text(encoding="utf-8"), _patched(recorded)) == ("", ["11", "12"])


def test_a_soft_failure_with_no_output_file_fails(monkeypatch, soft):
    """The flag is lost, so the job must not end green. Mutation: catch the `write_outputs`
    error and return -> `main` returns."""
    _, fail, _, _ = soft
    monkeypatch.delenv("GITHUB_OUTPUT")
    fail["11"] = _INVALID
    with pytest.raises(KeyError):
        _main(monkeypatch, [_entry(11)])
