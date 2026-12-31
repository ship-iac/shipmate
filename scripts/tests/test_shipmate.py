"""`scripts/_shipmate.py`: the shared runner, retries, deadlines and parsers.

The `gh-rules-free-private` and `gh-rulesets-free-private` fixtures are raw captures of a
private repository owned by an organization on GitHub Free: `gh api` with the
`X-GitHub-Api-Version: 2026-03-10` header, `repos/<owner>/<repo>/rules/branches/main?per_page=100`
and `repos/<owner>/<repo>/rulesets`, gh 2.107.0 with a user token, stdout and stderr redirected
to separate files (no TTY), `<name>.exit` the exit status. No byte changed.
"""

import concurrent.futures
import contextlib
import inspect
import io
import json
import os
import pathlib
import subprocess
import sys
import threading
import time
import types

import _shipmate
import pytest
from _loader import API_VERSION_ARGS, ENGINE, SCRIPTS, bash_only, write_stub
from _shipmate import (
    ERROR_BODY_CAP,
    NO_RULESETS_MESSAGE,
    NO_RULESETS_STATUS,
    PLAN_CELL_KEYS,
    PLAN_CELL_SKEW,
    GhTimeout,
    Refused,
    _run,
    approval_rules,
    cell_names,
    cell_summaries,
    check_runs,
    command_data,
    command_property,
    create_retried,
    cred_cloud,
    custom_branch_policy,
    event_action,
    event_payload,
    evict_release,
    gate_check,
    gh_deadline,
    gh_json,
    gh_timeout,
    is_head_sha,
    is_pr_number,
    is_transient,
    json_or_none,
    kept_error_body,
    known_holders,
    named,
    no_rulesets_on_plan,
    plan_runs_since,
    policy_names,
    pr_head,
    print_annotated,
    pull_merges,
    rate_limit_wait,
    retried,
    review_count,
    run,
    run_annotated,
    selected_stage,
    stack_slug,
    status_text,
    utf8_output,
    validate_head_sha,
    write_outputs,
    write_retried,
)
from test_apply_complete import _JobsRun
from test_cell_lock import Gh


def test_utf8_output_switches_both_streams_from_cp1252_to_utf8(monkeypatch):
    """Mutations: drop `sys.stdout` from the loop's tuple, or `sys.stderr`; either stream then
    writes `—` as cp1252's `\\x97`."""
    out = io.TextIOWrapper(io.BytesIO(), encoding="cp1252")
    err = io.TextIOWrapper(io.BytesIO(), encoding="cp1252")
    monkeypatch.setattr(sys, "stdout", out)
    monkeypatch.setattr(sys, "stderr", err)
    utf8_output()
    for stream in (out, err):
        stream.write("—")
        stream.flush()
    assert (out.buffer.getvalue(), err.buffer.getvalue()) == (b"\xe2\x80\x94", b"\xe2\x80\x94")


@pytest.mark.parametrize(
    "script, argv, refusal",
    [
        (
            "onboard",
            ["--app-id", "é"],
            "--app-id must be all digits: 'é'\n",
        ),
        (
            "register-app",
            ["--name", "x", "--repo", "é", "--out", "key.pem"],
            "--repo must be <owner>/<repo>: 'é'\n",
        ),
        (
            "repin",
            ["c", "é"],
            "'é' is not a vX.Y.Z release tag.\n",
        ),
    ],
)
def test_a_script_run_as_a_file_writes_its_refusal_as_utf8(tmp_path, script, argv, refusal):
    """Each refusal runs before any `gh` or `git` call. Mutation: delete `utf8_output()` from
    the script's `__main__` block; `é` then leaves as cp1252's `\\xe9`."""
    env = {**os.environ, "PYTHONIOENCODING": "cp1252"}
    proc = subprocess.run(
        [sys.executable, str(ENGINE / "scripts" / script), *argv],
        cwd=tmp_path,
        env=env,
        capture_output=True,
    )
    assert (proc.returncode, proc.stderr.replace(b"\r\n", b"\n")) == (1, refusal.encode("utf-8"))


def test_gate_check_returns_the_gate_entry_and_its_rules_parameters():
    """Mutation: return the first required-status-check entry -- the `lint` rule's comes back."""
    lint = {
        "required_status_checks": [{"context": "lint"}],
        "strict_required_status_checks_policy": False,
    }
    gate = {
        "required_status_checks": [{"context": "shipmate / gate", "integration_id": 7}],
        "strict_required_status_checks_policy": True,
    }
    rules = [
        {"type": "required_status_checks", "parameters": lint},
        {"type": "required_status_checks", "parameters": gate},
    ]
    assert gate_check(rules, "shipmate / gate", 7) == (
        {"context": "shipmate / gate", "integration_id": 7},
        {
            "required_status_checks": [{"context": "shipmate / gate", "integration_id": 7}],
            "strict_required_status_checks_policy": True,
        },
    )
    assert gate_check(rules[:1], "shipmate / gate", 7) == (None, None)


@pytest.mark.parametrize(
    ("rules", "expected"),
    [
        ([(None, False), (7, True)], (7, True)),
        ([(None, True), (7, False)], (7, True)),
        ([(7, False), (None, True)], (7, True)),
        ([(None, False), (7, False)], (7, False)),
        ([(None, False), (8, True)], (8, True)),
        ([(7, True), (8, False)], (8, True)),
        ([(8, False), (7, True)], (8, True)),
    ],
)
def test_gate_check_reads_the_pin_and_the_strict_flag_over_every_rule(rules, expected):
    """Every ruleset requiring the gate applies at once, so a weaker one hides nothing.

    Mutations: return the first match; drop the key of either `max`; take both from one rule;
    drop the foreign pin from the first key -- App 7 hides the App 8 requirement it cannot meet."""

    def rule(app, strict):
        params = {
            "required_status_checks": [{"context": "shipmate / gate", "integration_id": app}],
            "strict_required_status_checks_policy": strict,
        }
        return {"type": "required_status_checks", "parameters": params}

    chk, params = gate_check([rule(*r) for r in rules], "shipmate / gate", 7)
    assert (chk["integration_id"], params["strict_required_status_checks_policy"]) == expected


def test_review_count_is_the_highest_over_every_pull_request_rule():
    """Mutation: `min` for `max` -- the count reads 0."""
    rules = [
        {"type": "pull_request", "parameters": {"required_approving_review_count": 0}},
        {"type": "pull_request", "parameters": {"required_approving_review_count": 2}},
    ]
    assert review_count(rules) == 2


def test_approval_rules_drop_the_branch_policy_and_list_each_type_once():
    """Mutation: keep `branch_policy` -- it appears in the list; build `types` as a list and
    filter `branch_policy` out of it -- `wait_timer` appears twice."""
    env = {
        "protection_rules": [
            {"type": "wait_timer"},
            {"type": "branch_policy"},
            {"type": "required_reviewers"},
            {"type": "wait_timer"},
        ]
    }
    assert approval_rules(env) == ["required_reviewers", "wait_timer"]


def test_approval_rules_report_a_typeless_rule_as_unknown():
    """Mutation: `or "?"` -> `or "x"` -- `x` is listed instead; subtract `"?"` too -- the
    typeless rules vanish."""
    env = {"protection_rules": [{"type": "wait_timer"}, {}, {"type": ""}, {"type": None}]}
    assert approval_rules(env) == ["?", "wait_timer"]


def test_policy_names_splits_branches_from_tags():
    """Mutations: put a `tag` entry's name among the branches; drop an entry with no `type`;
    drop the `or {}` -- each red."""
    entries = [
        {"id": 1, "name": "main", "type": "branch"},
        {"id": 2, "name": "main", "type": "tag"},
        {"id": 3, "name": "v*", "type": "tag"},
        {"name": "release"},
    ]
    assert policy_names({"total_count": 4, "branch_policies": entries}) == (
        {"main", "release"},
        {"main", "v*"},
    )
    assert policy_names(None) == (set(), set())


def test_only_a_custom_branch_policy_is_custom():
    """Mutation: `bool(policy.get("custom_branch_policies"))` in place of `is True` (the string
    and `1` cases red)."""
    table = {
        "custom": {"protected_branches": False, "custom_branch_policies": True},
        "none": None,
        "empty": {},
        "protected": {"protected_branches": True, "custom_branch_policies": False},
        "protected-only": {"protected_branches": True},
        "string": {"custom_branch_policies": "true"},
        "one": {"custom_branch_policies": 1},
        "str-value": "custom",
        "list": [],
    }
    assert {k: custom_branch_policy(v) for k, v in table.items()} == {
        "custom": True,
        "none": False,
        "empty": False,
        "protected": False,
        "protected-only": False,
        "string": False,
        "one": False,
        "str-value": False,
        "list": False,
    }


def test_is_pr_number_accepts_github_numbers_only():
    """Mutations: pattern `[0-9]+` (`0`, `007` and the eleven digits red); `match` for
    `fullmatch` (`7a` and `7\\n` red)."""
    table = ["1", "7", "42", "1234567890", "0", "007", "12345678901", "", "7a", "-1", "7\n", "١"]
    assert {v: is_pr_number(v) for v in table} == {
        "1": True,
        "7": True,
        "42": True,
        "1234567890": True,
        "0": False,
        "007": False,
        "12345678901": False,
        "": False,
        "7a": False,
        "-1": False,
        "7\n": False,
        "١": False,
    }


def test_run_annotates_the_shared_runners_failure(monkeypatch, capsys):
    """`_run` re-raises `run`'s failure with `::error::` prepended and prints
    nothing itself: the stderr rides in the message. Reddens on returning `run(args)` with no
    `except` (the prefix is gone), and on writing stderr before raising."""

    def fake_subprocess_run(args, capture_output=False, input=None, env=None, timeout=None):
        return types.SimpleNamespace(returncode=1, stdout=b"", stderr=b"gh: boom\n")

    monkeypatch.setattr(subprocess, "run", fake_subprocess_run)
    with pytest.raises(SystemExit) as exc:
        _run(["gh", "api", "repos/an-org/a-repo"])
    assert str(exc.value) == "::error::command failed (1): gh api repos/an-org/a-repo\ngh: boom"
    assert capsys.readouterr().err == ""


def test_run_sends_stdin_to_the_child(monkeypatch):
    """Mutation: call `run(args)` in `_run`, dropping `stdin` -- the child gets no input."""
    seen = []

    def fake_subprocess_run(args, capture_output=False, input=None, env=None, timeout=None):
        seen.append(input)
        return subprocess.CompletedProcess(args, 0, b"out", b"")

    monkeypatch.setattr(subprocess, "run", fake_subprocess_run)
    assert (_run(["gh", "api", "graphql", "--input", "-"], stdin='{"a": 1}'), seen) == (
        "out",
        [b'{"a": 1}'],
    )


def test_run_hands_env_to_the_child(monkeypatch):
    """Mutation: drop the `env=` pass-through from `run`'s `subprocess.run` call -- the child
    gets no `env` and `seen` reads `[None]`."""
    seen = []

    def fake_subprocess_run(args, **kwargs):
        seen.append(kwargs.get("env"))
        return types.SimpleNamespace(returncode=0, stdout=b"out", stderr=b"")

    monkeypatch.setattr(subprocess, "run", fake_subprocess_run)
    assert run(["gh", "api", "x"], env={"GH_TOKEN": "t"}) == "out"
    assert seen == [{"GH_TOKEN": "t"}]


@pytest.mark.parametrize(
    ("args", "sent"),
    [
        (["gh", "api", "repos/o/r/pulls/1"], ["gh", "api", "repos/o/r/pulls/1", *API_VERSION_ARGS]),
        (
            ["gh", "api", "--paginate", "repos/o/r/pulls?state=closed", "--jq", ".[].number"],
            [
                "gh",
                "api",
                "--paginate",
                "repos/o/r/pulls?state=closed",
                "--jq",
                ".[].number",
                *API_VERSION_ARGS,
            ],
        ),
        (
            ["gh", "api", "-X", "POST", "repos/o/r/check-runs", "--input", "-"],
            ["gh", "api", "-X", "POST", "repos/o/r/check-runs", "--input", "-", *API_VERSION_ARGS],
        ),
        (
            ["gh", "api", "graphql", "-f", "query=query { viewer { login } }"],
            ["gh", "api", "graphql", "-f", "query=query { viewer { login } }"],
        ),
        (
            ["gh", "api", "graphql", "-H", "Content-Type: application/json", "--input", "-"],
            ["gh", "api", "graphql", "-H", "Content-Type: application/json", "--input", "-"],
        ),
        (
            ["gh", "api", "-X", "POST", "repos/o/r/git/commits", "-H", "Content-Type: a/j"],
            [
                "gh",
                "api",
                "-X",
                "POST",
                "repos/o/r/git/commits",
                "-H",
                "Content-Type: a/j",
                *API_VERSION_ARGS,
            ],
        ),
        (
            ["gh", "run", "download", "5", "--dir", "d"],
            ["gh", "run", "download", "5", "--dir", "d"],
        ),
        (["git", "fetch", "origin"], ["git", "fetch", "origin"]),
        (("gh", "api", "repos/o/r"), ["gh", "api", "repos/o/r", *API_VERSION_ARGS]),
        (("gh", "api", "graphql", "-f", "query=q"), ["gh", "api", "graphql", "-f", "query=q"]),
        (["gh", "api"], ["gh", "api", *API_VERSION_ARGS]),
    ],
    ids=[
        "rest",
        "paginate-jq",
        "post-input",
        "graphql",
        "graphql-input",
        "rest-content-type",
        "gh-run",
        "git",
        "tuple",
        "tuple-graphql",
        "bare",
    ],
)
def test_api_argv_pins_the_rest_version_on_gh_api_calls_only(args, sent):
    """Mutations, each run: drop the injection -- the REST rows; inject on `graphql` too -- the
    graphql rows; insert after `api` -- the REST rows; inject on every `gh` argv -- `gh-run`;
    compare `args[:2]` without `list` -- `tuple`; compare `args[2:3]` without `list` --
    `tuple-graphql`; read `args[2]` for `graphql` -- `bare` raises
    IndexError."""
    assert _shipmate.api_argv(args) == sent


@pytest.mark.parametrize(
    "header",
    ["X-GitHub-Api-Version: 2022-11-28", "x-github-api-version: 2026-03-10"],
    ids=["canonical", "lowercase"],
)
def test_api_argv_refuses_an_argv_that_sets_the_version_itself(header):
    """Mutations, each run: drop the check -- both rows; compare case-sensitively -- `lowercase`;
    refuse on any `-H` -- the `-H Content-Type` rows of the test above."""
    args = ["gh", "api", "repos/o/r", "-H", header]
    with pytest.raises(SystemExit) as exc:
        _shipmate.api_argv(args)
    assert str(exc.value) == (
        "gh api argv already sets X-GitHub-Api-Version, which run adds: "
        f"gh api repos/o/r -H {header}"
    )


def test_run_sends_the_version_each_time_and_leaves_the_callers_argv_alone(monkeypatch):
    """A retry hands `run` one list twice. Mutation: append the header to `args` in place --
    the second call refuses."""
    sent = []

    def fake(args, **kwargs):
        sent.append(args)
        return subprocess.CompletedProcess(args, 0, b"", b"")

    monkeypatch.setattr(subprocess, "run", fake)
    args = ["gh", "api", "repos/o/r/x"]
    run(args)
    run(args)
    assert (sent, args) == (
        [["gh", "api", "repos/o/r/x", *API_VERSION_ARGS]] * 2,
        ["gh", "api", "repos/o/r/x"],
    )


def test_run_names_the_callers_argv_in_its_failure(monkeypatch):
    """Mutation: build `command` from the sent argv -- the header joins the text."""

    def fake(args, **kwargs):
        return subprocess.CompletedProcess(args, 1, b"", b"gh: Not Found (HTTP 404)\n")

    monkeypatch.setattr(subprocess, "run", fake)
    with pytest.raises(SystemExit) as exc:
        run(["gh", "api", "repos/o/r/x"])
    assert str(exc.value) == "command failed (1): gh api repos/o/r/x\ngh: Not Found (HTTP 404)"


FIXTURES = pathlib.Path(__file__).parent / "fixtures"
RULES_ARGV = ["gh", "api", "repos/o/r/rules/branches/main?per_page=100"]
RULES_FAILURE = (
    "command failed (1): gh api repos/o/r/rules/branches/main?per_page=100\n"
    "gh: Upgrade to GitHub Pro or make this repository public to enable this feature. (HTTP 403)"
)


def _captured(name):
    """(exit, stdout, stderr) of the `gh-<name>-free-private` capture."""
    rc, out, err = (FIXTURES / f"gh-{name}-free-private.{e}" for e in ("exit", "stdout", "stderr"))
    return int(rc.read_text()), out.read_bytes(), err.read_bytes()


def _failure(monkeypatch, answer, runner=run, *, keep=True):
    """The exception `runner` raises for the rules read when `gh` answers `answer`, an
    (exit, stdout, stderr) triple, inside `kept_error_body()` when `keep`."""
    rc, out, err = answer
    monkeypatch.setattr(
        subprocess, "run", lambda args, **kwargs: subprocess.CompletedProcess(args, rc, out, err)
    )
    with kept_error_body() if keep else contextlib.nullcontext(), pytest.raises(SystemExit) as exc:
        runner(RULES_ARGV)
    return exc.value


def test_a_failed_run_keeps_its_body_only_when_asked(monkeypatch):
    """Mutation: keep the body unconditionally (the outside case reds). Mutation: do not restore
    the state on exit (the after-block cases red). Mutation: restore it on a normal exit only
    (the after-exception case reds)."""
    rules = _captured("rules")
    outside = _failure(monkeypatch, rules, keep=False)
    assert not hasattr(outside, "body")
    assert str(outside) == RULES_FAILURE
    inside = _failure(monkeypatch, rules)
    assert inside.body == rules[1].decode("utf-8")
    assert str(inside) == RULES_FAILURE
    with kept_error_body():
        pass
    assert not hasattr(_failure(monkeypatch, rules, keep=False), "body")
    with pytest.raises(ZeroDivisionError), kept_error_body():
        1 / 0  # noqa: B018
    assert not hasattr(_failure(monkeypatch, rules, keep=False), "body")


def test_a_kept_body_is_scrubbed(monkeypatch):
    """Synthetic body. Mutation: keep the body unscrubbed."""
    failure = _failure(
        monkeypatch, (1, b'{"message":"bad tok-123"}', b""), lambda argv: run(argv, ["tok-123"])
    )
    assert failure.body == '{"message":"bad ***"}'


def test_a_body_with_an_invalid_utf8_byte_is_not_kept(monkeypatch):
    """The captured plan answer with one byte of its `documentation_url` replaced by 0xFF, so a
    lenient decode still parses and matches. Mutation: decode with `"replace"` -> a body is kept
    and the failure is classified as the plan answer."""
    rc, out, err = _captured("rules")
    mangled = out.replace(b"docs.github.com", b"docs.github\xffcom", 1)
    assert mangled != out
    failure = _failure(monkeypatch, (rc, mangled, err))
    assert not hasattr(failure, "body")
    assert str(failure) == RULES_FAILURE
    assert no_rulesets_on_plan(failure) is False


def test_an_oversized_body_is_not_kept(monkeypatch):
    """Synthetic bodies of two-byte characters, so bytes and characters differ. Mutation: compare
    the decoded length (the oversized case reds). Mutation: `<` for `<=` (the exact case reds)."""
    exact = "é" * (ERROR_BODY_CAP // 2)
    assert len(exact.encode("utf-8")) == ERROR_BODY_CAP
    assert _failure(monkeypatch, (1, exact.encode("utf-8"), b"")).body == exact
    over = _failure(monkeypatch, (1, (exact + "x").encode("utf-8"), b""))
    assert not hasattr(over, "body")


def test_the_shared_runner_keeps_the_body(monkeypatch):
    """Mutation: drop the copy in `_run`."""
    rules = _captured("rules")
    failure = _failure(monkeypatch, rules, _run)
    assert failure.body == rules[1].decode("utf-8")
    assert str(failure) == f"::error::{RULES_FAILURE}"


def test_the_no_rulesets_constants_are_the_raw_capture():
    """Mutation: drop the trailing period of `feature.` in the constant."""
    for name in ("rules", "rulesets"):
        body = json.loads(_captured(name)[1])
        assert (body["message"], body["status"]) == (NO_RULESETS_MESSAGE, NO_RULESETS_STATUS)


@pytest.mark.parametrize("runner", [run, _run], ids=["run", "_run"])
@pytest.mark.parametrize("name", ["rules", "rulesets"])
def test_no_rulesets_on_plan_matches_the_captured_answers(monkeypatch, name, runner):
    """Mutation: compare `status` with the int 403 (every case reds). Mutation: drop the copy in
    `_run` (the `_run` cases red)."""
    assert no_rulesets_on_plan(_failure(monkeypatch, _captured(name), runner)) is True


def test_no_rulesets_on_plan_matches_the_rules_answer_through_the_shared_runner(monkeypatch):
    """The literal case beside the parametrization. Mutation: drop the copy in `_run`."""
    assert no_rulesets_on_plan(_failure(monkeypatch, _captured("rules"), _run)) is True


def test_no_rulesets_on_plan_ignores_the_stderr(monkeypatch):
    """The captured rules body with a synthetic 40-line stderr: the real `GH_DEBUG` stderr was
    not kept. Mutation: classify on gh's stderr whole."""
    _, out, _ = _captured("rules")
    stderr = "".join(f"* synthetic debug line {i}\n" for i in range(40)).encode()
    assert no_rulesets_on_plan(_failure(monkeypatch, (1, out, stderr))) is True


def _body_failure(stdout):
    return lambda monkeypatch: _failure(monkeypatch, (1, stdout, b"gh: (HTTP 403)\n"))


def _recursion_failure(monkeypatch):
    failure = _failure(monkeypatch, _captured("rules"))

    def deep(text):
        raise RecursionError

    monkeypatch.setattr(_shipmate.json, "loads", deep)
    return failure


def _timeout_failure(monkeypatch):
    def slow(args, **kwargs):
        raise subprocess.TimeoutExpired(args, kwargs["timeout"])

    monkeypatch.setattr(subprocess, "run", slow)
    with kept_error_body(), pytest.raises(GhTimeout) as exc:
        run(RULES_ARGV)
    return exc.value


_PLAN = NO_RULESETS_MESSAGE.encode()


@pytest.mark.parametrize(
    "failure",
    [
        pytest.param(
            _body_failure(b'{"message":"Resource not accessible by integration","status":"403"}'),
            id="another-403",
        ),
        pytest.param(_body_failure(b'{"message":"%s","status":"404"}' % _PLAN), id="404"),
        pytest.param(
            _body_failure(b'{"message":"%s Contact support.","status":"403"}' % _PLAN),
            id="suffix",
        ),
        pytest.param(_body_failure(b"null"), id="null"),
        pytest.param(_body_failure(b"[]"), id="list"),
        pytest.param(_body_failure(b"not json"), id="not-json"),
        pytest.param(_body_failure(b""), id="empty"),
        pytest.param(_recursion_failure, id="recursion"),
        pytest.param(_timeout_failure, id="timeout"),
        pytest.param(lambda monkeypatch: SystemExit("x"), id="plain"),
        pytest.param(
            lambda monkeypatch: _failure(monkeypatch, _captured("rules"), keep=False),
            id="outside",
        ),
    ],
)
def test_no_rulesets_on_plan_refuses_every_other_answer(monkeypatch, failure):
    """Synthetic bodies and stderr. Mutation: compare `NO_RULESETS_MESSAGE in body["message"]`
    (the suffix case reds). Mutation: drop the status compare (the 404 case reds). Mutation: drop
    the `isinstance(body, dict)` guard (the list case raises). Mutation: in `json_or_none`, catch
    only `ValueError` (the recursion case raises) or only `RecursionError` (the not-json case
    raises)."""
    assert no_rulesets_on_plan(failure(monkeypatch)) is False


def test_no_rulesets_on_plan_refuses_the_plan_message_with_more_text(monkeypatch):
    """The literal case beside the parametrization, a synthetic body. Mutation: compare
    `NO_RULESETS_MESSAGE in body["message"]`."""
    body = (
        b'{"message":"Upgrade to GitHub Pro or make this repository public to enable this'
        b' feature. Contact support.","status":"403"}'
    )
    assert no_rulesets_on_plan(_failure(monkeypatch, (1, body, b""))) is False


def _cell_refusal(tmp_path, cell, keys, skew):
    (tmp_path / "cell.json").write_text(json.dumps(cell), encoding="utf-8")
    with pytest.raises(SystemExit) as exc:
        list(cell_summaries(str(tmp_path), keys, skew))
    return str(exc.value), os.path.join(str(tmp_path), "cell.json")


@pytest.mark.parametrize(
    ("keys", "cell", "refusal"),
    [
        pytest.param({"s": str}, {"s": 1}, "key 's' must be str, got int", id="str"),
        pytest.param({"b": bool}, {"b": "false"}, "key 'b' must be bool, got str", id="bool"),
        pytest.param({"n": int}, {"n": True}, "key 'n' must be int, got bool", id="bool-as-int"),
    ],
)
def test_cell_summaries_refuses_a_key_of_another_type(tmp_path, keys, cell, refusal):
    """Mutation: `isinstance` for `type(...) is` (bool-as-int passes). Mutation: drop the type
    loop (every row passes)."""
    code, path = _cell_refusal(tmp_path, cell, keys, "-- skew")
    assert code == f"::error::cell summary {path} {refusal} -- skew"


def test_cell_summaries_refuses_a_string_changed_in_a_plan_cell(tmp_path):
    """A truthy `"false"` would mark a no-change cell pending. Mutation: drop the type loop
    (passes)."""
    cell = {"stack": "stacks/app", "environment": "dev", "changed": "false"}
    code, path = _cell_refusal(tmp_path, cell, PLAN_CELL_KEYS, PLAN_CELL_SKEW)
    assert code == (
        f"::error::cell summary {path} key 'changed' must be bool, got str -- plan-cell and the "
        "summary job must run the same engine revision; re-pin every engine reference to one "
        "commit, then re-plan (comment shipmate plan or push)"
    )


def test_named_lists_cap_items_whole_and_counts_the_rest():
    """Mutation: `>=` for `>` in `named` -- red on the `len == cap` case."""
    assert [named(["a", "b"], 2), named(["a", "b", "c"], 2)] == ["a, b", "a, b, and 1 more"]


@pytest.mark.parametrize(
    ("raw", "value"),
    [('{"a": 1}', {"a": 1}), ("{", None), ("1" * 5000, None), ("[" * 200_000, None)],
    ids=["object", "not-json", "digits", "nesting"],
)
def test_json_or_none_reads_json_or_none_and_never_raises(raw, value):
    """`json.loads` raises a bare `ValueError` on an integer past Python's digit limit and a
    `RecursionError` on deep nesting. Mutations: catch `json.JSONDecodeError` alone -- red on
    both; drop either exception from the `except` -- red on its own case."""
    assert json_or_none(raw) == value


@pytest.mark.parametrize(
    ("raw", "names"),
    [
        (
            '[{"stack": "a", "environment": "dev", "x": 1}]',
            [{"stack": "a", "environment": "dev"}],
        ),
        ("[]", []),
        ("", None),
        ("not json", None),
        ('{"stack": "a", "environment": "dev"}', None),
        ('[{"stack": "a"}]', None),
        ('[{"stack": "a", "environment": 1}]', None),
        ('["a / dev"]', None),
    ],
    ids=["names", "empty-list", "empty", "bad-json", "object", "no-env", "int-env", "string"],
)
def test_cell_names_reads_names_or_none_and_never_raises(raw, names):
    """Mutations: let bad JSON raise (drop the `except`) -- `empty` and `bad-json` red; drop the
    `environment` type check -- `no-env` and `int-env` red."""
    assert cell_names(raw) == names


_SHA = "0123456789abcdef0123456789abcdef01234567"


def test_is_head_sha_accepts_40_lowercase_hex_only():
    """Mutation: `match` for `fullmatch` -- the 41-character value reds."""
    table = {
        "valid": _SHA,
        "upper": _SHA.upper(),
        "non-hex": "g" * 40,
        "short": _SHA[:39],
        "long": _SHA + "0",
        "none": None,
    }
    assert {k: is_head_sha(v) for k, v in table.items()} == {
        "valid": True,
        "upper": False,
        "non-hex": False,
        "short": False,
        "long": False,
        "none": False,
    }


def test_validate_head_sha_names_its_source_in_the_refusal():
    """Mutation: change the message text in `validate_head_sha`."""
    with pytest.raises(SystemExit) as exc:
        validate_head_sha("../x", "the head")
    assert str(exc.value) == "::error::the head must be a 40-char lowercase hex SHA (got: '../x')"


def test_validate_head_sha_names_shipmate_head_sha_by_default():
    """The default `source` is the variable both apply-detect forms and unlock-detect read.

    Mutation: change `source`'s default -- the whole message differs."""
    with pytest.raises(SystemExit) as exc:
        validate_head_sha("abc123")
    assert str(exc.value) == (
        "::error::SHIPMATE_HEAD_SHA must be a 40-char lowercase hex SHA (got: 'abc123')"
    )


def _recording():
    calls = []

    def run(args):
        calls.append(args)
        return "listing"

    return calls, run


@pytest.mark.parametrize(
    ("jq", "expected"),
    [((), ".check_runs[]"), ((".check_runs[] | {name}",), ".check_runs[] | {name}")],
    ids=["default-jq", "passed-jq"],
)
def test_check_runs_sends_this_whole_argv(jq, expected):
    """Mutations, each run: drop `filter=all`; drop `--paginate`; `per_page=100` ->
    `per_page=30`."""
    calls, run = _recording()
    assert check_runs("o/r", _SHA, *jq, run=run) == "listing"
    assert calls == [
        [
            "gh",
            "api",
            "--paginate",
            f"repos/o/r/commits/{_SHA}/check-runs?filter=all&per_page=100",
            "--jq",
            expected,
        ]
    ]


def test_check_runs_narrows_to_one_name_url_encoded():
    """A name holds spaces and slashes. Mutations, each run: drop the `name` query; quote the
    name with the default `safe="/"`."""
    calls, run = _recording()
    check_runs("o/r", _SHA, run=run, name="shipmate / apply / dev / stacks/a")
    assert calls == [
        [
            "gh",
            "api",
            "--paginate",
            (
                f"repos/o/r/commits/{_SHA}/check-runs?filter=all&per_page=100"
                "&check_name=shipmate%20%2F%20apply%20%2F%20dev%20%2F%20stacks%2Fa"
            ),
            "--jq",
            ".check_runs[]",
        ]
    ]


def test_a_counted_listing_narrows_to_one_name_url_encoded():
    """Mutation: drop `query` from the counted `_pages` path -> the page names no check."""
    calls = []

    def run(args):
        calls.append(args)
        return json.dumps({"total_count": 1, "check_runs": [{"id": 1}]})

    out = check_runs("o/r", _SHA, run=run, name="shipmate / apply / dev / stacks/a", counted=True)
    assert (out, calls) == (
        '{"id": 1}\n',
        [
            [
                "gh",
                "api",
                (
                    f"repos/o/r/commits/{_SHA}/check-runs?filter=all"
                    "&check_name=shipmate%20%2F%20apply%20%2F%20dev%20%2F%20stacks%2Fa&per_page=100&page=1"
                ),
            ]
        ],
    )


def _check_pages(*pages):
    """A `run` double answering page N of the counted listing with `pages[N - 1]`, a
    `(rows, total_count)` pair, and the calls it got."""
    calls = []
    path = f"repos/o/r/commits/{_SHA}/check-runs?filter=all&per_page=100&page="

    def run(args):
        calls.append(args)
        rows, total = pages[int(args[2].removeprefix(path)) - 1]
        return json.dumps({"total_count": total, "check_runs": rows})

    return calls, run, [["gh", "api", f"{path}{n}"] for n in range(1, len(pages) + 1)]


_HUNDRED_ONE = [{"id": i} for i in range(101)]


def test_a_counted_listing_returns_every_row_of_every_page():
    """Mutation: ignore `counted` -> the `--paginate` argv is sent instead of the two pages."""
    calls, run, pages = _check_pages((_HUNDRED_ONE[:100], 101), (_HUNDRED_ONE[100:], 101))
    out = check_runs("o/r", _SHA, run=run, counted=True)
    assert (out, calls) == ("".join(json.dumps(r) + "\n" for r in _HUNDRED_ONE), pages)


def test_a_counted_listing_short_of_its_total_count_refuses(capsys):
    """Pages that advertise 102 checks and hold 101. Mutations: compare `>=` instead of `==` in
    `_pages`' count check -> the short listing is returned; ignore `counted` -> no refusal."""
    calls, run, pages = _check_pages((_HUNDRED_ONE[:100], 102), (_HUNDRED_ONE[100:], 102))
    with pytest.raises(SystemExit) as exc:
        check_runs("o/r", _SHA, run=run, counted=True)
    assert (exc.value.code, capsys.readouterr().err, calls) == (
        f"::error::the check-run listing on {_SHA} is incomplete",
        (
            f"::warning::repos/o/r/commits/{_SHA}/check-runs?filter=all advertised [102, 102] "
            "entries and returned 101\n"
        ),
        pages,
    )


def test_a_counted_listing_refuses_another_projection_before_any_call():
    """Rows come back whole, so a projection would be silently ignored. Mutation: drop the
    `jq` refusal -> the listing is read."""
    calls, run, _ = _check_pages(([], 0))
    with pytest.raises(SystemExit) as exc:
        check_runs("o/r", _SHA, ".check_runs[] | {name}", run=run, counted=True)
    assert (exc.value.code, calls) == (
        (
            "::error::a counted check-run listing serves only .check_runs[] "
            "(got '.check_runs[] | {name}')"
        ),
        [],
    )


_BAD_GATEWAY = "::error::command failed (1): gh api x\ngh: Bad Gateway (HTTP 502)\nretry 50%"
#: PROBE: gh's message for a refused connection, captured raw from a run behind a dead proxy.
_REFUSED = (
    "::error::command failed (1): gh api x\n"
    'Get "https://api.github.com/repos/o/r/commits/x/check-runs?filter=all&per_page=100": '
    "proxyconnect tcp: dial tcp 127.0.0.1:9: connect: connection refused"
)


def _failing(*messages):
    """A call raising each of `messages` in turn, then returning `"x"`; and its call count."""
    calls = []

    def call(*_):
        calls.append(None)
        if len(calls) <= len(messages):
            raise SystemExit(messages[len(calls) - 1])
        return "x"

    return calls, call


#: Not captured: Go's `url.Error` form (`<Op> "<URL>": <Err>`) for a connection closed mid-response.
_EOF = (
    '::error::command failed (1): gh api x\nGet "https://api.github.com/repos/o/r/statuses/x": EOF'
)


@pytest.mark.parametrize(
    "message", [_BAD_GATEWAY, _REFUSED, _EOF], ids=["502", "connection-refused", "eof"]
)
def test_retried_calls_again_after_a_transient_failure(message, sleeps, capsys):
    """Mutations, each run: drop the `HTTP 5xx` alternative from `TRANSIENT` -> the 502
    re-raises; drop `connection refused` -> the probe's message re-raises; drop `: EOF$` -> the
    EOF message re-raises; write the notice to stdout -> the streams swap."""
    calls, call = _failing(message)
    assert retried(call) == "x"
    head = "%0A".join(message.removeprefix("::error::").splitlines()[:2])
    assert (len(calls), sleeps, capsys.readouterr()) == (2, [2], ("", f"::notice::{head}\n"))


def test_retried_notes_the_command_and_first_stderr_line_whole(sleeps, capsys):
    """Mutations, each run: keep `::error::` -> a nested prefix; print every line -> `retry 50%25`
    trails; skip `command_data` -> a raw newline; print `::warning::` -> the annotation differs."""
    retried(_failing(_BAD_GATEWAY)[1])
    assert capsys.readouterr() == (
        "",
        "::notice::command failed (1): gh api x%0Agh: Bad Gateway (HTTP 502)\n",
    )


def test_retried_re_raises_a_4xx_at_once(sleeps, capsys):
    """Mutation: add an `HTTP 4xx` alternative to `TRANSIENT` -> a second call and a sleep."""
    message = "::error::command failed (1): gh api x\ngh: Not Found (HTTP 404)"
    calls, call = _failing(message)
    with pytest.raises(SystemExit) as exc:
        retried(call)
    assert (exc.value.code, len(calls), sleeps, capsys.readouterr()) == (message, 1, [], ("", ""))


def test_retried_ignores_transient_text_in_the_argv_line(sleeps):
    """A gate description is consumer text on the argv line. Mutation: search the whole message
    in `is_transient` -> a second call."""
    message = (
        "::error::command failed (1): gh api x -f description=HTTP 503\ngh: Not Found (HTTP 404)"
    )
    calls, call = _failing(message)
    with pytest.raises(SystemExit) as exc:
        retried(call)
    assert (exc.value.code, len(calls), sleeps) == (message, 1, [])


def test_retried_gives_up_after_three_attempts_with_the_last_failure(sleeps, capsys):
    """Mutations, each run: `RETRY_DELAYS = ()` (one attempt) -> the first message, one call;
    `RETRY_DELAYS = (2, 5, 9)` -> a fourth call returns `x`."""
    messages = [
        f"::error::command failed (1): gh api x\ngh: Server Error (HTTP 50{i})" for i in (0, 2, 3)
    ]
    calls, call = _failing(*messages)
    with pytest.raises(SystemExit) as exc:
        retried(call)
    assert (exc.value.code, len(calls), sleeps) == (messages[2], 3, [2, 5])
    assert capsys.readouterr().err == (
        "::notice::command failed (1): gh api x%0Agh: Server Error (HTTP 500)\n"
        "::notice::command failed (1): gh api x%0Agh: Server Error (HTTP 502)\n"
    )


def test_check_runs_retries_a_transient_failure_through_the_injected_run(sleeps):
    """The double takes `(args)` alone, as every injected `run` does. Mutation: call
    `(run or _run)(args)` without `retried` -> the 502 raises."""
    calls = []

    def run(args):
        calls.append(args)
        if len(calls) == 1:
            raise SystemExit(_BAD_GATEWAY)
        return "listing"

    assert check_runs("o/r", _SHA, run=run) == "listing"
    argv = [
        "gh",
        "api",
        "--paginate",
        f"repos/o/r/commits/{_SHA}/check-runs?filter=all&per_page=100",
        "--jq",
        ".check_runs[]",
    ]
    assert (calls, sleeps) == ([argv, argv], [2])


#: Not captured: gh's `gh: <message> (HTTP <code>)` form around the probed API message.
_SECONDARY = (
    "::error::command failed (1): gh api repos/o/r/statuses/x\n"
    "gh: You have exceeded a secondary rate limit. Please wait a few minutes before you try "
    "again. (HTTP 403)"
)
_SECONDARY_429 = (
    "::error::command failed (1): gh api repos/o/r/statuses/x\n"
    "gh: You have exceeded a secondary rate limit. (HTTP 429)"
)
_WAIT_NOTICE = (
    "::notice::waiting 60 s for GitHub's secondary rate limit, then retrying: "
    "command failed (1): gh api repos/o/r/statuses/x\n"
)


@pytest.mark.parametrize("message", [_SECONDARY, _SECONDARY_429], ids=["403", "429"])
def test_create_retried_waits_60_s_on_a_secondary_limit(message, sleeps, capsys):
    """Mutations, each run: `is_rate_limited` returns False -> both re-raise; `RATE_LIMIT_WAIT =
    30` -> the sleep differs; write the notice to stdout -> the streams swap."""
    calls, call = _failing(message)
    assert create_retried(call) == "x"
    assert (len(calls), sleeps, capsys.readouterr()) == (2, [60], ("", _WAIT_NOTICE))


@pytest.mark.parametrize(
    "stderr",
    [
        "gh: Resource not accessible by integration (HTTP 403)",
        "gh: API rate limit exceeded for installation ID 1. (HTTP 403)",
        "gh: API rate limit exceeded for installation ID 1. (HTTP 429)",
        "gh: Too Many Requests (HTTP 429)",
    ],
    ids=["permission-403", "primary-403", "primary-429", "bare-429"],
)
def test_create_retried_re_raises_any_other_limit_or_403_at_once(stderr, sleeps, capsys):
    """Mutations, each run: match any 429 (`or "HTTP 429" in ...`) -> the two 429 cases wait;
    match any 403 -> the two 403 cases wait."""
    message = f"::error::command failed (1): gh api x\n{stderr}"
    calls, call = _failing(message)
    with pytest.raises(SystemExit) as exc:
        create_retried(call)
    assert (exc.value.code, len(calls), sleeps, capsys.readouterr()) == (message, 1, [], ("", ""))


def test_create_retried_ignores_limit_text_in_the_argv_line(sleeps):
    """A gate description is consumer text on the argv line. Mutation: search the whole message
    in `is_rate_limited` -> a second call."""
    message = (
        "::error::command failed (1): gh api x -f description=secondary rate limit\n"
        "gh: Not Found (HTTP 404)"
    )
    calls, call = _failing(message)
    with pytest.raises(SystemExit) as exc:
        create_retried(call)
    assert (exc.value.code, len(calls), sleeps) == (message, 1, [])


def test_create_retried_does_not_retry_a_transient_failure(sleeps):
    """A POST that failed transiently may have landed. Mutation: route `create_retried` through
    `retried` -> a second call and a 2 s sleep."""
    message = "::error::command failed (1): gh api x\ngh: Bad Gateway (HTTP 502)"
    calls, call = _failing(message)
    with pytest.raises(SystemExit) as exc:
        create_retried(call)
    assert (exc.value.code, len(calls), sleeps) == (message, 1, [])


def test_create_retried_runs_before_retry_after_each_wait(monkeypatch):
    """Mutations, each run: skip `before_retry` -> no hook entries; run it before the sleep ->
    the order differs."""
    log = []

    def call():
        log.append("call")
        if log.count("call") <= 2:
            raise SystemExit(_SECONDARY)
        return "x"

    monkeypatch.setattr("_shipmate._sleep", lambda s: log.append(f"sleep {s}"))
    created = create_retried(call, before_retry=lambda: log.append("hook"))
    assert created == "x"
    assert log == ["call", "sleep 60", "hook", "call", "sleep 60", "hook", "call"]


def test_create_retried_stops_when_before_retry_raises(sleeps):
    """`gate-status refuse-newer`'s `NEWER` exit carries an int code. Mutation: swallow a
    `SystemExit` from `before_retry` -> a second call returns `x`."""
    calls, call = _failing(_SECONDARY)

    def refuse():
        raise SystemExit(4)

    with pytest.raises(SystemExit) as exc:
        create_retried(call, before_retry=refuse)
    assert (exc.value.code, len(calls), sleeps) == (4, 1, [60])


def test_the_wait_budget_is_per_process_not_per_write(sleeps):
    """Four writes each rate-limited once, through both helpers: three wait, the fourth re-raises.
    Mutation: a per-write budget (a local counter in `create_retried`) -> the fourth waits and
    returns `x`."""
    results = [create_retried(_failing(_SECONDARY)[1]) for _ in range(2)]
    results.append(write_retried(_failing(_SECONDARY)[1]))
    calls, call = _failing(_SECONDARY)
    with pytest.raises(SystemExit) as exc:
        write_retried(call)
    assert (results, exc.value.code, len(calls), sleeps) == (["x"] * 3, _SECONDARY, 1, [60] * 3)


def test_write_retried_retries_a_transient_failure_and_waits_out_a_limit(sleeps):
    """Mutations, each run: drop `retried` from `write_retried` -> the 502 raises; drop
    `create_retried` -> the limit raises."""
    calls, call = _failing(_BAD_GATEWAY, _SECONDARY)
    assert write_retried(call) == "x"
    assert (len(calls), sleeps) == (3, [2, 60])


def test_write_retried_does_not_wait_out_a_limit_raised_by_before_retry(sleeps):
    """The write fails transiently; the read in `before_retry` hits the secondary limit. Only
    the write call is waited out, so that read fails the write. Mutation: swap the nesting
    (`create_retried(lambda: retried(fn, before_retry), before_retry=before_retry)`) -> a 60 s
    sleep and a second call that returns `x`."""
    calls, call = _failing(_BAD_GATEWAY)
    hooks = []

    def hook():
        hooks.append(None)
        if len(hooks) == 1:
            raise SystemExit(_SECONDARY)

    with pytest.raises(SystemExit) as exc:
        write_retried(call, before_retry=hook)
    assert (exc.value.code, len(calls), len(hooks), sleeps) == (_SECONDARY, 1, 1, [2])


def test_retried_does_not_wait_out_a_rate_limit(sleeps):
    """A read outside the listed writes keeps `retried` alone. Mutation: wire `is_rate_limited`
    into `retried` (retry when `is_transient(e) or is_rate_limited(e)`) -> a second call."""
    calls, call = _failing(_SECONDARY)
    with pytest.raises(SystemExit) as exc:
        retried(call)
    assert (exc.value.code, len(calls), sleeps) == (_SECONDARY, 1, [])


def _answering(answer, *messages):
    """A `run` double raising each of `messages` in turn, then returning `answer`; and its argv
    list."""
    calls = []

    def run(args):
        calls.append(args)
        if len(calls) <= len(messages):
            raise SystemExit(messages[len(calls) - 1])
        return answer

    return calls, run


_GH_JSON_ARGV = ["gh", "api", "repos/o/r"]


def test_gh_json_retries_a_transient_failure_through_the_injected_run(sleeps):
    """Mutation: `json.loads(fetch())` without `retried` -> the 502 raises."""
    calls, run = _answering('{"a": 1}', _BAD_GATEWAY)
    assert (gh_json("repos/o/r", run), calls, sleeps) == (
        {"a": 1},
        [_GH_JSON_ARGV, _GH_JSON_ARGV],
        [2],
    )


def test_gh_json_retries_a_transient_failure_through_the_default_run(monkeypatch, sleeps):
    """Mutation: retry only when `run` is given (`retried(fetch) if retry and run else fetch()`)
    -> the 502 raises."""
    calls, run = _answering('{"a": 1}', _BAD_GATEWAY)
    monkeypatch.setattr("_shipmate._run", run)
    assert (gh_json("repos/o/r"), calls, sleeps) == ({"a": 1}, [_GH_JSON_ARGV, _GH_JSON_ARGV], [2])


def test_gh_json_gives_up_after_three_attempts_with_the_last_failure(sleeps):
    """Mutation: `retried(lambda: retried(fetch))` -> nine calls."""
    messages = [f"::error::command failed (1): gh api x\ngh: Error (HTTP 50{i})" for i in (0, 2, 3)]
    calls, run = _answering("{}", *messages, *messages, *messages)
    with pytest.raises(SystemExit) as exc:
        gh_json("repos/o/r", run)
    assert (exc.value.code, calls, sleeps) == (messages[2], [_GH_JSON_ARGV] * 3, [2, 5])


def test_gh_json_without_retry_reads_once(sleeps):
    """Mutation: ignore `retry` (always `retried(fetch)`) -> a second call returns `{}`."""
    calls, run = _answering("{}", _BAD_GATEWAY)
    with pytest.raises(SystemExit) as exc:
        gh_json("repos/o/r", run, retry=False)
    assert (exc.value.code, calls, sleeps) == (_BAD_GATEWAY, [_GH_JSON_ARGV], [])


def test_gh_json_raises_a_404_at_once(sleeps):
    """Mutation: retry any `SystemExit` (a loop around `fetch` catching every `SystemExit`) -> a
    second call returns `{}`."""
    message = "::error::command failed (1): gh api x\ngh: Not Found (HTTP 404)"
    calls, run = _answering("{}", message)
    with pytest.raises(SystemExit) as exc:
        gh_json("repos/o/r", run)
    assert (exc.value.code, calls, sleeps) == (message, [_GH_JSON_ARGV], [])


_MERGES_ARGV = [
    "gh",
    "api",
    "graphql",
    "-f",
    (
        "query=query($owner: String!, $name: String!) { repository(owner: $owner, name: $name) { "
        "p12: pullRequest(number: 12) { number merged headRefOid mergeCommit { oid } } "
        "p15: pullRequest(number: 15) { number merged headRefOid mergeCommit { oid } } } }"
    ),
    "-f",
    "owner=o",
    "-f",
    "name=r",
]
_MERGES_ANSWER = json.dumps(
    {
        "data": {
            "repository": {
                "p12": {
                    "number": 12,
                    "merged": True,
                    "headRefOid": "1" * 40,
                    "mergeCommit": {"oid": "2" * 40},
                },
                "p15": {"number": 15, "merged": False, "headRefOid": "3" * 40, "mergeCommit": None},
            }
        }
    }
)


def test_pull_merges_reads_each_number_once_in_ascending_order(sleeps):
    """The whole argv, hand-written. Mutations: drop `mergeCommit { oid }` from `MERGE_FIELDS`;
    alias the numbers unsorted or once per listing; pass `--jq` -- each changes the argv."""
    calls, run = _answering(_MERGES_ANSWER)
    assert (pull_merges("o/r", [15, 12, 12], run), calls) == (
        {12: (12, True, "1" * 40, "2" * 40), 15: (15, False, "3" * 40, None)},
        [_MERGES_ARGV],
    )


def test_pull_merges_retries_a_transient_failure(sleeps):
    """A 502 on gh's second line is retried. Mutation: raise the refusal inside the retried
    function -- its text no longer reads as transient, and the 502 refuses."""
    failed = "::error::command failed (1): gh api graphql\nHTTP 502: Bad Gateway"
    calls, run = _answering(_MERGES_ANSWER, failed)
    assert (pull_merges("o/r", [12, 15], run)[12], calls, sleeps) == (
        (12, True, "1" * 40, "2" * 40),
        [_MERGES_ARGV, _MERGES_ARGV],
        [2],
    )


@pytest.mark.parametrize(
    ("numbers", "answer", "cause"),
    [
        pytest.param([True], "", "not a pull request number: True", id="bool"),
        pytest.param([0], "", "not a pull request number: 0", id="zero"),
        pytest.param([12], "<html>", "not JSON", id="not-json"),
        pytest.param([12], "[]", "no repository in the answer", id="not-an-object"),
        pytest.param([12], '{"data": {"repository": {}}}', "no answer for #12", id="no-alias"),
        pytest.param(
            [12],
            json.dumps(
                {
                    "data": {
                        "repository": {
                            "p12": {**json.loads(_MERGES_ANSWER)["data"]["repository"]["p15"]}
                        }
                    }
                }
            ),
            "#12 answered as #15",
            id="mis-keyed",
        ),
        pytest.param(
            [12],
            json.dumps(
                {
                    "data": {
                        "repository": {
                            "p12": {
                                "number": 12,
                                "merged": True,
                                "headRefOid": "1" * 40,
                                "mergeCommit": {"oid": "2" * 40, "url": "x"},
                            }
                        }
                    }
                }
            ),
            'unreadable merge state: {"number": 12, "merged": true, "headRefOid": "'
            + "1" * 40
            + '", "mergeCommit": {"oid": "'
            + "2" * 40
            + '", "url": "x"}}',
            id="merge-commit-extra-key",
        ),
    ],
)
def test_pull_merges_refuses_what_it_cannot_read(sleeps, numbers, answer, cause):
    """Each refusal names its cause only. Mutations: test numbers by `isinstance(n, int)` --
    bool is read; drop the alias-number compare -- mis-keyed confirms #15 as #12; compare
    `mergeCommit` by its `oid` alone -- the extra key is read."""
    calls, run = _answering(answer)
    with pytest.raises(SystemExit) as exc:
        pull_merges("o/r", numbers, run)
    listed = ", ".join(f"#{n}" for n in numbers)
    assert exc.value.code == (
        f"::error::could not read the merge state of pull request(s) {listed} ({cause})"
    )


def test_pull_merges_reads_nothing_for_no_numbers(sleeps):
    """Mutation: drop the early return -- an aliasless query is sent."""
    calls, run = _answering("{}")
    assert (pull_merges("o/r", [], run), calls) == ({}, [])


def test_pull_merges_lists_an_invalid_read_sorted_and_distinct(sleeps):
    """The invalid-number refusal lists the numbers as every other refusal does. Mutation: list
    the raw numbers -- `#15, #0, #15`."""
    calls, run = _answering("")
    with pytest.raises(SystemExit) as exc:
        pull_merges("o/r", [15, 0, 15], run)
    assert calls == []
    assert exc.value.code == (
        "::error::could not read the merge state of pull request(s) #0, #15 (not a pull request "
        "number: 0)"
    )


_PULL_ARGV = ["gh", "api", "repos/o/r/pulls/7"]
#: A failure through the unprefixed `run` that `pr_head` defaults to.
_PULL_502 = "command failed (1): gh api repos/o/r/pulls/7\ngh: Bad Gateway (HTTP 502)"


def test_pr_head_retries_a_transient_failure(sleeps):
    """One read answers the head and the base branch. Mutations: read through
    `json.loads(run([...]))` directly -> the 502 raises; return `pull["head"]["ref"]` as the base
    -> red."""
    pull = {
        "head": {"sha": _SHA, "ref": "feature"},
        "draft": True,
        "state": "open",
        "base": {"ref": "main"},
    }
    calls, run = _answering(json.dumps(pull), _PULL_502)
    assert (pr_head("o/r", 7, run), calls, sleeps) == (
        (_SHA, True, "open", "main"),
        [_PULL_ARGV, _PULL_ARGV],
        [2],
    )


def test_pr_head_raises_one_unannotated_line_after_three_failures(sleeps):
    """Mutation: read through `json.loads(run([...]))` directly -> one call, no sleep."""
    calls, run = _answering("{}", _PULL_502, _PULL_502, _PULL_502)
    with pytest.raises(SystemExit) as exc:
        pr_head("o/r", 7, run)
    assert (exc.value.code, calls, sleeps) == (
        "command failed (1): gh api repos/o/r/pulls/7 | gh: Bad Gateway (HTTP 502)",
        [_PULL_ARGV] * 3,
        [2, 5],
    )


@pytest.mark.parametrize(
    ("base", "message"),
    [
        pytest.param(None, "pull request #7 has base ref None", id="null"),
        pytest.param("", "pull request #7 has base ref ''", id="empty"),
        pytest.param(["main"], "pull request #7 has base ref ['main']", id="list"),
        pytest.param({}, "unreadable pull request #7: KeyError('ref')", id="no-ref"),
    ],
)
def test_pr_head_refuses_a_base_ref_that_is_not_a_non_empty_string(base, message):
    """A base the summary cannot compare is a failed read, never a match. Mutations: drop the
    base check -- `null`, `empty` and `list` return; accept an empty string (`isinstance`
    alone) -- `empty` returns; read `pull["base"].get("ref")` -- `no-ref` reads as `null`."""
    pull = {"head": {"sha": _SHA}, "draft": False, "state": "open", "base": base}
    if not isinstance(base, dict):
        pull["base"] = {"ref": base}
    calls, run = _answering(json.dumps(pull))
    with pytest.raises(SystemExit) as exc:
        pr_head("o/r", 7, run)
    assert (exc.value.code, calls) == (message, [_PULL_ARGV])


def test_pr_head_refuses_a_pull_with_no_base():
    """Mutation: `pull.get("base", {}).get("ref", "main")` -- returns."""
    pull = {"head": {"sha": _SHA}, "draft": False, "state": "open"}
    calls, run = _answering(json.dumps(pull))
    with pytest.raises(SystemExit) as exc:
        pr_head("o/r", 7, run)
    assert exc.value.code == "unreadable pull request #7: KeyError('base')"


@pytest.mark.parametrize("sha", ["A" * 40, "a" * 39, "../x"])
def test_check_runs_refuses_a_bad_sha_before_any_call(sha):
    """Mutation: move `validate_head_sha` after the `run` call -- the double records a call."""
    calls, run = _recording()
    with pytest.raises(SystemExit) as exc:
        check_runs("o/r", sha, run=run)
    assert (str(exc.value), calls) == (
        f"::error::head SHA must be a 40-char lowercase hex SHA (got: {sha!r})",
        [],
    )


def test_command_data_escapes_percent_cr_and_lf():
    """Mutations: drop any one `replace`; or replace `%` last, which double-escapes `%0D`."""
    assert command_data("a%0Ab\r\nc%") == "a%250Ab%0D%0Ac%25"


def test_command_property_also_escapes_colon_and_comma():
    """Mutation: drop the `,` replacement -- red."""
    assert command_property("a%b\r\nc:d,e") == "a%25b%0D%0Ac%3Ad%2Ce"


def _raising(code):
    def main():
        raise SystemExit(code)

    return main


def _annotated(main, capsys):
    """(exit code, stderr) of `run_annotated(main)`; exit code None when it returns."""
    try:
        run_annotated(main)
        code = None
    except SystemExit as exc:
        code = exc.code
    return code, capsys.readouterr().err


def test_run_annotated_prints_a_refusal_as_one_escaped_command(capsys):
    """A literal `%0A` or `%25` in a stack path stays verbatim in the annotation, and every line
    of a multi-line refusal reaches it. Mutation: print `code` unescaped -- red."""
    main = _raising("::error::needs a%0Ab\n- 100%25 x")
    assert _annotated(main, capsys) == (1, "::error::needs a%250Ab%0A- 100%2525 x\n")


def test_run_annotated_ends_a_line_at_cr_lf_and_crlf(capsys):
    """The `refusal` output splits lines with the same `splitlines`, so the two surfaces agree
    on where a line ends. Mutation: split on `"\\n"` only -- `%0D` appears."""
    main = _raising("::error::first\r\nsecond\rthird")
    assert _annotated(main, capsys) == (1, "::error::first%0Asecond%0Athird\n")


def test_run_annotated_drops_trailing_empty_lines(capsys):
    """A refusal ending in newlines, alone or before another error, prints no trailing `%0A`.
    Mutation: drop the `rstrip` -- red."""
    main = _raising("::error::first\n\n::error::second\n\n")
    assert _annotated(main, capsys) == (1, "::error::first\n::error::second\n")


def test_run_annotated_prints_each_joined_error_as_its_own_command(capsys):
    """The `"\\n".join(errors)` shape of `build-matrix` and `env-config`: each error stays its
    own annotation, carrying the lines under it. Mutation: one chunk for the whole code -- red."""
    main = _raising("::error::first\nmore\n::error::second")
    assert _annotated(main, capsys) == (1, "::error::first%0Amore\n::error::second\n")


def test_run_annotated_puts_a_failed_commands_whole_stderr_in_one_annotation(capsys):
    """A `_run` failure carries the tool's stderr on the lines under its first. Deliberate: the
    annotation is where a reader looks, and doctor's harvest bounds the row it renders.
    Mutation: print `code` unescaped -- red."""
    main = _raising("::error::command failed (1): gh api x\nHTTP 404\nnot found")
    assert _annotated(main, capsys) == (
        1,
        "::error::command failed (1): gh api x%0AHTTP 404%0Anot found\n",
    )


@pytest.mark.parametrize("code", [0, 3, "plain"])
def test_run_annotated_passes_any_other_exit_through(capsys, code):
    """Mutation: treat every `str` code as an annotation -- the `plain` case red."""
    assert _annotated(_raising(code), capsys) == (code, "")


def test_run_annotated_returns_when_main_returns(capsys):
    """Mutation: `raise SystemExit(1)` after `main()` returns -- red."""
    assert _annotated(lambda: None, capsys) == (None, "")


def test_run_annotated_passes_its_arguments_to_main():
    """The arguments after `main` reach `main` unchanged. Mutation: call `main()` without
    `*args` -- red."""
    calls = []
    run_annotated(lambda *a: calls.append(a), ["refresh", "x"], "y")
    assert calls == [(["refresh", "x"], "y")]


@pytest.mark.parametrize(
    ("argv", "usage", "expected"),
    [
        (["x"], "demo", (1, "", "::error::usage: demo\n", [])),
        ([], "demo", (None, "", "", ["ran"])),
        (["x"], None, (None, "", "", ["ran"])),
    ],
    ids=["argument", "no-argument", "no-usage"],
)
def test_run_annotated_refuses_any_argument_when_given_a_usage(
    monkeypatch, capsys, argv, usage, expected
):
    """Mutations: drop the check -- argument red; move it after `main(*args)` -- argument red,
    `main` ran; drop `usage is not None` -- no-usage red; test `args` instead of
    `sys.argv[1:]` -- argument red."""
    calls = []
    monkeypatch.setattr(sys, "argv", ["demo", *argv])
    try:
        run_annotated(lambda: calls.append("ran"), usage=usage)
        code = None
    except SystemExit as exc:
        code = exc.code
    out, err = capsys.readouterr()
    assert (code, out, err, calls) == expected


def _refusal_output(monkeypatch, tmp_path, main, **switch):
    """(exit code, `GITHUB_OUTPUT` bytes) of `run_annotated(main, **switch)`. Bytes, because a
    text read would turn a CR into a line end and hide one written into the value."""
    out = tmp_path / "out.txt"
    out.write_bytes(b"")
    monkeypatch.setenv("GITHUB_OUTPUT", str(out))
    with pytest.raises(SystemExit) as exc:
        run_annotated(main, **switch)
    return exc.value.code, out.read_bytes()


def test_run_annotated_writes_the_whole_first_error_as_the_refusal_output(monkeypatch, tmp_path):
    """Joined errors share one output: the first error, prefix removed, its lines stripped and
    joined by a space. Mutations: drop the `write_outputs` call -- empty; keep only the first
    line -- `first`; write the last error -- `second`."""
    main = _raising("::error::first\n  more \n\n::error::second")
    assert _refusal_output(monkeypatch, tmp_path, main, refusal_output=True) == (
        1,
        b"refusal=first more\n",
    )


def test_run_annotated_keeps_a_failed_commands_stderr_in_the_refusal_output(monkeypatch, tmp_path):
    """A `_run` failure's cause is on the lines under its first. Mutation: keep only the first
    line -- the `HTTP 404` cause is lost."""
    main = _raising("::error::command failed (1): gh api x\nHTTP 404\nnot found")
    assert _refusal_output(monkeypatch, tmp_path, main, refusal_output=True) == (
        1,
        b"refusal=command failed (1): gh api x HTTP 404 not found\n",
    )


def test_run_annotated_ends_a_refusal_output_line_at_a_lone_cr(monkeypatch, tmp_path):
    """The output splits lines as the annotation does, so no CR reaches the value. A CRLF and an
    LF end a line too, but their split cannot differ after the strip; the lone CR is what pins
    `splitlines`. Mutation: split on `"\\n"` only -- `second\\rthird` stays inside the value."""
    main = _raising("::error::first\r\nsecond\rthird\n::error::x")
    assert _refusal_output(monkeypatch, tmp_path, main, refusal_output=True) == (
        1,
        b"refusal=first second third\n",
    )


def test_run_annotated_marks_a_refused_exit_as_refused_by_rule(monkeypatch, tmp_path):
    """A `Refused` writes both outputs and still exits 1. Mutations: never write
    `refused_by_rule` -- the one `refusal` line; return instead of exiting 1 for a `Refused`
    -- nothing raised."""
    main = _raising_refused("::error::apply refused: 1 cell(s) behind main")
    assert _refusal_output(monkeypatch, tmp_path, main, refusal_output=True) == (
        1,
        b"refusal=apply refused: 1 cell(s) behind main\nrefused_by_rule=true\n",
    )


def test_run_annotated_writes_no_refused_by_rule_for_a_plain_refusal(monkeypatch, tmp_path):
    """Mutation: write `refused_by_rule` for every `::error::` exit -- a second line."""
    main = _raising("::error::command failed (1): gh api x")
    assert _refusal_output(monkeypatch, tmp_path, main, refusal_output=True) == (
        1,
        b"refusal=command failed (1): gh api x\n",
    )


def _raising_refused(code):
    def main():
        raise Refused(code)

    return main


def test_run_annotated_prints_the_annotation_before_it_writes_the_refusal_output(
    monkeypatch, capsys
):
    """A write that fails (`GITHUB_OUTPUT` unset, an `OSError`) cannot cost the annotation.
    Mutation: write the output before printing -- the annotation is missing."""

    def fail(**pairs):
        raise OSError("GITHUB_OUTPUT not writable")

    monkeypatch.setattr("_shipmate.write_outputs", fail)
    with pytest.raises(OSError):
        run_annotated(_raising("::error::first\nmore"), refusal_output=True)
    assert capsys.readouterr().err == "::error::first%0Amore\n"


def test_run_annotated_cuts_the_refusal_output_at_the_reason_cap(monkeypatch, tmp_path):
    """An env var holding the value must stay under Linux's 128 KiB per-string limit, or the
    step reading it fails at exec. Mutation: drop the `REASON_CAP` cut -- red."""
    main = _raising("::error::" + "x" * 3998 + "\nyz tail")
    assert _refusal_output(monkeypatch, tmp_path, main, refusal_output=True) == (
        1,
        b"refusal=" + b"x" * 3998 + b" y\nrefusal_cut=true\n",
    )


@pytest.mark.parametrize(
    ("length", "logged"),
    [(4000, ""), (4001, "x" * 3999 + " y")],
    ids=["at the cap", "one past"],
)
def test_a_cut_refusal_is_logged_whole_in_a_stop_block_first(
    monkeypatch, tmp_path, capsys, whole_block, length, logged
):
    """The runner cuts an `::error::` line at 4,096 UTF-16 units in the log too, so a refusal past
    `REASON_CAP` is printed whole once, on one line inside a stop-commands block, before its
    annotation; one at the cap is not. Mutations: drop the plain print -- the second, red; print
    the reason with its line ends -- the second, red; print it after the annotation -- red."""
    main = _raising("::error::" + "x" * (length - 2) + "\n y")
    _refusal_output(monkeypatch, tmp_path, main, refusal_output=True)
    annotation = "::error::" + "x" * (length - 2) + "%0A y\n"
    assert capsys.readouterr().err == (logged and whole_block(logged)) + annotation


@pytest.mark.parametrize(
    ("length", "written"),
    [
        (4000, b"refusal=" + b"x" * 4000 + b"\n"),
        (4001, b"refusal=" + b"x" * 4000 + b"\nrefusal_cut=true\n"),
    ],
    ids=["at the cap", "one past"],
)
def test_a_refusal_longer_than_the_cap_is_marked_cut(monkeypatch, tmp_path, length, written):
    """A text of exactly `REASON_CAP` characters is whole and unmarked; one character more is
    cut and marked in the same write. Mutations: compare `>=` in place of `>` -- the first gains
    the mark, red; drop the mark -- the second loses it, red."""
    main = _raising("::error::" + "x" * length)
    assert _refusal_output(monkeypatch, tmp_path, main, refusal_output=True) == (1, written)


def test_a_plain_refusal_copy_runs_no_command_between_stop_and_resume(
    monkeypatch, tmp_path, capsys, stop_mark
):
    """The runner parses `##[` anywhere in a plain line and `::` at its start, so the
    `whole refusal:` copy of a branch-controlled reason is written unchanged between
    `::stop-commands::<token>` and `::<token>::`, one token drawn from `_stop_token` per block.
    Mutations: drop the stop line -- red; write a fixed token in place of `_stop_token()` --
    red."""
    reason = "##[warning]x ###[ ##[##[ ::error::y " + "y" * 4000
    _refusal_output(monkeypatch, tmp_path, _raising("::error::" + reason), refusal_output=True)
    assert capsys.readouterr().err == (
        "::stop-commands::5f0c9a1e2b7d4c3a8e6f1b2d9c0a7e4f\n"
        "whole refusal: ##[warning]x ###[ ##[##[ ::error::y " + "y" * 4000 + "\n"
        "::5f0c9a1e2b7d4c3a8e6f1b2d9c0a7e4f::\n"
        "::error::##[warning]x ###[ ##[##[ ::error::y " + "y" * 4000 + "\n"
    )
    assert len(stop_mark) == 1


def test_each_stop_token_is_drawn_from_token_hex(monkeypatch):
    """A guessable token lets branch-controlled text resume commands inside the block, so each
    token is what `secrets.token_hex(16)` returned for that call. Mutation: return a fixed or
    counted token -- red."""
    drawn = []

    def token_hex(n):
        drawn.append(f"{n}-{len(drawn)}")
        return drawn[-1]

    monkeypatch.setattr("_shipmate.secrets.token_hex", token_hex)
    assert [_shipmate._stop_token(), _shipmate._stop_token()] == ["16-0", "16-1"]
    assert drawn == ["16-0", "16-1"]


class _Stream:
    """A stream recording `(name, call, text)` in the shared `events`; `fail` raises on a write
    of that text, `fail_flush` on every flush."""

    def __init__(self, name, events, fail=None, fail_flush=False):
        self.name, self.events, self.fail, self.fail_flush = name, events, fail, fail_flush

    def write(self, text):
        self.events.append((self.name, "write", text))
        if text == self.fail:
            raise OSError("broken pipe")

    def flush(self):
        self.events.append((self.name, "flush", None))
        if self.fail_flush:
            raise OSError("broken pipe")


def _streams(monkeypatch, fail=None, fail_flush=False):
    events = []
    monkeypatch.setattr(sys, "stdout", _Stream("out", events, fail_flush=fail_flush))
    monkeypatch.setattr(sys, "stderr", _Stream("err", events, fail=fail))
    return events


def test_write_stopped_flushes_both_streams_then_the_opener_before_the_body(monkeypatch, stop_mark):
    """Buffered output written earlier must not land inside the block, and the opener must
    reach the runner before the body. Mutations: drop the `sys.stdout` flush; drop the flush
    after the opener; write the opener with the body -- each red."""
    events = _streams(monkeypatch)
    _shipmate.write_stopped("a\n")
    assert events == [
        ("out", "flush", None),
        ("err", "flush", None),
        ("err", "write", "::stop-commands::5f0c9a1e2b7d4c3a8e6f1b2d9c0a7e4f\n"),
        ("err", "flush", None),
        ("err", "write", "a\n"),
        ("err", "write", "::5f0c9a1e2b7d4c3a8e6f1b2d9c0a7e4f::\n"),
        ("err", "flush", None),
    ]
    assert len(stop_mark) == 1


def test_write_stopped_writes_the_block_when_a_pre_flush_raises(monkeypatch, stop_mark):
    """A stdout that cannot flush does not cost the block. Mutation: flush `sys.stdout` outside
    the suppression -- red."""
    events = _streams(monkeypatch, fail_flush=True)
    _shipmate.write_stopped("a\n")
    assert [e for e in events if e[1] == "write"] == [
        ("err", "write", "::stop-commands::5f0c9a1e2b7d4c3a8e6f1b2d9c0a7e4f\n"),
        ("err", "write", "a\n"),
        ("err", "write", "::5f0c9a1e2b7d4c3a8e6f1b2d9c0a7e4f::\n"),
    ]


def test_write_stopped_resumes_on_its_own_line_after_a_body_with_no_line_end(capsys, stop_mark):
    """The runner reads `::<token>::` only at a line start. Mutation: write the resume marker
    without the newline -- red."""
    _shipmate.write_stopped("a")
    assert capsys.readouterr().err == (
        "::stop-commands::5f0c9a1e2b7d4c3a8e6f1b2d9c0a7e4f\na\n"
        "::5f0c9a1e2b7d4c3a8e6f1b2d9c0a7e4f::\n"
    )


def test_write_stopped_resumes_on_a_fresh_line_when_the_body_write_raises(monkeypatch, stop_mark):
    """Commands stay stopped for the rest of the step unless the resume marker starts a line,
    and a failed write may have left part of a line. Mutations: write the resume marker outside
    `finally`; mark the body ended before writing it -- each red."""
    events = _streams(monkeypatch, fail="a\n")
    with pytest.raises(OSError):
        _shipmate.write_stopped("a\n")
    assert events[-2:] == [
        ("err", "write", "\n::5f0c9a1e2b7d4c3a8e6f1b2d9c0a7e4f::\n"),
        ("err", "flush", None),
    ]


def test_write_stopped_resumes_on_a_fresh_line_when_the_opener_write_raises(monkeypatch, stop_mark):
    """A failed opener write may have reached the runner in part. Mutation: write the opener
    before the `try` -- red."""
    events = _streams(monkeypatch, fail="::stop-commands::5f0c9a1e2b7d4c3a8e6f1b2d9c0a7e4f\n")
    with pytest.raises(OSError):
        _shipmate.write_stopped("a\n")
    assert events[-2:] == [
        ("err", "write", "\n::5f0c9a1e2b7d4c3a8e6f1b2d9c0a7e4f::\n"),
        ("err", "flush", None),
    ]


def test_a_failed_whole_refusal_copy_still_prints_the_annotations(monkeypatch, tmp_path, stop_mark):
    """The annotations carry the refusal; the copy before them is best effort. Mutation: drop the
    suppression around `write_stopped` in `_log_whole` -- red."""
    body = "whole refusal: " + "z" * 4097 + "\n"
    events = _streams(monkeypatch, fail=body)
    main = _raising("::error::" + "z" * 4097)
    assert _refusal_output(monkeypatch, tmp_path, main, refusal_output=True)[0] == 1
    assert events[-2:] == [
        ("err", "write", "::error::" + "z" * 4097 + "\n"),
        ("err", "flush", None),
    ]


def test_a_secret_holding_a_legacy_marker_stays_whole_in_the_plain_refusal_copy(
    capsys, whole_block
):
    """The runner masks a registered secret by its exact value, so a reason holding one, here
    `abc##[xyz`, is logged unchanged inside the stop block. Mutation: rewrite `##[` as `# #[`
    -- red."""
    _shipmate._log_whole([["abc##[xyz " + "z" * 4097]], "abc##[xyz", False)
    assert capsys.readouterr().err == whole_block("abc##[xyz " + "z" * 4097)


@pytest.mark.parametrize(
    ("message", "logged", "written"),
    [
        ("😀" * 2048, "", "refusal=" + "😀" * 2048 + "\n"),
        ("x" + "😀" * 2048, "x" + "😀" * 2048, "refusal=x" + "😀" * 2048 + "\n"),
        ("%" * 1400, "", "refusal=" + "%" * 1400 + "\n"),
    ],
    ids=["4,096 units", "4,097 units", "escaped past, unescaped under"],
)
def test_an_annotation_past_the_runners_cut_is_logged_whole(
    monkeypatch, tmp_path, capsys, whole_block, message, logged, written
):
    """The runner cuts an annotation's decoded message at 4,096 UTF-16 units, so a refusal under
    `REASON_CAP` characters whose first message passes that is printed whole first, without the
    `refusal_cut` mark; one at 4,096 units is not, nor one only its escaping takes past.
    Mutations: count `len(message)` in place of UTF-16 units -- the 4,097 case, red; count the
    escaped line, prefix and `command_data` -- the `%` case, red; compare `>=` -- the 4,096 case,
    red; mark `refusal_cut` on either trigger -- the 4,097 case, red."""
    main = _raising("::error::" + message)
    out = _refusal_output(monkeypatch, tmp_path, main, refusal_output=True)
    assert out == (1, written.encode())
    annotation = "::error::" + message.replace("%", "%25") + "\n"
    assert capsys.readouterr().err == (logged and whole_block(logged)) + annotation


def _raising_with_refusal(code, refusal):
    def main():
        exc = SystemExit(code)
        exc.refusal = refusal
        raise exc

    return main


def test_a_later_annotation_past_the_runners_cut_logs_every_annotation_whole(
    monkeypatch, tmp_path, capsys, whole_block
):
    """A short first annotation does not hide a second the runner cuts: every annotation is
    logged whole, in order. Mutation: measure only the first annotation -- red."""
    main = _raising("::error::short\n::error::" + "y" * 4097)
    _refusal_output(monkeypatch, tmp_path, main, refusal_output=True)
    assert capsys.readouterr().err == (
        whole_block("short", "y" * 4097) + "::error::short\n::error::" + "y" * 4097 + "\n"
    )


def test_a_lone_surrogate_in_a_later_annotation_is_measured_not_raised_on(capsys):
    """A lone surrogate counts as one UTF-16 unit, so measuring it raises nothing before the
    annotations print, and a short message logs no `whole refusal:` line. Mutation: drop
    `surrogatepass` -- red."""
    _shipmate._log_whole([["short"], ["\ud800"]], "short", False)
    assert capsys.readouterr().err == ""


def test_a_refusal_attribute_does_not_replace_the_cut_annotation_in_the_log(
    monkeypatch, tmp_path, capsys, whole_block
):
    """A `refusal` attribute shorter than the annotation is the output, while the log line holds
    the annotation's whole text. Mutation: print `reason` in place of the annotations -- red."""
    main = _raising_with_refusal("::error::" + "z" * 4097, "brief")
    assert _refusal_output(monkeypatch, tmp_path, main, refusal_output=True) == (
        1,
        b"refusal=brief\n",
    )
    assert capsys.readouterr().err == (whole_block("z" * 4097) + "::error::" + "z" * 4097 + "\n")


def test_a_refusal_attribute_past_the_cap_is_logged_whole_before_the_annotations(
    monkeypatch, tmp_path, capsys, whole_block
):
    """A `refusal` attribute past `REASON_CAP` is cut in the output, so its whole text gets its
    own line before the annotation's. Mutation: drop the attribute's line -- red."""
    main = _raising_with_refusal("::error::short", "o" * 4001)
    _refusal_output(monkeypatch, tmp_path, main, refusal_output=True)
    assert capsys.readouterr().err == (whole_block("o" * 4001, "short") + "::error::short\n")


@pytest.mark.parametrize("code", [1, "plain"])
def test_run_annotated_writes_no_refusal_output_for_another_exit(monkeypatch, tmp_path, code):
    """A crash or a non-refusal exit leaves the comment as it is without a refusal. Mutation:
    write the output before the `::error::` check -- red."""
    main = _raising(code)
    assert _refusal_output(monkeypatch, tmp_path, main, refusal_output=True) == (code, b"")


def test_run_annotated_writes_no_refusal_output_without_the_switch(monkeypatch, tmp_path):
    """Mutation: write the output whatever `refusal_output` says -- red."""
    main = _raising("::error::first")
    assert _refusal_output(monkeypatch, tmp_path, main) == (1, b"")


def test_write_outputs_opens_the_file_for_lf_lines(monkeypatch, tmp_path):
    """Text mode would end each line in CRLF on Windows. Mutation: drop `newline="\\n"` -- red."""
    path = str(tmp_path / "out.txt")
    monkeypatch.setenv("GITHUB_OUTPUT", path)
    calls = []

    def recorder(*args, **kwargs):
        calls.append((args, kwargs))
        return io.StringIO()

    monkeypatch.setattr("_shipmate.open", recorder, raising=False)
    write_outputs(a="1")
    assert calls == [((path, "a"), {"encoding": "utf-8", "newline": "\n"})]


def test_print_annotated_prints_each_error_escaped_and_returns_its_lines(capsys):
    """`run_annotated`'s printer, called directly. Mutation: drop `command_data` -- red."""
    errors = print_annotated("::error::first\nmore 100%\n::error::second\n")
    assert capsys.readouterr().err == "::error::first%0Amore 100%25\n::error::second\n"
    assert errors == [["first", "more 100%"], ["second"]]


def test_event_payload_degrades_to_empty_dict(tmp_path):
    """Each of these reaches pr-facts' main() as {}, which has neither a pull request nor a
    `pr_number` and so refuses rather than emitting empty facts.

    Mutation: return `payload` without the `isinstance(payload, dict)` check -- the list case
    returns `[1, 2]`."""
    assert event_payload("") == {}
    assert event_payload(str(tmp_path / "absent.json")) == {}
    bad = tmp_path / "bad.json"
    bad.write_text("{not json", encoding="utf-8")
    assert event_payload(str(bad)) == {}
    listy = tmp_path / "list.json"
    listy.write_text("[1, 2]", encoding="utf-8")
    assert event_payload(str(listy)) == {}


@pytest.mark.parametrize(
    ("body", "action"),
    [
        pytest.param(None, "", id="unset"),
        pytest.param('{"action": "synchronize"}', "synchronize", id="push"),
        pytest.param('{"action": 1}', "", id="not-a-string"),
        pytest.param('{"inputs": {}}', "", id="dispatch"),
    ],
)
def test_event_action_reads_the_payloads_action_or_empty(tmp_path, monkeypatch, body, action):
    """Mutation: read `os.environ["GITHUB_EVENT_PATH"]` (the unset row raises KeyError).
    Mutation: drop the `isinstance(action, str)` check (the not-a-string row returns 1)."""
    if body is None:
        monkeypatch.delenv("GITHUB_EVENT_PATH", raising=False)
    else:
        path = tmp_path / "event.json"
        path.write_text(body, encoding="utf-8")
        monkeypatch.setenv("GITHUB_EVENT_PATH", str(path))
    assert event_action() == action


@pytest.mark.parametrize(
    ("stderr", "transient"),
    [
        ('Get "https://api.github.com/x": EOF', True),
        (
            'Get "https://api.github.com/x": net/http: request canceled (Client.Timeout exceeded)',
            True,
        ),
        ('Post "https://api.github.com/x": context deadline exceeded', True),
        (
            'Get "https://api.github.com/x": http2: server sent GOAWAY and closed the connection',
            True,
        ),
        ("gh: parse error: EOF marker missing (HTTP 422)", False),
    ],
    ids=["eof", "client-timeout", "deadline", "goaway", "eof-mid-line"],
)
def test_the_go_transport_errors_are_transient(stderr, transient):
    """Mutations, each run: drop one of `: EOF$`, `Client.Timeout exceeded`, `context deadline
    exceeded`, `GOAWAY` -> its row; drop the `$` anchor -> `eof-mid-line`."""
    exc = SystemExit(f"::error::command failed (1): gh api x\n{stderr}")
    assert is_transient(exc) is transient


def test_known_holders_names_the_known_ones_ascending_and_evict_release_appends_the_unknown():
    """`evict_release` and the summary comment's run wait name holders through
    `known_holders`. Mutations: drop its `sorted` -- red; keep the unknown holder (`if h is not
    None` dropped) -- red."""
    assert known_holders([12, None, 5, 12]) == ["#5", "#12"]
    assert evict_release([12, None, 5], "dev", "it") == (
        "release the locks #5, #12 and an unknown holder hold; applying it after that may "
        "overwrite what they applied to dev"
    )


# Shaped like `gh api 'repos/ship-iac/repo-example-stacks/actions/workflows/shipmate.yml/runs?
# event=workflow_dispatch&created=%3E%3D2026-11-15T22%3A47%3A48Z&per_page=100'` (2026-11-16).
_SINCE = "2026-11-15T22:47:48Z"
_SINCE_ARGV = [
    "gh",
    "api",
    (
        "repos/o/r/actions/workflows/shipmate.yml/runs?event=workflow_dispatch"
        "&created=%3E%3D2026-11-15T22%3A47%3A48Z&per_page=100&page=1"
    ),
]


def _dispatched(run_id, title, status="completed", login="shipmate-iac[bot]"):
    return {
        "id": run_id,
        "display_title": title,
        "event": "workflow_dispatch",
        "status": status,
        "conclusion": "success" if status == "completed" else None,
        "run_attempt": 1,
        "created_at": _SINCE,
        "actor": {"login": login},
    }


def _since(rows, pr="7", since=_SINCE, argv=None):
    argv = [] if argv is None else argv

    def gh(args):
        argv.append(args)
        if isinstance(rows, BaseException):
            raise rows
        return json.dumps({"total_count": len(rows), "workflow_runs": rows})

    return plan_runs_since("o/r", pr, since, run=gh), argv


def test_plan_runs_since_lists_every_status_and_actor_of_this_pull_requests_plans():
    """The read is one per-workflow `workflow_dispatch` listing from `since`, `>=` encoded.
    Rows: 9 another pull request whose number starts with 7; 3 an unparsed plan of #7 with a
    ref; 4 an unparsed apply title; 6 an unparsed plan of #8; 2 a human's completed plan; 7 an
    event-titled run of #7. Mutations: drop the `created=` filter (the argv differs); ignore
    prefix-matching unparsed titles (3 drops); count every unparsed title (4, 6, 7 and 9 join);
    widen the prefix to `plan|synchronize` (7 joins); match the prefix without its
    trailing space (`plan pr=7` matches 9's `plan pr=70 ref=x`); drop the pull request filter
    (5 of #8 joins); keep only live runs (2 drops); sort by listing order (8 before 2)."""
    rows = [
        _dispatched(9, "shipmate · plan pr=70 ref=x comment="),
        _dispatched(5, "shipmate · plan pr=8 ref= comment="),
        _dispatched(3, "shipmate · plan pr=7 ref=x comment=", status="queued"),
        _dispatched(4, "shipmate · apply pr=7 ref=x comment="),
        _dispatched(6, "shipmate · plan pr=8 ref=x comment="),
        _dispatched(8, "shipmate · plan pr=7 ref= comment=11", status="in_progress"),
        _dispatched(2, "shipmate · plan pr=7 ref= comment=", login="octocat"),
        _dispatched(7, "shipmate · synchronize pr=7 ref= comment="),
    ]
    (runs, complete), argv = _since(rows)
    assert ([r["id"] for r in runs], complete) == ([2, 3, 8], True)
    assert argv == [_SINCE_ARGV]


def test_plan_runs_since_refuses_an_int_pull_request_number_before_any_read():
    """`cell-lock` holds the number as an int, and a parsed title's is a str: an int matches no
    run and the read fails open. Mutations: drop the boundary check (the read is made and the int
    reaches `re.escape`, a `TypeError`); drop only `plan_runs_since`'s call of it (the read is
    made before `_plans_of` raises)."""
    argv = []
    with pytest.raises(ValueError, match=r"pull request number 7 is not a decimal str"):
        _since([_dispatched(2, "shipmate · plan pr=7 ref= comment=")], pr=7, argv=argv)
    assert argv == []


@pytest.mark.parametrize(
    "since",
    [None, "", "2026-11-15 22:47:48", "2026-11-15T22:47:48Z\n", "2026-11-15T22:47:48.5Z", "x"],
)
def test_plan_runs_since_reads_nothing_from_a_malformed_timestamp(since):
    """GitHub answers a malformed `created` filter with an empty listing (probed 2026-11-16), so
    the read would count no run. Mutation: drop the timestamp check (the read is made and
    answers complete); `re.match` for `fullmatch` with a `$` anchor (the trailing newline
    passes)."""
    rows = [_dispatched(2, "shipmate · plan pr=7 ref= comment=")]
    assert _since(rows, since=since) == (([], False), [])


def test_plan_runs_since_is_incomplete_over_a_failed_read_or_an_unshaped_run(capsys):
    """Mutations: answer a failed page as complete; count a run with no title as complete
    (the shaped run 3 is still returned)."""
    assert _since(SystemExit("::error::gh failed"))[0] == ([], False)
    rows = [_dispatched(3, "shipmate · plan pr=7 ref= comment="), {"id": 4, "status": "queued"}]
    runs, complete = _since(rows)[0]
    assert ([r["id"] for r in runs], complete) == ([3], False)


@pytest.mark.parametrize(
    "total",
    [
        pytest.param(1, id="more-advertised"),
        pytest.param(None, id="missing"),
        pytest.param(True, id="bool"),
    ],
)
def test_plan_runs_since_is_incomplete_when_the_listing_returns_another_count_than_it_advertises(
    total, capsys
):
    """A listing advertising one run and returning none hides it. Mutations: drop the count
    check (more-advertised answers complete); skip it when `total_count` is absent (missing);
    accept a bool count (`True == 1`, so bool passes)."""
    argv = []

    def gh(args):
        argv.append(args)
        rows = [_dispatched(2, "shipmate · plan pr=7 ref= comment=")] if total is True else []
        body = {"workflow_runs": rows}
        if total is not None:
            body["total_count"] = total
        return json.dumps(body)

    assert plan_runs_since("o/r", "7", _SINCE, run=gh) == ([], False)
    assert "::warning::" in capsys.readouterr().err


def test_status_text_reads_a_listed_status_as_words():
    """Mutations: drop the `_` replacement; drop `one_line` (the newline survives)."""
    assert status_text("in_progress") == "in progress"
    assert status_text("a\nb") == "a | b"


def test_a_gh_call_gets_a_timeout_and_git_and_terramate_get_none():
    """Mutations: give `git` the gh timeout (git reads 120); ignore the `timeout` override (the
    override reads 1030); bound `--paginate` by `_MAX_PAGES` (it reads 220)."""
    assert [
        gh_timeout(["gh", "api", "x"]),
        gh_timeout(["gh", "api", "--paginate", "x"]),
        gh_timeout(["gh", "api", "--paginate", "x"], 300),
        gh_timeout(["git", "fetch"]),
        gh_timeout(["terramate", "list"]),
    ] == [120, 1030, 300, None, None]


def test_run_hands_the_timeout_to_the_child(monkeypatch):
    """Mutation: drop `timeout=` from `run`'s `subprocess.run` call (the fake reads None)."""
    seen = []

    def fake(args, **kwargs):
        seen.append(kwargs["timeout"])
        return subprocess.CompletedProcess(args, 0, b"", b"")

    monkeypatch.setattr(subprocess, "run", fake)
    run(["gh", "api", "x"])
    run(["git", "fetch"])
    assert seen == [120, None]


#: How long the fake child takes to answer.
_ANSWER = 1


def _slow_child(calls, answer=_ANSWER):
    """A `subprocess.run` fake that times out below `answer` seconds and answers after them
    otherwise."""

    def fake(args, capture_output=False, input=None, env=None, timeout=None):
        calls.append(args)
        if timeout is not None and timeout < answer:
            raise subprocess.TimeoutExpired(args, timeout)
        time.sleep(answer)
        return subprocess.CompletedProcess(args, 0, b"late", b"")

    return fake


def test_a_gh_call_past_its_timeout_raises_gh_timeout_scrubbed(monkeypatch):
    """A 0.5 s bound prints as 1 s: whole seconds, rounded up. Mutations: drop `timeout=` from
    `run`'s `subprocess.run` call (the call answers `late`); build the message from the raw
    argv (the secret shows); print `{limit:g}` (`0.5 s`)."""
    calls = []
    monkeypatch.setattr(subprocess, "run", _slow_child(calls))
    with pytest.raises(GhTimeout) as exc:
        run(["gh", "api", "-f", "token=s3cret", "x"], secrets=["s3cret"], timeout=0.5)
    assert (type(exc.value), exc.value.code) == (
        GhTimeout,
        "gh did not answer within 1 s: gh api -f token=*** x",
    )


def _clock_at(monkeypatch, now):
    """Patch `_shipmate._clock` to read `now[0]`."""
    monkeypatch.setattr(_shipmate, "_clock", lambda: now[0])


def test_run_sends_nothing_with_no_time_left(monkeypatch):
    """Mutations: build the message from the raw argv (the secret shows); start the call anyway
    (the fake records it)."""
    now, calls = [0], []
    _clock_at(monkeypatch, now)
    monkeypatch.setattr(subprocess, "run", _slow_child(calls))
    with gh_deadline(10), pytest.raises(SystemExit) as exc:
        now[0] = 10
        run(["gh", "api", "-f", "token=s3cret", "x"], secrets=["s3cret"])
    assert (type(exc.value), exc.value.code, calls, is_transient(exc.value)) == (
        SystemExit,
        "not sent: no time left before the deadline: gh api -f token=*** x",
        [],
        False,
    )


def test_run_annotated_keeps_a_timeouts_type(monkeypatch):
    """`_run` under a 10 s deadline 4 s in: the call gets 6 s. Mutations: re-raise it as a plain
    `SystemExit` in `_run`; drop the `::error::` prefix."""
    now = [0]
    _clock_at(monkeypatch, now)
    monkeypatch.setattr(subprocess, "run", _slow_child([], answer=7))
    with gh_deadline(10), pytest.raises(SystemExit) as exc:
        now[0] = 4
        _run(["gh", "api", "x"])
    assert (type(exc.value), exc.value.code) == (
        GhTimeout,
        "::error::gh did not answer within 6 s: gh api x",
    )


_TIMED_OUT = "gh did not answer within 120 s: gh api x"


def test_retried_resends_after_a_timeout_and_create_retried_does_not(sleeps):
    """A timed-out call has an unknown outcome: a read is asked again, a create is not.
    Mutation: classify by text only in `is_transient` (the one-line message is not transient,
    so `retried` raises after one call)."""
    calls = []

    def call():
        calls.append(None)
        if len(calls) == 1:
            raise GhTimeout(_TIMED_OUT)
        return "x"

    assert retried(call) == "x"
    calls.clear()
    with pytest.raises(GhTimeout):
        create_retried(call)
    assert (len(calls), sleeps) == (1, [2])


def test_a_nested_deadline_never_raises_the_outer_one(monkeypatch):
    """Under a 10 s deadline 4 s in, a gh call gets 6 s, a nested 60 s deadline included.
    Mutation: set the nested deadline without the min with the outer one (it reads 60)."""
    now = [0]
    _clock_at(monkeypatch, now)
    with gh_deadline(10):
        now[0] = 4
        outer = gh_timeout(["gh", "api", "x"])
        with gh_deadline(60):
            nested = gh_timeout(["gh", "api", "x"])
        after = gh_timeout(["gh", "api", "x"])
    assert (outer, nested, after, gh_timeout(["gh", "api", "x"])) == (6, 6, 6, 120)


def test_a_deadline_left_by_an_exception_restores_the_outer_one(monkeypatch):
    """Mutation: restore the outer deadline outside a `finally` (the inner 5 s stays)."""
    _clock_at(monkeypatch, [0])
    with gh_deadline(10):
        with pytest.raises(ValueError), gh_deadline(5):
            raise ValueError
        assert gh_timeout(["gh", "api", "x"]) == 10


def test_retried_re_raises_the_failure_when_too_little_time_is_left_to_retry(monkeypatch, sleeps):
    """A 502 at 3 s before the deadline: a retry after the 2 s sleep would have 1 s, less than
    `MIN_RETRY_CALL`, so the 502 itself re-raises. Mutation: check only the sleep against the
    deadline (`_past_deadline(delay)`) -- the retry is called and returns `x`."""
    now = [0]
    _clock_at(monkeypatch, now)
    calls, call = _failing(_BAD_GATEWAY)
    with gh_deadline(10), pytest.raises(SystemExit) as exc:
        now[0] = 7
        retried(call)
    assert (exc.value.code, len(calls), sleeps) == (_BAD_GATEWAY, 1, [])


def test_a_rate_limit_wait_past_the_deadline_is_not_taken(monkeypatch, sleeps):
    """A 60 s wait does not fit a 30 s deadline: nothing is spent or slept and the write
    re-raises. Mutations: drop the deadline check in `rate_limit_wait` (a 60 s sleep); check it
    after spending (`spare` or the process budget drops)."""
    _clock_at(monkeypatch, [0])
    spare = [1]
    calls, call = _failing(_SECONDARY)
    with gh_deadline(30):
        waited = rate_limit_wait(SystemExit(_SECONDARY), spare)
        no_spare = rate_limit_wait(SystemExit(_SECONDARY))
        with pytest.raises(SystemExit):
            create_retried(call)
    assert (waited, no_spare, spare, _shipmate.rate_limit_spent["waits"]) == (False, False, [1], 0)
    assert (len(calls), sleeps) == (1, [])


def test_a_retry_sleep_past_the_deadline_is_not_taken(monkeypatch, sleeps, capsys):
    """With 1 s left, a transient read re-raises rather than sleep 2 s; with 29 s left it sleeps
    and retries. Mutation: drop the deadline check in `retried` (a 2 s sleep and a second call
    with 1 s left)."""
    now = [0]
    _clock_at(monkeypatch, now)
    with gh_deadline(30):
        calls, call = _failing(_BAD_GATEWAY)
        assert retried(call) == "x"
        now[0] = 29
        late_calls, late = _failing(_BAD_GATEWAY)
        with pytest.raises(SystemExit) as exc:
            retried(late)
    assert (len(calls), len(late_calls), exc.value.code, sleeps) == (2, 1, _BAD_GATEWAY, [2])
    assert capsys.readouterr().err.count("::notice::") == 1


def test_run_doubles_take_runs_keywords():
    """The `run` doubles passed in place of `run` accept its keyword-only `timeout`.
    Mutation: drop `timeout` from `Gh.__call__` in `test_cell_lock.py`."""

    def keywords(fn):
        params = inspect.signature(fn).parameters
        return {n: (params[n].kind, params[n].default) for n in ("timeout",) if n in params}

    want = {"timeout": (inspect.Parameter.KEYWORD_ONLY, None)}
    assert [keywords(run), keywords(Gh()), keywords(_JobsRun())] == [want] * 3


#: A level map whose first stage holds no cell.
_LEVEL = {"L0-W0": [], "L0-W1": [{"stack": "a", "environment": "dev"}]}


@pytest.mark.parametrize("raw", ["", "not json"], ids=["empty", "unparseable"])
def test_selected_stage_refuses_text_that_does_not_parse(raw):
    """Mutation: let the parse error escape -- a `JSONDecodeError` in place of the refusal, red."""
    with pytest.raises(SystemExit) as exc:
        selected_stage(raw, "", "")
    assert str(exc.value) == (
        "::error::the wave matrices did not parse as JSON (Expecting value: line 1 column 1 "
        "(char 0)), so no cell could be checked; refusing to continue."
    )


@pytest.mark.parametrize("raw", ["{}", "[]", "null", '["L0-W0"]'])
def test_selected_stage_refuses_anything_but_a_non_empty_object(raw):
    """Mutation: drop the refusal -- `{}` returns `{}`, red."""
    with pytest.raises(SystemExit) as exc:
        selected_stage(raw, "", "")
    assert str(exc.value) == (
        "::error::the wave matrices hold no stage, so no cell could be checked; this is a "
        "malformed hand-off rather than an empty run; refusing to continue."
    )


@pytest.mark.parametrize("stage", ["L0-W9", "L0-W0"], ids=["absent", "empty"])
def test_selected_stage_refuses_a_calling_stage_without_a_cell(stage):
    """Mutation: test `stage in waves` alone -- the `empty` case passes, red."""
    with pytest.raises(SystemExit) as exc:
        selected_stage(json.dumps(_LEVEL), "", stage)
    assert str(exc.value) == (
        f"::error::stage `{stage}` holds no cell in the wave matrices, so it cannot be checked; "
        "this is a malformed hand-off rather than an empty run; refusing to continue."
    )


def test_selected_stage_keeps_an_empty_stage_other_than_the_calling_one():
    """The first-stage and `lock` forms: no `stage`, or one that holds a cell. Mutation: refuse
    any empty stage of the map -- red."""
    assert selected_stage(json.dumps(_LEVEL), "", "") == _LEVEL
    assert selected_stage(json.dumps(_LEVEL), "", "L0-W1") == _LEVEL
    assert selected_stage(json.dumps(_LEVEL), "L0-W1", "L0-W1") == {"L0-W1": _LEVEL["L0-W1"]}


@pytest.mark.parametrize(
    ("stack", "slug"),
    [("stacks/app/eu", "stacks-app-eu"), ("stacks/app", "stacks-app"), (".", ".")],
)
def test_stack_slug_turns_each_slash_into_a_dash(stack, slug):
    """Mutation: `replace("/", "_")` -- red."""
    assert stack_slug(stack) == slug


_ROLE = "arn:aws:iam::1:role/x"
_GOOGLE_CRED = {"provider": "p", "service_account": "a@b"}
_AZURE_CRED = {"client_id": "c", "subscription_id": "s", "tenant_id": "t"}


@pytest.mark.parametrize(
    ("cred", "cloud"),
    [
        ({"role": _ROLE, "region": "eu-west-1"}, "aws"),
        ({}, "none"),
        (None, None),
        ([], None),
        ("", None),
        ({"role": _ROLE}, None),
        ({"region": "eu-west-1"}, None),
        ({"role": _ROLE, "region": "eu-west-1", "account": "1"}, None),
        ({"role": _ROLE, "region": ""}, None),
        ({"role": "", "region": "eu-west-1"}, None),
        ({"role": _ROLE, "region": 1}, None),
        ({"role": _ROLE, "region": None}, None),
        (_GOOGLE_CRED, "gcp"),
        ({**_GOOGLE_CRED, "role": _ROLE, "region": "eu-west-1"}, None),
        ({"provider": "p"}, None),
        ({"service_account": "a@b"}, None),
        ({"provider": "p", "region": "eu-west-1"}, None),
        ({"provider": "p", "service_account": ""}, None),
        ({"provider": "p", "service_account": None}, None),
        (_AZURE_CRED, "azure"),
        ({"client_id": "c", "tenant_id": "t"}, None),
        ({**_AZURE_CRED, "subscription_id": ""}, None),
        ({**_AZURE_CRED, **_GOOGLE_CRED}, None),
        ({**_AZURE_CRED, "region": "eu-west-1"}, None),
    ],
    ids=str,
)
def test_cred_cloud_admits_exactly_four_shapes(cred, cloud):
    """Mutations: read a falsy `cred` as `{}` (`None`, `[]`, `""` red); accept an empty string
    (both empty cases red); test for the two keys as a subset (the extra key red); drop the
    `isinstance(value, str)` check (`1` red)."""
    assert cred_cloud(cred) == cloud


@bash_only
def test_a_terramate_call_reads_git_paths_unquoted(tmp_path, monkeypatch):
    """Terramate finds no stack for a path git quotes. The stub stands in for it and asks git for
    the setting; the configuration the caller already passed stays, and a git call gets none.

    Mutations: drop the `_unquoted_paths` call -- red; number the added key 0 -- `user.name`
    is lost, red; add it to every call -- the git call prints `false`, red."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    write_stub(bin_dir, "terramate", "git config core.quotePath; git config user.name\n")
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    monkeypatch.setenv("GIT_CONFIG_COUNT", "1")
    monkeypatch.setenv("GIT_CONFIG_KEY_0", "user.name")
    monkeypatch.setenv("GIT_CONFIG_VALUE_0", "kept")
    assert _shipmate.run(["terramate", "list"]) == "false\nkept\n"
    with pytest.raises(SystemExit):
        _shipmate.run(["git", "config", "core.quotePath"])


@pytest.fixture
def gh_load(monkeypatch):
    """The process before its first `gh` call. Returns `fake(thread)`, which stands `thread` in
    for `threading.Thread` in `_shipmate` alone."""
    monkeypatch.setattr(_shipmate, "_gh_load", threading.Lock())

    def fake(thread):
        monkeypatch.setattr(_shipmate, "threading", types.SimpleNamespace(Thread=thread))

    return fake


def _answered(args, **kwargs):
    return subprocess.CompletedProcess(args, 0, b"out", b"")


def test_the_first_gh_call_starts_the_read_before_it_and_no_other_call_does(monkeypatch, gh_load):
    """Mutations: start the read after `subprocess.run`; start it on every `gh` call; start it
    for every program; start it above the deadline check (it precedes `git`)."""
    events = []

    class Thread:
        def __init__(self, **kwargs):
            pass

        def start(self):
            events.append("read")

    def child(args, **kwargs):
        events.append(args[0])
        return _answered(args)

    gh_load(Thread)
    monkeypatch.setattr(subprocess, "run", child)
    with gh_deadline(0), pytest.raises(SystemExit):
        run(["gh", "api", "x"])
    for program in ("git", "terramate", "gh", "gh"):
        run([program, "x"])
    assert events == ["git", "terramate", "read", "gh", "gh"]


def test_eight_first_calls_at_once_start_one_read(monkeypatch, gh_load):
    """Every caller waits, in `start` or in its `gh` call, until all eight have arrived.
    Mutation: a plain flag, tested before the start and set after it (eight reads)."""
    arrived = threading.Barrier(8, timeout=10)
    starters = []

    class Thread:
        def __init__(self, **kwargs):
            pass

        def start(self):
            starters.append(threading.get_ident())
            arrived.wait()

    def child(args, **kwargs):
        if threading.get_ident() not in starters:
            arrived.wait()
        return _answered(args)

    gh_load(Thread)
    monkeypatch.setattr(subprocess, "run", child)
    with concurrent.futures.ThreadPoolExecutor(8) as pool:
        calls = [pool.submit(run, ["gh", "api", "x"]) for _ in range(8)]
        assert [c.result() for c in calls] == ["out"] * 8
    assert len(starters) == 1


def test_a_read_that_cannot_start_leaves_the_call_as_it_was(monkeypatch, gh_load):
    """Mutation: drop the `RuntimeError` handler."""

    class Thread:
        def __init__(self, **kwargs):
            pass

        def start(self):
            raise RuntimeError("can't start new thread")

    gh_load(Thread)
    monkeypatch.setattr(subprocess, "run", _answered)
    assert run(["gh", "api", "x"]) == "out"


#: `which` finds an extensionless stub, and FIFOs exist, on POSIX only.
_posix_only = pytest.mark.skipif(os.name == "nt", reason="needs POSIX executables and FIFOs")
_MIB = 1024 * 1024


@_posix_only
@pytest.mark.parametrize(
    ("env", "loaded"),
    [
        (None, "process"),
        ({"PATH": "{tmp}/child"}, "child"),
        ({}, "default"),
        ({"PATH": ""}, None),
    ],
    ids=["inherited", "another-path", "no-path", "empty-path"],
)
def test_the_read_takes_the_whole_gh_the_call_would_start(
    monkeypatch, tmp_path, gh_load, env, loaded
):
    """Mutations: ignore `env` (`another-path` and `empty-path` read the process's `gh`); pass
    `env.get("PATH")` to `which` (`no-path` reads it); read once instead of to the end; read in
    one piece."""
    for name in ("process", "child", "default"):
        (tmp_path / name).mkdir()
        gh = tmp_path / name / "gh"
        gh.write_bytes(b"x" * (2 * _MIB + 5))
        gh.chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path / "process"))
    monkeypatch.setattr(os, "defpath", str(tmp_path / "default"))
    if env is not None:
        env = {k: v.replace("{tmp}", str(tmp_path)) for k, v in env.items()}
    threads, opened, pieces, envs = [], [], [], []

    class File(io.FileIO):
        def read(self, size=-1):
            data = super().read(size)
            pieces.append(len(data))
            return data

    def open_recorded(path, *args, **kwargs):
        opened.append(path)
        return File(path)

    def thread(**kwargs):
        threads.append(threading.Thread(**kwargs))
        return threads[-1]

    def child(args, **kwargs):
        envs.append(kwargs["env"])
        return _answered(args)

    gh_load(thread)
    monkeypatch.setattr(_shipmate, "open", open_recorded, raising=False)
    monkeypatch.setattr(subprocess, "run", child)
    assert run(["gh", "api", "x"], env=env) == "out"
    (reader,) = threads
    reader.join(10)
    assert not reader.is_alive()
    assert envs == [env]
    assert (opened, pieces) == (
        ([str(tmp_path / loaded / "gh")], [_MIB, _MIB, 5, 0]) if loaded else ([], [])
    )


#: One `gh` call, then the end of its reader, so an error the reader prints is in stderr. With
#: `taken` the call is not the first, so nothing is read.
_ONE_CALL = """\
import sys, threading
import _shipmate
if sys.argv[1] == "taken":
    _shipmate._gh_load.acquire()
try:
    _shipmate.run(["gh", "api", "x"])
finally:
    for t in threading.enumerate():
        if t is not threading.main_thread():
            t.join()
"""


@_posix_only
@pytest.mark.parametrize("gh", ["missing", "unreadable"])
def test_a_gh_that_cannot_be_read_fails_as_it_does_without_the_read(tmp_path, gh):
    """Mutations: drop the `OSError` handler (`unreadable` prints a traceback); open what
    `which` returned unchecked (`missing` prints one)."""
    if gh == "unreadable":
        write_stub(tmp_path, "gh", "exit 1")
        (tmp_path / "gh").chmod(0o111)
    env = {"PATH": str(tmp_path), "PYTHONPATH": str(SCRIPTS)}
    first, later = (
        subprocess.run(
            [sys.executable, "-c", _ONE_CALL, lock],
            env=env,
            capture_output=True,
            text=True,
            timeout=30,
        )
        for lock in ("free", "taken")
    )
    assert later.returncode == 1
    assert (first.returncode, first.stdout, first.stderr) == (1, later.stdout, later.stderr)


#: A script whose `gh` is the FIFO in argv; it ends once its stdin does.
_BLOCKED_READ = """\
import shutil, subprocess, sys
import _shipmate
shutil.which = lambda *args, **kwargs: sys.argv[1]
subprocess.run = lambda args, **kwargs: subprocess.CompletedProcess(args, 0, b"", b"")
_shipmate.run(["gh", "api", "x"])
sys.stdin.read()
"""


@_posix_only
def test_a_script_ends_without_waiting_for_the_read(tmp_path):
    """The write end opens only once the reader has the FIFO open, and stays open with nothing
    written, so the read never returns. Mutation: a thread that is not a daemon."""
    fifo = tmp_path / "gh"
    os.mkfifo(fifo)
    script = subprocess.Popen(
        [sys.executable, "-c", _BLOCKED_READ, str(fifo)],
        env={**os.environ, "PYTHONPATH": str(SCRIPTS)},
        stdin=subprocess.PIPE,
    )
    writer = None
    try:
        end = time.monotonic() + 20
        while writer is None:
            try:
                writer = os.open(fifo, os.O_WRONLY | os.O_NONBLOCK)
            except OSError:
                assert time.monotonic() < end, "no reader opened the FIFO"
                time.sleep(0.01)
        script.communicate(timeout=10)
        assert script.returncode == 0
    finally:
        script.kill()
        script.wait()
        if writer is not None:
            os.close(writer)
