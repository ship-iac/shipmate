"""`pr-facts` resolves the plan path's pull-request facts for every plan job that runs it.

The properties worth pinning are all about where a fact comes from. A dispatched plan may state
a pull-request number and nothing else: the moment a head SHA or head repository could arrive as
a dispatch input, anyone holding `actions: write` could name a fork's head while claiming this
repository, and `build-matrix`'s fork refusal, which keys on the head repository stated to it,
would pass.

So the payload leg spends no API call unless its payload says draft, the dispatch leg resolves
everything from the number through one hand-written API path, and every partial answer is refused
rather than emitted as an empty fact.
"""

import json
import os
import subprocess
import sys

import pytest
from _loader import (
    SCRIPTS,
    action_yaml,
    bash_only,
    load_script,
    run_step,
    write_python3_shim,
    write_stub,
)

pf = load_script("pr-facts")

_PAYLOAD_PR = {
    "number": 7,
    "state": "open",
    "draft": False,
    "head": {"sha": "a" * 40, "ref": "feat-a", "repo": {"full_name": "own/repo"}},
    "base": {"sha": "b" * 40, "ref": "main"},
}

_API_PR = {
    "number": 42,
    "state": "open",
    "draft": True,
    "head": {"sha": "c" * 40, "ref": "feat-b", "repo": {"full_name": "own/repo"}},
    "base": {"sha": "d" * 40, "ref": "feat-a"},
}


def _no_api(path):
    raise RuntimeError(f"the payload leg must make no API call (got {path!r})")


def _main(monkeypatch, tmp_path, payload, gh=_no_api, repo="own/repo", module=pf):
    """main() over `payload`, with the API stubbed. Returns (raw GITHUB_OUTPUT text, api paths
    called): raw text so key order and one-per-line are observable, and the call list so a
    refusal before any API call is observable too."""
    event = tmp_path / "event.json"
    event.write_text(json.dumps(payload), encoding="utf-8")
    out = tmp_path / "out.txt"
    out.write_text("", encoding="utf-8")
    monkeypatch.setenv("GITHUB_EVENT_PATH", str(event))
    monkeypatch.setenv("GITHUB_OUTPUT", str(out))
    monkeypatch.setenv("GITHUB_REPOSITORY", repo)
    calls = []

    def fake(path):
        calls.append(path)
        return gh(path)

    # The alias binds at import, so patching `_shipmate.gh_json` would never be seen.
    monkeypatch.setattr(module, "_gh_json", fake)

    # Any read that bypasses the alias (`_shipmate.pr_head`, say) reaches a subprocess.
    def spawned(args, *_, **__):
        calls.append(args)
        raise RuntimeError(f"unstubbed subprocess {args!r}")

    monkeypatch.setattr(subprocess, "run", spawned)
    try:
        module.main()
    finally:
        text = out.read_text(encoding="utf-8")
    return text, calls


def _api(pr):
    return lambda path: pr


def test_payload_leg_reads_the_payload_and_makes_no_api_call(monkeypatch, tmp_path):
    """A `pull_request` payload that is not a draft supplies all eight facts, with zero API
    calls. Mutations: emit `base.ref` as `head_ref`; re-read the draft flag on every payload;
    drop `base_ref` from the facts."""
    text, calls = _main(monkeypatch, tmp_path, {"pull_request": _PAYLOAD_PR})
    assert calls == []
    assert text.splitlines() == [
        f"head_sha={'a' * 40}",
        "head_repo=own/repo",
        "head_ref=feat-a",
        f"base_sha={'b' * 40}",
        "base_ref=main",
        "pr_number=7",
        "is_draft=false",
        "on_demand=false",
    ]


def test_pr_facts_needs_no_yaml_parser(monkeypatch, tmp_path):
    """`pr-facts` never reads the config, so no step installs a parser before it. Mutation:
    add `import yaml` at the top of `env-config`, which `pr-facts` loads through
    `build-matrix` -- the load raises `ImportError`."""
    monkeypatch.setitem(sys.modules, "yaml", None)
    module = load_script("pr-facts")
    text, _ = _main(monkeypatch, tmp_path, {"pull_request": _PAYLOAD_PR}, module=module)
    assert text.splitlines()[0] == f"head_sha={'a' * 40}"


def test_dispatch_leg_resolves_the_inputs_number_through_one_api_path(monkeypatch, tmp_path):
    """No pull request in the payload: the `pr_number` input is looked up once, at the pulls
    path, and every fact comes from the answer.

    The inputs also state a head SHA and a head repository, as anyone holding `actions: write`
    could. Neither reaches an output: `build-matrix`'s fork refusal keys on the head repository
    this action emits, so a stated one would run fork-authored code on the consumer's
    runners. Mutations: emit `base.ref` as `head_ref`; also read `_shipmate.pr_head` on this
    leg, which the `_gh_json` stub does not see (the subprocess stub does)."""
    text, calls = _main(
        monkeypatch,
        tmp_path,
        {"inputs": {"pr_number": "42", "head_sha": "e" * 40, "head_repo": "evil/fork"}},
        gh=_api(_API_PR),
    )
    assert calls == ["repos/own/repo/pulls/42"]
    assert text.splitlines() == [
        f"head_sha={'c' * 40}",
        "head_repo=own/repo",
        "head_ref=feat-b",
        f"base_sha={'d' * 40}",
        "base_ref=feat-a",
        "pr_number=42",
        "is_draft=true",
        "on_demand=true",
    ]


def test_a_run_with_neither_source_is_refused(monkeypatch, tmp_path):
    """Mutation: change one word of the remedy sentence in `scripts/pr-facts` (red)."""
    with pytest.raises(SystemExit) as exc:
        _main(monkeypatch, tmp_path, {"inputs": {}})
    assert str(exc.value) == (
        "::error::this run has neither a pull request nor a pr_number input, so there is nothing "
        "to plan. A pull-request event supplies the first and a dispatched plan the second. "
        "Declare a `pr_number` input under `.github/workflows/shipmate.yml`'s "
        "`workflow_dispatch` trigger, and dispatch with `verb: plan` "
        "(see `docs/getting-started.md`)."
    )


def test_on_demand_marks_the_dispatch_leg_only(monkeypatch, tmp_path):
    """`on_demand` says which leg produced the facts, which is what lets an explicitly requested
    plan override the draft skip, so the two legs must not answer it the same way. Mutation:
    pass `"true"` to `_facts` on `main`'s payload leg."""
    text, _ = _main(monkeypatch, tmp_path, {"pull_request": _PAYLOAD_PR})
    assert text.splitlines()[-1] == "on_demand=false"
    monkeypatch.setattr(pf, "_gh_json", _api(_API_PR))
    assert pf.from_api("42", "own/repo")["on_demand"] == "true"


@pytest.mark.parametrize(
    "number",
    ["", "0", "abc", "12a", "1e3", "-1", "1/../../repos/other/repo/pulls/1", "12345678901", " 1"],
)
def test_a_number_that_is_not_a_pull_request_number_is_refused_before_the_api_call(
    monkeypatch, number
):
    """The number is interpolated into an API path, so it is validated whole: an 11-digit value
    and a path-traversing one are both refused, and the refusal lands before the call."""
    monkeypatch.setattr(pf, "_gh_json", _no_api)
    with pytest.raises(SystemExit) as exc:
        pf.from_api(number, "own/repo")
    assert "must be a pull-request number" in str(exc.value)


@pytest.mark.parametrize("state", ["closed", "merged", None])
def test_a_pull_request_that_is_not_open_is_refused(monkeypatch, state):
    """Apply checks published for a closed pull request leave work that cannot be applied through
    it while it stays closed: `cell-lock verify` refuses every cell of a pull request that is not
    open. Mutation: restore the old text after "not open", ", so there is nothing to plan.
    Planning a closed pull request would queue apply checks on a head the deploy path has already
    been through." -- red."""
    monkeypatch.setattr(pf, "_gh_json", _api(dict(_API_PR, state=state)))
    with pytest.raises(SystemExit) as exc:
        pf.from_api("42", "own/repo")
    assert str(exc.value) == (
        f"::error::pull request #42 is {state or 'in an unknown state'}, not open. Only open "
        "pull requests can be planned."
    )


def test_an_unset_repository_is_refused(monkeypatch):
    monkeypatch.setattr(pf, "_gh_json", _no_api)
    with pytest.raises(SystemExit) as exc:
        pf.from_api("42", "")
    assert "GITHUB_REPOSITORY is unset" in str(exc.value)


def test_a_deleted_fork_head_is_refused_as_such():
    """A null `head.repo` is the deleted-fork case: refused with that name, not passed on as an
    empty head repository for the fork refusal to read. Mutation: refuse a null `head.repo` as
    a missing fact (the incomplete-read refusal names `head_repo`)."""
    pr = dict(_PAYLOAD_PR, head={"sha": "a" * 40, "repo": None})
    with pytest.raises(SystemExit) as exc:
        pf._facts(pr, "false")
    assert str(exc.value) == (
        "::error::this pull request's head repository no longer exists (a deleted fork), so "
        "there is nothing to check the fork refusal against, and planning it would run code "
        "from a repository that is gone. Close the pull request, or push the branch to this "
        "repository and open it here."
    )


def test_a_head_without_a_repo_key_is_refused_as_an_incomplete_read():
    """An absent `head.repo` is a partial object, not a deleted fork, so it gets the
    incomplete-read refusal and not the deleted-fork remedy of closing a valid pull request.
    Mutation: treat an absent `head.repo` as null (`head.get("repo") is None`), which refuses
    it as a deleted fork."""
    pr = dict(_PAYLOAD_PR, head={"sha": "a" * 40, "ref": "feat-a"})
    with pytest.raises(SystemExit) as exc:
        pf._facts(pr, "false")
    assert str(exc.value) == (
        "::error::this run's pull request is missing head_repo. Every pull request has them, so "
        "the event payload was unreadable or the API answered a partial object. Nothing else "
        "names the commit to plan: without it the checkout stays on the base, the matrix comes "
        "out empty, and the gate greens with nothing queued to apply. Re-run the workflow."
    )


@pytest.mark.parametrize(
    ("patch", "named", "unnamed"),
    [
        (
            {"head": {"repo": {"full_name": "own/repo"}}},
            ["head_sha"],
            ["base_sha", "base_ref", "pr_number"],
        ),
        ({"base": {}}, ["base_sha", "base_ref"], ["head_sha", "pr_number"]),
        ({"base": {"sha": "b" * 40}}, ["base_ref"], ["head_sha", "base_sha", "pr_number"]),
        ({"base": {"sha": "b" * 40, "ref": 7}}, ["base_ref"], ["head_sha", "pr_number"]),
        ({"number": 0}, ["pr_number"], ["head_sha", "base_sha", "base_ref"]),
    ],
)
def test_a_missing_fact_is_refused_and_named(patch, named, unnamed):
    """Each absent fact is refused by name: an empty head SHA would leave the checkout on the
    base and green a gate over a pull request nobody planned. An absent base branch leaves
    `build-matrix` unable to tell which cells the base changed. Mutation: default `base_ref` to
    `""` without refusing -- the `base_ref` rows are not refused."""
    with pytest.raises(SystemExit) as exc:
        pf._facts(dict(_PAYLOAD_PR, **patch), "false")
    message = str(exc.value)
    assert [key for key in named if key in message] == named
    assert [key for key in unnamed if key in message] == []


@pytest.mark.parametrize("ref", [None, "", 7, ["feat-a"]], ids=["missing", "empty", "int", "list"])
def test_a_missing_or_non_string_head_ref_is_emitted_empty_and_refuses_nothing(
    monkeypatch, tmp_path, ref
):
    """The head branch only decides whether a lock holder is stacked on this pull request, which
    is reviewer-facing, so its absence degrades instead of refusing. Mutation: add `head_ref` to
    the required facts -- the run refuses."""
    head = {"sha": "a" * 40, "repo": {"full_name": "own/repo"}}
    if ref is not None:
        head["ref"] = ref
    text, _ = _main(monkeypatch, tmp_path, {"pull_request": dict(_PAYLOAD_PR, head=head)})
    assert text.splitlines()[2] == "head_ref="


@pytest.mark.parametrize(
    ("draft", "expected"),
    [(True, "true"), (False, "false"), (None, "false"), ("yes", "false")],
)
def test_is_draft_is_the_string_the_guards_compare_against(draft, expected):
    """The summary job's guard compares against 'false'; a Python bool renders as
    'True' and matches neither."""
    value = pf._facts(dict(_PAYLOAD_PR, draft=draft), "false")["is_draft"]
    assert value == expected
    assert isinstance(value, str)


def test_the_actions_outputs_are_exactly_the_nine_step_outputs():
    """Hand-written, whole-mapping: the action's kebab-case outputs and the script's snake_case
    GITHUB_OUTPUT keys are two spellings of one list, and a rename on either side leaves the
    other reading an empty string. Mutation: delete the `refusal` output."""
    spec = action_yaml("pr-facts")
    assert {name: out["value"] for name, out in spec["outputs"].items()} == {
        "head-sha": "${{ steps.facts.outputs.head_sha }}",
        "head-repo": "${{ steps.facts.outputs.head_repo }}",
        "head-ref": "${{ steps.facts.outputs.head_ref }}",
        "base-sha": "${{ steps.facts.outputs.base_sha }}",
        "base-ref": "${{ steps.facts.outputs.base_ref }}",
        "pr-number": "${{ steps.facts.outputs.pr_number }}",
        "is-draft": "${{ steps.facts.outputs.is_draft }}",
        "on-demand": "${{ steps.facts.outputs.on_demand }}",
        "refusal": "${{ steps.facts.outputs.refusal }}",
    }


@bash_only
def test_a_failed_api_read_writes_its_diagnostic_first_as_the_refusal(tmp_path):
    """The gate description keeps the first 140 characters of the refusal, so gh's diagnostic
    comes before the command. Mutations: drop `refusal_output=True` (the output file is empty);
    put the command before the diagnostic; pass the cause through `command_data` (`%25`)."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    write_python3_shim(bin_dir)
    write_stub(bin_dir, "gh", "echo 'HTTP 502: 100% Bad Gateway' >&2\nexit 1")
    event = tmp_path / "event.json"
    event.write_text(json.dumps({"inputs": {"pr_number": "42"}}), encoding="utf-8")
    output = tmp_path / "output"
    output.write_text("", encoding="utf-8")
    env = {
        **os.environ,
        "PATH": f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}",
        "GITHUB_EVENT_PATH": str(event),
        "GITHUB_OUTPUT": str(output),
        "GITHUB_REPOSITORY": "own/repo",
        "PYTHON3_SHIM_NO_SLEEP": "1",
        "SCRIPT": str(SCRIPTS / "pr-facts"),
    }
    proc = run_step(tmp_path, 'python3 "$SCRIPT"', env, timeout=60)
    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert output.read_text(encoding="utf-8") == (
        "refusal=could not read pull request #42: HTTP 502: 100% Bad Gateway (command failed "
        "(1): gh api repos/own/repo/pulls/42); comment shipmate plan to try again.\n"
    )


def _not_json(path):
    raise json.JSONDecodeError("Expecting value", "<html>", 0)


_UNREADABLE = {
    "not json": (_not_json, "the API answer is not JSON"),
    "list": (_api([]), "the API answer is a JSON list, not an object"),
    "nested list": (_api({"head": ["x"]}), "the API answer is not a pull request object"),
}


def _refusal(cause):
    return f"::error::could not read pull request #42: {cause}; comment shipmate plan to try again."


@pytest.mark.parametrize("case", list(_UNREADABLE))
def test_an_unreadable_api_answer_is_refused_with_its_cause(monkeypatch, tmp_path, case):
    """Mutations: drop the `ValueError` branch (`not json`: `JSONDecodeError` escapes uncaught);
    drop the `dict` check (`list`: refused as not a pull request object); drop the guard around
    `_facts` (`nested list`: `AttributeError` escapes uncaught)."""
    gh, cause = _UNREADABLE[case]
    with pytest.raises(SystemExit) as exc:
        _main(monkeypatch, tmp_path, {"inputs": {"pr_number": "42"}}, gh=gh)
    assert str(exc.value) == _refusal(cause)


def test_a_json_list_answer_is_refused_as_not_an_object(monkeypatch, tmp_path):
    """The literal case beside the parametrization. Mutation: drop the `dict` check."""
    with pytest.raises(SystemExit) as exc:
        _main(monkeypatch, tmp_path, {"inputs": {"pr_number": "42"}}, gh=lambda path: [])
    assert str(exc.value) == (
        "::error::could not read pull request #42: the API answer is a JSON list, not an object; "
        "comment shipmate plan to try again."
    )


def test_the_actions_inputs_are_the_two_flags_and_reach_the_script_env():
    """Whole-mapping: exactly `refuse-fork` and `strict-draft`, both off by default, each passed
    to the step env under its own name. Mutations: default either to `"true"`; drop either env
    line."""
    spec = action_yaml("pr-facts")
    assert {name: i.get("default") for name, i in spec["inputs"].items()} == {
        "refuse-fork": "false",
        "strict-draft": "false",
    }
    assert spec["runs"]["steps"][0]["env"] == {
        "GH_TOKEN": "${{ github.token }}",
        "SHIPMATE_REFUSE_FORK": "${{ inputs.refuse-fork }}",
        "SHIPMATE_STRICT_DRAFT": "${{ inputs.strict-draft }}",
    }


_DRAFT_PAYLOAD = {"pull_request": dict(_PAYLOAD_PR, draft=True)}
_PULLS_7 = "repos/own/repo/pulls/7"


def _facts_out(text):
    return dict(line.split("=", 1) for line in text.splitlines())


def test_a_draft_payload_takes_the_draft_flag_from_one_api_read(monkeypatch, tmp_path):
    """A payload that says draft re-reads the pull request once: a ready click in the seconds
    after the push has turned the draft off, and the run plans. Every other fact stays the
    payload's, the head included, since the API answers with the head as it is now.
    Mutations: drop the API read; take the API head."""
    api = dict(_PAYLOAD_PR, draft=False, head={"sha": "f" * 40, "repo": {"full_name": "o/r"}})
    text, calls = _main(monkeypatch, tmp_path, _DRAFT_PAYLOAD, gh=_api(api))
    assert calls == [_PULLS_7]
    assert text.splitlines() == [
        f"head_sha={'a' * 40}",
        "head_repo=own/repo",
        "head_ref=feat-a",
        f"base_sha={'b' * 40}",
        "base_ref=main",
        "pr_number=7",
        "is_draft=false",
        "on_demand=false",
    ]


def test_a_draft_payload_still_a_draft_stays_a_draft(monkeypatch, tmp_path, capsys):
    """Mutation: take `draft` as `false` whenever the read succeeds."""
    text, calls = _main(
        monkeypatch, tmp_path, _DRAFT_PAYLOAD, gh=_api(_PAYLOAD_PR | {"draft": True})
    )
    assert calls == [_PULLS_7]
    assert _facts_out(text)["is_draft"] == "true"
    assert "::warning::" not in capsys.readouterr().err


def _fail(path):
    raise SystemExit(f"::error::command failed (1): gh api {path}\nHTTP 502")


@pytest.mark.parametrize(
    ("gh", "cause"),
    [
        (_fail, "command failed (1): gh api repos/own/repo/pulls/7 | HTTP 502"),
        (_api(dict(_PAYLOAD_PR, draft=None)), "draft is None"),
        (_api(dict(_PAYLOAD_PR, draft="false")), "draft is 'false'"),
        (_api({}), "KeyError('draft')"),
        (_api(dict(_PAYLOAD_PR, draft="100%")), "draft is '100%25'"),
    ],
    ids=["failed", "null", "string", "missing", "percent"],
)
def test_an_unreadable_draft_flag_keeps_the_payload_draft_and_warns(
    monkeypatch, tmp_path, capsys, gh, cause
):
    """The fresh read can only turn a skip into a plan: a failed read or a non-bool `draft`
    keeps the payload's draft, with one warning naming the cause, escaped as workflow-command
    data. Mutations: default to `false` on failure; drop the warning; drop `command_data` from
    the warning (`percent`)."""
    text, calls = _main(monkeypatch, tmp_path, _DRAFT_PAYLOAD, gh=gh)
    assert calls == [_PULLS_7]
    assert _facts_out(text)["is_draft"] == "true"
    assert capsys.readouterr().err.splitlines() == [
        (
            f"::warning::could not re-read whether pull request #7 is still a draft ({cause}); "
            "this step keeps the payload's draft=true, and the draft job's own read decides "
            "whether this run plans"
        )
    ]


def _facts_line(draft):
    return f"pull request #7 at {'a' * 40} (own/repo), draft={draft}, on-demand=false"


def test_a_ready_payload_logs_its_draft_value_alone(monkeypatch, tmp_path, capsys):
    """No re-read, so no provenance. Mutation: print the payload and re-read values on every
    payload leg."""
    text, _ = _main(monkeypatch, tmp_path, {"pull_request": _PAYLOAD_PR})
    assert _facts_out(text)["is_draft"] == "false"
    assert capsys.readouterr().out == _facts_line("false") + "\n"


@pytest.mark.parametrize("now", ["false", "true"])
def test_a_draft_payload_logs_the_payload_and_re_read_values(monkeypatch, tmp_path, capsys, now):
    """A stale draft payload and a real draft read apart in the log. Mutation: log only the
    final draft value."""
    gh = _api(_PAYLOAD_PR | {"draft": now == "true"})
    text, _ = _main(monkeypatch, tmp_path, _DRAFT_PAYLOAD, gh=gh)
    assert _facts_out(text)["is_draft"] == now
    assert capsys.readouterr().out == (
        _facts_line(f"{now} (payload draft=true, re-read draft={now})") + "\n"
    )


def test_a_failed_re_read_logs_failed_and_keeps_the_payload_draft(monkeypatch, tmp_path, capsys):
    """Mutations: map a failed read to `false`; log a failed read as `re-read draft=true`; refuse a
    failed re-read whatever `SHIPMATE_STRICT_DRAFT` says."""
    text, _ = _main(monkeypatch, tmp_path, _DRAFT_PAYLOAD, gh=_fail)
    assert _facts_out(text)["is_draft"] == "true"
    captured = capsys.readouterr()
    assert captured.out == _facts_line("true (payload draft=true, re-read failed)") + "\n"
    assert captured.err == (
        "::warning::could not re-read whether pull request #7 is still a draft "
        "(command failed (1): gh api repos/own/repo/pulls/7 | HTTP 502); this step keeps the "
        "payload's draft=true, and the draft job's own read decides whether this run plans\n"
    )


def test_the_dispatch_leg_logs_the_api_draft_value_alone(monkeypatch, tmp_path, capsys):
    """The dispatch leg never re-reads, even for a draft. Mutation: print the payload and
    re-read values on the dispatch leg."""
    text, _ = _main(monkeypatch, tmp_path, {"inputs": {"pr_number": "42"}}, gh=_api(_API_PR))
    assert _facts_out(text)["is_draft"] == "true"
    assert capsys.readouterr().out == (
        f"pull request #42 at {'c' * 40} (own/repo), draft=true, on-demand=true\n"
    )


_FORK_PAYLOAD = {
    "pull_request": dict(
        _PAYLOAD_PR, head={"sha": "a" * 40, "ref": "feat-a", "repo": {"full_name": "evil/repo"}}
    )
}


def test_refuse_fork_refuses_a_fork_head_after_writing_every_output(monkeypatch, tmp_path):
    """The refusal is `build-matrix`'s fork text, and every output is still written, so the jobs
    reading them see the fork head. Mutations: ignore `SHIPMATE_REFUSE_FORK`; refuse before
    `write_outputs`."""
    monkeypatch.setenv("SHIPMATE_REFUSE_FORK", "true")
    out = tmp_path / "out.txt"
    with pytest.raises(SystemExit) as exc:
        _main(monkeypatch, tmp_path, _FORK_PAYLOAD)
    assert str(exc.value) == load_script("build-matrix").fork_pr_error(
        "own/repo", "evil/repo", sweep=False
    )
    assert str(exc.value).startswith("::error::fork pull requests are not supported")
    assert _facts_out(out.read_text(encoding="utf-8")) == {
        "head_sha": "a" * 40,
        "head_repo": "evil/repo",
        "head_ref": "feat-a",
        "base_sha": "b" * 40,
        "base_ref": "main",
        "pr_number": "7",
        "is_draft": "false",
        "on_demand": "false",
    }


def test_refuse_fork_refuses_a_head_repository_differing_only_in_case(monkeypatch, tmp_path):
    """Mutation: compare the head repository case-insensitively."""
    monkeypatch.setenv("SHIPMATE_REFUSE_FORK", "true")
    payload = {
        "pull_request": dict(_PAYLOAD_PR, head={"sha": "a" * 40, "repo": {"full_name": "Own/Repo"}})
    }
    with pytest.raises(SystemExit) as exc:
        _main(monkeypatch, tmp_path, payload)
    assert str(exc.value).startswith("::error::fork pull requests are not supported")


def test_refuse_fork_passes_a_same_repository_head(monkeypatch, tmp_path):
    """Mutation: refuse whenever `SHIPMATE_REFUSE_FORK` is set, dropping `if refusal:`."""
    monkeypatch.setenv("SHIPMATE_REFUSE_FORK", "true")
    text, _ = _main(monkeypatch, tmp_path, {"pull_request": _PAYLOAD_PR})
    assert _facts_out(text)["head_repo"] == "own/repo"


def test_without_refuse_fork_a_fork_head_is_emitted(monkeypatch, tmp_path):
    """Mutation: refuse a fork whatever the flag says."""
    monkeypatch.delenv("SHIPMATE_REFUSE_FORK", raising=False)
    text, _ = _main(monkeypatch, tmp_path, _FORK_PAYLOAD)
    assert _facts_out(text)["head_repo"] == "evil/repo"


@pytest.mark.parametrize(
    ("gh", "cause"),
    [
        (_fail, "command failed (1): gh api repos/own/repo/pulls/7 | HTTP 502"),
        (_api(dict(_PAYLOAD_PR, draft=None)), "draft is None"),
    ],
    ids=["failed", "null"],
)
def test_strict_draft_refuses_an_unreadable_draft_flag_and_emits_nothing(
    monkeypatch, tmp_path, capsys, gh, cause
):
    """Under `strict-draft` a failed re-read is a failure, not a draft skip. Mutations: ignore
    `SHIPMATE_STRICT_DRAFT`; return `"true"` on a failed read in strict mode."""
    monkeypatch.setenv("SHIPMATE_STRICT_DRAFT", "true")
    out = tmp_path / "out.txt"
    with pytest.raises(SystemExit) as exc:
        _main(monkeypatch, tmp_path, _DRAFT_PAYLOAD, gh=gh)
    assert str(exc.value) == (
        f"::error::could not re-read whether pull request #7 is still a draft ({cause}), so "
        "this run cannot tell whether to plan it; push again or comment shipmate plan."
    )
    assert out.read_text(encoding="utf-8") == ""
    assert capsys.readouterr().err == ""


@bash_only
def test_strict_draft_escapes_its_refusal_once(tmp_path):
    """Through the script entry: the annotation escapes the cause's `%` once and the `refusal`
    output keeps it raw. Mutation: pass the cause through `command_data` in the strict refusal
    (the annotation shows `%2525`)."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    write_python3_shim(bin_dir)
    write_stub(bin_dir, "gh", "echo 'HTTP 502: 100% Bad Gateway' >&2\nexit 1")
    event = tmp_path / "event.json"
    event.write_text(json.dumps(_DRAFT_PAYLOAD), encoding="utf-8")
    output = tmp_path / "output"
    output.write_text("", encoding="utf-8")
    env = {
        **os.environ,
        "PATH": f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}",
        "GITHUB_EVENT_PATH": str(event),
        "GITHUB_OUTPUT": str(output),
        "GITHUB_REPOSITORY": "own/repo",
        "PYTHON3_SHIM_NO_SLEEP": "1",
        "SHIPMATE_STRICT_DRAFT": "true",
        "SCRIPT": str(SCRIPTS / "pr-facts"),
    }
    proc = run_step(tmp_path, 'python3 "$SCRIPT"', env, timeout=60)
    assert proc.returncode == 1, proc.stdout + proc.stderr
    errors = [line for line in proc.stderr.splitlines() if line.startswith("::error::")]
    assert errors == [
        (
            "::error::could not re-read whether pull request #7 is still a draft (command failed "
            "(1): gh api repos/own/repo/pulls/7 | HTTP 502: 100%25 Bad Gateway), so this run "
            "cannot tell whether to plan it; push again or comment shipmate plan."
        )
    ]
    assert output.read_text(encoding="utf-8") == (
        "refusal=could not re-read whether pull request #7 is still a draft (command failed "
        "(1): gh api repos/own/repo/pulls/7 | HTTP 502: 100% Bad Gateway), so this run cannot "
        "tell whether to plan it; push again or comment shipmate plan.\n"
    )


def test_strict_draft_plans_a_ready_re_read(monkeypatch, tmp_path):
    """Mutations: keep the payload's draft after a read that answered `false`; refuse every read
    under `strict-draft`."""
    monkeypatch.setenv("SHIPMATE_STRICT_DRAFT", "true")
    text, _ = _main(monkeypatch, tmp_path, _DRAFT_PAYLOAD, gh=_api(_PAYLOAD_PR))
    assert _facts_out(text)["is_draft"] == "false"
