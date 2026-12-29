"""Unit tests for `scripts/onboard`, the per-repository reconciler.

Threat model: accidental regression -- a dropped API call, an inverted dry-run
branch, a case-sensitive comparison against an API that uppercases names. Not a
hostile edit to this repository, which is reviewed on every pull request.
"""

import ast
import base64
import json
import os
import pathlib
import re
import subprocess
import sys
import time
from unittest import mock

import _shipmate
import pytest
from _loader import ENGINE, load_script, record_calls
from _shipmate import GhTimeout, load_workflow_text

onboard = load_script("onboard")
ec = load_script("env-config")
PAGE = (ENGINE / "docs" / "getting-started.md").read_text(encoding="utf-8")


class Raw:
    """A route answer `make_gh` returns as `text`, unencoded: a read that is not JSON."""

    def __init__(self, text):
        self.text = text


class Captured:
    """A route answer `make_gh` sends through the real `_shipmate.run`, over a `subprocess.run`
    answering `(exit, stdout bytes, stderr bytes)`: a failure carries what `run` itself sets,
    the `body` too inside `kept_error_body`."""

    def __init__(self, rc, out, err):
        self.answer = (rc, out, err)

    def run(self, args, secrets, stdin):
        def child(argv, **_kwargs):
            return subprocess.CompletedProcess(argv, *self.answer)

        with mock.patch.object(subprocess, "run", child):
            return _shipmate.run(args, secrets=secrets, stdin=stdin)


def captured(name):
    """The raw `gh-<name>` capture under `fixtures/` as a `Captured` answer."""
    base = pathlib.Path(__file__).parent / "fixtures" / f"gh-{name}"
    rc, out, err = (base.with_suffix(f".{e}") for e in ("exit", "stdout", "stderr"))
    return Captured(int(rc.read_text()), out.read_bytes(), err.read_bytes())


def make_gh(routes):
    """A fake `_run`: records every invocation, answers reads from `routes`,
    returns "" for every unrouted write.

    A read is `gh api <path>` with no `-X`, keyed by the path, or `gh secret list ...` /
    `gh variable list ...`, keyed by its whole command line; anything else is a write and
    is recorded and answered "", unless its whole command line is a route key: then it is
    answered as a read is, so a write's answer or failure can be stubbed. A `git` call is
    keyed by its whole command line and answered raw, "" when unrouted: to `git ls-files`
    that is "nothing tracked", the `todo` direction. An unrouted read raises
    `AssertionError`, deliberately NOT `SystemExit`: `_gh_json_or_none` reads a
    `SystemExit` naming HTTP 404 as "absent", so a routing mistake phrased that way would
    be swallowed into the absent branch and the test
    would pass while the implementation wrote against a read nobody stubbed.

    A route whose value is a `SystemExit` is a failed read; one whose message names
    HTTP 404 is the absent case, any other is a real failure the caller must not
    mistake for absence. A `Captured` value is answered by the real `_shipmate.run`.

    `_run.stdin` and `_run.secrets` are the per-call stdin and scrub list, positionally
    parallel to `_run.calls`, so a body can be parsed and compared rather than matched as
    text and a credential's placement can be asserted.
    """
    calls = []
    stdins = []
    scrubbed = []

    def _run(args, secrets=(), stdin=None):
        calls.append(list(args))
        stdins.append(stdin)
        scrubbed.append(secrets)
        if args[0] == "git":
            return routes.get(" ".join(args), "")
        api_read = args[:2] == ["gh", "api"] and "-X" not in args
        key = args[2] if api_read else " ".join(args)
        listed = args[:3] in (["gh", "secret", "list"], ["gh", "variable", "list"])
        if not (api_read or listed or key in routes):
            return ""
        if key not in routes:
            raise AssertionError(f"unrouted read: {key}")
        answer = routes[key]
        if isinstance(answer, SystemExit):
            raise answer
        if isinstance(answer, Raw):
            return answer.text
        if isinstance(answer, Captured):
            return answer.run(args, secrets, stdin)
        return json.dumps(answer)

    _run.calls = calls  # ty: ignore[unresolved-attribute]
    _run.stdin = stdins  # ty: ignore[unresolved-attribute]
    _run.secrets = scrubbed  # ty: ignore[unresolved-attribute]
    return _run


ENGINE_PATH = "repos/o/r/environments/shipmate-engine"
ENGINE_POLICIES = f"{ENGINE_PATH}/deployment-branch-policies"
ENGINE_SECRETS = f"{ENGINE_PATH}/secrets?per_page=100"
ENGINE_RULES = f"{ENGINE_PATH}/deployment_protection_rules"
NO_CUSTOM_RULES = {"total_count": 0, "custom_deployment_protection_rules": []}
# Named without the word ruff S105 flags: this is a command line, not a credential.
REPO_KEY_LIST = "gh secret list --json name"
VARIABLE_LIST = "gh variable list --json name,value"
RULES = "repos/o/r/rules/branches/main?per_page=100"
REMOTE_SHIM = "repos/o/r/contents/.github/workflows/shipmate.yml?ref=main"
CUSTOM_POLICY = {"protected_branches": False, "custom_branch_policies": True}
ACTIONS = "repos/o/r/actions/permissions"
ACTIONS_WORKFLOW = f"{ACTIONS}/workflow"
SELECTED_ACTIONS = f"{ACTIONS}/selected-actions"
#: Every Actions-settings row met, with one consumer pattern beyond the engine's two.
ACTIONS_OK_ROUTES = {
    ACTIONS: {"enabled": True, "allowed_actions": "selected", "sha_pinning_required": True},
    ACTIONS_WORKFLOW: {
        "default_workflow_permissions": "read",
        "can_approve_pull_request_reviews": False,
    },
    SELECTED_ACTIONS: {
        "github_owned_allowed": True,
        "verified_allowed": False,
        "patterns_allowed": [
            "ship-iac/shipmate/*@*",
            "aws-actions/configure-aws-credentials@*",
            "terramate-io/terramate-action@*",
        ],
    },
}
POLICIES = "repos/o/r/actions/policies"
POLICY_LIST = f"{POLICIES}?per_page=100"
#: The samples' policy, as `GET repos/{owner}/{repo}/actions/policies/{id}` returns it.
SAMPLE_POLICY = {
    "id": 12890,
    "name": "Allow shipmate events",
    "enforcement": "active",
    "conditions": {"workflow_path": {"include": [".github/workflows/shipmate.yml"], "exclude": []}},
    "rules": [
        {
            "type": "restrict_action_events",
            "parameters": {
                "allowed_events": [
                    "pull_request_target",
                    "issue_comment",
                    "push",
                    "workflow_dispatch",
                ]
            },
        }
    ],
}
ACTIONS_OK_ROUTES[POLICY_LIST] = {
    "total_count": 1,
    "policies": [{"id": 12890, "name": "Allow shipmate events", "enforcement": "active"}],
}
ACTIONS_OK_ROUTES[f"{POLICIES}/12890"] = SAMPLE_POLICY
ACTIONS_READS = [
    ["gh", "api", ACTIONS],
    ["gh", "api", ACTIONS_WORKFLOW],
    ["gh", "api", SELECTED_ACTIONS],
]
POLICY_POST = "gh api -X POST repos/o/r/actions/policies --input -"
WORKFLOW_PERMS_PUT = (
    "gh api -X PUT repos/o/r/actions/permissions/workflow "
    "-f default_workflow_permissions=read -F can_approve_pull_request_reviews=false"
)
SHA_PIN_PUT = (
    "gh api -X PUT repos/o/r/actions/permissions -F enabled=true -F sha_pinning_required=true"
)
MODE_PUT = "gh api -X PUT repos/o/r/actions/permissions -F enabled=true -f allowed_actions=selected"
LIST_PUT = (
    "gh api -X PUT repos/o/r/actions/permissions/selected-actions "
    "-F github_owned_allowed=true -F verified_allowed=false "
    "-f 'patterns_allowed[]=ship-iac/shipmate/*@*' "
    "-f 'patterns_allowed[]=aws-actions/configure-aws-credentials@*'"
)


def ctx(**over):
    base = {
        "repo": "o/r",
        "default_branch": "main",
        "app_id": "1",
        "key": "-----BEGIN RSA PRIVATE KEY-----\npem\n-----END RSA PRIVATE KEY-----\n",
        "envs": ["dev-eu"],
        "stacks": [],
        "shared": set(),
        "unresolved": set(),
        "root": None,
        "engine": None,
        "variables": {},
        "sha": "a" * 40,
        "version": "v0.26.0",
        "is_private": False,
        "in_organization": True,
        "shim_on_default": False,
        "default_shim": None,
        "engine_secrets": set(),
        "repo_secrets": set(),
        "table": None,
        "apply_envs": {},
        "review_count": 0,
        "code_owner_review": False,
        "merge_enforcement": True,
        "tags_by_stack": {},
        "tagged": {"dev-eu": frozenset()},
        "tree_errors": [],
        "cells": [],
        "event_policy_row": None,
    }
    base.update(over)
    return base


def body_of(fake, argv):
    """The parsed stdin of the one recorded call whose argv is `argv`."""
    hits = [i for i, c in enumerate(fake.calls) if c == argv]
    assert len(hits) == 1, f"{argv} recorded {len(hits)} times"
    return json.loads(fake.stdin[hits[0]])


@pytest.fixture(autouse=True)
def _reset_module_state(monkeypatch):
    """`REPORT` and `_DRY` are module-level, and `main` sets GH_REPO. Without this, one test's
    dry-run flag, report lines or repository leak into the next and the suite passes or fails
    on order."""
    monkeypatch.setenv("GH_REPO", "other/repo")
    onboard.REPORT.clear()
    onboard._DRY = False
    yield
    onboard.REPORT.clear()
    onboard._DRY = False


def test_engine_pin_refuses_an_untagged_head(monkeypatch, tmp_path):
    """A consumer must never be pinned to a commit with no release: doctor's pin
    probe reports that as staleness and tells the consumer to re-pin backwards.

    Mutation: make `_engine_pin` fall through to returning the SHA with an empty
    version when `git tag --points-at HEAD` prints nothing.
    """
    monkeypatch.setattr(
        onboard,
        "_run",
        lambda args, secrets=(), stdin=None: "a" * 40 if "rev-parse" in args else "\n",
    )
    with pytest.raises(SystemExit) as e:
        onboard._engine_pin(tmp_path)
    assert "docs/releasing.md" in str(e.value)


def test_engine_pin_takes_the_v_tag(monkeypatch, tmp_path):
    """A tagged HEAD yields (sha, tag). Mutation: return the first line of
    `git tag --points-at` unconditionally, so a repository carrying a non-release
    tag first is pinned with that tag as its version comment.
    """
    monkeypatch.setattr(
        onboard,
        "_run",
        lambda args, secrets=(), stdin=None: (
            "b" * 40 if "rev-parse" in args else "nightly\nv0.26.0\n"
        ),
    )
    assert onboard._engine_pin(tmp_path) == ("b" * 40, "v0.26.0")


def test_empty_key_file_is_refused(tmp_path):
    """An empty PEM must fail before any write, not after half the repository is
    configured. Mutation: drop the `.strip()` so a whitespace-only file passes.
    """
    pem = tmp_path / "key.pem"
    pem.write_text("   \n", encoding="utf-8")
    with pytest.raises(SystemExit) as e:
        onboard._read_key(pem)
    assert "empty" in str(e.value)


@pytest.mark.parametrize(
    "label", ["RSA PRIVATE KEY", "PRIVATE KEY", "CERTIFICATE", "PUBLIC KEY", None]
)
def test_only_a_pem_private_key_is_read(tmp_path, label):
    """GitHub's App key is an RSA one; an `openssl` conversion drops the `RSA`.

    Mutations: drop the `_PEM_RE` check; match `-----BEGIN` alone; require `RSA`."""
    path = tmp_path / "key.pem"
    text = f"-----BEGIN {label}-----\nx\n-----END {label}-----\n" if label else "ID=1\n"
    path.write_text(text, encoding="utf-8", newline="\n")
    if label in ("RSA PRIVATE KEY", "PRIVATE KEY"):
        assert onboard._read_key(path) == text
        return
    with pytest.raises(SystemExit) as e:
        onboard._read_key(path)
    assert e.value.code == (
        f"--key: {path} is not one `-----BEGIN ... PRIVATE KEY-----` block and nothing else, so "
        "it is not the App's PEM private key."
    )


@pytest.mark.parametrize(
    "text",
    [
        '{"private_key": "-----BEGIN PRIVATE KEY-----\\nx\\n-----END PRIVATE KEY-----"}\n',
        'KEY="\n-----BEGIN RSA PRIVATE KEY-----\nx\n-----END RSA PRIVATE KEY-----\n"\n',
        "-----BEGIN PRIVATE KEY-----\nx\n-----END PRIVATE KEY-----\nTOKEN=x\n",
        "-----BEGIN PRIVATE KEY-----\nx\n",
        "-----BEGIN PRIVATE KEY-----\n\n-----END PRIVATE KEY-----\n",
        "-----BEGIN PRIVATE KEY----- x -----END PRIVATE KEY-----\n",
    ],
    ids=["json", "env", "trailing", "cut-short", "no-key", "one-line"],
)
def test_a_key_inside_another_file_is_refused(tmp_path, text):
    """GitHub would store the whole file as the key. Mutations: `search` for `fullmatch` -- `env`
    and `trailing` are read; drop the `END` line from `_PEM_RE` -- `cut-short` is;
    let `\\s+` stand for the key's lines -- `no-key` is; read a space as a line break --
    `one-line` is."""
    path = tmp_path / "export"
    path.write_text(text, encoding="utf-8", newline="\n")
    with pytest.raises(SystemExit, match="is not one"):
        onboard._read_key(path)


def test_dry_run_issues_no_write(monkeypatch):
    """`--dry-run` reads and reports; it must not run a single write command.

    Mutation: make `write` fall through to `_run` when `_DRY` is set.
    """
    fake = make_gh({})
    monkeypatch.setattr(onboard, "_run", fake)
    monkeypatch.setattr(onboard, "_DRY", True)
    onboard.REPORT.clear()
    onboard.write("create", "thing", ["gh", "api", "-X", "PUT", "x"])
    assert fake.calls == []
    assert onboard.REPORT == [("would create", "thing", "")]


def write_table(root, entry):
    """A `.github/shipmate-config.yml` under `root` with one `dev-eu` entry ending in `entry`,
    which is indented as the file needs it."""
    (root / ".github").mkdir(exist_ok=True)
    (root / ".github" / "shipmate-config.yml").write_text(
        f"layout: tf_vars\n\nenvironments:\n  dev-eu:\n    vars: {{TF_VAR_env: dev-eu}}\n{entry}",
        encoding="utf-8",
        newline="\n",
    )


def test_a_shared_entry_no_stack_tags_is_provisioned(monkeypatch, tmp_path, capsys):
    """A `split: false` entry is provisioned like any other, tagged or not: its bare
    environment exists before the first pull request tagging a stack into it merges.

    Mutation: restore the loop refusing a shared name outside the tag-derived environments.
    """
    write_table(tmp_path, "    split: false\n")
    policies = {"repos/o/r/environments/dev-eu/deployment-branch-policies": ABSENT}
    _, exc = run_main(monkeypatch, tmp_path, policies, ["--dry-run"], membership=({}, {}))
    assert exc.code == 0
    assert _would_create("dev-eu") == ["dev-eu", "dev-eu branch policy"]


def test_only_the_exact_verb_differs_sets_exit_code_2():
    """The report verbs are an open set -- each reconciler names its own -- so the
    predicate is an equality on one string.

    Mutations: `verb == "differs"` to `"differs" in verb`, or to `verb != "differs"`;
    either reddens on the second case below, as does counting `todo` too.
    """
    onboard.REPORT.extend([("differs", "a", ""), ("would create", "b", ""), ("pin-only", "c", "")])
    assert onboard._exit_code() == 2
    onboard.REPORT.clear()
    onboard.REPORT.extend(
        [
            ("ok", "a", ""),
            ("would create", "b", ""),
            ("pin-only", "c", ""),
            ("no-differs-found", "d", ""),
            ("cannot check", "e", ""),
            ("todo", "f", ""),
            ("set", "g", ""),
        ]
    )
    assert onboard._exit_code() == 0


def test_absent_read_returns_none(monkeypatch):
    """A 404 is how every reconciler asks "does this exist yet".

    Mutation: let `_gh_json_or_none` propagate the `SystemExit` instead of
    returning None, so a fresh repository aborts on its first probe.
    """
    fake = make_gh({"repos/o/r/environments/dev-eu": SystemExit("gh: Not Found (HTTP 404)")})
    monkeypatch.setattr(onboard, "_run", fake)
    assert onboard._gh_json_or_none("repos/o/r/environments/dev-eu") is None
    assert fake.calls == [["gh", "api", "repos/o/r/environments/dev-eu"]]


def test_repo_root_is_the_checkout_root_not_the_cwd(monkeypatch):
    """The shims land at `<root>/.github/workflows/`. `gh repo view` resolves the same
    repository from any subdirectory, so a run started in a stack directory would otherwise
    report files created where GitHub never looks -- exit 0 over a repository nothing was set
    up in.

    Mutations: `pathlib.Path.cwd()`, which records no call at all; `.strip()` on git's answer,
    which names another directory when the checkout's name ends in a space.
    """
    calls = []

    def fake(args, secrets=(), stdin=None):
        calls.append(list(args))
        return "/w/consumer \n"

    monkeypatch.setattr(onboard, "_run", fake)
    assert onboard._repo_root() == pathlib.Path("/w/consumer ")
    assert calls == [["git", "rev-parse", "--show-toplevel"]]


def test_repo_facts_refuses_a_missing_default_branch(monkeypatch):
    """`gh repo view` outside a repository answers with nulls, and every later
    write would target the wrong place.

    Mutation: `.get("name") or ""` to `.get("name", "main")`, defaulting the branch.
    """
    monkeypatch.setattr(
        onboard,
        "_run",
        lambda args, secrets=(), stdin=None: json.dumps(
            {"nameWithOwner": "o/r", "defaultBranchRef": None, "isPrivate": False}
        ),
    )
    with pytest.raises(SystemExit) as e:
        onboard._repo_facts()
    assert "default branch" in str(e.value)


FACTS_ARGV = [
    "gh",
    "repo",
    "view",
    "--json",
    "nameWithOwner,defaultBranchRef,isPrivate,isInOrganization",
]


def test_repo_facts_reports_a_private_repository_and_asks_gh_for_the_field(monkeypatch):
    """`is_private` decides what the reviewer checklist item tells the operator, and nothing
    else reads `_repo_facts`'s third element -- every other test either refuses before the
    return or stubs the function. Both halves are needed: the tuple compared whole catches a
    wrong key, and the argv compared whole catches `isPrivate` dropping out of the `--json`
    list, which the payload alone cannot, because a recording fake answers the same JSON
    whatever it is asked for.

    A recording lambda, not `make_gh`: `gh repo view` matches neither of its read branches, so it
    falls through to the write branch and returns "", which `json.loads` rejects.

    Mutations: `facts.get("is_private")`, which reds the tuple; drop `isPrivate` or
    `isInOrganization` from the `--json` argument, which reds the argv alone.
    """
    seen = []

    def fake(args, secrets=(), stdin=None):
        seen.append(list(args))
        return json.dumps(
            {
                "nameWithOwner": "o/r",
                "defaultBranchRef": {"name": "main"},
                "isPrivate": True,
                "isInOrganization": False,
            }
        )

    monkeypatch.setattr(onboard, "_run", fake)
    assert onboard._repo_facts() == ("o/r", "main", True, False)
    assert seen == [FACTS_ARGV]


def test_repo_facts_keeps_an_unknown_owner_type(monkeypatch):
    """An answer without `isInOrganization` leaves the owner type unknown, which the
    encryption-key reconciler reads as `cannot check` rather than as user-owned.

    Mutation: `bool(facts.get("isInOrganization"))`.
    """
    monkeypatch.setattr(
        onboard,
        "_run",
        lambda args, secrets=(), stdin=None: json.dumps(
            {"nameWithOwner": "o/r", "defaultBranchRef": {"name": "main"}, "isPrivate": True}
        ),
    )
    assert onboard._repo_facts() == ("o/r", "main", True, None)


def test_repo_facts_refuses_an_unusable_slug(monkeypatch):
    """The slug is interpolated into API paths. Mutation: drop the `REPO_RE`
    check, so `../../o/r` reaches them.
    """
    monkeypatch.setattr(
        onboard,
        "_run",
        lambda args, secrets=(), stdin=None: json.dumps(
            {"nameWithOwner": "../../o/r", "defaultBranchRef": {"name": "main"}, "isPrivate": False}
        ),
    )
    with pytest.raises(SystemExit) as e:
        onboard._repo_facts()
    assert "unusable repository slug" in str(e.value)


def _facts_with_branch(monkeypatch, branch):
    monkeypatch.setattr(
        onboard,
        "_run",
        lambda args, secrets=(), stdin=None: json.dumps(
            {"nameWithOwner": "o/r", "defaultBranchRef": {"name": branch}, "isPrivate": False}
        ),
    )


@pytest.mark.parametrize("branch", ["a,b", "1.0", "main+"])
def test_repo_facts_refuses_a_branch_the_trigger_cannot_carry_unquoted(monkeypatch, branch):
    """The branch lands unquoted in `branches: [<branch>]`: `a,b` is two YAML list items,
    `1.0` a float, and `main+` a GitHub filter pattern rather than the branch. One case per
    class; the message is compared whole.

    Mutation: drop the `_BRANCH_RE` check from `_repo_facts`.
    """
    _facts_with_branch(monkeypatch, branch)
    with pytest.raises(SystemExit) as e:
        onboard._repo_facts()
    assert str(e.value) == (
        f"the default branch {branch!r} cannot be written unquoted into the workflow file's "
        "`push: branches:` filter, so this script does not onboard it. Configure it by hand from "
        "docs/setup-reference.md, taking the workflow file from "
        "docs/getting-started.md §The workflow file, and edit `branches:` to match the branch."
    )


def test_a_branch_with_a_slash_is_accepted_and_quoted_in_every_api_path(monkeypatch):
    """`/` and `.` are legal in a branch and in the trigger, but `/` inside a path segment
    or a query value must be escaped; GitHub decodes both spellings.

    Mutations: drop `safe=""` from the `_gate_entry` quote; drop it from the
    `_default_shim` quote.
    """
    _facts_with_branch(monkeypatch, "release/1.x")
    assert onboard._repo_facts() == ("o/r", "release/1.x", False, None)
    rules = "repos/o/r/rules/branches/release%2F1.x?per_page=100"
    shim = "repos/o/r/contents/.github/workflows/shipmate.yml?ref=release%2F1.x"
    fake = make_gh({rules: [], shim: {"type": "file"}})
    monkeypatch.setattr(onboard, "_run", fake)
    assert onboard._gate_entry(ctx(default_branch="release/1.x")) == (None, None, 0, False)
    assert onboard._default_shim("o/r", "release/1.x") == {"type": "file"}
    assert fake.calls == [["gh", "api", rules], ["gh", "api", shim]]


def test_run_passes_stdin_as_bytes_with_text_mode_off(monkeypatch):
    r"""`text=True` wraps the child's stdin in a `TextIOWrapper` that rewrites every
    \n to `os.linesep`, so the PEM stored on Windows is not the PEM that was read.

    The whole kwargs mapping is compared against a hand-written dict rather than the
    bytes a child observes: the translation only happens where `os.linesep` is
    `\r\n`, so an observed-bytes assertion is inert on the Linux runner CI uses.

    Mutation: add `text=True` back to `_shipmate.run`'s `subprocess.run` call.
    """
    seen = {}

    def fake(*args, **kwargs):
        seen["args"] = args
        seen["kwargs"] = kwargs
        return subprocess.CompletedProcess(args, 0, b"out", b"")

    monkeypatch.setattr(subprocess, "run", fake)
    assert onboard._run(["gh", "secret", "set", "X"], stdin="-----BEGIN-----\nabc\n") == "out"
    assert seen["args"] == (["gh", "secret", "set", "X"],)
    assert seen["kwargs"] == {
        "capture_output": True,
        "input": b"-----BEGIN-----\nabc\n",
        "env": None,
        "timeout": 120,
    }


def test_run_scrubs_secrets_from_a_failure():
    """The App key fails exactly when it has been minted but not yet stored, so the
    failure path must not echo it.

    The child concatenates the token from two halves, so the whole value appears only in
    its stderr and never in the argv: scrubbing the argv alone cannot satisfy the
    assertions, and the stderr clause is load-bearing rather than incidental.

    Three mutations redden it: drop the `scrub` call around the stderr, so the token
    appears verbatim; drop the `raise` and return `p.stdout`, so a failed write is
    reported as done; or drop the `+ f"\\n{scrub(stderr, secrets)}"` clause, which also
    takes `_gh_json_or_none`'s only channel for spotting an `HTTP 404`.
    """
    with pytest.raises(SystemExit) as e:
        onboard._run(
            [sys.executable, "-c", "import sys; sys.stderr.write('tok-' + 'abc'); sys.exit(3)"],
            secrets=("tok-abc",),
        )
    assert "tok-abc" not in str(e.value)
    assert "***" in str(e.value)
    assert "command failed (3)" in str(e.value)


def test_run_prints_nothing_of_its_own(capsys):
    """`_gh_json_or_none` swallows the exception; if `_run` also wrote to stderr, a
    fresh repository's probes would bury the report in 404s.

    Mutation: restore `sys.stderr.write(...)` before the raise.
    """
    with pytest.raises(SystemExit):
        onboard._run([sys.executable, "-c", "import sys; sys.stderr.write('noise'); sys.exit(1)"])
    captured = capsys.readouterr()
    assert captured.err == ""
    assert captured.out == ""


def test_main_refuses_a_non_numeric_app_id():
    """Mutation: `_APP_ID_RE.fullmatch` to `args.app_id.isdigit()`, which accepts
    the superscript digit below."""
    with pytest.raises(SystemExit) as e:
        onboard.main(["--app-id", "²", "--key", "k"])
    assert "--app-id" in str(e.value)


def test_write_forwards_secrets_to_run(monkeypatch):
    """A write carrying the App key must reach `_run` with it in `secrets`, or the
    failure path echoes the PEM.

    Mutation: drop `secrets=secrets` from `write`'s `_run` call.
    """
    seen = {}

    def fake(args, secrets=(), stdin=None):
        seen["secrets"] = secrets
        return ""

    monkeypatch.setattr(onboard, "_run", fake)
    onboard.write("set", "key", ["gh", "secret", "set", "X"], stdin="pem", secrets=("pem",))
    assert seen["secrets"] == ("pem",)


def _calls_in_order(node):
    """`ast.unparse` of every call inside `node`, in source order, depth first."""
    out = []
    for child in ast.iter_child_nodes(node):
        if isinstance(child, ast.Call):
            out.append(ast.unparse(child))
        out.extend(_calls_in_order(child))
    return out


def test_main_calls_every_stage_in_order():
    """Each reconciler is exercised directly by its own test, which leaves `main`'s
    call sites unguarded: deleting both `_reconcile_*` lines left the whole suite green.
    The refusals and `sys.exit(_exit_code())` have the same exposure.

    One hand-written ordered list, compared with `==`, so a call to a private helper or
    to `sys.exit` that is dropped, reordered or added has to be reflected here
    deliberately. Ceiling: the filter is exactly that -- a stage added as `report(...)`
    or `write(...)` directly in `main` is not seen.

    Mutations, each proven: delete `_reconcile_env(ctx, ENGINE_ENV, "apply", ENGINE_ENV)`;
    delete `_reconcile_key(ctx)`; swap those two, which writes the key to an environment that
    does not exist yet; delete `_reconcile_envs(ctx)`; delete `_reconcile_variables(ctx)`;
    delete `_reconcile_ruleset(ctx)`; delete `_reconcile_shim(ctx)`; delete
    `_reconcile_encryption_key(ctx)`; delete `_reconcile_gitignore(ctx)`; delete
    `_reconcile_event_policy(ctx)`; delete `_checklist(ctx)`;
    `_repo_root()` back to `pathlib.Path.cwd()`; delete
    `_refuse_diverging_app_id(args.app_id, variables)`, which is the only guard against a
    ruleset pinned to an App the workflows do not use; delete `sys.exit(_exit_code())`;
    swap two reconcilers; move the `"shim_on_default"` read into
    `_reconcile_ruleset`, after the first write, where a 403 aborts a half-written run; move
    the `_engine_secrets` and `_repo_secrets` reads below `_reconcile_env(ctx, ENGINE_ENV,
    "apply", ENGINE_ENV)`, after the first write; delete
    `_refuse_missing_key(ctx)`, which lets a run with no key create environments before
    `_reconcile_key` finds nothing to set. `_read_key` sits in a conditional expression,
    whose call `_calls_in_order` still lists.
    """
    tree = ast.parse((ENGINE / "scripts" / "onboard").read_text(encoding="utf-8"))
    main = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "main")
    stages = [c for c in _calls_in_order(main) if c.startswith("_") or c.startswith("sys.exit")]
    assert stages == [
        "_APP_ID_RE.fullmatch(args.app_id)",
        "_read_key(args.key)",
        "_engine_pin(engine)",
        "_repo_root()",
        "_repo_facts()",
        "_env_membership()",
        "_variables()",
        "_refuse_diverging_app_id(args.app_id, variables)",
        "_resolve_shared(root, repo, variables)",
        "_default_shim(repo, default_branch)",
        "_engine_secrets(repo)",
        "_repo_secrets()",
        "_refuse_missing_key(ctx)",
        "_reconcile_env(ctx, ENGINE_ENV, 'apply', ENGINE_ENV)",
        "_reconcile_key(ctx)",
        "_reconcile_envs(ctx)",
        "_reconcile_variables(ctx)",
        "_reconcile_ruleset(ctx)",
        "_reconcile_shim(ctx)",
        "_reconcile_encryption_key(ctx)",
        "_reconcile_gitignore(ctx)",
        "_reconcile_event_policy(ctx)",
        "_checklist(ctx)",
        "sys.exit(_exit_code())",
        "_exit_code()",
    ]


_CONFORMING_ENGINE = {
    ENGINE_PATH: {"deployment_branch_policy": CUSTOM_POLICY},
    ENGINE_POLICIES: {"total_count": 1, "branch_policies": [{"name": "main"}]},
    ENGINE_RULES: NO_CUSTOM_RULES,
}
#: The secret-name set `main` reads when the App key is already on `shipmate-engine`.
PLACED = {"SHIPMATE_APP_PRIVATE_KEY"}


def test_fresh_engine_environment_is_created_with_the_policy_and_the_key(monkeypatch):
    """A repository with no `shipmate-engine` gets the environment, a custom branch
    policy naming the default branch, and the key -- in that order, because a secret
    cannot be written to an environment that does not exist.

    The recorded call list is compared whole against a hand-written constant: a
    membership check would pass a run that also issued a call nobody intended.

    Mutation: drop the deployment-branch-policies POST from `_ensure_policy`.
    """
    fake = make_gh(
        {
            ENGINE_PATH: SystemExit("gh: Not Found (HTTP 404)"),
            ENGINE_POLICIES: {"total_count": 0, "branch_policies": []},
        }
    )
    monkeypatch.setattr(onboard, "_run", fake)
    onboard._reconcile_env(ctx(), onboard.ENGINE_ENV, "apply", onboard.ENGINE_ENV)
    onboard._reconcile_key(ctx())
    assert fake.calls == [
        ["gh", "api", "repos/o/r/environments/shipmate-engine"],
        ["gh", "api", "-X", "PUT", "repos/o/r/environments/shipmate-engine", "--input", "-"],
        ["gh", "api", "repos/o/r/environments/shipmate-engine/deployment-branch-policies"],
        [
            "gh",
            "api",
            "-X",
            "POST",
            "repos/o/r/environments/shipmate-engine/deployment-branch-policies",
            "-f",
            "name=main",
        ],
        ["gh", "secret", "set", "SHIPMATE_APP_PRIVATE_KEY", "--env", "shipmate-engine"],
    ]


def test_the_key_reaches_gh_secret_set_on_stdin_and_as_a_secret(monkeypatch):
    """`gh secret set` has no `--body` sentinel for stdin -- `--body -` stores the
    literal one-character string `-` -- and the PEM must be in `secrets` so a failed
    write cannot echo it.

    Mutation: pass the PEM as `["--body", ctx["key"]]` instead of on stdin; or drop
    `secrets=(ctx["key"],)`.
    """
    fake = make_gh({})
    monkeypatch.setattr(onboard, "_run", fake)
    onboard._reconcile_key(ctx())
    sets = [
        (argv, fake.stdin[i], fake.secrets[i])
        for i, argv in enumerate(fake.calls)
        if argv[:3] == ["gh", "secret", "set"]
    ]
    assert sets == [
        (
            ["gh", "secret", "set", "SHIPMATE_APP_PRIVATE_KEY", "--env", "shipmate-engine"],
            "-----BEGIN RSA PRIVATE KEY-----\npem\n-----END RSA PRIVATE KEY-----\n",
            ("-----BEGIN RSA PRIVATE KEY-----\npem\n-----END RSA PRIVATE KEY-----\n",),
        )
    ]


def test_null_policy_on_an_existing_engine_environment_is_repaired(monkeypatch):
    """An environment created without a branch policy lets a workflow on any branch
    claim the App key. The repair is a PUT naming only `deployment_branch_policy`,
    which is additive -- reviewers and `wait_timer` survive it.

    No `gh secret set`: the key is already listed, and its value is unreadable, so
    overwriting could only destroy a working placement.

    Mutation: change `_APPLY_BODY` to
    `{"protected_branches": True, "custom_branch_policies": False}`.
    """
    fake = make_gh(
        {
            ENGINE_PATH: {"deployment_branch_policy": None},
            ENGINE_POLICIES: {"total_count": 0, "branch_policies": []},
        }
    )
    monkeypatch.setattr(onboard, "_run", fake)
    onboard._reconcile_env(ctx(), onboard.ENGINE_ENV, "apply", onboard.ENGINE_ENV)
    onboard._reconcile_key(ctx(engine_secrets=PLACED))
    assert fake.calls == [
        ["gh", "api", "repos/o/r/environments/shipmate-engine"],
        ["gh", "api", "-X", "PUT", "repos/o/r/environments/shipmate-engine", "--input", "-"],
        ["gh", "api", "repos/o/r/environments/shipmate-engine/deployment-branch-policies"],
        [
            "gh",
            "api",
            "-X",
            "POST",
            "repos/o/r/environments/shipmate-engine/deployment-branch-policies",
            "-f",
            "name=main",
        ],
    ]
    assert body_of(
        fake, ["gh", "api", "-X", "PUT", "repos/o/r/environments/shipmate-engine", "--input", "-"]
    ) == {"deployment_branch_policy": {"protected_branches": False, "custom_branch_policies": True}}


def test_conforming_engine_environment_writes_nothing(monkeypatch):
    """A second run over a configured repository must change nothing: two reads (the
    secret names are read in `main`), no write, and every report line `ok` so the exit
    code stays 0.

    Mutations: drop the `custom_branch_policies` test in `_reconcile_env`, so a
    conforming environment is PUT again; raise doctor's apply-role no-approval finding
    from NOTICE to WARNING, so it becomes a `differs` line and the run exits 2.
    """
    fake = make_gh(dict(_CONFORMING_ENGINE))
    monkeypatch.setattr(onboard, "_run", fake)
    onboard._reconcile_env(ctx(), onboard.ENGINE_ENV, "apply", onboard.ENGINE_ENV)
    onboard._reconcile_key(ctx(engine_secrets=PLACED))
    assert fake.calls == [
        ["gh", "api", "repos/o/r/environments/shipmate-engine"],
        ["gh", "api", "repos/o/r/environments/shipmate-engine/deployment-branch-policies"],
    ]
    assert onboard.REPORT == [
        ("ok", "shipmate-engine", ""),
        ("ok", "shipmate-engine branch policy", "main"),
        ("ok", "shipmate-engine SHIPMATE_APP_PRIVATE_KEY", ""),
        ("ok", "no repository-level SHIPMATE_APP_PRIVATE_KEY", ""),
    ]
    assert onboard._exit_code() == 0


def test_repository_level_key_is_deleted(monkeypatch):
    """A repository-level copy of the App key defeats the environment scoping
    entirely -- a workflow on any branch can read it -- so it is removed, not
    reported.

    Mutation: downgrade the deletion to `report("differs", ...)`.
    """
    fake = make_gh(dict(_CONFORMING_ENGINE))
    monkeypatch.setattr(onboard, "_run", fake)
    onboard._reconcile_env(ctx(), onboard.ENGINE_ENV, "apply", onboard.ENGINE_ENV)
    onboard._reconcile_key(ctx(engine_secrets=PLACED, repo_secrets=PLACED))
    assert fake.calls == [
        ["gh", "api", "repos/o/r/environments/shipmate-engine"],
        ["gh", "api", "repos/o/r/environments/shipmate-engine/deployment-branch-policies"],
        ["gh", "secret", "delete", "SHIPMATE_APP_PRIVATE_KEY"],
    ]
    assert [(verb, subject) for verb, subject, _detail in onboard.REPORT] == [
        ("ok", "shipmate-engine"),
        ("ok", "shipmate-engine branch policy"),
        ("ok", "shipmate-engine SHIPMATE_APP_PRIVATE_KEY"),
        ("delete", "repository secret SHIPMATE_APP_PRIVATE_KEY"),
    ]


def test_split_false_binds_one_bare_environment(monkeypatch):
    """An environment whose table entry holds `split: false` is one bare
    `<env>` on both paths; no `<env>-plan` is created for it.

    The two suffixed reads are the naming-conflict probe, which under `split: false` looks for
    the split pair: they 404 here, so the bare environment is reconciled.

    Mutation: pass `False` for `shared` to `ec.env_names` in `_reconcile_envs`, which
    reconciles the split pair instead.
    """
    fake = make_gh(
        {
            "repos/o/r/environments/dev-eu": {"deployment_branch_policy": CUSTOM_POLICY},
            "repos/o/r/environments/dev-eu-plan": SystemExit("gh: Not Found (HTTP 404)"),
            "repos/o/r/environments/dev-eu-apply": SystemExit("gh: Not Found (HTTP 404)"),
            "repos/o/r/environments/dev-eu/deployment-branch-policies": {
                "total_count": 1,
                "branch_policies": [{"name": "main"}],
            },
        }
    )
    monkeypatch.setattr(onboard, "_run", fake)
    onboard._reconcile_envs(ctx(shared={"dev-eu"}))
    assert fake.calls == [
        ["gh", "api", "repos/o/r/environments/dev-eu-plan"],
        ["gh", "api", "repos/o/r/environments/dev-eu-apply"],
        ["gh", "api", "repos/o/r/environments/dev-eu"],
        ["gh", "api", "repos/o/r/environments/dev-eu/deployment-branch-policies"],
    ]


def test_plan_environment_gets_no_branch_policy(monkeypatch):
    """Onboard writes no branch policy on a plan environment: its PUT body sets
    `deployment_branch_policy` to null and no POST follows it.

    Mutation: reuse `_APPLY_BODY` for the plan half.
    """
    fake = make_gh(
        {
            "repos/o/r/environments/dev-eu": SystemExit("gh: Not Found (HTTP 404)"),
            "repos/o/r/environments/dev-eu-plan": SystemExit("gh: Not Found (HTTP 404)"),
            "repos/o/r/environments/dev-eu-apply": SystemExit("gh: Not Found (HTTP 404)"),
            "repos/o/r/environments/dev-eu-apply/deployment-branch-policies": {
                "total_count": 0,
                "branch_policies": [],
            },
        }
    )
    monkeypatch.setattr(onboard, "_run", fake)
    onboard._reconcile_envs(ctx())
    assert fake.calls == [
        ["gh", "api", "repos/o/r/environments/dev-eu"],
        ["gh", "api", "repos/o/r/environments/dev-eu-plan"],
        ["gh", "api", "-X", "PUT", "repos/o/r/environments/dev-eu-plan", "--input", "-"],
        ["gh", "api", "repos/o/r/environments/dev-eu-apply"],
        ["gh", "api", "-X", "PUT", "repos/o/r/environments/dev-eu-apply", "--input", "-"],
        ["gh", "api", "repos/o/r/environments/dev-eu-apply/deployment-branch-policies"],
        [
            "gh",
            "api",
            "-X",
            "POST",
            "repos/o/r/environments/dev-eu-apply/deployment-branch-policies",
            "-f",
            "name=main",
        ],
    ]
    assert body_of(
        fake, ["gh", "api", "-X", "PUT", "repos/o/r/environments/dev-eu-plan", "--input", "-"]
    ) == {"deployment_branch_policy": None}
    assert body_of(
        fake, ["gh", "api", "-X", "PUT", "repos/o/r/environments/dev-eu-apply", "--input", "-"]
    ) == {"deployment_branch_policy": {"protected_branches": False, "custom_branch_policies": True}}


def test_existing_policy_naming_another_branch_is_reported_not_edited(monkeypatch):
    """The spec is *exactly* the default branch, not *at least*: with `release/*` also
    named, a workflow on a release branch can still claim the App key, and `doctor`
    warns on it. Adding the default branch is additive, so the POST is issued; removing
    the other name is the consumer's call, so it is a `differs` line and no DELETE.

    Both halves are pinned whole -- the calls and the report -- because a run that only
    POSTs and exits 0 disagrees with `doctor` over the same repository.

    Mutations: delete the policies that do not name the default branch; drop the `extra`
    report so the run is silently `ok`.
    """
    fake = make_gh(
        dict(
            _CONFORMING_ENGINE,
            **{ENGINE_POLICIES: {"total_count": 1, "branch_policies": [{"name": "release/*"}]}},
        )
    )
    monkeypatch.setattr(onboard, "_run", fake)
    onboard._reconcile_env(ctx(), onboard.ENGINE_ENV, "apply", onboard.ENGINE_ENV)
    onboard._reconcile_key(ctx(engine_secrets=PLACED))
    assert fake.calls == [
        ["gh", "api", "repos/o/r/environments/shipmate-engine"],
        ["gh", "api", "repos/o/r/environments/shipmate-engine/deployment-branch-policies"],
        [
            "gh",
            "api",
            "-X",
            "POST",
            "repos/o/r/environments/shipmate-engine/deployment-branch-policies",
            "-f",
            "name=main",
        ],
    ]
    assert onboard.REPORT == [
        ("ok", "shipmate-engine", ""),
        ("create", "shipmate-engine branch policy", "main"),
        (
            "differs",
            "shipmate-engine branch policy",
            (
                "also permits release/*: a workflow on those refs can still claim what "
                "`shipmate-engine` scopes. Remove them by hand if that is not intended."
            ),
        ),
        ("ok", "shipmate-engine SHIPMATE_APP_PRIVATE_KEY", ""),
        ("ok", "no repository-level SHIPMATE_APP_PRIVATE_KEY", ""),
    ]
    assert onboard._exit_code() == 2


def test_a_tag_entry_named_like_the_default_branch_does_not_admit_it(monkeypatch):
    """Mutations: read the names without their types, so the run reports `ok` and never POSTs;
    drop the tags from `extra` -- each red."""
    entries = [{"name": "main", "type": "tag"}]
    fake = make_gh({ENGINE_POLICIES: {"total_count": 1, "branch_policies": entries}})
    monkeypatch.setattr(onboard, "_run", fake)
    onboard._ensure_policy(ctx(), onboard.ENGINE_ENV)
    assert fake.calls == [
        ["gh", "api", ENGINE_POLICIES],
        ["gh", "api", "-X", "POST", ENGINE_POLICIES, "-f", "name=main"],
    ]
    assert onboard.REPORT == [
        ("create", "shipmate-engine branch policy", "main"),
        (
            "differs",
            "shipmate-engine branch policy",
            (
                "also permits tag main: a workflow on those refs can still claim what "
                "`shipmate-engine` scopes. Remove them by hand if that is not intended."
            ),
        ),
    ]


#: doctor's WARNING sentences `_reconcile_env` reports as `differs` details. Hand-written:
#: a detail derived from the code it checks says whatever the code says.
PLAN_RULES_WARNING = (
    "GitHub Environment `dev-eu-plan` is a plan environment but has protection rules "
    "(required_reviewers, wait_timer), so plan jobs will not start immediately; put "
    "reviewers on `dev-eu-apply` instead."
)
SHARED_RULES_WARNING = (
    "GitHub Environment `dev-eu` (shared between plan and apply by `split: false` in its "
    "`environments.dev-eu` entry) has protection rules (required_reviewers, wait_timer). A "
    "protection rule gates every job that binds the environment and GitHub offers no per-job "
    "filter, so the plan cells and every drift sweep covering it will not start immediately "
    "either. To gate applies only, split it into `dev-eu-plan` and `dev-eu-apply` and remove "
    "`split: false` from its `environments.dev-eu` entry."
)


def test_plan_environment_carrying_a_policy_is_ok_and_not_stripped(monkeypatch):
    """shipmate runs plan cells at the default branch, so a policy that admits it is correct, and
    removing a consumer's policy is not this script's call: the plan half is reported `ok`
    and left untouched, and the run exits 0.

    Mutations: PUT `_PLAN_BODY` over the plan environment in place of the `ok` report branch;
    restore doctor's plan-role WARNING on a branch policy.
    """
    fake = make_gh(
        {
            "repos/o/r/environments/dev-eu": SystemExit("gh: Not Found (HTTP 404)"),
            "repos/o/r/environments/dev-eu-plan": {"deployment_branch_policy": CUSTOM_POLICY},
            "repos/o/r/environments/dev-eu-apply": {"deployment_branch_policy": CUSTOM_POLICY},
            "repos/o/r/environments/dev-eu-apply/deployment-branch-policies": {
                "total_count": 1,
                "branch_policies": [{"name": "main"}],
            },
        }
    )
    monkeypatch.setattr(onboard, "_run", fake)
    onboard._reconcile_envs(ctx())
    assert fake.calls == [
        ["gh", "api", "repos/o/r/environments/dev-eu"],
        ["gh", "api", "repos/o/r/environments/dev-eu-plan"],
        ["gh", "api", "repos/o/r/environments/dev-eu-apply"],
        ["gh", "api", "repos/o/r/environments/dev-eu-apply/deployment-branch-policies"],
    ]
    assert onboard.REPORT == [
        ("ok", "dev-eu-plan", ""),
        ("ok", "dev-eu-apply", ""),
        ("ok", "dev-eu-apply branch policy", "main"),
    ]
    assert onboard._exit_code() == 0


APPLY_PUT = ["gh", "api", "-X", "PUT", "repos/o/r/environments/dev-eu-apply", "--input", "-"]


def _apply_policy_routes(policy):
    """A split pair whose plan half conforms and whose reviewed apply half carries `policy`
    and no policy entry."""
    return {
        "repos/o/r/environments/dev-eu": SystemExit("gh: Not Found (HTTP 404)"),
        "repos/o/r/environments/dev-eu-plan": {"deployment_branch_policy": None},
        "repos/o/r/environments/dev-eu-apply": {
            "deployment_branch_policy": policy,
            "protection_rules": [{"type": "required_reviewers"}, {"type": "branch_policy"}],
        },
        "repos/o/r/environments/dev-eu-apply/deployment-branch-policies": {
            "total_count": 0,
            "branch_policies": [],
        },
    }


#: The reads `_reconcile_envs` makes over `_apply_policy_routes`, in order.
APPLY_POLICY_READS = [
    ["gh", "api", "repos/o/r/environments/dev-eu"],
    ["gh", "api", "repos/o/r/environments/dev-eu-plan"],
    ["gh", "api", "repos/o/r/environments/dev-eu-apply"],
]
APPLY_POLICY_ENTRIES = [
    "gh",
    "api",
    "repos/o/r/environments/dev-eu-apply/deployment-branch-policies",
]
APPLY_POLICY_POST = [
    "gh",
    "api",
    "-X",
    "POST",
    "repos/o/r/environments/dev-eu-apply/deployment-branch-policies",
    "-f",
    "name=main",
]


@pytest.mark.parametrize("dry", [True, False])
def test_a_protected_branches_apply_environment_is_replaced_with_a_custom_policy(monkeypatch, dry):
    """verify-environments refuses a protected-branches policy on an apply binding, and doctor
    warns on it; onboard repairs it like a null policy, as an `update`, never a `differs` line.
    The dry run reports the same verbs and runs no write.

    Mutation: move doctor's non-custom WARNING into `_env_shape_findings` -- a `differs` line
    appears and the run exits 2."""
    fake = make_gh(
        _apply_policy_routes({"protected_branches": True, "custom_branch_policies": False})
    )
    monkeypatch.setattr(onboard, "_run", fake)
    monkeypatch.setattr(onboard, "_DRY", dry)
    onboard._reconcile_envs(ctx())
    if dry:
        assert fake.calls == [*APPLY_POLICY_READS, APPLY_POLICY_ENTRIES]
    else:
        assert fake.calls == [
            *APPLY_POLICY_READS,
            APPLY_PUT,
            APPLY_POLICY_ENTRIES,
            APPLY_POLICY_POST,
        ]
        assert body_of(fake, APPLY_PUT) == {"deployment_branch_policy": CUSTOM_POLICY}
    update, create = ("would update", "would create") if dry else ("update", "create")
    expected = [
        ("ok", "dev-eu-plan", ""),
        (update, "dev-eu-apply", ""),
        (create, "dev-eu-apply branch policy", "main"),
    ]
    assert expected == onboard.REPORT
    assert onboard._exit_code() == 0


def test_a_string_custom_flag_is_not_a_custom_policy(monkeypatch):
    """Only `custom_branch_policies` `True` is custom, as verify-environments reads it; a
    string `"true"` would be refused there, so onboard must repair it, not report it `ok`.

    Mutation: test `custom_branch_policies` truthily in `_reconcile_env` -- the apply half
    reports `ok` and no PUT runs."""
    fake = make_gh(_apply_policy_routes({"custom_branch_policies": "true"}))
    monkeypatch.setattr(onboard, "_run", fake)
    onboard._reconcile_envs(ctx())
    assert fake.calls == [*APPLY_POLICY_READS, APPLY_PUT, APPLY_POLICY_ENTRIES, APPLY_POLICY_POST]
    assert onboard.REPORT == [
        ("ok", "dev-eu-plan", ""),
        ("update", "dev-eu-apply", ""),
        ("create", "dev-eu-apply branch policy", "main"),
    ]


#: The one `differs` line `_naming_conflict` writes, per mode. Hand-written, not built
#: from the module: a detail derived from the code it checks says whatever the code says.
SPLIT_CONFLICT = (
    "differs",
    "dev-eu",
    (
        "the engine binds `dev-eu-plan` / `dev-eu-apply` for `dev-eu`, and `dev-eu` is also "
        "present. Nothing binds `dev-eu`, so nothing was created or changed for `dev-eu`. "
        "Delete `dev-eu`, or set `split: false` in `environments.dev-eu` so the engine "
        "binds the bare `dev-eu` instead."
    ),
)
SHARED_CONFLICT = (
    "differs",
    "dev-eu",
    (
        "the engine binds `dev-eu` for `dev-eu`, and `dev-eu-plan` and `dev-eu-apply` are "
        "also present. Nothing binds `dev-eu-plan` and `dev-eu-apply`, so nothing was created "
        "or changed for `dev-eu`. Delete `dev-eu-plan` and `dev-eu-apply`, or drop "
        "`split: false` from `environments.dev-eu`."
    ),
)


def test_a_bare_env_alongside_an_apply_env_is_reported_as_unused(monkeypatch):
    """Which naming the engine binds depends on the table's `split` key, so a repository
    holding both is a state the script must not resolve by guessing: it reports and
    writes nothing.

    Mutation: fall through to reconciling `dev-eu-apply` and say nothing.
    """
    fake = make_gh(
        {
            "repos/o/r/environments/dev-eu": {"deployment_branch_policy": CUSTOM_POLICY},
            # Routed though a conforming run never reads them: the split naming's own
            # halves are what the mutation above would go on to reconcile, and without
            # these it would redden on an unrouted read rather than on the property here.
            "repos/o/r/environments/dev-eu-plan": SystemExit("gh: Not Found (HTTP 404)"),
            "repos/o/r/environments/dev-eu-apply": {"deployment_branch_policy": CUSTOM_POLICY},
            "repos/o/r/environments/dev-eu-apply/deployment-branch-policies": {
                "total_count": 1,
                "branch_policies": [{"name": "main"}],
            },
        }
    )
    monkeypatch.setattr(onboard, "_run", fake)
    onboard._reconcile_envs(ctx())
    assert fake.calls == [["gh", "api", "repos/o/r/environments/dev-eu"]]
    assert onboard.REPORT == [SPLIT_CONFLICT]


def test_a_bare_env_alone_is_refused_before_the_split_pair_is_created(monkeypatch):
    """The conflict is probed before the create, so this script never manufactures the
    state its own next run refuses. A repository carrying a plain `dev-eu` from before it
    adopted shipmate would otherwise have `dev-eu-plan` / `dev-eu-apply` created beside
    it, exit 0, and then be refused by every later run -- with the pair it just wrote
    never reconciled again.

    Mutation: `_naming_conflict` back to returning False unless a suffixed half already
    exists, which creates both halves here and reports nothing.
    """
    fake = make_gh(
        {
            "repos/o/r/environments/dev-eu": {"deployment_branch_policy": CUSTOM_POLICY},
            "repos/o/r/environments/dev-eu-plan": SystemExit("gh: Not Found (HTTP 404)"),
            "repos/o/r/environments/dev-eu-apply": SystemExit("gh: Not Found (HTTP 404)"),
            "repos/o/r/environments/dev-eu-apply/deployment-branch-policies": SystemExit(
                "gh: Not Found (HTTP 404)"
            ),
        }
    )
    monkeypatch.setattr(onboard, "_run", fake)
    context = ctx()
    onboard._reconcile_envs(context)
    assert fake.calls == [["gh", "api", "repos/o/r/environments/dev-eu"]]
    assert onboard.REPORT == [SPLIT_CONFLICT]
    assert context["unresolved"] == {"dev-eu"}


def test_the_split_pair_alone_is_refused_before_the_bare_env_is_created(monkeypatch):
    """The mirror of the case above, reached by marking a split repository's environment
    `split: false`: creating the bare `dev-eu` beside the pair leaves the same unused
    naming behind, so it is refused rather than written.

    Mutation: `[env]` in place of `_naming_conflict`'s unused names, which reads the bare
    name, finds it absent, and creates it beside the pair.
    """
    fake = make_gh(
        {
            "repos/o/r/environments/dev-eu": SystemExit("gh: Not Found (HTTP 404)"),
            "repos/o/r/environments/dev-eu-plan": {"deployment_branch_policy": None},
            "repos/o/r/environments/dev-eu-apply": {"deployment_branch_policy": CUSTOM_POLICY},
            "repos/o/r/environments/dev-eu/deployment-branch-policies": SystemExit(
                "gh: Not Found (HTTP 404)"
            ),
        }
    )
    monkeypatch.setattr(onboard, "_run", fake)
    context = ctx(shared={"dev-eu"})
    onboard._reconcile_envs(context)
    assert fake.calls == [
        ["gh", "api", "repos/o/r/environments/dev-eu-plan"],
        ["gh", "api", "repos/o/r/environments/dev-eu-apply"],
    ]
    assert onboard.REPORT == [SHARED_CONFLICT]
    assert context["unresolved"] == {"dev-eu"}


def test_plan_environment_with_a_protection_rule_is_reported(monkeypatch):
    """A required reviewer or a wait timer on a plan environment stalls that
    environment's plan cells and every drift sweep covering it. It is drift, not something
    to strip: removing a protection a consumer set is not this script's call.

    Mutation: pass `"apply"` instead of `role` to `_env_shape_findings` for a plan
    environment, so the environment reports `ok` and the run exits 0.
    """
    fake = make_gh(
        {
            "repos/o/r/environments/dev-eu": SystemExit("gh: Not Found (HTTP 404)"),
            "repos/o/r/environments/dev-eu-plan": {
                "deployment_branch_policy": None,
                "protection_rules": [{"type": "required_reviewers"}, {"type": "wait_timer"}],
            },
            "repos/o/r/environments/dev-eu-apply": {"deployment_branch_policy": CUSTOM_POLICY},
            "repos/o/r/environments/dev-eu-apply/deployment-branch-policies": {
                "total_count": 1,
                "branch_policies": [{"name": "main"}],
            },
        }
    )
    monkeypatch.setattr(onboard, "_run", fake)
    onboard._reconcile_envs(ctx())
    assert fake.calls == [
        ["gh", "api", "repos/o/r/environments/dev-eu"],
        ["gh", "api", "repos/o/r/environments/dev-eu-plan"],
        ["gh", "api", "repos/o/r/environments/dev-eu-apply"],
        ["gh", "api", "repos/o/r/environments/dev-eu-apply/deployment-branch-policies"],
    ]
    assert onboard.REPORT == [
        ("differs", "dev-eu-plan", PLAN_RULES_WARNING),
        ("ok", "dev-eu-apply", ""),
        ("ok", "dev-eu-apply branch policy", "main"),
    ]
    assert onboard._exit_code() == 2


def test_a_read_failure_that_is_not_a_404_refuses(monkeypatch):
    """`_gh_json_or_none` treating every nonzero exit as absent would make a transient
    read failure on `<env>-plan` take the create branch and PUT a null
    `deployment_branch_policy` over a policy the consumer set -- the exact write
    `test_plan_environment_carrying_a_policy_is_reported_not_stripped` exists to
    forbid, reached by a different route.

    Mutation: `if "HTTP 404" not in str(e): raise` back to a bare `return None`; the
    refusal becomes a `PUT` and both assertions below fail.
    """
    fake = make_gh(
        {"repos/o/r/environments/dev-eu-plan": SystemExit("command failed (1): gh api\nHTTP 403")}
    )
    monkeypatch.setattr(onboard, "_run", fake)
    with pytest.raises(SystemExit) as e:
        onboard._reconcile_env(ctx(), "dev-eu-plan", "plan", "dev-eu")
    assert "HTTP 403" in str(e.value)
    assert fake.calls == [["gh", "api", "repos/o/r/environments/dev-eu-plan"]]


def test_dry_run_reaches_every_write_path_and_issues_only_reads(monkeypatch, tmp_path):
    """`test_dry_run_issues_no_write` pins `write` itself; it says nothing about whether
    a reconciler routes through it. This drives every reconciler over a repository shaped
    so that all eight `write(...)` sites, the one `write_file(...)` site, the `.gitignore`
    append and the event policy POST are reached -- create, update, the branch-policy POST,
    the key, the destructive repository-secret delete, the variable set, the ruleset POST, the
    absent workflow file, the generated encryption key, the absent `.gitignore` and the absent
    event policy -- and compares
    the whole recorded call list against a hand-written constant of reads.

    The engine environment exists with a null policy (the update path) and a
    repository-level copy of the key exists (the delete path); everything else is absent,
    and the repository has no variable, no rule and no workflow file in the checkout. The
    remote default branch holds one (`shim_on_default`), or the ruleset POST would be
    deferred rather than reached.

    Mutations, each proven: swap any one of the eight `write(...)` calls for a direct
    `_run(...)`, which appears in the call list below; and make `write_file` fall through to
    `write_text` under `_DRY`, which puts a file in a checkout the operator was promised
    would not be touched; swap the key's two `_DRY` detail texts, so a dry run reads as
    done; drop `_reconcile_gitignore`'s `_DRY` check, which creates `.gitignore` in the
    checkout; call `_run` for the event policy POST under `_DRY`. `_checklist` is driven here
    too: it writes nothing, so every `gh` call it makes is a read in the list below.
    """
    absent = SystemExit("gh: Not Found (HTTP 404)")
    fake = make_gh(
        {
            ENGINE_PATH: {"deployment_branch_policy": None},
            ENGINE_POLICIES: {"total_count": 0, "branch_policies": []},
            "repos/o/r/environments/dev-eu": absent,
            "repos/o/r/environments/dev-eu-plan": absent,
            "repos/o/r/environments/dev-eu-apply": absent,
            "repos/o/r/environments/dev-eu-apply/deployment-branch-policies": absent,
            VARIABLE_LIST: [],
            RULES: [],
            **ACTIONS_OK_ROUTES,
            POLICY_LIST: {"total_count": 0, "policies": []},
            **NO_KEY_ROUTES,
        }
    )
    monkeypatch.setattr(onboard, "_run", fake)
    monkeypatch.setattr(onboard, "_DRY", True)
    onboard._reconcile_env(ctx(), onboard.ENGINE_ENV, "apply", onboard.ENGINE_ENV)
    onboard._reconcile_key(ctx(repo_secrets=PLACED))
    onboard._reconcile_envs(ctx())
    onboard._reconcile_variables(ctx())
    onboard._reconcile_ruleset(ctx(shim_on_default=True))
    onboard._reconcile_shim(ctx(root=tmp_path, engine=ENGINE))
    onboard._reconcile_encryption_key(ctx())
    onboard._reconcile_gitignore(ctx(root=tmp_path))
    onboard._reconcile_event_policy(ctx(engine=ENGINE, default_shim=ON_DEFAULT))
    onboard._checklist(ctx(root=tmp_path))
    assert list(tmp_path.iterdir()) == []
    assert fake.calls == [
        ["gh", "api", "repos/o/r/environments/shipmate-engine"],
        ["gh", "api", "repos/o/r/environments/shipmate-engine/deployment-branch-policies"],
        ["gh", "api", "repos/o/r/environments/dev-eu"],
        ["gh", "api", "repos/o/r/environments/dev-eu-plan"],
        ["gh", "api", "repos/o/r/environments/dev-eu-apply"],
        ["gh", "api", "repos/o/r/environments/dev-eu-apply/deployment-branch-policies"],
        ["gh", "api", RULES],
        ["gh", "api", KEY_VARIABLES],
        ["gh", "api", KEY_SECRETS],
        ["gh", "api", ORG_SECRETS],
        ["gh", "api", ENV_LIST],
        ["gh", "api", POLICY_LIST],
        *ACTIONS_READS,
    ]
    assert [verb for verb, _subject, _detail in onboard.REPORT] == [
        "would update",
        "would create",
        "would set",
        "would delete",
        "would create",
        "would create",
        "would create",
        "would set",
        "would create",
        "would create",
        "would set",
        "would append",
        "would create",
    ]
    assert onboard.REPORT[-1] == ("would create", "Actions event policy", "Allow shipmate events")
    assert onboard.REPORT[-2] == (
        "would append",
        ".gitignore",
        "*.otplan, fingerprint.txt, planned-head.txt, plan.txt, plan.json, cell.json, .terraform/",
    )
    assert onboard.REPORT[-3] == (
        "would set",
        ENCRYPTION_KEY,
        (
            "a generated repository secret; no copy would exist "
            "(docs/setup-reference.md §The encryption key)"
        ),
    )


def test_absent_variables_are_set_from_the_flags_and_no_tool_version_is_written(monkeypatch):
    """A repository with no variables gets exactly the one the workflows still read. The
    tool versions are not among them: `actions/setup` takes each from `tools` in the
    default branch's config file, else from the release's own VERSIONS file, so a repository
    variable would be a third source of truth.

    The whole recorded call list is compared against a hand-written constant: an assertion
    that TERRAMATE_VERSION is absent is satisfied by a run that wrote nothing at all.

    Mutation: add a second `write("set", ...)` for TERRAMATE_VERSION to
    `_reconcile_variables`.
    """
    fake = make_gh({VARIABLE_LIST: []})
    monkeypatch.setattr(onboard, "_run", fake)
    onboard._reconcile_variables(ctx(variables=onboard._variables()))
    assert fake.calls == [
        ["gh", "variable", "list", "--json", "name,value"],
        ["gh", "variable", "set", "SHIPMATE_APP_ID", "--body", "1"],
    ]


def test_variable_names_are_matched_uppercased(monkeypatch):
    """The API returns variable names uppercased whatever case they were created in, so
    a case-sensitive lookup would set a variable that is already there.

    Mutation: drop the `.upper()` in `_variables`.
    """
    fake = make_gh({VARIABLE_LIST: [{"name": "shipmate_app_id", "value": "1"}]})
    monkeypatch.setattr(onboard, "_run", fake)
    onboard._reconcile_variables(ctx(variables=onboard._variables()))
    assert fake.calls == [["gh", "variable", "list", "--json", "name,value"]]
    assert onboard.REPORT == [("ok", "SHIPMATE_APP_ID", "1")]


KEY_VARIABLES = "repos/o/r/actions/variables?per_page=30"
KEY_SECRETS = "repos/o/r/actions/secrets?per_page=100"
ORG_SECRETS = "repos/o/r/actions/organization-secrets?per_page=100"
ENV_LIST = "repos/o/r/environments?per_page=100"


def env_secrets(env):
    return f"repos/o/r/environments/{env}/secrets?per_page=100"


def names_page(key, *names):
    """One complete listing page of `key` rows, as GitHub answers it."""
    return {"total_count": len(names), key: [{"name": n} for n in names]}


#: Every encryption-key placement read, each answering an empty list.
NO_KEY_ROUTES = {
    KEY_VARIABLES: names_page("variables"),
    KEY_SECRETS: names_page("secrets"),
    ORG_SECRETS: names_page("secrets"),
    ENV_LIST: names_page("environments"),
}
ENCRYPTION_KEY = "SHIPMATE_ENCRYPTION_KEY"
KEY_SET = ["gh", "secret", "set", ENCRYPTION_KEY]

ORG_VARS = "repos/o/r/actions/organization-variables"
ORG_VARS_READ = ["gh", "api", ORG_VARS, "--paginate", "--slurp"]
ABSENT = SystemExit("gh: Not Found (HTTP 404)")
NO_ORG_VARS = [{"variables": [], "total_count": 0}]

FRESH_ROUTES = {
    ENGINE_PATH: ABSENT,
    ENGINE_POLICIES: ABSENT,
    ENGINE_SECRETS: ABSENT,
    REPO_KEY_LIST: [],
    "repos/o/r/environments/dev-eu": ABSENT,
    "repos/o/r/environments/dev-eu-plan": ABSENT,
    "repos/o/r/environments/dev-eu-apply": ABSENT,
    "repos/o/r/environments/dev-eu-apply/deployment-branch-policies": ABSENT,
    VARIABLE_LIST: [],
    RULES: [],
    REMOTE_SHIM: ABSENT,
    # Unhardened Actions settings, as observed on a consumer's repository; a new
    # repository's own defaults depend on its organization.
    ACTIONS: {"enabled": True, "allowed_actions": "all", "sha_pinning_required": False},
    ACTIONS_WORKFLOW: {
        "default_workflow_permissions": "write",
        "can_approve_pull_request_reviews": True,
    },
    POLICY_LIST: {"total_count": 0, "policies": []},
    POLICY_POST: {**onboard.EVENT_POLICY_BODY, "id": 31565},
    f"{POLICIES}/31565": {**onboard.EVENT_POLICY_BODY, "id": 31565},
    **NO_KEY_ROUTES,
}


#: One stack, `stacks/app`, tagged for `dev-eu`: what `_env_membership` returns in `run_main`.
ONE_STACK = ({"dev-eu": ["stacks/app"]}, {"stacks/app": ["env/dev-eu"]})


def run_main(
    monkeypatch,
    tmp_path,
    extra_routes,
    argv,
    key=True,
    membership=ONE_STACK,
    facts=("o/r", "main", False, True),
    start=None,
):
    """Drive `main()` over `FRESH_ROUTES` plus `extra_routes`, returning (fake, SystemExit).

    Only the reads `main` does before its first reconciler are stubbed -- the git, terramate
    and `gh repo view` reads, each with its own test. Everything below them runs for real
    against the fake, which is what makes the order of the reads and writes observable.
    `key=False` passes no `--key`; `membership=None` leaves `_env_membership` real; `facts` is
    what `_repo_facts` answers. The run starts in `start`, by default `tmp_path`, the checkout
    root.
    """
    fake = make_gh({**FRESH_ROUTES, **extra_routes})
    monkeypatch.setattr(onboard, "_run", fake)
    monkeypatch.setattr(onboard, "_engine_pin", lambda engine: ("a" * 40, "v0.26.0"))
    monkeypatch.setattr(onboard, "_repo_root", lambda: tmp_path)
    monkeypatch.setattr(onboard, "_repo_facts", lambda: facts)
    if membership is not None:
        monkeypatch.setattr(onboard, "_env_membership", lambda: membership)
    monkeypatch.chdir(start or tmp_path)
    pem = tmp_path / "key.pem"
    pem.write_text(
        "-----BEGIN RSA PRIVATE KEY-----\npem\n-----END RSA PRIVATE KEY-----\n",
        encoding="utf-8",
        newline="\n",
    )
    with pytest.raises(SystemExit) as excinfo:
        onboard.main(["--app-id", "1", *(["--key", str(pem)] if key else []), *argv])
    return fake, excinfo.value


def test_a_run_from_a_subdirectory_acts_on_the_whole_checkout_and_its_repository(
    monkeypatch, tmp_path
):
    """`terramate list` lists only the stacks below its directory, and `gh secret` and
    `gh variable` write to an inherited GH_REPO. Both are read at the stack listing, which
    `test_main_calls_every_stage_in_order` puts before the first of those calls.

    Mutations: drop the `os.chdir`; drop the GH_REPO assignment."""
    seen = []

    def membership():
        seen.append((pathlib.Path.cwd(), os.environ["GH_REPO"]))
        return ONE_STACK

    monkeypatch.setattr(onboard, "_env_membership", membership)
    start = tmp_path / "stacks" / "app"
    start.mkdir(parents=True)
    _fake, exit_ = run_main(monkeypatch, tmp_path, {}, [], membership=None, start=start)
    assert exit_.code == 0
    assert seen == [(tmp_path.resolve(), "o/r")]


def test_a_reviewer_on_the_engine_environment_is_reported_and_left(monkeypatch):
    """Every gate write would wait for the reviewer. Mutation: drop the engine branch of
    doctor's `_env_shape_findings` -- the environment reads `ok`."""
    reviewed = {
        "deployment_branch_policy": CUSTOM_POLICY,
        "protection_rules": [{"type": "required_reviewers"}, {"type": "branch_policy"}],
    }
    fake = make_gh({**_CONFORMING_ENGINE, ENGINE_PATH: reviewed})
    monkeypatch.setattr(onboard, "_run", fake)
    onboard._reconcile_env(ctx(), onboard.ENGINE_ENV, "apply", onboard.ENGINE_ENV)
    assert [r for r in onboard.REPORT if r[0] == "differs"] == [
        (
            "differs",
            "shipmate-engine",
            (
                "GitHub Environment `shipmate-engine` has protection rules (required_reviewers), "
                "so every job that reads the App private key waits for them, the jobs that write "
                "the gate included. Remove them and put reviewers on the apply environments "
                "instead."
            ),
        )
    ]


def test_a_key_in_no_placement_is_generated_and_set_once(monkeypatch, tmp_path):
    """Where no placement holds the key, one random 32-byte key goes to `gh secret set` on
    stdin and in the scrub list; a run that finds the repository secret sets none.

    Mutations: generate 16 bytes; ignore the repository-secret read; swap the two
    `_DRY` detail texts.
    """
    fake, exit_ = run_main(monkeypatch, tmp_path, {}, [])
    assert exit_.code == 0
    hits = [i for i, c in enumerate(fake.calls) if c == KEY_SET]
    assert len(hits) == 1
    value = fake.stdin[hits[0]]
    assert len(base64.b64decode(value, validate=True)) == 32
    assert fake.secrets[hits[0]] == (value,)
    assert (
        "set",
        ENCRYPTION_KEY,
        (
            "generated as a repository secret; no copy exists "
            "(docs/setup-reference.md §The encryption key)"
        ),
    ) in onboard.REPORT
    placed = {KEY_SECRETS: names_page("secrets", ENCRYPTION_KEY)}
    fake, exit_ = run_main(monkeypatch, tmp_path, placed, [])
    assert exit_.code == 0
    assert KEY_SET not in fake.calls


def key_run(monkeypatch, routes, **over):
    """`_reconcile_encryption_key` over `NO_KEY_ROUTES` plus `routes`, returning the fake."""
    fake = make_gh({**NO_KEY_ROUTES, **routes})
    monkeypatch.setattr(onboard, "_run", fake)
    onboard._reconcile_encryption_key(ctx(**over))
    return fake


FORBIDDEN = SystemExit("command failed (1): gh api x\ngh: Resource not accessible (HTTP 403)")


@pytest.mark.parametrize(
    ("routes", "over", "line"),
    [
        ({KEY_SECRETS: names_page("secrets", ENCRYPTION_KEY)}, {}, ("ok", "repository secret")),
        (
            {KEY_SECRETS: names_page("secrets", ENCRYPTION_KEY), ORG_SECRETS: FORBIDDEN},
            {},
            ("ok", "repository secret"),
        ),
        ({ORG_SECRETS: names_page("secrets", ENCRYPTION_KEY)}, {}, ("ok", "organization secret")),
        (
            {
                KEY_SECRETS: names_page("secrets", ENCRYPTION_KEY),
                ENV_LIST: names_page("environments", "prod-apply", "dev-eu-plan", "ci"),
                env_secrets("prod-apply"): names_page("secrets", ENCRYPTION_KEY),
                env_secrets("dev-eu-plan"): names_page("secrets", "OTHER", ENCRYPTION_KEY),
                env_secrets("ci"): names_page("secrets"),
            },
            {},
            (
                "ok",
                (
                    "repository secret; the environment secret on dev-eu-plan, prod-apply wins "
                    "for jobs that bind it"
                ),
            ),
        ),
        (
            {
                ENV_LIST: names_page("environments", "staging-plan"),
                env_secrets("staging-plan"): names_page("secrets", ENCRYPTION_KEY),
                env_secrets("dev-eu"): names_page("secrets"),
            },
            {"envs": ["dev-eu"]},
            (
                "todo",
                (
                    "environment secret on staging-plan only. Every environment a cell binds "
                    "needs the same value, which onboard cannot compare"
                ),
            ),
        ),
        (
            {KEY_VARIABLES: names_page("variables", "shipmate_encryption_key")},
            {},
            (
                "differs",
                (
                    "a repository variable, which every cell refuses, so its value is public. "
                    "Delete it, and if a SHIPMATE_ENCRYPTION_KEY secret holds that value, delete "
                    "that secret too (a new key re-plans open pull requests). Then run again: "
                    "onboard sets a new key where none is left"
                ),
            ),
        ),
    ],
    ids=["repository", "repository-org-403", "organization", "beside-env", "env-only", "variable"],
)
def test_each_placement_is_reported_and_writes_no_key(monkeypatch, routes, over, line):
    """Each placement found is reported where it is, and nothing is set.

    Mutations: drop the organization read; read environment secrets for `ctx["envs"]` instead
    of the listed environments; report an environment-only key `ok`; rank an unknown read
    above a found repository secret.
    """
    fake = key_run(monkeypatch, routes, **over)
    assert list(onboard.REPORT) == [(line[0], ENCRYPTION_KEY, line[1])]
    assert KEY_SET not in fake.calls


def test_a_variable_on_the_second_page_is_found(monkeypatch):
    """GitHub lists at most 30 variables a page, so a key variable past the first page is
    still the `differs` line.

    Mutation: read the first page only, so the 45-variable list is `cannot check`."""
    first = [f"V{i}" for i in range(30)]
    second = [f"V{i}" for i in range(30, 44)] + [ENCRYPTION_KEY]
    routes = {
        KEY_VARIABLES: {"total_count": 45, "variables": [{"name": n} for n in first]},
        f"{KEY_VARIABLES}&page=2": {"total_count": 45, "variables": [{"name": n} for n in second]},
    }
    fake = key_run(monkeypatch, routes)
    assert [verb for verb, _subject, _detail in onboard.REPORT] == ["differs"]
    assert fake.calls[:2] == [
        ["gh", "api", KEY_VARIABLES],
        ["gh", "api", f"{KEY_VARIABLES}&page=2"],
    ]
    assert KEY_SET not in fake.calls


@pytest.mark.parametrize(
    ("routes", "over", "reason"),
    [
        (
            {ORG_SECRETS: FORBIDDEN},
            {},
            f"`{ORG_SECRETS}` could not be read: gh: Resource not accessible (HTTP 403)",
        ),
        (
            {
                KEY_SECRETS: {"total_count": 2, "secrets": [{"name": "A"}]},
                f"{KEY_SECRETS}&page=2": {"total_count": 2, "secrets": []},
            },
            {},
            f"`{KEY_SECRETS}&page=2` answered no complete list",
        ),
        (
            {
                KEY_SECRETS: {"total_count": 2, "secrets": [{"name": "A"}]},
                f"{KEY_SECRETS}&page=2": {"total_count": 3, "secrets": [{"name": "B"}]},
            },
            {},
            f"`{KEY_SECRETS}&page=2` answered no complete list",
        ),
        (
            {KEY_SECRETS: {"total_count": True, "secrets": [{"name": "A"}]}},
            {},
            f"`{KEY_SECRETS}` answered no complete list",
        ),
        (
            {KEY_SECRETS: {"total_count": 2, "secrets": [{"name": "A"}, {"name": "A"}]}},
            {},
            f"`{KEY_SECRETS}` answered no complete list",
        ),
        (
            {KEY_SECRETS: {"total_count": 1, "secrets": [{"name": ""}]}},
            {},
            f"`{KEY_SECRETS}` answered no complete list",
        ),
        (
            {
                ENV_LIST: names_page("environments", "dev-eu-plan"),
                env_secrets("dev-eu-plan"): {"secrets": []},
            },
            {},
            f"`{env_secrets('dev-eu-plan')}` answered no complete list",
        ),
        ({ENV_LIST: []}, {}, f"`{ENV_LIST}` answered no complete list"),
        (
            {KEY_VARIABLES: Raw("not json")},
            {},
            f"`{KEY_VARIABLES}` could not be read: Expecting value: line 1 column 1 (char 0)",
        ),
        ({}, {"in_organization": None}, "gh repo view gave no isInOrganization"),
    ],
    ids=[
        "org-403",
        "short-second-page",
        "total-changes",
        "count-bool",
        "duplicate-name",
        "empty-name",
        "env-secrets-no-count",
        "env-list-not-mapping",
        "variables-not-json",
        "owner-unknown",
    ],
)
def test_an_incomplete_placement_read_sets_nothing(monkeypatch, routes, over, reason):
    """A read that fails or answers no complete list leaves the key unknown: `cannot check`,
    naming the read, and nothing set.

    Mutations: `_listed_names` returns an empty list on failure; `isinstance(total, int)`
    alone; drop the distinct-name check; accept a page that adds no rows; drop the check that
    every page answers the first page's `total_count`; delete the non-`bool` owner guard, so
    `None` takes the user-owned path and sets the key.
    """
    fake = key_run(monkeypatch, routes, **over)
    assert list(onboard.REPORT) == [
        (
            "cannot check",
            ENCRYPTION_KEY,
            f"{reason}. Nothing was set; run again once the read succeeds",
        )
    ]
    assert KEY_SET not in fake.calls


def test_a_user_owned_repository_reads_no_organization_secrets(monkeypatch):
    """GitHub answers 422 to the organization-secrets read on a user-owned repository, so a
    user-owned one skips it and sets the key.

    Mutation: read organization secrets regardless, which hits the 422 route below.
    """
    unprocessable = SystemExit("command failed (1): gh api x\ngh: Unprocessable (HTTP 422)")
    fake = key_run(monkeypatch, {ORG_SECRETS: unprocessable}, in_organization=False)
    assert fake.calls == [
        ["gh", "api", KEY_VARIABLES],
        ["gh", "api", KEY_SECRETS],
        ["gh", "api", ENV_LIST],
        KEY_SET,
    ]


def test_the_generated_key_reaches_no_output(monkeypatch, capsys):
    """A failed `gh secret set` that echoes its stdin leaks the key through neither the raised
    message, the output nor `REPORT`: the set goes through the real `_shipmate.run`, whose
    scrub list the write must fill.

    Mutation: pass no `secrets=` at the key's `write`.
    """
    raw = bytes(range(32))
    value = base64.b64encode(raw).decode()
    monkeypatch.setattr(onboard, "token_bytes", lambda n: raw[:n])
    reads = make_gh(NO_KEY_ROUTES)
    real = onboard._run

    def dispatch(args, secrets=(), stdin=None):
        if args[:3] == ["gh", "secret", "set"]:
            return real(args, secrets=secrets, stdin=stdin)
        return reads(args, secrets, stdin)

    def echo(args, **kwargs):
        return subprocess.CompletedProcess(args, 1, b"", kwargs["input"])

    monkeypatch.setattr(onboard, "_run", dispatch)
    monkeypatch.setattr(subprocess, "run", echo)
    with pytest.raises(SystemExit) as exc:
        onboard._reconcile_encryption_key(ctx())
    out = capsys.readouterr()
    for text in (str(exc.value), out.out, out.err, repr(onboard.REPORT)):
        assert value not in text
    assert "command failed (1)" in str(exc.value)


def test_a_python_without_pyyaml_refuses_before_any_read(monkeypatch):
    """The install command per platform, whole, and nothing read or written first.

    Mutation: move the check after `_repo_facts()`, the first `gh` call -- its stub fails the
    test."""

    def unreachable(*args):
        pytest.fail("onboard read something before refusing a missing PyYAML")

    for name in ("_run", "_engine_pin", "_repo_root", "_repo_facts", "_read_key"):
        monkeypatch.setattr(onboard, name, unreachable)
    monkeypatch.setitem(sys.modules, "yaml", None)
    with pytest.raises(SystemExit) as excinfo:
        onboard.main(["--app-id", "1"])
    assert excinfo.value.code == (
        "onboard needs PyYAML. Install it for the python you run onboard with: sudo apt install "
        "python3-yaml (Debian or Ubuntu), brew install pyyaml (macOS), python -m pip install "
        "pyyaml (Windows or any other)."
    )


def test_a_python_below_the_floor_refuses_before_any_read(monkeypatch):
    """The floor in the operator's words, whole: onboard runs on their machine, so the runner
    wording `ec.runner_refusal` gives (choose a newer `runs_on` image) does not apply.

    Mutation: delete the floor check in `main` -- the PyYAML check passes and the first read's
    stub fails the test."""

    def unreachable(*args):
        pytest.fail("onboard read something before refusing an old python")

    for name in ("_run", "_engine_pin", "_repo_root", "_repo_facts", "_read_key"):
        monkeypatch.setattr(onboard, name, unreachable)
    monkeypatch.setattr(sys, "version_info", (3, 11, 9, "final", 0))
    with pytest.raises(SystemExit) as excinfo:
        onboard.main(["--app-id", "1"])
    assert excinfo.value.code == (
        "onboard needs Python 3.12 or later; the python you run onboard with is 3.11.9. Run "
        "onboard with a python 3.12 or later."
    )


def test_a_whole_run_writes_two_files_and_no_configuration(monkeypatch, tmp_path):
    """`onboard` moves no pin -- `_reconcile_shim` reports `pin-only` and leaves it, and that
    status never reaches `_exit_code`. A `.github/shipmate-config.yml` written here could therefore
    hand a repository still pinned to an older engine a file that engine refuses, silently,
    because a top-level key it predates is rejected outright. So the file stays a checklist
    item for a human who merges it in the right order.

    The whole set of files under the checkout is compared against a hand-written constant
    rather than the absence of one name: a write added under any other name reddens here.
    `key.pem` is this harness's own input, not something the run created. The drift file is
    the consumer's to name, so `shipmate.yml` is the only workflow file a run writes.
    `.gitignore` is the other file: shipmate's own patterns, which no engine pin can refuse.

    Mutations: write a `.github/shipmate-config.yml` from `_checklist`; render the `shipmate drift`
    fence to `.github/workflows/shipmate-drift.yml` from `main`; remove `_reconcile_gitignore`
    from `main`.
    """
    run_main(monkeypatch, tmp_path, {}, [])
    assert sorted(
        p.relative_to(tmp_path).as_posix() for p in tmp_path.rglob("*") if p.is_file()
    ) == [".github/workflows/shipmate.yml", ".gitignore", "key.pem"]


ALL_PATTERNS = (
    "*.otplan",
    "fingerprint.txt",
    "planned-head.txt",
    "plan.txt",
    "plan.json",
    "cell.json",
    ".terraform/",
)
GITIGNORE_DIFFERS = (
    "differs",
    ".gitignore",
    (
        "a symlink or not a regular file, which git does not read; replace it with a regular "
        "file and run again"
    ),
)


def gitignore_run(root, old):
    """`_reconcile_gitignore` over `root`, whose `.gitignore` holds `old` (absent when None);
    returns the file's bytes afterwards, None when it is still absent."""
    path = root / ".gitignore"
    if old is not None:
        path.write_bytes(old)
    onboard._reconcile_gitignore(ctx(root=root))
    return path.read_bytes() if path.exists() else None


@pytest.mark.parametrize(
    ("old", "new"),
    [
        (
            b"node_modules/\n*.otplan\nplan.txt\ncell.json\n.terraform/\n",
            (
                b"node_modules/\n*.otplan\nplan.txt\ncell.json\n.terraform/\n"
                b"fingerprint.txt\nplanned-head.txt\nplan.json\n"
            ),
        ),
        (
            b"node_modules/\n*.otplan\nplan.txt\ncell.json\n.terraform/",
            (
                b"node_modules/\n*.otplan\nplan.txt\ncell.json\n.terraform/\n"
                b"fingerprint.txt\nplanned-head.txt\nplan.json\n"
            ),
        ),
        (
            b"node_modules/\r\n*.otplan\r\nplan.txt\r\ncell.json\r\n.terraform/\r\n",
            (
                b"node_modules/\r\n*.otplan\r\nplan.txt\r\ncell.json\r\n.terraform/\r\n"
                b"fingerprint.txt\r\nplanned-head.txt\r\nplan.json\r\n"
            ),
        ),
        (
            None,
            (
                b"*.otplan\nfingerprint.txt\nplanned-head.txt\nplan.txt\nplan.json\ncell.json\n"
                b".terraform/\n"
            ),
        ),
    ],
    ids=["lf", "lf-no-final-newline", "crlf", "absent"],
)
def test_gitignore_gets_only_its_missing_lines(tmp_path, old, new):
    """Only the missing patterns are appended, in the file's own line ending, after a line
    ending the file's last line lacked. The resulting bytes are compared whole.

    Mutations: skip the line ending a file without a final newline needs; always append LF.
    """
    assert gitignore_run(tmp_path, old) == new
    added = ", ".join(ALL_PATTERNS)
    detail = added if old is None else "fingerprint.txt, planned-head.txt, plan.json"
    assert [("appended", ".gitignore", detail)] == onboard.REPORT


def test_gitignore_is_only_ever_appended(monkeypatch, tmp_path):
    """The consumer's bytes are never rewritten: over an existing file, of every `Path.open`,
    exactly one can write, and it appends; no whole-file write happens; the bytes are the old
    ones plus the patterns.

    Mutations: write `old + suffix` with `path.write_bytes`, a byte-identical result; the
    same only when the file already has content.
    """
    path = tmp_path / ".gitignore"
    path.write_bytes(b"node_modules/\n")
    opens, whole = [], []
    real_open = pathlib.Path.open

    def spy_open(self, mode="r", *args, **kwargs):
        opens.append(mode)
        return real_open(self, mode, *args, **kwargs)

    monkeypatch.setattr(pathlib.Path, "open", spy_open)
    monkeypatch.setattr(pathlib.Path, "write_bytes", lambda self, data: whole.append(self))
    monkeypatch.setattr(pathlib.Path, "write_text", lambda self, *a, **k: whole.append(self))
    onboard._reconcile_gitignore(ctx(root=tmp_path))
    assert [m for m in opens if set(m) & set("wax+")] == ["ab"]
    assert whole == []
    assert path.read_bytes() == (
        b"node_modules/\n*.otplan\nfingerprint.txt\nplanned-head.txt\nplan.txt\nplan.json\n"
        b"cell.json\n.terraform/\n"
    )


def test_an_unreadable_gitignore_fails_with_a_reason(monkeypatch, tmp_path):
    """A read failure ends the run as a failed append does: exit 1 with one line naming the
    cause, not a traceback, and nothing reported for `.gitignore`.

    Mutation: move the `read_bytes` call out of the `try`, so the `PermissionError` escapes.
    """
    (tmp_path / ".gitignore").write_bytes(b"node_modules/\n")

    def refuse(self):
        raise PermissionError(13, "Permission denied", str(self))

    monkeypatch.setattr(pathlib.Path, "read_bytes", refuse)
    with pytest.raises(SystemExit) as excinfo:
        onboard._reconcile_gitignore(ctx(root=tmp_path))
    assert str(excinfo.value) == (
        f".gitignore could not be appended: [Errno 13] Permission denied: "
        f"'{tmp_path / '.gitignore'}'"
    )
    assert onboard.REPORT == []


#: `GITIGNORE_PATTERNS`, hand-written one per line.
PATTERN_LINES = (
    b"*.otplan\nfingerprint.txt\nplanned-head.txt\nplan.txt\nplan.json\ncell.json\n.terraform/\n"
)
_GITIGNORE_TODO = (
    "todo",
    ".gitignore",
    (
        "your .gitignore has ! exceptions; add these where they fit: *.otplan, fingerprint.txt, "
        "planned-head.txt, plan.txt, plan.json, cell.json, .terraform/"
    ),
)


@pytest.mark.parametrize(
    ("old", "verdict"),
    [
        (
            b"!testdata/plan.json\n",
            _GITIGNORE_TODO,
        ),
        (b"!keep.txt\n" + PATTERN_LINES, ("ok", ".gitignore", "")),
        (
            b"\xef\xbb\xbf!testdata/plan.json\n",
            _GITIGNORE_TODO,
        ),
    ],
    ids=["todo", "ok", "bom"],
)
def test_a_gitignore_with_exceptions_gets_nothing_appended(tmp_path, old, verdict):
    """A pattern appended after a `!` line can re-ignore what that line un-ignores, so a file
    holding any `!` line is left byte-identical and the missing patterns are listed instead.
    Git strips a leading UTF-8 BOM, so a first-line `!` behind one counts, and the BOM stays.

    Mutations, each proven: append the missing patterns anyway; scan without stripping the BOM.
    """
    assert gitignore_run(tmp_path, old) == old
    assert [verdict] == onboard.REPORT


@pytest.mark.parametrize("dry", [False, True], ids=["real", "dry-run"])
@pytest.mark.parametrize("kind", ["symlink", "directory"])
def test_a_symlinked_or_irregular_gitignore_is_refused(monkeypatch, tmp_path, kind, dry):
    """git does not read a symlinked `.gitignore`, so appending through one would report a
    fix git never sees. A symlink, even to a file holding every pattern, and a directory are
    `differs` in both modes, with neither the path nor its target opened or read.

    Mutations: drop the `is_symlink()` check (the symlink case reads through and reports
    `ok`); drop the non-regular check (the directory case raises).
    """
    path = tmp_path / ".gitignore"
    target = tmp_path / "real"
    held = b"".join(p.encode() + b"\n" for p in ALL_PATTERNS)
    target.write_bytes(held)
    if kind == "symlink":
        try:
            path.symlink_to(target)
        except OSError:
            pytest.skip("this platform cannot create a symlink")
    else:
        path.mkdir()
    touched = []
    real_open, real_read = pathlib.Path.open, pathlib.Path.read_bytes

    def spy_open(self, *args, **kwargs):
        touched.append(self)
        return real_open(self, *args, **kwargs)

    def spy_read(self):
        touched.append(self)
        return real_read(self)

    monkeypatch.setattr(pathlib.Path, "open", spy_open)
    monkeypatch.setattr(pathlib.Path, "read_bytes", spy_read)
    monkeypatch.setattr(onboard, "_DRY", dry)
    onboard._reconcile_gitignore(ctx(root=tmp_path))
    assert onboard.REPORT == [GITIGNORE_DIFFERS]
    assert touched == []
    assert target.read_bytes() == held


def test_a_dry_run_and_a_second_run_leave_gitignore_byte_identical(monkeypatch, tmp_path):
    """A dry run writes nothing, and a second real run over a CRLF file finds every pattern
    the first appended, so the file converges.

    Mutations: drop the `_DRY` check; keep the trailing `\\r` when comparing lines.
    """
    old = b"node_modules/\r\n*.otplan\r\n"
    monkeypatch.setattr(onboard, "_DRY", True)
    assert gitignore_run(tmp_path, old) == old
    assert [verb for verb, _subject, _detail in onboard.REPORT] == ["would append"]
    monkeypatch.setattr(onboard, "_DRY", False)
    onboard.REPORT.clear()
    first = gitignore_run(tmp_path, None)
    second = gitignore_run(tmp_path, None)
    assert second == first
    assert onboard.REPORT[-1] == ("ok", ".gitignore", "")


def test_the_gitignore_patterns_are_the_documented_ones():
    """The constant and the `docs/setup-reference.md` §Working-tree files `.gitignore`
    paragraph name the same patterns in the same order, both compared against a hand-written
    tuple.

    Mutations: add `.terraform*` to the constant; drop `cell.json` from the paragraph.
    """
    assert onboard.GITIGNORE_PATTERNS == ALL_PATTERNS
    page = (ENGINE / "docs" / "setup-reference.md").read_text(encoding="utf-8")
    head = "**A `.gitignore` covering what shipmate writes into your working tree:**"
    start = page.index(head) + len(head)
    paragraph = page[start : page.index(". Left untracked", start)]
    assert tuple(re.findall(r"`([^`]+)`", paragraph)) == ALL_PATTERNS


KEY = "SHIPMATE_APP_PRIVATE_KEY"
#: Hand-written: `main`'s reads up to the missing-key refusal, and nothing after them.
READS_BEFORE_KEY_REFUSAL = [
    ["gh", "variable", "list", "--json", "name,value"],
    ["gh", "api", REMOTE_SHIM],
    ["gh", "api", ENGINE_SECRETS],
    ["gh", "secret", "list", "--json", "name"],
]
MISSING_KEY = (
    "shipmate-engine holds no SHIPMATE_APP_PRIVATE_KEY, so this run has no key to place "
    "there. Re-run with --key <path to the App's PEM private key>."
)


def test_a_run_without_key_reuses_the_placed_key(monkeypatch, tmp_path):
    """A second run needs no PEM: `shipmate-engine` already holds the key, and no REST path
    returns its value, so there is nothing to compare or rewrite.

    Mutation: make `--key` `required=True` again, so argparse refuses the run with exit 2.
    """
    fake, exit_ = run_main(
        monkeypatch,
        tmp_path,
        {
            **_CONFORMING_ENGINE,
            ENGINE_SECRETS: {"total_count": 1, "secrets": [{"name": KEY}]},
            KEY_SECRETS: names_page("secrets", ENCRYPTION_KEY),
        },
        [],
        key=False,
    )
    assert exit_.code == 0
    assert [c for c in fake.calls if c[:3] == ["gh", "secret", "set"]] == []
    assert ("ok", f"shipmate-engine {KEY}", "") in onboard.REPORT


def test_a_run_without_key_refuses_before_its_first_write(monkeypatch, tmp_path):
    """No `--key` and no key on `shipmate-engine` (it does not exist, so its secret read
    answers 404) leaves nothing to place: the run refuses before it creates anything. The
    whole call list is compared, so any write ahead of the refusal reddens it.

    Mutation: move `_refuse_missing_key(ctx)` below `_reconcile_env(ctx, ENGINE_ENV,
    "apply", ENGINE_ENV)`, which creates `shipmate-engine` first.
    """
    fake, exc = run_main(monkeypatch, tmp_path, {}, [], key=False)
    assert str(exc) == MISSING_KEY
    assert fake.calls == READS_BEFORE_KEY_REFUSAL


def test_a_dry_run_without_key_refuses_too(monkeypatch, tmp_path):
    """A `would set` with no key to set is a false report. Mutation: return early from
    `_refuse_missing_key` under `_DRY`."""
    fake, exc = run_main(monkeypatch, tmp_path, {}, ["--dry-run"], key=False)
    assert str(exc) == MISSING_KEY
    assert fake.calls == READS_BEFORE_KEY_REFUSAL


def _would_create(prefix):
    """The subjects `--dry-run` reported it would create, of those starting with `prefix`."""
    return [s for verb, s, _ in onboard.REPORT if verb == "would create" and s.startswith(prefix)]


def _environment_puts(fake):
    return [c[4] for c in fake.calls if c[:4] == ["gh", "api", "-X", "PUT"]]


def _variable_sets(fake):
    return [c for c in fake.calls if c[:3] == ["gh", "variable", "set"]]


def test_the_table_decides_which_naming_is_created(monkeypatch, tmp_path):
    """The checkout's `.github/shipmate-config.yml` is the only source of the shared set: an
    entry holding `split: false` gets the bare environment and no split pair, and no run
    writes a variable naming it.

    Mutations: `_resolve_shared` returning `set()` without reading the file reddens the
    shared case; writing a SHIPMATE_SHARED_ENVS variable from `_reconcile_variables`
    reddens its variable list.
    """
    write_table(tmp_path, "    split: false\n")
    fake, _ = run_main(
        monkeypatch,
        tmp_path,
        {"repos/o/r/environments/dev-eu/deployment-branch-policies": ABSENT},
        [],
    )
    assert _environment_puts(fake) == [ENGINE_PATH, "repos/o/r/environments/dev-eu"]
    assert _variable_sets(fake) == [["gh", "variable", "set", "SHIPMATE_APP_ID", "--body", "1"]]


def test_without_a_table_every_environment_is_split(monkeypatch, tmp_path):
    """No file shares nothing. Mutation: `_resolve_shared` returning every derived
    environment when the file is absent."""
    fake, _ = run_main(monkeypatch, tmp_path, {}, [])
    assert _environment_puts(fake) == [
        ENGINE_PATH,
        "repos/o/r/environments/dev-eu-plan",
        "repos/o/r/environments/dev-eu-apply",
    ]


def test_an_invalid_table_refuses_before_any_write(monkeypatch, tmp_path):
    """`shared_envs` trusts the table's shape, and a `yes` reads as unshared, the split
    naming. The structural check refuses first, while no write has run.

    Mutation: drop the `validate_structure` call in `_resolve_shared`, which reconciles
    the split pair.
    """
    write_table(tmp_path, "    split: yes\n")
    fake, exc = run_main(monkeypatch, tmp_path, {}, [])
    assert fake.calls == [["gh", "variable", "list", "--json", "name,value"]]
    assert str(exc) == ("::error::environments.dev-eu.split must be true or false, got 'yes'.")


def write_referencing_table(root):
    """A `.github/shipmate-config.yml` whose shared `dev-eu` takes `TF_VAR_region` from
    DEV_EU_REGION."""
    (root / ".github").mkdir(exist_ok=True)
    (root / ".github" / "shipmate-config.yml").write_text(
        "layout: tf_vars\n\nenvironments:\n  dev-eu:\n"
        "    vars: {TF_VAR_region: {vars: DEV_EU_REGION}}\n"
        "    split: false\n",
        encoding="utf-8",
        newline="\n",
    )


def org_region(value):
    return {ORG_VARS: [{"variables": [{"name": "DEV_EU_REGION", "value": value}]}]}


def test_a_repository_variable_resolves_a_reference(monkeypatch, tmp_path):
    """A reference-holding table resolves from the repository listing, and `shared` is read
    from the resolved table. Mutation: pass `variables=None` to `parse_table`, which reads
    the absent SHIPMATE_GITHUB_VARS and refuses."""
    monkeypatch.delenv("SHIPMATE_GITHUB_VARS", raising=False)
    monkeypatch.setattr(onboard, "_run", make_gh({ORG_VARS: NO_ORG_VARS}))
    write_referencing_table(tmp_path)
    _, shared = onboard._resolve_shared(tmp_path, "o/r", {"DEV_EU_REGION": "eu-west-1"})
    assert shared == {"dev-eu"}


def test_an_organization_variable_resolves_a_reference(monkeypatch, tmp_path):
    """Mutation: pass only the repository `variables` to `parse_table`, so the name reads
    as unset."""
    monkeypatch.delenv("SHIPMATE_GITHUB_VARS", raising=False)
    monkeypatch.setattr(onboard, "_run", make_gh(org_region("eu-west-1")))
    write_referencing_table(tmp_path)
    assert onboard._resolve_shared(tmp_path, "o/r", {})[1] == {"dev-eu"}


def test_the_repository_variable_wins_over_the_organization_one(monkeypatch, tmp_path):
    """GitHub gives a repository variable precedence over an organization variable of the
    same name. Mutation: swap the merge order, so the organization's empty value refuses."""
    monkeypatch.delenv("SHIPMATE_GITHUB_VARS", raising=False)
    monkeypatch.setattr(onboard, "_run", make_gh(org_region("")))
    write_referencing_table(tmp_path)
    _, shared = onboard._resolve_shared(tmp_path, "o/r", {"DEV_EU_REGION": "eu-west-1"})
    assert shared == {"dev-eu"}


def test_a_failed_organization_read_names_the_table_reference(monkeypatch, tmp_path):
    """The failed read names the table reference that caused it, so the operator knows why
    onboard read organization variables at all. Mutation: pass a different remedy from
    `_resolve_shared`."""
    monkeypatch.setattr(
        onboard, "_run", make_gh({ORG_VARS: SystemExit("gh: Forbidden (HTTP 403)")})
    )
    write_referencing_table(tmp_path)
    with pytest.raises(SystemExit) as excinfo:
        onboard._resolve_shared(tmp_path, "o/r", {"DEV_EU_REGION": "eu-west-1"})
    assert str(excinfo.value) == (
        "could not read the organization variables reaching o/r: gh: Forbidden (HTTP 403)\n"
        "A fine-grained token needs this repository's Variables read permission, and "
        "`--slurp` needs a recent `gh`. .github/shipmate-config.yml "
        "environments.dev-eu.vars.TF_VAR_region references GitHub variable DEV_EU_REGION, and "
        "onboard resolves a reference from "
        "these variables and the repository's."
    )


def test_resolve_shared_returns_the_table_it_validated(tmp_path):
    """`main` keeps the table for the checklist. Mutation: return `{}, set()` when there is
    no file, which reads as a table declaring nothing."""
    assert onboard._resolve_shared(tmp_path, "o/r", {}) == (None, set())
    write_table(tmp_path, "    split: false\n")
    assert onboard._resolve_shared(tmp_path, "o/r", {}) == (
        {
            "layout": "tf_vars",
            "environments": {"dev-eu": {"vars": {"TF_VAR_env": "dev-eu"}, "split": False}},
        },
        {"dev-eu"},
    )


def test_a_table_without_a_reference_makes_no_api_call(monkeypatch, tmp_path):
    """Mutation: call `_reaching_variables` whether or not the file holds a reference."""

    def refuse(*args, **kwargs):
        raise AssertionError(f"unexpected call: {args}")

    monkeypatch.setattr(onboard, "_run", refuse)
    write_table(tmp_path, "    split: false\n")
    assert onboard._resolve_shared(tmp_path, "o/r", {})[1] == {"dev-eu"}


def test_an_organization_app_id_still_gets_a_repository_copy(monkeypatch, tmp_path):
    """An organization-level SHIPMATE_APP_ID equal to --app-id is not consulted: with no
    repository copy, the run writes one. The organization route is never read.

    Mutation: return early from `_reconcile_variables`, which writes no variable.
    """
    fake, exit_ = run_main(
        monkeypatch,
        tmp_path,
        {ORG_VARS: [{"variables": [{"name": "SHIPMATE_APP_ID", "value": "1"}]}]},
        [],
    )
    assert exit_.code == 0
    assert _variable_sets(fake) == [["gh", "variable", "set", "SHIPMATE_APP_ID", "--body", "1"]]
    assert [c for c in fake.calls if ORG_VARS in c] == []


def test_a_diverging_repository_app_id_refuses_before_any_write(monkeypatch, tmp_path):
    """A repository SHIPMATE_APP_ID differing from --app-id would pin the gate ruleset to an
    App the workflows do not mint from. The whole call list is compared, so any write ahead
    of the refusal reddens it.

    Mutations: delete the `_refuse_diverging_app_id(args.app_id, variables)` call in `main`;
    downgrade the refusal to `report("differs", ...)`.
    """
    fake, exc = run_main(
        monkeypatch, tmp_path, {VARIABLE_LIST: [{"name": "SHIPMATE_APP_ID", "value": "2"}]}, []
    )
    assert str(exc) == (
        "the SHIPMATE_APP_ID repository variable is 2 and --app-id is 1. The workflows mint "
        "their token from the variable, so a gate ruleset pinned to 1 could never be satisfied "
        "and the default branch would be blocked. Re-run with --app-id 2, or change the "
        "variable first."
    )
    assert fake.calls == [["gh", "variable", "list", "--json", "name,value"]]


def test_the_organization_read_is_paginated_and_slurped(monkeypatch):
    """`make_gh` keys a `gh api` read on the URL alone, so the fake hands back both pages
    whether or not the flags are passed: resolving a name off the second page proves the loop
    over pages, and only the argv assertion proves the request that produces them.

    Mutations, three: drop `--paginate`; drop `--slurp` -- both red the argv assertion and
    leave the two-page resolution green, which is why that assertion exists; and read
    `pages[0]` alone, which reds the second-page fixture.
    """
    two_pages = [
        {"variables": [{"name": "OTHER_VARIABLE", "value": "ops"}], "total_count": 1},
        {"variables": [{"name": "SHIPMATE_APP_ID", "value": "1"}], "total_count": 1},
    ]
    fake = make_gh({ORG_VARS: two_pages})
    monkeypatch.setattr(onboard, "_run", fake)
    assert onboard._reaching_variables("o/r", "") == {
        "OTHER_VARIABLE": "ops",
        "SHIPMATE_APP_ID": "1",
    }
    assert fake.calls == [ORG_VARS_READ]


def test_missing_gate_rule_creates_the_ruleset(monkeypatch):
    """A repository with no gate requirement gets exactly the gate rule, pinned to the
    App id, with `strict` on -- and nothing else, because a second ruleset carrying a
    `pull_request` rule would conflict with one the repository may already have.

    The POST body is compared whole against a hand-written dict.

    The workflow file is on the remote default branch here, so a pull request can
    satisfy the gate and the ruleset is created.

    Mutations: drop `strict_required_status_checks_policy` from the body; treat the
    remote workflow file as always absent.
    """
    fake = make_gh({RULES: []})
    monkeypatch.setattr(onboard, "_run", fake)
    onboard._reconcile_ruleset(ctx(app_id="4326562", shim_on_default=True))
    post = ["gh", "api", "-X", "POST", "repos/o/r/rulesets", "--input", "-"]
    assert fake.calls == [["gh", "api", RULES], post]
    assert body_of(fake, post) == {
        "name": "shipmate-gate",
        "target": "branch",
        "enforcement": "active",
        "conditions": {"ref_name": {"include": ["~DEFAULT_BRANCH"], "exclude": []}},
        "rules": [
            {
                "type": "required_status_checks",
                "parameters": {
                    "required_status_checks": [
                        {"context": "shipmate / gate", "integration_id": 4326562}
                    ],
                    "strict_required_status_checks_policy": True,
                },
            }
        ],
    }


def test_the_gate_ruleset_waits_for_the_workflow_file_on_the_default_branch(monkeypatch, tmp_path):
    """`pull_request_target` runs the default branch's workflow file, so until that file
    is merged no pull request can produce `shipmate / gate`, and a ruleset requiring it
    blocks the pull request that adds the file. The checkout already holds the file here,
    which is why the presence read must go to the remote default branch.

    Mutation: treat the remote workflow file as always present.
    """
    shim = tmp_path / ".github" / "workflows" / "shipmate.yml"
    shim.parent.mkdir(parents=True)
    shim.write_text(
        onboard._render(PAGE, "a" * 40, "v0.26.0", "main"), encoding="utf-8", newline="\n"
    )
    fake, exit_ = run_main(monkeypatch, tmp_path, {}, [])
    assert exit_.code == 0
    assert [c for c in fake.calls if "repos/o/r/rulesets" in c] == []
    assert [r for r in onboard.REPORT if r[1] == "gate ruleset"] == [
        (
            "deferred",
            "gate ruleset",
            (
                "`.github/workflows/shipmate.yml` is not on main yet, or this token cannot read "
                "it and GitHub answered 404. No pull request can produce `shipmate / gate` "
                "before the file is there. Merge the pull request that adds it, then run this "
                "again to create the ruleset."
            ),
        )
    ]


def test_a_required_gate_without_the_workflow_file_is_reported(monkeypatch):
    """A gate already required -- by hand, at organization level, or by an earlier run --
    while the workflow file is not on the default branch blocks the pull request that adds
    the file, because nothing can produce the status for it.

    Mutation: drop the `chk is not None and not ctx["shim_on_default"]` arm, so a
    conforming gate reports `ok`.
    """
    fake = make_gh({RULES: _rules()})
    monkeypatch.setattr(onboard, "_run", fake)
    onboard._reconcile_ruleset(ctx())
    assert fake.calls == [["gh", "api", RULES]]
    assert onboard.REPORT == [
        (
            "differs",
            "gate ruleset",
            (
                "`shipmate / gate` is already required, but `.github/workflows/shipmate.yml` is "
                "not on main yet, or this token cannot read it and GitHub answered 404. The pull "
                "request adding the file cannot get the gate: disable the gate rule until it "
                "merges, or merge it through a bypass actor."
            ),
        )
    ]
    assert onboard._exit_code() == 2


def test_a_forbidden_workflow_file_read_stops_the_run_before_any_write(monkeypatch, tmp_path):
    """A token without Contents read answers the presence read 403, which is not absence.
    Read after the first write, that leaves environments and secrets written and the run
    dead; read in the facts phase, nothing is written.

    Mutation: move the `"shim_on_default"` read into `_reconcile_ruleset`.
    """
    fake, exit_ = run_main(
        monkeypatch,
        tmp_path,
        {REMOTE_SHIM: SystemExit("gh: Resource not accessible (HTTP 403)")},
        [],
    )
    assert str(exit_) == "gh: Resource not accessible (HTTP 403)"
    assert fake.calls == [
        ["gh", "variable", "list", "--json", "name,value"],
        ["gh", "api", REMOTE_SHIM],
    ]


def test_a_forbidden_engine_secret_read_stops_the_run_before_any_write(monkeypatch, tmp_path):
    """A 403 on the `shipmate-engine` secret list is not absence. Read as "no key placed",
    a run with `--key` would overwrite a working placement.

    Mutation: replace the `_gh_json_or_none` call in `_engine_secrets` with a broad
    `except SystemExit` returning no names.
    """
    fake, exit_ = run_main(
        monkeypatch,
        tmp_path,
        {ENGINE_SECRETS: SystemExit("gh: Forbidden (HTTP 403)")},
        [],
    )
    assert str(exit_) == "gh: Forbidden (HTTP 403)"
    assert fake.calls == [
        ["gh", "variable", "list", "--json", "name,value"],
        ["gh", "api", REMOTE_SHIM],
        ["gh", "api", ENGINE_SECRETS],
    ]


def _rules(integration_id=1, strict=True):
    """The effective branch rules of a repository whose gate is already required."""
    return [
        {
            "type": "required_status_checks",
            "parameters": {
                "required_status_checks": [
                    {"context": "other / check", "integration_id": 15368},
                    {"context": "shipmate / gate", "integration_id": integration_id},
                ],
                "strict_required_status_checks_policy": strict,
            },
        }
    ]


@pytest.mark.parametrize(
    ("pin", "effect"),
    [
        (15368, "only a status from that identity satisfies it, never shipmate's"),
        (None, "a status from another identity satisfies it"),
    ],
    ids=["another-app", "unpinned"],
)
def test_gate_under_another_integration_id_is_reported_not_edited(monkeypatch, pin, effect):
    """A gate pinned to another identity is satisfied by a status that identity writes,
    so it is real drift -- but editing a ruleset this script did not create is a policy
    change it must not make silently.

    Mutation: make the wrong-`integration_id` branch fall through to the POST; the call
    list gains `repos/o/r/rulesets` and the report loses its `differs` line.
    """
    fake = make_gh({RULES: _rules(integration_id=pin)})
    monkeypatch.setattr(onboard, "_run", fake)
    onboard._reconcile_ruleset(ctx(app_id="4326562", shim_on_default=True))
    assert fake.calls == [["gh", "api", RULES]]
    assert [
        (
            "differs",
            "gate ruleset",
            (
                f"`shipmate / gate` is required under integration_id {pin}, not the shipmate "
                f"App (4326562), so {effect}. Change it by hand."
            ),
        )
    ] == onboard.REPORT
    assert onboard._exit_code() == 2


def test_conforming_gate_is_ok(monkeypatch):
    """A second run over a configured repository reads the rules and writes nothing.

    Mutation: compare `integration_id` against `ctx["app_id"]` without `int(...)`, so a
    conforming repository is reported as differing on every run.
    """
    fake = make_gh({RULES: _rules()})
    monkeypatch.setattr(onboard, "_run", fake)
    onboard._reconcile_ruleset(ctx(shim_on_default=True))
    assert fake.calls == [["gh", "api", RULES]]
    assert onboard.REPORT == [("ok", "gate ruleset", "")]
    assert onboard._exit_code() == 0


def test_a_gate_without_strict_is_reported(monkeypatch):
    """Without `strict`, GitHub never re-tests the merge result and a plan can go stale
    against the base before merge.

    Mutation: drop the `strict_required_status_checks_policy` arm, so the repository is
    reported `ok` and the run exits 0.
    """
    fake = make_gh({RULES: _rules(strict=False)})
    monkeypatch.setattr(onboard, "_run", fake)
    onboard._reconcile_ruleset(ctx(shim_on_default=True))
    assert fake.calls == [["gh", "api", RULES]]
    assert onboard.REPORT == [
        (
            "differs",
            "gate ruleset",
            (
                "it does not require branches to be up to date (strict), so plans can go "
                "stale against the base before merge. Change it by hand."
            ),
        )
    ]


@pytest.mark.parametrize("status", ["HTTP 403", "HTTP 404"])
def test_ruleset_post_forbidden_is_reported_with_the_plan_sentence(monkeypatch, status):
    """Rulesets need a paid plan or a public repository. A plan without rulesets answers 403
    with GitHub's upgrade body, pinned by its own test; this one pins every other 403 and
    404, each driven below rather than reasoned about. Every other setting is reconciled by
    then, so it is a report line, not a crash the operator has to re-run past.

    Mutations: drop the `except SystemExit` arm, so the failure propagates and the run
    dies with no report line; or drop either half of the 403/404 test, which reddens
    that half's case alone.
    """

    def fake(args, secrets=(), stdin=None):
        if "-X" in args:
            raise SystemExit(f"command failed (1): gh api\ngh: refused ({status})")
        return json.dumps([])

    monkeypatch.setattr(onboard, "_run", fake)
    onboard._reconcile_ruleset(ctx(shim_on_default=True))
    assert onboard.REPORT == [
        (
            "differs",
            "gate ruleset",
            (
                "rulesets need GitHub Pro, Team, Enterprise, or a public repository "
                "(docs/branch-protection.md §Reproducible ruleset). Configure the gate by "
                "hand there."
            ),
        )
    ]
    assert onboard._exit_code() == 2


def test_an_invisible_shipmate_gate_ruleset_is_reported_not_fatal(monkeypatch):
    """A `shipmate-gate` ruleset whose enforcement is `evaluate` or `disabled` requires
    nothing, so the effective-rules read cannot see it and the create branch is taken --
    where the POST answers 422 `name already in use`. Letting that propagate breaks the
    promise that a second run over a configured repository changes nothing.

    Mutation: drop the `HTTP 422` arm of `_post_failure`, so the run dies here.
    """

    def fake(args, secrets=(), stdin=None):
        if "-X" in args:
            raise SystemExit("command failed (1): gh api\ngh: Validation Failed (HTTP 422)")
        return json.dumps([])

    monkeypatch.setattr(onboard, "_run", fake)
    onboard._reconcile_ruleset(ctx(shim_on_default=True))
    assert onboard.REPORT == [
        (
            "differs",
            "gate ruleset",
            (
                "the rulesets POST was rejected (HTTP 422). Most likely a `shipmate-gate` "
                "ruleset already exists but requires nothing on this branch, because its "
                "enforcement is `evaluate` or `disabled` and the effective-rules read cannot "
                "see it. A 422 has other causes, so read `gh api repos/OWNER/REPO/rulesets` "
                "before acting. Set it to active, or delete it and run this again."
            ),
        )
    ]
    assert onboard._exit_code() == 2


def test_an_unrecognised_ruleset_post_failure_propagates(monkeypatch):
    """A 500 or an expired token is not a plan-tier limitation: reporting `differs` over
    it would tell the operator to configure the gate by hand when the truth is that the
    call never landed.

    Mutation: `return None` in `_post_failure` to `return _PLAN_TIER`.
    """

    def fake(args, secrets=(), stdin=None):
        if "-X" in args:
            raise SystemExit("command failed (1): gh api\ngh: Server Error (HTTP 500)")
        return json.dumps([])

    monkeypatch.setattr(onboard, "_run", fake)
    with pytest.raises(SystemExit) as e:
        onboard._reconcile_ruleset(ctx(shim_on_default=True))
    assert "HTTP 500" in str(e.value)


#: `doctor.no_merge_enforcement("main")`, whole and hand-written.
NO_MERGE_ENFORCEMENT = (
    "merge enforcement is unavailable on this plan: GitHub answers rulesets and branch "
    "protection on this repository with HTTP 403 `Upgrade to GitHub Pro or make this "
    "repository public to enable this feature.`, so nothing can require `shipmate / gate` or "
    "a review before a merge to `main`. Every writer is trusted with the App key and each "
    "environment's apply privileges (docs/hardening.md §Plan prerequisites)."
)
UNAVAILABLE = ("unavailable", "gate ruleset", NO_MERGE_ENFORCEMENT)
RULESET_POST = "gh api -X POST repos/o/r/rulesets --input -"


@pytest.mark.parametrize("shim_on_default", [True, False], ids=["shim-on-default", "no-shim"])
def test_a_plan_without_rulesets_reports_unavailable(monkeypatch, shim_on_default):
    """The raw capture's 403 on the rules read is `unavailable`, with or without the workflow
    file on the default branch: no POST, no `deferred`, exit 0.

    Mutations, each red: re-raise instead of returning None in `_gate_entry`; report
    `differs` in `_no_enforcement` (`REPORT` and exit); report `deferred` and return when the
    shim is not on the default branch, before `_gate_entry` (the no-shim case).
    """
    fake = make_gh({RULES: captured("rules-free-private")})
    monkeypatch.setattr(onboard, "_run", fake)
    c = ctx(shim_on_default=shim_on_default)
    onboard._reconcile_ruleset(c)
    assert onboard.REPORT == [UNAVAILABLE]
    assert fake.calls == [["gh", "api", RULES]]
    assert c["merge_enforcement"] is False
    assert onboard._exit_code() == 0


#: A 403 body that is not the plan answer: a token without the permission. Synthetic.
_INTEGRATION_403 = (
    b'{"message":"Resource not accessible by integration","documentation_url":'
    b'"https://docs.github.com/rest/repos/rules#get-rules-for-a-branch","status":"403"}'
)


@pytest.mark.parametrize(
    ("answer", "raised", "message"),
    [
        pytest.param(
            Captured(
                1, _INTEGRATION_403, b"gh: Resource not accessible by integration (HTTP 403)\n"
            ),
            SystemExit,
            f"command failed (1): gh api {RULES}\n"
            "gh: Resource not accessible by integration (HTTP 403)",
            id="integration-403",
        ),
        pytest.param(
            Captured(
                1,
                b'{"message":"Not Found","documentation_url":"https://docs.github.com/rest",'
                b'"status":"404"}',
                b"gh: Not Found (HTTP 404)\n",
            ),
            SystemExit,
            f"command failed (1): gh api {RULES}\ngh: Not Found (HTTP 404)",
            id="404",
        ),
        pytest.param(
            Captured(1, b"", b"gh: HTTP 502: Bad Gateway\n"),
            SystemExit,
            f"command failed (1): gh api {RULES}\ngh: HTTP 502: Bad Gateway",
            id="502",
        ),
        pytest.param(
            Captured(0, b"null", b""), TypeError, "'NoneType' object is not iterable", id="null"
        ),
    ],
)
def test_another_failure_of_the_rules_read_still_stops_onboard(
    monkeypatch, answer, raised, message
):
    """Every rules-read failure but the plan answer propagates with its own message and
    reports nothing; a successful read answering `null` still fails in `gate_check`. The
    bodies and stderr are synthetic.

    Mutation: return None from `_gate_entry` on any `SystemExit` -- the three failure cases
    report `unavailable` instead of raising.
    """
    monkeypatch.setattr(_shipmate, "_sleep", lambda _s: None)
    monkeypatch.setattr(onboard, "_run", make_gh({RULES: answer}))
    with pytest.raises(raised) as e:
        onboard._reconcile_ruleset(ctx(shim_on_default=True))
    assert type(e.value) is raised
    assert str(e.value) == message
    assert onboard.REPORT == []


def test_a_ruleset_post_answering_the_plan_answer_reports_unavailable(monkeypatch):
    """The rules read answers `[]`, then the POST answers with the raw `rulesets` GET capture
    (synthetic for a POST: no write was captured): the same `unavailable` line, exit 0.

    Mutation: test `_post_failure` before `no_rulesets_on_plan` in `_create_ruleset` --
    `differs` with the plan-tier sentence, exit 2.
    """
    fake = make_gh({RULES: [], RULESET_POST: captured("rulesets-free-private")})
    monkeypatch.setattr(onboard, "_run", fake)
    c = ctx(shim_on_default=True)
    onboard._reconcile_ruleset(c)
    assert onboard.REPORT == [UNAVAILABLE]
    assert c["merge_enforcement"] is False
    assert onboard._exit_code() == 0


#: Owner-agnostic, like the docs guard's selector: one keyed on one owner silently stops
#: checking a fence that spells another.
_CALL_PATH = "/shipmate/.github/workflows/"

_EXPECTED_CALLEES = {"shipmate.yml": ["entry.yml"]}


def _callees(text):
    """The engine reusable workflow each job of a rendered shim calls, in document order."""
    doc = load_workflow_text(text)
    return [
        job["uses"].split(_CALL_PATH, 1)[1].split("@", 1)[0]
        for job in doc["jobs"].values()
        if _CALL_PATH in (job.get("uses") or "")
    ]


def test_every_shim_fence_is_found_and_calls_exactly_the_expected_engine_workflows():
    """The locator reads the workflow file's body out of the docs rather than carrying a
    copy. It must find exactly one fence, and that fence must call engine `entry.yml` and
    nothing else.

    The expected callee list is hand-written here, never read out of the docs, and the
    whole mapping is compared with `==`.

    Two claims, two mutations, each proved separately:
    - edit the fence's top-level `name:` line -> the locator matches zero fences and refuses;
    - edit a `uses:` filename in the fence -> the callee list differs.
    """
    found = {"shipmate.yml": _callees(onboard._render(PAGE, "c" * 40, "v9.9.9", "main"))}
    assert found == _EXPECTED_CALLEES


def test_the_published_drift_fence_calls_drift_yml_on_the_placeholder():
    """The consumer saves the `shipmate drift` fence by hand, so nothing renders or pins it,
    and only this test reads it. Exactly one fence carries the name (`_fence` refuses
    otherwise), and its `uses:` lines, compared whole against a hand-written list, are one
    call of engine `drift.yml` on the placeholder, which `scripts/repin` does not rewrite: the
    consumer replaces it with a 40-hex pin by hand.

    Mutation: `@main` in place of `@<engine-sha>` in the fence.
    """
    page = (ENGINE / "docs" / "getting-started.md").read_text(encoding="utf-8")
    uses = [
        line.strip()
        for line in onboard._fence(page, "shipmate drift").splitlines()
        if line.strip().startswith("uses:")
    ]
    assert uses == [
        "uses: ship-iac/shipmate/.github/workflows/drift.yml@<engine-sha>  # see the latest release"
    ]


_EXPECTED_PINS = {"shipmate.yml": 1}


def test_every_shim_is_pinned_at_every_site():
    """One file, one pin, and a file shipped still carrying `@<engine-sha>` resolves to
    nothing.

    Nothing else can see a missed rewrite: `_callees` splits before the `@`, so a surviving
    placeholder reads as a callee like any other. Two live triggers make that silence
    expensive: `_DOC_PIN` requires the trailing `#` comment, so a docs edit dropping
    `# see the latest release` from one line stops that pin being rewritten; and it is
    anchored on `ship-iac`, so normalising an owner in the docs to `<owner>` would unpin it.
    `_DOC_PIN` stays anchored deliberately -- `scripts/repin` is anchored the same way and the
    two writers must agree -- and this vector is what makes either edit loud.

    Hand-written, never derived from the docs.

    Mutations: return `text` from `_render` without the `_DOC_PIN.sub`; and delete
    `  # see the latest release` from the `shipmate` job's `uses:` line in the docs, which
    leaves the call on `@<engine-sha>`.
    """
    rendered = {"shipmate.yml": onboard._render(PAGE, "c" * 40, "v9.9.9", "main")}
    assert {name: text.count(f"@{'c' * 40} # v9.9.9") for name, text in rendered.items()} == (
        _EXPECTED_PINS
    )
    assert [name for name, text in rendered.items() if "<engine-sha>" in text] == []


def _shim_ctx(tmp_path):
    return ctx(root=tmp_path, engine=ENGINE, sha="c" * 40, version="v9.9.9")


def _plan_shim(tmp_path):
    """(path to the consumer's shipmate.yml, the text this script would render for it)."""
    path = tmp_path / ".github" / "workflows" / "shipmate.yml"
    path.parent.mkdir(parents=True, exist_ok=True)
    return path, onboard._render(PAGE, "c" * 40, "v9.9.9", "main")


def test_the_rendered_push_trigger_names_the_default_branch():
    """The fence says `branches: [main]`, and on a repository whose default branch is
    anything else the post-merge run never fires. The whole text is compared, so the substitution
    can touch nothing but that one line.

    Mutation: drop the substitution from `_render`.
    """
    main = onboard._render(PAGE, "c" * 40, "v9.9.9", "main")
    assert onboard._render(PAGE, "c" * 40, "v9.9.9", "develop") == main.replace(
        "    branches: [main]\n", "    branches: [develop]\n"
    )


def test_a_file_rendered_for_the_default_branch_reports_ok(tmp_path):
    """A re-run on a `develop` repository reads back the file the first run wrote for it.
    Rendered for `main` instead, it reports `differs` there on every run.

    Mutation: drop the substitution from `_render`.
    """
    path, main = _plan_shim(tmp_path)
    path.write_text(
        main.replace("    branches: [main]\n", "    branches: [develop]\n"),
        encoding="utf-8",
        newline="\n",
    )
    onboard._reconcile_shim({**_shim_ctx(tmp_path), "default_branch": "develop"})
    assert onboard.REPORT == [("ok", "shipmate.yml", "")]


def test_an_identical_file_reports_ok_through_crlf(tmp_path):
    """A CRLF checkout of an otherwise identical shim is not drift: git's autocrlf gives a
    Windows consumer one, and reporting it `differs` would tell every such repository it
    diverges from the published fence when it does not.

    Mutation: read the existing file with `newline=""`, which stops the translation.
    """
    path, text = _plan_shim(tmp_path)
    on_disk = text.replace("\n", "\r\n").encode("utf-8")
    path.write_bytes(on_disk)
    onboard._reconcile_shim(_shim_ctx(tmp_path))
    assert onboard.REPORT == [("ok", "shipmate.yml", "")]
    assert path.read_bytes() == on_disk


def test_a_file_differing_only_in_its_pin_reports_pin_only(tmp_path):
    """A consumer sitting on an older release differs only in its pin, and moving a pin is
    `scripts/repin`'s job. Naming that remedy is the whole point of the verb,
    and it is not drift, so it must not set exit 2 and fail the operator's run.

    Mutation: make `_depin` leave the trailing comment in place, so the version comment alone
    reads as `differs`.
    """
    path, _text = _plan_shim(tmp_path)
    older = onboard._render(PAGE, "d" * 40, "v9.9.8", "main")
    path.write_text(older, encoding="utf-8", newline="\n")
    onboard._reconcile_shim(_shim_ctx(tmp_path))
    assert onboard.REPORT == [
        (
            "pin-only",
            "shipmate.yml",
            "move every engine ref in one commit with scripts/repin (docs/releasing.md)",
        )
    ]
    assert path.read_text(encoding="utf-8") == older
    assert onboard._exit_code() == 0


def test_a_locally_edited_file_is_reported_and_not_overwritten(tmp_path):
    """A consumer's own edit to a shim is theirs. Overwriting it is this script exceeding
    its mandate, and it is unrecoverable from the run output.

    Mutation: overwrite on the `differs` branch.
    """
    path, text = _plan_shim(tmp_path)
    edited = text + "# a local edit\n"
    path.write_text(edited, encoding="utf-8", newline="\n")
    onboard._reconcile_shim(_shim_ctx(tmp_path))
    assert onboard.REPORT == [
        (
            "differs",
            "shipmate.yml",
            (
                "differs beyond its pin, not overwritten; reconcile it by hand, or take the "
                "published fence with scripts/repin --write-fence (docs/troubleshooting.md)"
            ),
        )
    ]
    assert path.read_text(encoding="utf-8") == edited
    assert onboard._exit_code() == 2


SMALL_PAGE = """# Getting started

```yaml
name: shipmate
on:
  push:
    branches: [main]
jobs:
  plan:
    uses: ship-iac/shipmate/.github/workflows/plan.yml@<engine-sha>  # see the latest release

  apply:
    uses: ship-iac/shipmate/.github/workflows/apply.yml@<engine-sha>  # see the latest release
```
"""


def test_a_locally_edited_file_prints_its_diff_after_the_report_line(tmp_path, capsys):
    """The `differs` line alone leaves the operator to find the edit, and the diff is indented
    under it so it does not read as more report lines. The page is this test's own, so an edit
    to the real fence cannot redden it.

    Mutations: drop the `shim_diff` print from `_reconcile_shim`; drop the indent; drop the
    indent's predicate (the blank context line stays unindented).
    """
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "getting-started.md").write_text(SMALL_PAGE, encoding="utf-8")
    path = tmp_path / ".github" / "workflows" / "shipmate.yml"
    path.parent.mkdir(parents=True)
    old = "d" * 40
    path.write_text(
        "name: shipmate\non:\n  push:\n    branches: [main]\njobs:\n  plan:\n"
        f"    uses: ship-iac/shipmate/.github/workflows/plan.yml@{old} # v9.9.8\n"
        "    with: {x: 1}\n\n  apply:\n"
        f"    uses: ship-iac/shipmate/.github/workflows/apply.yml@{old} # v9.9.8\n",
        encoding="utf-8",
    )
    onboard._reconcile_shim(ctx(root=tmp_path, engine=tmp_path, sha="c" * 40, version="v9.9.9"))
    assert capsys.readouterr().out == (
        "differs shipmate.yml: differs beyond its pin, not overwritten; reconcile it by hand, "
        "or take the published fence with scripts/repin --write-fence (docs/troubleshooting.md)\n"
        "    --- shipmate.yml (fence)\n"
        "    +++ shipmate.yml\n"
        "    @@ -5,6 +5,7 @@\n"
        "     jobs:\n"
        "       plan:\n"
        "         uses: ship-iac/shipmate/.github/workflows/plan.yml@<pin>\n"
        "    +    with: {x: 1}\n"
        "     \n"
        "       apply:\n"
        "         uses: ship-iac/shipmate/.github/workflows/apply.yml@<pin>\n"
    )


def test_a_diff_ends_in_a_newline_when_the_shim_does_not():
    """Both callers print the diff with `end=""`, so an unterminated last line would glue onto
    the next output. Mutation: return the joined diff as it is."""
    assert onboard.shim_diff("a\n", "b", "f") == "--- f (fence)\n+++ f\n@@ -1 +1 @@\n-a\n+b\n"


def test_an_absent_file_is_created_with_lf_endings(tmp_path, monkeypatch):
    """The shim is written LF-delimited whatever platform the operator runs on: every other
    copy of it -- the docs, the other consumers -- is LF; `scripts/repin` keeps whatever
    endings a file already has.

    The whole kwargs mapping is compared against a hand-written dict rather than only the
    bytes on disk, for the reason `test_run_passes_stdin_as_bytes_with_text_mode_off` gives:
    translation only happens where the platform newline is `\r\n`, so a bytes-only assertion
    is inert on the Linux runner CI uses and the guard could not fail where it runs.

    Mutation: drop `newline="\\n"` from `write_file`.
    """
    seen = {}
    real = pathlib.Path.write_text

    def fake(self, data, **kwargs):
        seen["kwargs"] = kwargs
        return real(self, data, **kwargs)

    monkeypatch.setattr(pathlib.Path, "write_text", fake)
    path, text = _plan_shim(tmp_path)
    onboard._reconcile_shim(_shim_ctx(tmp_path))
    assert onboard.REPORT == [("created", "shipmate.yml", "")]
    assert seen["kwargs"] == {"encoding": "utf-8", "newline": "\n"}
    assert path.read_bytes().decode("utf-8") == text


def test_a_file_still_carrying_the_docs_placeholder_is_not_reported_pin_only(tmp_path):
    """A consumer who pasted the published fence by hand holds `@<engine-sha>`, which is not a
    pin `scripts/repin` can move: it rewrites only a 40-hex pin, so it would refuse the file's
    refs as left over. Naming a remedy that cannot work is worse than naming none, so
    that file is `differs`.

    Mutation: widen `_ANY_PIN` from `[0-9a-f]{40}` to `\\S+`.
    """
    path, _text = _plan_shim(tmp_path)
    page = (ENGINE / "docs" / "getting-started.md").read_text(encoding="utf-8")
    path.write_text(onboard._fence(page, "shipmate"), encoding="utf-8", newline="\n")
    onboard._reconcile_shim(_shim_ctx(tmp_path))
    assert onboard.REPORT == [
        ("differs", "shipmate.yml", "the published fence, never pinned: delete it and run again")
    ]


#: Hand-written, not captured from the implementation: a constant pasted from the output
#: passes whatever the output says. A fresh public repository under `--dry-run`: no table,
#: no secret, every environment absent, no rule, no `CODEOWNERS`, no workflow file on the
#: default branch, so the adoption item ends by asking for the re-run that creates the gate
#: ruleset.
FRESH_CHECKLIST = f"""
Still yours, each item marked from what this run read:

todo          `.github/shipmate-config.yml`
    Add one: copy the example in docs/getting-started.md §Write the table.

cannot check  o/r in the App installation's repository selection
    Reading `repos/o/r/installation` needs an App JWT, which this run
    does not hold. Check it, or add the repository, at
    https://github.com/organizations/o/settings/installations
    under the App's `Configure` button, in `Repository access`.
    The add-repository endpoint accepts PAT-classic tokens only, so it stays a UI step.

todo          GITHUB_TOKEN read-only, Actions may not approve pull requests (hardening.md row 10)
    Workflows without their own `permissions:` block then get a read-only `GITHUB_TOKEN`.
    {WORKFLOW_PERMS_PUT}

todo          allowed actions (hardening.md row 12)
    `allowed_actions` is `all`, not `selected`.
    The list below holds only what shipmate needs. For each other third-party action
    this repository's own workflows use, add `-f 'patterns_allowed[]=<pattern>'`, or
    those workflows fail at "Set up job" too: this run cannot read the current list
    while the mode is not `selected`, so it cannot add them.
    Run the second command straight after the first: switching from `all`, the list
    was observed empty until the second call, so a shipmate run in between stops at
    "Set up job".
    {MODE_PUT}
    {LIST_PUT}

todo          actions pinned to a full-length commit SHA (hardening.md row 20)
    With this on, GitHub refuses a `uses:` not pinned to a full-length commit SHA,
    with the exemptions in docs/hardening.md row 20.
    {SHA_PIN_PUT}

todo          approving review before apply
    Required reviewers and `Prevent self-review` on dev-eu-apply
    (docs/setup-reference.md §Environment setup).

todo          CODEOWNERS entry covering the IaC, workflows, shipmate-config.yml and CODEOWNERS
    Add one in `.github/CODEOWNERS`.

todo          Provider lock files
    1 of 1 stack(s) have no git-tracked `.terraform.lock.hcl`,
    so the provider cache serves none of them. Remove any `.gitignore` entry for the
    file first, since git refuses to add an ignored path:
      stacks/app
    In each, run `tofu init -backend=false`, then
    `tofu providers lock -platform=linux_amd64`, and commit the file.

ok            unmanaged stacks
ok            stack tags
todo          drift sweeps
    Add one workflow file per drift sweep from the `shipmate drift` fence in
    docs/getting-started.md, under any name in `.github/workflows/`, with the same
    pin as `shipmate.yml`. Without one, no stack is checked for drift (docs/drift.md).

todo          adoption pull request
    Re-run without --dry-run, then commit the workflow file, `.gitignore` and the
    table together, in a pull request that changes no stack. The table is read
    from the default branch, so the first plan needs it merged.
    Once it merges, run this script again: that run creates or checks the gate
    ruleset.
"""

#: Hand-written: a configured public repository with the `repo-example-folders` drift file.
#: Every item this run can read is `ok`; the App installation and CODEOWNERS items stay
#: `cannot check`.
CONFIGURED_CHECKLIST = """
Still yours, each item marked from what this run read:

ok            `.github/shipmate-config.yml`
cannot check  o/r in the App installation's repository selection
    Reading `repos/o/r/installation` needs an App JWT, which this run
    does not hold. Check it, or add the repository, at
    https://github.com/organizations/o/settings/installations
    under the App's `Configure` button, in `Repository access`.
    The add-repository endpoint accepts PAT-classic tokens only, so it stays a UI step.

ok            GITHUB_TOKEN read-only, Actions may not approve pull requests (hardening.md row 10)
ok            allowed actions (hardening.md row 12)
ok            actions pinned to a full-length commit SHA (hardening.md row 20)
ok            approving review before apply
cannot check  CODEOWNERS entry covering the IaC, workflows, shipmate-config.yml and CODEOWNERS
    `.github/CODEOWNERS` exists. Which paths it covers is GitHub's matching, not this run's.

ok            Provider lock files
ok            unmanaged stacks
ok            stack tags
ok            drift sweeps
    Read drift.yml in this working tree; a drift run reads the default branch's copy.

ok            adoption pull request
"""

REVIEWERS_RULE = {
    "type": "required_reviewers",
    "prevent_self_review": True,
    "reviewers": [{"type": "Team", "reviewer": {"slug": "ops"}}],
}
REVIEWED_APPLY = {"deployment_branch_policy": CUSTOM_POLICY, "protection_rules": [REVIEWERS_RULE]}
MAIN_POLICY = {"total_count": 1, "branch_policies": [{"name": "main"}]}


def checklist_of(out):
    """The checklist part of `main`'s stdout: everything from its heading on."""
    return out[out.index("\nStill yours") :]


def checklist_items(out):
    """{item: (verdict, detail lines)} parsed from `_checklist`'s output."""
    items = {}
    for line in out.splitlines()[3:]:
        if line and not line.startswith(" "):
            current = line[14:]
            items[current] = (line[:12].rstrip(), [])
        elif line:
            items[current][1].append(line[4:])
    return items


def test_the_checklist_of_a_fresh_repository_in_a_dry_run(monkeypatch, tmp_path, capsys):
    """Every item a fresh repository still needs is `todo`, and the App installation, which
    this run cannot read, is `cannot check`. The block is compared whole: a membership check
    passes a block that silently lost one item, a command, or its verdict.

    The environments are all absent, so `apply_envs` holds `None` for each: a dry run must
    not read that as reviewed.

    The checkout holds no `.github/workflows/`, so the drift sweeps item asks for a file.

    `shipmate.yml` is not on the default branch yet, so the event policy is a `todo` line,
    not a create, and not listed.

    Mutations: delete `_drift_sweeps_item` from `_checklist`; append a `gate ruleset` todo item
    to it; revert `_adoption_item`'s closing two lines to the bare
    `Then run this script again.`; append `_event_policy_item(ctx)[0]` to `_checklist`.
    """
    _fake, exit_ = run_main(monkeypatch, tmp_path, {}, ["--dry-run"])
    assert exit_.code == 0
    assert _held_back(".github/workflows/shipmate.yml is not on main") in onboard.REPORT
    assert checklist_of(capsys.readouterr().out) == FRESH_CHECKLIST


def test_a_policy_the_run_did_not_create_is_listed(monkeypatch, tmp_path, capsys):
    """A row the reconciler leaves in `ctx["event_policy_row"]` reaches the printed checklist.

    Mutation: delete the `items.append(ctx["event_policy_row"])` in `_checklist`."""
    narrow = _policy(rules=[{"type": "restrict_action_events", "parameters": THREE_EVENTS}])
    routes = {
        POLICY_LIST: {"total_count": 1, "policies": [_listed(narrow)]},
        f"{POLICIES}/12890": narrow,
    }
    run_main(monkeypatch, tmp_path, routes, ["--dry-run"])
    assert checklist_items(checklist_of(capsys.readouterr().out))[EVENT_ROW] == (
        "todo",
        ["Policy Allow shipmate events does not allow issue_comment.", *EVENT_POLICY_TODO],
    )


def test_the_checklist_of_a_configured_public_repository(monkeypatch, tmp_path, capsys):
    """Driven through `main`, so the reviewer verdict rests on the `dev-eu-apply` read that
    `_reconcile_env` recorded, not on a hand-filled `apply_envs`.

    Mutations: drop the `ctx["apply_envs"][name] = data` record from `_reconcile_env`, so the
    reviewer item turns `todo`; delete `_drift_sweeps_item` from `_checklist`.
    """
    (tmp_path / ".github" / "workflows").mkdir(parents=True)
    (tmp_path / ".github" / "workflows" / "drift.yml").write_bytes(FOLDERS_DRIFT)
    (tmp_path / ".github" / "CODEOWNERS").write_text("* @o/ops\n", encoding="utf-8")
    (tmp_path / ".github" / "shipmate-config.yml").write_text(
        "layout: tf_vars\n\nenvironments:\n  dev-eu:\n    vars: {TF_VAR_env: dev-eu}\n",
        encoding="utf-8",
        newline="\n",
    )
    routes = {
        ENGINE_PATH: {"deployment_branch_policy": CUSTOM_POLICY},
        ENGINE_POLICIES: MAIN_POLICY,
        ENGINE_SECRETS: {"secrets": [{"name": KEY}]},
        ENGINE_RULES: NO_CUSTOM_RULES,
        KEY_SECRETS: names_page("secrets", ENCRYPTION_KEY),
        "repos/o/r/environments/dev-eu-plan": {"deployment_branch_policy": None},
        "repos/o/r/environments/dev-eu-apply": REVIEWED_APPLY,
        "repos/o/r/environments/dev-eu-apply/deployment-branch-policies": MAIN_POLICY,
        VARIABLE_LIST: [{"name": "SHIPMATE_APP_ID", "value": "1"}],
        REMOTE_SHIM: {"name": "shipmate.yml"},
        "git ls-files -z -- :(top)*.terraform.lock.hcl": "stacks/app/.terraform.lock.hcl\0",
        **ACTIONS_OK_ROUTES,
    }
    _fake, exit_ = run_main(monkeypatch, tmp_path, routes, [])
    assert exit_.code == 0
    assert ("ok", "Actions event policy", UNREAD) in onboard.REPORT
    assert checklist_of(capsys.readouterr().out) == CONFIGURED_CHECKLIST


def test_todo_items_leave_the_exit_code_at_0(monkeypatch, tmp_path, capsys):
    """Exit 2 means a `differs` line and nothing else: every checklist item is the
    consumer's to do, so a wrapper branching on 2 would fail every first run.

    Mutation, proven: record each checklist verdict in `REPORT` and count `todo` in
    `_exit_code`. Counting `todo` alone cannot redden here: the checklist writes nothing to
    `REPORT`, and this run's reconcilers report no `todo`;
    `test_only_the_exact_verb_differs_sets_exit_code_2` pins a reported one.
    """
    _fake, exit_ = run_main(monkeypatch, tmp_path, {}, ["--dry-run"])
    assert "\ntodo  " in capsys.readouterr().out
    assert [v for v, _s, _d in onboard.REPORT if v == "differs"] == []
    assert exit_.code == 0


#: The checklist items of `ctx(root=tmp_path)` over `ACTIONS_OK_ROUTES`, in order, with merge
#: enforcement; without it the review and `CODEOWNERS` items are gone.
_ITEMS_WITH_ENFORCEMENT = [
    "`.github/shipmate-config.yml`",
    "o/r in the App installation's repository selection",
    "GITHUB_TOKEN read-only, Actions may not approve pull requests (hardening.md row 10)",
    "allowed actions (hardening.md row 12)",
    "actions pinned to a full-length commit SHA (hardening.md row 20)",
    "approving review before apply",
    "CODEOWNERS entry covering the IaC, workflows, shipmate-config.yml and CODEOWNERS",
    "Provider lock files",
    "unmanaged stacks",
    "stack tags",
    "drift sweeps",
    "adoption pull request",
]
_ITEMS_WITHOUT_ENFORCEMENT = [
    "`.github/shipmate-config.yml`",
    "o/r in the App installation's repository selection",
    "GITHUB_TOKEN read-only, Actions may not approve pull requests (hardening.md row 10)",
    "allowed actions (hardening.md row 12)",
    "actions pinned to a full-length commit SHA (hardening.md row 20)",
    "Provider lock files",
    "unmanaged stacks",
    "stack tags",
    "drift sweeps",
    "adoption pull request",
]


@pytest.mark.parametrize(
    ("enforced", "expected"),
    [(True, _ITEMS_WITH_ENFORCEMENT), (False, _ITEMS_WITHOUT_ENFORCEMENT)],
    ids=["enforced", "unavailable"],
)
def test_the_review_and_codeowners_items_are_left_out_without_merge_enforcement(
    monkeypatch, tmp_path, capsys, enforced, expected
):
    """`dev-eu` is under review and unreviewed, so with merge enforcement both items are
    listed; on a plan without rulesets neither can be met, so neither is.

    Mutations, each red in the unavailable case: drop the `merge_enforcement` condition on
    `_review_item`; drop it on `_codeowners_item`.
    """
    monkeypatch.setattr(onboard, "_run", make_gh(ACTIONS_OK_ROUTES))
    onboard._checklist(ctx(root=tmp_path, merge_enforcement=enforced))
    assert list(checklist_items(capsys.readouterr().out)) == expected


_ADOPTION_LEAD = [
    "Commit the workflow file, `.gitignore` and the",
    "table together, in a pull request that changes no stack. The table is read",
    "from the default branch, so the first plan needs it merged.",
]


@pytest.mark.parametrize(
    ("enforced", "tail"),
    [
        (
            True,
            [
                "Once it merges, run this script again: that run creates or checks the gate",
                "ruleset.",
            ],
        ),
        (False, ["Once it merges, run this script again to check the setup."]),
    ],
    ids=["enforced", "unavailable"],
)
def test_the_adoption_item_promises_a_ruleset_only_with_merge_enforcement(enforced, tail):
    """Mutation: keep the ruleset sentence for both values -- the unavailable case reds."""
    assert onboard._adoption_item(ctx(merge_enforcement=enforced)) == (
        "todo",
        "adoption pull request",
        [*_ADOPTION_LEAD, *tail],
    )


#: Hand-written: `main`'s checklist on a fresh private repository of a plan without rulesets,
#: not a dry run. No review or `CODEOWNERS` item, and the adoption item promises no ruleset.
FREE_PRIVATE_CHECKLIST = f"""
Still yours, each item marked from what this run read:

todo          `.github/shipmate-config.yml`
    Add one: copy the example in docs/getting-started.md §Write the table.

cannot check  o/r in the App installation's repository selection
    Reading `repos/o/r/installation` needs an App JWT, which this run
    does not hold. Check it, or add the repository, at
    https://github.com/organizations/o/settings/installations
    under the App's `Configure` button, in `Repository access`.
    The add-repository endpoint accepts PAT-classic tokens only, so it stays a UI step.

todo          GITHUB_TOKEN read-only, Actions may not approve pull requests (hardening.md row 10)
    Workflows without their own `permissions:` block then get a read-only `GITHUB_TOKEN`.
    {WORKFLOW_PERMS_PUT}

todo          allowed actions (hardening.md row 12)
    `allowed_actions` is `all`, not `selected`.
    The list below holds only what shipmate needs. For each other third-party action
    this repository's own workflows use, add `-f 'patterns_allowed[]=<pattern>'`, or
    those workflows fail at "Set up job" too: this run cannot read the current list
    while the mode is not `selected`, so it cannot add them.
    Run the second command straight after the first: switching from `all`, the list
    was observed empty until the second call, so a shipmate run in between stops at
    "Set up job".
    {MODE_PUT}
    {LIST_PUT}

todo          actions pinned to a full-length commit SHA (hardening.md row 20)
    With this on, GitHub refuses a `uses:` not pinned to a full-length commit SHA,
    with the exemptions in docs/hardening.md row 20.
    {SHA_PIN_PUT}

todo          Provider lock files
    1 of 1 stack(s) have no git-tracked `.terraform.lock.hcl`,
    so the provider cache serves none of them. Remove any `.gitignore` entry for the
    file first, since git refuses to add an ignored path:
      stacks/app
    In each, run `tofu init -backend=false`, then
    `tofu providers lock -platform=linux_amd64`, and commit the file.

ok            unmanaged stacks
ok            stack tags
todo          drift sweeps
    Add one workflow file per drift sweep from the `shipmate drift` fence in
    docs/getting-started.md, under any name in `.github/workflows/`, with the same
    pin as `shipmate.yml`. Without one, no stack is checked for drift (docs/drift.md).

todo          adoption pull request
    Commit the workflow file, `.gitignore` and the
    table together, in a pull request that changes no stack. The table is read
    from the default branch, so the first plan needs it merged.
    Once it merges, run this script again to check the setup.
"""
SHIM_FILE = pathlib.Path(".github", "workflows", "shipmate.yml")


@pytest.mark.parametrize("in_organization", [True, False], ids=["organization", "personal"])
def test_onboard_completes_on_a_plan_without_rulesets(
    monkeypatch, tmp_path, capsys, in_organization
):
    """A private repository whose rules read answers the raw plan capture: the `unavailable`
    line, then every later reconciler acts and the run exits 0.

    Mutations, each red: re-raise in `_gate_entry` (exit 1); replace the encryption-key
    `write` with a bare `report` (`KEY_SET`); skip the `.gitignore` append while keeping its
    report (the `.gitignore` bytes); make `write_file` report without writing (the shim bytes);
    read organization secrets whatever `owner` is (the personal case).
    """
    routes = {RULES: captured("rules-free-private")}
    facts = ("o/r", "main", True, in_organization)
    fake, exit_ = run_main(monkeypatch, tmp_path, routes, [], facts=facts)
    assert exit_.code == 0
    assert UNAVAILABLE in onboard.REPORT
    hits = [i for i, c in enumerate(fake.calls) if c == KEY_SET]
    assert len(hits) == 1
    assert len(base64.b64decode(fake.stdin[hits[0]], validate=True)) == 32
    assert (tmp_path / SHIM_FILE).read_bytes() == onboard._render(
        PAGE, "a" * 40, "v0.26.0", "main"
    ).encode("utf-8")
    assert (tmp_path / ".gitignore").read_bytes() == PATTERN_LINES
    assert (["gh", "api", ORG_SECRETS] in fake.calls) is in_organization
    want = FREE_PRIVATE_CHECKLIST
    if not in_organization:
        assert want.count(ORG_INSTALLATIONS) == 1
        want = want.replace(ORG_INSTALLATIONS, "https://github.com/settings/installations")
    assert checklist_of(capsys.readouterr().out) == want


#: The remote state a first run on a plan without rulesets leaves behind.
FREE_PRIVATE_PERSISTED = {
    RULES: captured("rules-free-private"),
    ENGINE_PATH: {"deployment_branch_policy": CUSTOM_POLICY},
    ENGINE_POLICIES: MAIN_POLICY,
    ENGINE_SECRETS: {"secrets": [{"name": "SHIPMATE_APP_PRIVATE_KEY"}]},
    ENGINE_RULES: NO_CUSTOM_RULES,
    "repos/o/r/environments/dev-eu-plan": {"deployment_branch_policy": None},
    "repos/o/r/environments/dev-eu-apply": {"deployment_branch_policy": CUSTOM_POLICY},
    "repos/o/r/environments/dev-eu-apply/deployment-branch-policies": MAIN_POLICY,
    VARIABLE_LIST: [{"name": "SHIPMATE_APP_ID", "value": "1"}],
    KEY_SECRETS: names_page("secrets", ENCRYPTION_KEY),
    REMOTE_SHIM: {"name": "shipmate.yml"},
}


def _writes(calls):
    """The recorded calls that write: a `gh api -X`, `gh secret set|delete`, `gh variable set`."""
    return [
        c
        for c in calls
        if (c[:2] == ["gh", "api"] and "-X" in c)
        or c[:3] in (["gh", "secret", "set"], ["gh", "secret", "delete"], ["gh", "variable", "set"])
    ]


def test_a_second_run_on_a_plan_without_rulesets_writes_nothing(monkeypatch, tmp_path):
    """Over the state the first run left, the second writes no API call and no file.

    Mutations: drop the `found` check in `_settle_encryption_key`, so a key is always set;
    append to `.gitignore` when no pattern is missing.
    """
    facts = ("o/r", "main", True, True)
    first = {RULES: captured("rules-free-private")}
    _fake, exit_ = run_main(monkeypatch, tmp_path, first, [], facts=facts)
    assert exit_.code == 0
    files = [tmp_path / SHIM_FILE, tmp_path / ".gitignore"]
    before = [(f.read_bytes(), f.stat().st_mtime_ns) for f in files]
    onboard.REPORT.clear()
    fake, exit_ = run_main(monkeypatch, tmp_path, FREE_PRIVATE_PERSISTED, [], facts=facts)
    assert exit_.code == 0
    assert UNAVAILABLE in onboard.REPORT
    assert _writes(fake.calls) == []
    assert [(f.read_bytes(), f.stat().st_mtime_ns) for f in files] == before


def _custom_rule(rule_id, slug, enabled):
    return {"id": rule_id, "enabled": enabled, "app": {"id": 7, "slug": slug}}


def _custom_rule_items(monkeypatch, answer):
    monkeypatch.setattr(onboard, "_run", make_gh({ENGINE_RULES: answer}))
    return onboard._custom_rule_items(ctx(apply_envs={"shipmate-engine": {}}))


def test_an_enabled_custom_rule_on_the_engine_environment_is_todo(monkeypatch):
    """Mutations: ignore `enabled`, so the disabled rule is listed too; read the
    environment's `protection_rules` instead of the dedicated endpoint."""
    answer = {
        "total_count": 2,
        "custom_deployment_protection_rules": [
            _custom_rule(3, "gatekeeper", True),
            _custom_rule(4, "dormant", False),
        ],
    }
    assert _custom_rule_items(monkeypatch, answer) == [
        (
            "todo",
            "custom deployment protection rules on shipmate-engine",
            [
                "The engine's jobs bind `shipmate-engine` with `deployment: false`, which GitHub",
                "refuses while the environment has a custom deployment protection rule, so every",
                "engine job fails. Enabled: gatekeeper. Remove each:",
                (
                    "gh api -X DELETE "
                    "repos/o/r/environments/shipmate-engine/deployment_protection_rules/3"
                ),
            ],
        )
    ]


@pytest.mark.parametrize(
    "answer",
    [
        {"total_count": 1, "custom_deployment_protection_rules": [_custom_rule(4, "d", False)]},
        NO_CUSTOM_RULES,
        SystemExit("gh: Not Found (HTTP 404)"),
    ],
    ids=["disabled", "none", "absent"],
)
def test_no_enabled_custom_rule_on_the_engine_environment_is_no_item(monkeypatch, answer):
    """Mutation: ignore `enabled`, so the disabled case lists its rule."""
    assert _custom_rule_items(monkeypatch, answer) == []


def test_an_unreadable_custom_rule_list_cannot_be_checked(monkeypatch):
    """Mutation: catch nothing around the read, so the failure ends the run."""
    assert _custom_rule_items(monkeypatch, SystemExit("gh: Server Error (HTTP 500)")) == [
        (
            "cannot check",
            "custom deployment protection rules on shipmate-engine",
            [
                (
                    "`repos/o/r/environments/shipmate-engine/deployment_protection_rules` could "
                    "not be read."
                )
            ],
        )
    ]


def test_the_checklist_reports_an_enabled_custom_rule(monkeypatch, tmp_path, capsys):
    """Mutation: drop `_custom_rule_items` from `_checklist`."""
    rules = {"total_count": 1, "custom_deployment_protection_rules": [_custom_rule(3, "g", True)]}
    routes = {**_CONFORMING_ENGINE, ENGINE_SECRETS: {"secrets": [{"name": KEY}]}}
    run_main(monkeypatch, tmp_path, {**routes, ENGINE_RULES: rules}, ["--dry-run"])
    items = checklist_items(checklist_of(capsys.readouterr().out))
    assert items["custom deployment protection rules on shipmate-engine"][0] == "todo"


def test_a_table_failing_tf_vars_coverage_is_todo_naming_the_refusal():
    """The checkout's table already passed `validate_structure` in `_resolve_shared`; only
    `validate` sees a checked environment with no non-empty `vars`, which every `tf_vars`
    cell refuses.

    Mutation: call `ec.validate_structure` instead of `ec.validate`.
    """
    table = ec.parse_table("layout: tf_vars\n\nenvironments:\n  dev-eu:\n    split: true\n")
    assert onboard._table_item(ctx(table=table)) == (
        "todo",
        "`.github/shipmate-config.yml`",
        [
            (
                "layout: tf_vars derives no variable, so the entry of each environment the "
                "run checks must set the variables that tell it apart in vars, "
                "and dev-eu has an entry with no "
                "non-empty vars. Add them, for example vars: {TF_VAR_env: dev-eu}."
            )
        ],
    )


def test_a_private_repository_with_an_approving_review_rule_is_ok():
    """A private repository below Enterprise cannot carry environment reviewers, so a
    `pull_request` rule at one approval is its apply gate.

    Mutation: compare `review_count > 1`.
    """
    item = "approving review before apply"
    ruled = ctx(is_private=True, review_count=1)
    assert onboard._review_item(ruled, ["dev-eu-apply"]) == ("ok", item, [])
    assert onboard._review_item(ctx(is_private=True), ["dev-eu-apply"]) == (
        "todo",
        item,
        [
            "Required reviewers and `Prevent self-review` on dev-eu-apply",
            "(docs/setup-reference.md §Environment setup). On a private repository below",
            "Enterprise, GitHub refuses required reviewers, so the apply gate is then an",
            "approving-review `pull_request` rule on the default branch, which this script",
            "does not create (docs/branch-protection.md §Reproducible ruleset).",
        ],
    )


def test_an_environment_a_dry_run_would_create_is_not_reviewed():
    """Mutation: read a `None` environment as reviewed."""
    c = ctx(apply_envs={"dev-eu-apply": None})
    assert onboard._review_item(c, ["dev-eu-apply"])[0] == "todo"


@pytest.mark.parametrize(
    "rule",
    [
        {**REVIEWERS_RULE, "prevent_self_review": False},
        {**REVIEWERS_RULE, "reviewers": []},
    ],
    ids=["self-review-allowed", "no-reviewer"],
)
def test_a_reviewer_rule_missing_a_condition_is_todo(rule):
    """Mutations, each proven: drop the `prevent_self_review` condition from `_reviewed`;
    drop the `reviewers` condition."""
    c = ctx(apply_envs={"dev-eu-apply": {"protection_rules": [rule]}})
    assert onboard._review_item(c, ["dev-eu-apply"])[0] == "todo"
    reviewed = ctx(apply_envs={"dev-eu-apply": {"protection_rules": [REVIEWERS_RULE]}})
    assert onboard._review_item(reviewed, ["dev-eu-apply"])[0] == "ok"


def test_the_reviewer_verdict_ignores_the_engine_environment():
    """`shipmate-engine` is recorded in `apply_envs` too, but no apply cell binds it.

    Mutation: judge over every name in `apply_envs` instead of `names`.
    """
    c = ctx(apply_envs={"shipmate-engine": {}, "dev-eu-apply": REVIEWED_APPLY})
    assert onboard._review_item(c, ["dev-eu-apply"])[0] == "ok"


def test_the_review_count_reads_past_the_gate_rule(monkeypatch):
    """`_gate_entry` returns at the gate's own `required_status_checks` rule, so a count
    taken in that loop never sees a `pull_request` rule listed after it. The code-owner flag
    is read from the same rule.

    Mutations: take the count inside the loop, before its `return`; return `False` for the
    code-owner flag.
    """
    rules = [
        {
            "type": "required_status_checks",
            "parameters": {"required_status_checks": [{"context": onboard.GATE}]},
        },
        {
            "type": "pull_request",
            "parameters": {"required_approving_review_count": 1, "require_code_owner_review": True},
        },
    ]
    monkeypatch.setattr(onboard, "_run", make_gh({RULES: rules}))
    assert onboard._gate_entry(ctx()) == (
        {"context": onboard.GATE},
        {"required_status_checks": [{"context": onboard.GATE}]},
        1,
        True,
    )


ROW_10 = "GITHUB_TOKEN read-only, Actions may not approve pull requests (hardening.md row 10)"
ROW_12 = "allowed actions (hardening.md row 12)"
ROW_20 = "actions pinned to a full-length commit SHA (hardening.md row 20)"
ROWS_OK = [("ok", ROW_10, []), ("ok", ROW_12, []), ("ok", ROW_20, [])]
GH_403 = "gh: Resource not accessible by integration (HTTP 403)"
ACTIONS_FORBIDDEN = SystemExit(f"command failed (1): gh api {ACTIONS}\n{GH_403}")


def _settings_rows(monkeypatch, answers, drop=()):
    """`_actions_settings_items` over `ACTIONS_OK_ROUTES` with `answers` replacing reads
    and the paths in `drop` unrouted, so reading one fails the test."""
    routes = {k: v for k, v in {**ACTIONS_OK_ROUTES, **answers}.items() if k not in drop}
    monkeypatch.setattr(onboard, "_run", make_gh(routes))
    return onboard._actions_settings_items(ctx())


def test_hardened_actions_settings_are_ok_beside_extra_consumer_patterns(monkeypatch):
    """A consumer's own pattern beyond the engine's two keeps row 12 `ok`.

    Mutation: add `or set(current) != set(ALLOWED_PATTERNS)` to the `missing` test in
    `_allowed_actions_gaps`, comparing the list for equality instead of as a superset.
    """
    assert _settings_rows(monkeypatch, {}) == ROWS_OK


@pytest.mark.parametrize(
    "workflow",
    [
        {"default_workflow_permissions": "write", "can_approve_pull_request_reviews": False},
        {"default_workflow_permissions": "read", "can_approve_pull_request_reviews": True},
    ],
)
def test_either_workflow_permission_off_alone_makes_row_10_todo(monkeypatch, workflow):
    """Mutation: drop the `can_approve_pull_request_reviews` test from `_token_item`,
    judging on `default_workflow_permissions` alone."""
    items = _settings_rows(monkeypatch, {ACTIONS_WORKFLOW: workflow})
    assert items == [
        (
            "todo",
            ROW_10,
            [
                (
                    "Workflows without their own `permissions:` block then get a read-only"
                    " `GITHUB_TOKEN`."
                ),
                WORKFLOW_PERMS_PUT,
            ],
        ),
        *ROWS_OK[1:],
    ]


def test_sha_pinning_off_makes_row_20_todo(monkeypatch):
    """Mutation: invert `_sha_pinning_item`'s predicate to `is not True`."""
    perms = {"enabled": True, "allowed_actions": "selected", "sha_pinning_required": False}
    assert _settings_rows(monkeypatch, {ACTIONS: perms}) == [
        *ROWS_OK[:2],
        (
            "todo",
            ROW_20,
            [
                "With this on, GitHub refuses a `uses:` not pinned to a full-length commit SHA,",
                "with the exemptions in docs/hardening.md row 20.",
                SHA_PIN_PUT,
            ],
        ),
    ]


def test_mode_all_prints_the_mode_put_then_the_required_list(monkeypatch):
    """The mode PUT carries no `sha_pinning_required`, so it cannot undo row 20, and the
    selected-actions list, which GitHub refuses with 409 outside mode `selected`, is not read.

    Mutations, each proven: swap the two commands in `_allowed_actions_setup`; add
    `-F sha_pinning_required=false` to its first; read `selected-actions` in
    `_allowed_actions_item` before the mode test.
    """
    perms = {"enabled": True, "allowed_actions": "all", "sha_pinning_required": True}
    items = _settings_rows(monkeypatch, {ACTIONS: perms}, drop={SELECTED_ACTIONS})
    assert items == [
        ROWS_OK[0],
        (
            "todo",
            ROW_12,
            [
                "`allowed_actions` is `all`, not `selected`.",
                "The list below holds only what shipmate needs. For each other third-party action",
                "this repository's own workflows use, add `-f 'patterns_allowed[]=<pattern>'`, or",
                'those workflows fail at "Set up job" too: this run cannot read the current list',
                "while the mode is not `selected`, so it cannot add them.",
                "Run the second command straight after the first: switching from `all`, the list",
                "was observed empty until the second call, so a shipmate run in between stops at",
                '"Set up job".',
                MODE_PUT,
                LIST_PUT,
            ],
        ),
        ROWS_OK[2],
    ]


def test_a_missing_required_pattern_is_appended_to_the_current_list(monkeypatch):
    """The PUT replaces the whole list, so the command keeps every current entry, in order,
    and appends the missing one; printing the required set alone would delete the consumer's.

    Mutation: pass `ALLOWED_PATTERNS` instead of `patterns` to `_selected_actions_command`
    in `_allowed_actions_item`.
    """
    selected = {
        "github_owned_allowed": True,
        "verified_allowed": False,
        "patterns_allowed": [
            "terramate-io/terramate-action@*",
            "ship-iac/shipmate/*@*",
        ],
    }
    items = _settings_rows(monkeypatch, {SELECTED_ACTIONS: selected})
    assert items[1] == (
        "todo",
        ROW_12,
        [
            "missing aws-actions/configure-aws-credentials@*.",
            (
                "gh api -X PUT repos/o/r/actions/permissions/selected-actions "
                "-F github_owned_allowed=true -F verified_allowed=false "
                "-f 'patterns_allowed[]=terramate-io/terramate-action@*' "
                "-f 'patterns_allowed[]=ship-iac/shipmate/*@*' "
                "-f 'patterns_allowed[]=aws-actions/configure-aws-credentials@*'"
            ),
        ],
    )


@pytest.mark.parametrize(
    ("field", "value", "detail"),
    [
        (
            "verified_allowed",
            True,
            [
                "`verified_allowed` is on.",
                "The command turns verified-creator actions off. For each one this repository's",
                "own workflows use, add `-f 'patterns_allowed[]=<pattern>'`, or those workflows",
                'fail at "Set up job".',
            ],
        ),
        ("github_owned_allowed", False, ["`github_owned_allowed` is off."]),
    ],
)
def test_either_selected_actions_boolean_off_alone_makes_row_12_todo(
    monkeypatch, field, value, detail
):
    """With `verified_allowed` on, the PUT that sets it off warns first that the
    verified-creator actions this repository's own workflows use need their own pattern.

    Mutations, each proven: drop the `verified_allowed` test from `_allowed_actions_gaps`;
    drop the `github_owned_allowed` test from it; delete the `VERIFIED_OFF` branch in
    `_allowed_actions_item`; make that branch unconditional.
    """
    selected = {**ACTIONS_OK_ROUTES[SELECTED_ACTIONS], field: value}
    items = _settings_rows(monkeypatch, {SELECTED_ACTIONS: selected})
    assert items[1] == (
        "todo",
        ROW_12,
        [
            *detail,
            (
                "gh api -X PUT repos/o/r/actions/permissions/selected-actions "
                "-F github_owned_allowed=true -F verified_allowed=false "
                "-f 'patterns_allowed[]=ship-iac/shipmate/*@*' "
                "-f 'patterns_allowed[]=aws-actions/configure-aws-credentials@*' "
                "-f 'patterns_allowed[]=terramate-io/terramate-action@*'"
            ),
        ],
    )


@pytest.mark.parametrize(
    ("failing", "expected"),
    [
        (
            ACTIONS,
            [
                ROWS_OK[0],
                ("cannot check", ROW_12, [f"`{ACTIONS}` could not be read: {GH_403}"]),
                ("cannot check", ROW_20, [f"`{ACTIONS}` could not be read: {GH_403}"]),
            ],
        ),
        (
            ACTIONS_WORKFLOW,
            [
                ("cannot check", ROW_10, [f"`{ACTIONS_WORKFLOW}` could not be read: {GH_403}"]),
                *ROWS_OK[1:],
            ],
        ),
        (
            SELECTED_ACTIONS,
            [
                ROWS_OK[0],
                ("cannot check", ROW_12, [f"`{SELECTED_ACTIONS}` could not be read: {GH_403}"]),
                ROWS_OK[2],
            ],
        ),
    ],
)
def test_a_failed_read_makes_only_the_rows_it_serves_cannot_check(monkeypatch, failing, expected):
    """Mutation: re-raise the `SystemExit` in `_read_or_reason`."""
    assert _settings_rows(monkeypatch, {failing: ACTIONS_FORBIDDEN}) == expected


@pytest.mark.parametrize(
    ("message", "reason"),
    [
        (
            (
                f"command failed (1): gh api {ACTIONS_WORKFLOW}\n\n{GH_403}\n\n"
                "Try authenticating with:  gh auth login\n"
            ),
            GH_403,
        ),
        ("command failed (1): gh api x\n", "command failed (1): gh api x"),
    ],
)
def test_cannot_check_names_gh_s_error_line(monkeypatch, message, reason):
    """gh prints its error first and hints after, so the reason is the first non-empty line
    after `command failed ...`; with no stderr it is that `command failed` line.

    Mutations, each proven: take the last line instead; keep blank lines; drop the
    fallback to the `command failed` line.
    """
    items = _settings_rows(monkeypatch, {ACTIONS_WORKFLOW: SystemExit(message)})
    assert items[0] == (
        "cannot check",
        ROW_10,
        [f"`{ACTIONS_WORKFLOW}` could not be read: {reason}"],
    )


DISABLED = [
    "Actions are disabled on this repository, by its own setting or an organization",
    "policy. Enable them in Settings → Actions → General, then run onboard again.",
]


@pytest.mark.parametrize(
    "perms",
    [
        {"enabled": False},
        {"enabled": False, "allowed_actions": "selected", "sha_pinning_required": True},
    ],
)
def test_disabled_actions_point_to_settings_and_print_no_command(monkeypatch, perms):
    """Actions off makes rows 12 and 20 `todo` with the Settings pointer and no `gh api`,
    whatever the mode and pinning fields hold.

    Mutations, each proven: drop the `enabled` test from `_allowed_actions_item`; drop it
    from `_sha_pinning_item`.
    """
    items = _settings_rows(monkeypatch, {ACTIONS: perms}, drop={SELECTED_ACTIONS})
    assert items[1:] == [("todo", ROW_12, DISABLED), ("todo", ROW_20, DISABLED)]


@pytest.mark.parametrize("perms", [{"enabled": True, "sha_pinning_required": True}, {}])
def test_a_read_without_allowed_actions_says_so(monkeypatch, perms):
    """Mutation: drop the `mode is None` case from `_allowed_actions_setup`'s first line."""
    items = _settings_rows(monkeypatch, {ACTIONS: perms}, drop={SELECTED_ACTIONS})
    assert items[1] == (
        "todo",
        ROW_12,
        [
            "`allowed_actions` was not in the read.",
            "The list below holds only what shipmate needs. For each other third-party action",
            "this repository's own workflows use, add `-f 'patterns_allowed[]=<pattern>'`, or",
            'those workflows fail at "Set up job" too: this run cannot read the current list',
            "while the mode is not `selected`, so it cannot add them.",
            "Run the second command straight after the first: switching from `all`, the list",
            "was observed empty until the second call, so a shipmate run in between stops at",
            '"Set up job".',
            MODE_PUT,
            LIST_PUT,
        ],
    )


def test_the_ruleset_reconciler_stores_the_review_count(monkeypatch):
    """`_checklist` judges the reviewer item on `ctx["review_count"]`, which only
    `_reconcile_ruleset` sets.

    Mutation: unpack the count into `_` in `_reconcile_ruleset`.
    """
    rules = [{"type": "pull_request", "parameters": {"required_approving_review_count": 2}}]
    monkeypatch.setattr(onboard, "_run", make_gh({RULES: rules}))
    c = ctx()
    onboard._reconcile_ruleset(c)
    assert c["review_count"] == 2


def test_a_shared_only_repository_is_judged_on_the_review_rule_alone(monkeypatch, capsys, tmp_path):
    """A shared env is bound by plan cells and every drift sweep covering it too, so a required
    reviewer on it stalls them rather than gating an apply: no environment is asked for
    reviewers, and the `pull_request` rule is the only apply gate left to judge.

    Mutations, each proven: select the reviewer names on `role == "apply"` alone, which a
    bare shared environment satisfies; drop the `if under_review` arm, omitting the item; compare
    `review_count > 1` in `_review_item`.
    """
    monkeypatch.setattr(onboard, "_run", make_gh(ACTIONS_OK_ROUTES))
    item = "approving review before apply"
    onboard._checklist(ctx(root=tmp_path, shared={"dev-eu"}))
    assert checklist_items(capsys.readouterr().out)[item] == (
        "todo",
        [
            "Shared, so no `<env>-apply` carries required reviewers: dev-eu.",
            "Their apply gate is an approving-review `pull_request` rule on the default",
            "branch, which this script does not create (docs/branch-protection.md",
            "§Reproducible ruleset).",
        ],
    )
    onboard._checklist(ctx(root=tmp_path, shared={"dev-eu"}, review_count=1))
    assert checklist_items(capsys.readouterr().out)[item] == (
        "ok",
        ["`required_approving_review_count` is 1 on the default branch's `pull_request` rule."],
    )


def test_a_shared_environment_beside_a_reviewed_one_needs_the_review_rule(
    monkeypatch, capsys, tmp_path
):
    """A shared env forfeits the environment reviewer gate, so a reviewed `prod-apply`
    beside it does not gate its applies: only the `pull_request` rule does.

    Mutation: drop `and not shared` from `_review_item`'s second `ok`.
    """
    monkeypatch.setattr(onboard, "_run", make_gh(ACTIONS_OK_ROUTES))
    item = "approving review before apply"
    mixed = {
        "root": tmp_path,
        "envs": ["dev-eu", "prod"],
        "shared": {"dev-eu"},
        "apply_envs": {"prod-apply": REVIEWED_APPLY},
    }
    onboard._checklist(ctx(**mixed))
    assert checklist_items(capsys.readouterr().out)[item] == (
        "todo",
        [
            "Shared, so no `<env>-apply` carries required reviewers: dev-eu.",
            "Their apply gate is an approving-review `pull_request` rule on the default",
            "branch, which this script does not create (docs/branch-protection.md",
            "§Reproducible ruleset).",
        ],
    )
    onboard._checklist(ctx(**mixed, review_count=1))
    assert checklist_items(capsys.readouterr().out)[item] == (
        "ok",
        ["`required_approving_review_count` is 1 on the default branch's `pull_request` rule."],
    )


def test_a_review_exempt_environment_is_not_asked_for_reviewers(monkeypatch, capsys, tmp_path):
    """`review: false` exempts an environment from the review requirement, so asking for
    reviewers on it contradicts the table.

    Mutation: drop the `e not in exempt` filter from `_checklist`.
    """
    monkeypatch.setattr(onboard, "_run", make_gh(ACTIONS_OK_ROUTES))
    onboard._checklist(
        ctx(
            root=tmp_path,
            envs=["dev-eu", "dev-us"],
            table={"environments": {"dev-us": {"review": False}}},
            apply_envs={"dev-eu-apply": REVIEWED_APPLY, "dev-us-apply": {}},
        )
    )
    items = checklist_items(capsys.readouterr().out)
    assert items["approving review before apply"] == ("ok", [])


def test_the_checklist_skips_an_environment_the_reconciler_left_alone(
    monkeypatch, capsys, tmp_path
):
    """`_reconcile_envs` touches neither half of an environment holding both a bare
    `<env>` and an `<env>-apply`, because which the engine binds is undecided. Naming its
    `<env>-apply` in the reviewer item points at one the run refused to reconcile.

    Mutation: drop the `env not in ctx["unresolved"]` filter from `_checklist`.
    """
    monkeypatch.setattr(onboard, "_run", make_gh(ACTIONS_OK_ROUTES))
    onboard._checklist(ctx(root=tmp_path, envs=["dev-eu", "dev-us"], unresolved={"dev-us"}))
    items = checklist_items(capsys.readouterr().out)
    assert items["approving review before apply"] == (
        "todo",
        [
            "Required reviewers and `Prevent self-review` on dev-eu-apply",
            "(docs/setup-reference.md §Environment setup).",
        ],
    )


EVENT_ROW = "a repository Actions event policy allows shipmate's events (public repository)"
UNREAD = "Organization and enterprise policies are not read."
EVENT_POLICY_TODO = [
    "From 2026-12-02 GitHub blocks `pull_request_target` in a public repository unless an",
    "Actions event policy allows it. Add the missing events in Settings > Actions > Policies",
    "(docs/setup-reference.md#allow-shipmates-events-on-a-public-repository).",
    UNREAD,
]
NO_MATCH = ["No active policy restricts the events of `.github/workflows/shipmate.yml`."]
THREE_EVENTS = {"allowed_events": ["pull_request_target", "push", "workflow_dispatch"]}


def _policy(**over):
    return {**SAMPLE_POLICY, **over}


def _paths(include, exclude=()):
    return {"workflow_path": {"include": include, "exclude": list(exclude)}}


def _listed(policy):
    """A policy as `GET repos/{owner}/{repo}/actions/policies` lists it."""
    return {k: policy[k] for k in ("id", "name", "enforcement")}


def _event_row(monkeypatch, *policies, **over):
    """`_event_policy_item` over `policies`, each listed and readable at its own id."""
    routes = {
        POLICY_LIST: {"total_count": len(policies), "policies": [_listed(p) for p in policies]}
    }
    routes |= {f"{POLICIES}/{p['id']}": p for p in policies}
    fake = make_gh(routes)
    monkeypatch.setattr(onboard, "_run", fake)
    return onboard._event_policy_item(ctx(**over))[0], fake


def test_the_samples_policy_is_ok(monkeypatch):
    """Mutation: drop `push` from `SHIPMATE_EVENTS` and add `pull_request` in its place."""
    assert _event_row(monkeypatch, SAMPLE_POLICY)[0] == ("ok", EVENT_ROW, [UNREAD])


@pytest.mark.parametrize(
    ("policies", "lines"),
    [
        ([], NO_MATCH),
        ([_policy(enforcement="disabled")], NO_MATCH),
        (
            [
                _policy(
                    conditions=_paths(
                        [".github/workflows/shipmate.yml"], [".github/workflows/shipmate.yml"]
                    )
                )
            ],
            NO_MATCH,
        ),
        (
            [_policy(rules=[{"type": "restrict_action_events", "parameters": THREE_EVENTS}])],
            ["Policy Allow shipmate events does not allow issue_comment.", *EVENT_POLICY_TODO],
        ),
    ],
    ids=["none", "disabled", "excluded", "missing-event"],
)
def test_no_matching_policy_or_a_missing_event_is_todo(monkeypatch, policies, lines):
    """No match is the bare row the reconciler creates on; a missing event carries the steps.

    Mutations, each proven: ignore `enforcement`; ignore `exclude`; accept a policy
    allowing any one of the events; restore `*EVENT_POLICY_TODO` in `NO_POLICY_ROW`."""
    assert _event_row(monkeypatch, *policies)[0] == ("todo", EVENT_ROW, lines)


def test_a_policy_listed_as_disabled_is_not_read(monkeypatch):
    """Mutation: drop the list-level `enforcement` skip in `_policy_gaps`, reading the
    disabled policy's detail anyway."""
    row, fake = _event_row(monkeypatch, _policy(enforcement="disabled"))
    assert (row, fake.calls) == (
        ("todo", EVENT_ROW, NO_MATCH),
        [["gh", "api", POLICY_LIST]],
    )


def test_a_disabled_policy_listed_without_enforcement_is_judged_on_its_detail(monkeypatch):
    """Mutation: drop the `enforcement` test in `_policy_gap`."""
    disabled = _policy(enforcement="disabled")
    routes = {
        POLICY_LIST: {"total_count": 1, "policies": [{"id": 12890}]},
        f"{POLICIES}/12890": disabled,
    }
    monkeypatch.setattr(onboard, "_run", make_gh(routes))
    assert onboard._event_policy_item(ctx())[0] == ("todo", EVENT_ROW, NO_MATCH)


PATTERN = ["`repos/o/r/actions/policies/12890` names a workflow path pattern."]
UNSCOPED = ["`repos/o/r/actions/policies/12890` names no workflow path to include."]


@pytest.mark.parametrize(
    ("conditions", "lines"),
    [
        (_paths([".github/workflows/*.yml"]), PATTERN),
        (_paths([".github/workflows/shipmate.yml"], [".github/workflows/*"]), PATTERN),
        (_paths([".github/workflows/shipmate.ym?"]), PATTERN),
        (_paths([".github/workflows/[s]hipmate.yml"]), PATTERN),
        (_paths(["!.github/workflows/other.yml"]), PATTERN),
        (_paths([".github/workflows/shipmate.yml"], [".github/workflows/shipmate.ym?"]), PATTERN),
        (_paths([".github/workflows/shipmate.yml"], [".github/workflows/[s]hipmate.yml"]), PATTERN),
        (_paths([".github/workflows/shipmate.yml"], ["!.github/workflows/shipmate.yml"]), PATTERN),
        (_paths([".github/workflows/shipmate+x.yml"]), PATTERN),
        (_paths([".github/workflows/shipmate.yml"], [r".github\workflows\shipmate.yml"]), PATTERN),
        (_paths([]), UNSCOPED),
        ({"workflow_path": {"exclude": []}}, UNSCOPED),
    ],
    ids=[
        "include-star",
        "exclude-star",
        "include-question",
        "include-bracket",
        "include-negation",
        "exclude-question",
        "exclude-bracket",
        "exclude-negation",
        "include-plus",
        "exclude-backslash",
        "empty-include",
        "missing-include",
    ],
)
def test_a_policy_whose_scope_is_unprobed_cannot_be_checked(monkeypatch, conditions, lines):
    """GitHub's pattern matching and an unscoped policy's reach are unprobed.

    Mutations, each proven: test for `*` alone, so each `?`, `[` and `!` case reads as a
    literal path; the denylist (a leading `!`, or `*`, `?` or `[`) for the allowlist, so the `+`
    and backslash cases read as literal; drop the pattern test on `include`, reading the include
    patterns as paths;
    test `include` alone, so every exclude pattern is `ok`; drop the empty-`include` test, so
    both unscoped policies are `todo`.
    """
    assert _event_row(monkeypatch, _policy(conditions=conditions))[0] == (
        "cannot check",
        EVENT_ROW,
        lines,
    )


def test_a_policy_path_of_allowlisted_characters_is_literal(monkeypatch):
    """Mutation: drop `-` or `_` from `_LITERAL_PATH` -- `cannot check`."""
    paths = _paths([".github/workflows/shipmate.yml", ".github/workflows/my_other-flow.v2.yml"])
    assert _event_row(monkeypatch, _policy(conditions=paths))[0][0] == "ok"


def test_a_policy_list_longer_than_its_page_cannot_be_checked(monkeypatch):
    """The list is read as one page, so a `total_count` above what it returned leaves
    policies unread.

    Mutation: drop the `total_count` comparison, so the one listed policy reads `ok`.
    """
    routes = {
        POLICY_LIST: {"total_count": 2, "policies": [_listed(SAMPLE_POLICY)]},
        f"{POLICIES}/12890": SAMPLE_POLICY,
    }
    monkeypatch.setattr(onboard, "_run", make_gh(routes))
    assert onboard._event_policy_item(ctx())[0] == (
        "cannot check",
        EVENT_ROW,
        [f"`{POLICY_LIST}` lists 1 of 2 policies; onboard reads one page of 100."],
    )


def test_a_forbidden_policy_read_cannot_be_checked(monkeypatch):
    """Mutation: return `todo` instead of `_unread` when the list read fails."""
    denied = SystemExit(f"command failed (1): gh api {POLICY_LIST}\n{GH_403}")
    monkeypatch.setattr(onboard, "_run", make_gh({POLICY_LIST: denied}))
    assert onboard._event_policy_item(ctx())[0] == (
        "cannot check",
        EVENT_ROW,
        [f"`{POLICY_LIST}` could not be read: {GH_403}"],
    )


def test_a_policy_for_another_workflow_is_ignored(monkeypatch):
    """A `ci.yml` policy allowing nothing shipmate needs leaves the row `ok`.

    Mutation: replace `SHIPMATE_WORKFLOW not in include` in `_policy_gap` with `not include`.
    """
    ci = _policy(
        id=7,
        name="ci",
        conditions=_paths([".github/workflows/ci.yml"]),
        rules=[{"type": "restrict_action_events", "parameters": {"allowed_events": ["push"]}}],
    )
    assert _event_row(monkeypatch, SAMPLE_POLICY, ci)[0] == ("ok", EVENT_ROW, [UNREAD])


def test_every_matching_policy_must_allow_every_event(monkeypatch):
    """Mutation: `break` after the first matching policy."""
    second = _policy(
        id=8, name="narrow", rules=[{"type": "restrict_action_events", "parameters": THREE_EVENTS}]
    )
    assert _event_row(monkeypatch, SAMPLE_POLICY, second)[0] == (
        "todo",
        EVENT_ROW,
        ["Policy narrow does not allow issue_comment.", *EVENT_POLICY_TODO],
    )


def test_two_matching_policies_sharing_a_name_are_both_judged(monkeypatch):
    """Mutation: collect the gaps in a dict keyed by policy name, so the second policy's
    empty gap overwrites the first's."""
    only_push = {"type": "restrict_action_events", "parameters": {"allowed_events": ["push"]}}
    first = _policy(id=10, name="X", rules=[only_push])
    second = _policy(id=11, name="X")
    assert _event_row(monkeypatch, first, second)[0] == (
        "todo",
        EVENT_ROW,
        [
            "Policy X does not allow pull_request_target, issue_comment, workflow_dispatch.",
            *EVENT_POLICY_TODO,
        ],
    )


def test_a_policy_naming_shipmate_beside_another_path_must_allow_every_event(monkeypatch):
    """Mutation: match on `include != [SHIPMATE_WORKFLOW]`, ignoring a policy that names a
    second path."""
    wide = _policy(
        id=9,
        name="wide",
        conditions=_paths([".github/workflows/shipmate.yml", ".github/workflows/ci.yml"]),
        rules=[{"type": "restrict_action_events", "parameters": THREE_EVENTS}],
    )
    assert _event_row(monkeypatch, SAMPLE_POLICY, wide)[0] == (
        "todo",
        EVENT_ROW,
        ["Policy wide does not allow issue_comment.", *EVENT_POLICY_TODO],
    )


def test_a_failed_policy_read_cannot_be_checked(monkeypatch):
    """Mutation: `continue` instead of returning `_unread` when a policy's read fails."""
    detail = f"{POLICIES}/12890"
    denied = SystemExit(f"command failed (1): gh api {detail}\n{GH_403}")
    routes = {POLICY_LIST: {"total_count": 1, "policies": [_listed(SAMPLE_POLICY)]}, detail: denied}
    monkeypatch.setattr(onboard, "_run", make_gh(routes))
    assert onboard._event_policy_item(ctx())[0] == (
        "cannot check",
        EVENT_ROW,
        [f"`{detail}` could not be read: {GH_403}"],
    )


CREATED = {**onboard.EVENT_POLICY_BODY, "id": 31565}
CREATED_PATH = f"{POLICIES}/31565"
POLICY_POST_ARGV = ["gh", "api", "-X", "POST", POLICIES, "--input", "-"]
SUBJECT = "Actions event policy"
HOW = "(docs/setup-reference.md#allow-shipmates-events-on-a-public-repository)"
NO_POLICIES = {POLICY_LIST: {"total_count": 0, "policies": []}}


def _policy_routes(*policies):
    """The list and detail routes of `policies`, each listed and readable at its own id."""
    listed = {"total_count": len(policies), "policies": [_listed(p) for p in policies]}
    return {POLICY_LIST: listed} | {f"{POLICIES}/{p['id']}": p for p in policies}


def _reconcile_policy(monkeypatch, routes, **over):
    """`_reconcile_event_policy` over `routes`, with the published fence on the default branch
    unless `over` says otherwise, returning its ctx and the fake."""
    fake = make_gh(routes)
    monkeypatch.setattr(onboard, "_run", fake)
    run_ctx = ctx(**{"engine": ENGINE, "default_shim": ON_DEFAULT, **over})
    onboard._reconcile_event_policy(run_ctx)
    return run_ctx, fake


def _posts(fake):
    return [c for c in fake.calls if "-X" in c]


def test_no_matching_policy_creates_the_published_one_and_reads_it_back(monkeypatch):
    """Mutation: report `created` straight after the POST, without the read-back."""
    routes = {**NO_POLICIES, POLICY_POST: CREATED, CREATED_PATH: CREATED}
    run_ctx, fake = _reconcile_policy(monkeypatch, routes)
    assert fake.calls == [["gh", "api", POLICY_LIST], POLICY_POST_ARGV, ["gh", "api", CREATED_PATH]]
    assert json.loads(fake.stdin[1]) == onboard.EVENT_POLICY_BODY
    assert onboard.REPORT == [("created", SUBJECT, "Allow shipmate events (id 31565), read back")]
    assert run_ctx["event_policy_row"] is None


def test_a_policy_lacking_events_is_left_to_the_checklist(monkeypatch):
    """Mutations, each proven: create on any `todo` row; restore "Create one" in
    `EVENT_POLICY_TODO`."""
    narrow = _policy(rules=[{"type": "restrict_action_events", "parameters": THREE_EVENTS}])
    run_ctx, fake = _reconcile_policy(monkeypatch, _policy_routes(narrow))
    assert _posts(fake) == []
    assert onboard.REPORT == []
    assert run_ctx["event_policy_row"] == (
        "todo",
        EVENT_ROW,
        ["Policy Allow shipmate events does not allow issue_comment.", *EVENT_POLICY_TODO],
    )


NO_LIST = [f"`{POLICY_LIST}` answered no readable policy list."]
MALFORMED = [f"`{POLICIES}/12890` answered a malformed policy."]
UNJUDGED = "a policy has enforcement 'evaluate', which onboard does not judge."
OTHER_PATH = _policy(id=7, name="ci", conditions=_paths([".github/workflows/ci.yml"]))
NO_RULES = {k: v for k, v in SAMPLE_POLICY.items() if k != "rules"}


@pytest.mark.parametrize(
    ("routes", "lines"),
    [
        (_policy_routes(_policy(conditions=_paths([".github/workflows/*.yml"]))), PATTERN),
        (_policy_routes(_policy(conditions=_paths([]))), UNSCOPED),
        (
            {
                **_policy_routes(SAMPLE_POLICY),
                f"{POLICIES}/12890": SystemExit(f"command failed (1): gh api x\n{GH_403}"),
            },
            [f"`{POLICIES}/12890` could not be read: {GH_403}"],
        ),
        (
            {
                POLICY_LIST: {"total_count": 2, "policies": [_listed(SAMPLE_POLICY)]},
                f"{POLICIES}/12890": SAMPLE_POLICY,
            },
            [f"`{POLICY_LIST}` lists 1 of 2 policies; onboard reads one page of 100."],
        ),
        (
            {
                POLICY_LIST: {"total_count": True, "policies": [_listed(OTHER_PATH)]},
                f"{POLICIES}/7": OTHER_PATH,
            },
            NO_LIST,
        ),
        ({POLICY_LIST: {"total_count": 0, "policies": None}}, NO_LIST),
        (
            {
                POLICY_LIST: {
                    "total_count": 1,
                    "policies": [{"name": "x", "enforcement": "disabled"}],
                }
            },
            NO_LIST,
        ),
        (
            {
                POLICY_LIST: {
                    "total_count": 1,
                    "policies": [{"id": 0, "name": "x", "enforcement": "disabled"}],
                }
            },
            NO_LIST,
        ),
        (
            {
                POLICY_LIST: {
                    "total_count": 1,
                    "policies": [{"id": 12890, "name": "x", "enforcement": None}],
                },
                f"{POLICIES}/12890": SAMPLE_POLICY,
            },
            NO_LIST,
        ),
        ({**_policy_routes(SAMPLE_POLICY), f"{POLICIES}/12890": NO_RULES}, MALFORMED),
        ({**_policy_routes(SAMPLE_POLICY), f"{POLICIES}/12890": _policy(rules=[{}])}, MALFORMED),
        ({**_policy_routes(SAMPLE_POLICY), f"{POLICIES}/12890": _policy(rules=[None])}, MALFORMED),
        (
            _policy_routes(
                _policy(conditions={"workflow_path": {"include": ".github/workflows/shipmate.yml"}})
            ),
            MALFORMED,
        ),
        (
            _policy_routes(
                _policy(
                    rules=[
                        {"type": "restrict_action_events", "parameters": {"allowed_events": "push"}}
                    ]
                )
            ),
            MALFORMED,
        ),
        (
            _policy_routes(_policy(enforcement="evaluate")),
            [f"`{POLICY_LIST}`: {UNJUDGED}"],
        ),
        (
            {
                POLICY_LIST: {"total_count": 1, "policies": [{"id": 12890, "name": "x"}]},
                f"{POLICIES}/12890": _policy(enforcement="evaluate"),
            },
            [f"`{POLICIES}/12890`: {UNJUDGED}"],
        ),
    ],
    ids=[
        "pattern-include",
        "empty-include",
        "unread-detail",
        "partial-list",
        "bool-total",
        "null-policies",
        "entry-without-id",
        "entry-zero-id",
        "null-listed-enforcement",
        "detail-without-rules",
        "empty-rule",
        "null-rule",
        "string-include",
        "string-allowed-events",
        "listed-evaluate",
        "detail-evaluate",
    ],
)
def test_an_unjudgeable_policy_creates_nothing(monkeypatch, routes, lines):
    """Anything the list or a detail leaves unknown is the checklist's `cannot check` row.

    Mutations, each proven: create whenever the row is not `ok`; restore
    `listed.get("policies") or []`; restore the `total != len(entries)` check alone; drop the
    `id` check; drop its `> 0`; drop the listed-`enforcement` check; drop the rule-shape
    check (`[{}]` reads as no match and POSTs); drop the `allowed_events` list-of-strings
    check; return `True` for any `conditions` shape (a string `include` reads as a substring
    match); accept any string `enforcement` in the list, then in the detail (`evaluate` reads
    as not active: the listed case reports `differs`, the detail case POSTs)."""
    run_ctx, fake = _reconcile_policy(monkeypatch, routes)
    assert _posts(fake) == []
    assert onboard.REPORT == []
    assert run_ctx["event_policy_row"] == ("cannot check", EVENT_ROW, lines)


DIFFERS = (
    "differs",
    SUBJECT,
    (
        "a policy named Allow shipmate events exists but does not allow shipmate's events for "
        ".github/workflows/shipmate.yml (disabled, or another path or events). Fix or delete it "
        "in Settings > Actions > Policies, then run again"
    ),
)
UNNAMED = (
    "cannot check",
    SUBJECT,
    (
        "the policy list names a policy without a name, so the name cannot be checked. Create "
        f"it by hand {HOW}"
    ),
)


@pytest.mark.parametrize(
    ("routes", "line", "code"),
    [
        (_policy_routes(_policy(enforcement="disabled")), DIFFERS, 2),
        (_policy_routes(_policy(conditions=_paths([".github/workflows/ci.yml"]))), DIFFERS, 2),
        (
            {POLICY_LIST: {"total_count": 1, "policies": [{"id": 7, "enforcement": "disabled"}]}},
            UNNAMED,
            0,
        ),
    ],
    ids=["disabled", "other-path", "unnamed"],
)
def test_a_listed_name_is_reported_not_created(monkeypatch, routes, line, code):
    """Policy names are unique per repository, so a POST over a taken name cannot succeed.

    Mutations, each proven: drop the name check; skip unnamed entries."""
    run_ctx, fake = _reconcile_policy(monkeypatch, routes)
    assert _posts(fake) == []
    assert [line] == onboard.REPORT
    assert run_ctx["event_policy_row"] is None
    assert onboard._exit_code() == code


def _unconfirmed(reason):
    return (
        f"the create could not be confirmed: {reason}. It may have made the policy: look for "
        f"Allow shipmate events in gh api {POLICIES} before running again or creating it by "
        f"hand {HOW}"
    )


def _unread_back(reason):
    return (
        f"policy 31565 was created but {reason}. Check it with gh api {CREATED_PATH}, or delete "
        "it and run again"
    )


GH_422 = "gh: Validation Failed (HTTP 422)"
GH_404 = "gh: Not Found (HTTP 404)"
TIMED_OUT = f"gh did not answer within 30 s: {POLICY_POST}"
NO_ID = "the answer has no positive integer id"
OTHER_FIELDS = "reads back other fields"


@pytest.mark.parametrize(
    ("post", "back", "detail"),
    [
        (SystemExit(f"command failed (1): {POLICY_POST}\n{GH_422}"), None, _unconfirmed(GH_422)),
        (SystemExit(f"command failed (1): {POLICY_POST}\n{GH_403}"), None, _unconfirmed(GH_403)),
        (GhTimeout(TIMED_OUT), None, _unconfirmed(TIMED_OUT)),
        (Raw("not json"), None, _unconfirmed("the answer is not JSON")),
        (onboard.EVENT_POLICY_BODY, None, _unconfirmed(NO_ID)),
        ({**CREATED, "id": 0}, None, _unconfirmed(NO_ID)),
        ({**CREATED, "id": True}, None, _unconfirmed(NO_ID)),
        (
            CREATED,
            SystemExit(f"command failed (1): gh api {CREATED_PATH}\n{GH_404}"),
            _unread_back(f"could not be read: {GH_404}"),
        ),
        (CREATED, [CREATED], _unread_back(OTHER_FIELDS)),
        (
            CREATED,
            {**CREATED, "rules": [{"type": "restrict_action_events", "parameters": THREE_EVENTS}]},
            _unread_back(OTHER_FIELDS),
        ),
    ],
    ids=[
        "post-422",
        "post-403",
        "post-timeout",
        "post-not-json",
        "no-id",
        "zero-id",
        "bool-id",
        "read-back-404",
        "read-back-not-a-mapping",
        "read-back-missing-event",
    ],
)
def test_an_unconfirmed_create_cannot_be_checked(monkeypatch, sleeps, post, back, detail):
    """A create is sent once and is `created` only when its read-back matches; anything else is
    `cannot check` with exit 0, since a failed POST may still have landed.

    Mutations, each proven: map 422 to `differs`; send the POST through `retried` (three
    POSTs on the timeout); catch only `SystemExit`; `isinstance(id, int)`; drop the read-back;
    drop the field comparison."""
    routes = {**NO_POLICIES, POLICY_POST: post, f"{POLICIES}/True": ABSENT}
    if back is not None:
        routes[CREATED_PATH] = back
    _run_ctx, fake = _reconcile_policy(monkeypatch, routes)
    assert _posts(fake) == [POLICY_POST_ARGV]
    assert [("cannot check", SUBJECT, detail)] == onboard.REPORT
    assert onboard._exit_code() == 0


def _contents(text):
    """A contents API answer for a file holding `text`."""
    return {
        "type": "file",
        "encoding": "base64",
        "content": base64.b64encode(text.encode()).decode(),
    }


#: The published fence as the default branch would hold it, at this run's pin and at another.
ON_DEFAULT = _contents(onboard._render(PAGE, "a" * 40, "v0.26.0", "main"))
OLD_PIN_ON_DEFAULT = _contents(onboard._render(PAGE, "b" * 40, "v0.25.0", "main"))


def _held_back(reason):
    return (
        "todo",
        SUBJECT,
        (
            f"not created, because {reason}, and the policy lets that file's events run. Create "
            f"it by hand {HOW}, or run onboard again once shipmate.yml matching the fence is on "
            "main"
        ),
    )


ON_MAIN = ".github/workflows/shipmate.yml on main"


@pytest.mark.parametrize("dry", [False, True], ids=["real", "dry-run"])
@pytest.mark.parametrize(
    ("default_shim", "line"),
    [
        (None, _held_back(".github/workflows/shipmate.yml is not on main")),
        (_contents("name: other\n"), _held_back(f"{ON_MAIN} differs from the published fence")),
        (
            {"type": "file", "encoding": "none", "content": ""},
            _held_back(f"{ON_MAIN} could not be read"),
        ),
        ({**ON_DEFAULT, "content": "////"}, _held_back(f"{ON_MAIN} could not be read")),
        ({"type": "dir"}, _held_back(f"{ON_MAIN} could not be read")),
    ],
    ids=["absent", "different", "too-large", "not-utf8", "not-a-file"],
)
def test_the_policy_waits_for_the_published_file_on_the_default_branch(
    monkeypatch, default_shim, line, dry
):
    """The policy lets the default branch's `shipmate.yml` events run, so a copy there that is
    absent, unreadable or not the fence gets the manual step instead of a create, in a dry run
    too, with exit 0.

    Mutation: drop the `_default_shim_gap` gate in `_reconcile_event_policy`."""
    monkeypatch.setattr(onboard, "_DRY", dry)
    _run_ctx, fake = _reconcile_policy(monkeypatch, NO_POLICIES, default_shim=default_shim)
    assert _posts(fake) == []
    assert [line] == onboard.REPORT
    assert onboard._exit_code() == 0


def test_the_published_file_on_the_default_branch_lets_the_policy_be_created(monkeypatch):
    """A default-branch copy equal to the fence, pins aside, is the file `_reconcile_shim`
    calls `ok` or `pin-only`.

    Mutation: compare without `_depin`, so the old-pin copy is held back."""
    routes = {**NO_POLICIES, POLICY_POST: CREATED, CREATED_PATH: CREATED}
    _run_ctx, fake = _reconcile_policy(monkeypatch, routes, default_shim=OLD_PIN_ON_DEFAULT)
    assert _posts(fake) == [POLICY_POST_ARGV]
    assert onboard.REPORT == [("created", SUBJECT, "Allow shipmate events (id 31565), read back")]


def test_main_hands_the_default_branch_file_to_the_policy(monkeypatch, tmp_path):
    """Mutation: store None as `ctx["default_shim"]` in `main`, so the run holds back."""
    routes = {REMOTE_SHIM: ON_DEFAULT}
    run_main(monkeypatch, tmp_path, routes, [])
    assert [r for r in onboard.REPORT if r[1] == SUBJECT] == [
        ("created", SUBJECT, "Allow shipmate events (id 31565), read back")
    ]


def test_a_private_repository_reports_its_policy_ok(monkeypatch):
    """Mutation: drop the `is_private` return, reading an unrouted list."""
    run_ctx, fake = _reconcile_policy(monkeypatch, {}, is_private=True)
    assert fake.calls == []
    assert onboard.REPORT == [("ok", SUBJECT, "")]
    assert run_ctx["event_policy_row"] is None


def test_the_required_events_are_the_fences_on_events():
    """`SHIPMATE_EVENTS` is hand-written; the published `shipmate` fence is the source.

    Mutation: drop `issue_comment` from `SHIPMATE_EVENTS`.
    """
    fence = load_workflow_text(onboard._fence(PAGE, "shipmate"))
    assert sorted(onboard.SHIPMATE_EVENTS) == sorted(fence["on"])


def test_codeowners_outside_github_is_found_but_not_matched(tmp_path):
    """GitHub reads `CODEOWNERS` from `.github/`, the root or `docs/`; which paths an entry
    covers is not reimplemented here.

    Mutation: drop `docs/CODEOWNERS` from `CODEOWNERS_PATHS`.
    """
    item = "CODEOWNERS entry covering the IaC, workflows, shipmate-config.yml and CODEOWNERS"
    assert onboard._codeowners_item(ctx(root=tmp_path)) == (
        "todo",
        item,
        ["Add one in `.github/CODEOWNERS`."],
    )
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "CODEOWNERS").write_text("* @o/ops\n", encoding="utf-8")
    assert onboard._codeowners_item(ctx(root=tmp_path)) == (
        "cannot check",
        item,
        ["`docs/CODEOWNERS` exists. Which paths it covers is GitHub's matching, not this run's."],
    )


CODEOWNERS_ITEM = "CODEOWNERS entry covering the IaC, workflows, shipmate-config.yml and CODEOWNERS"
COMMENTS_ONLY = "# owners\n\n   # none yet\n"
#: The whole item for a comment-only `.github/CODEOWNERS` under code-owner review, hand-written.
NO_OWNERS_ITEM = (
    "todo",
    CODEOWNERS_ITEM,
    [
        "`.github/CODEOWNERS` in this working tree holds no rule line, so no path has a",
        "code owner and the code-owner review the `pull_request` rule on `main` requires",
        "holds no pull request: GitHub asks an owner only for changed files an entry",
        "owns. Add an entry covering the paths the IaC lives in (docs/hardening.md #3 to",
        "#5).",
    ],
)
GITHUB_DIR_EXISTS = (
    "cannot check",
    CODEOWNERS_ITEM,
    ["`.github/CODEOWNERS` exists. Which paths it covers is GitHub's matching, not this run's."],
)


def write_codeowners(root, files):
    for path, text in files.items():
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_text(text, encoding="utf-8")


def test_code_owner_review_over_a_codeowners_with_no_rule_line_is_todo(tmp_path):
    """Mutation: count a `#` line as a rule in `codeowners_rules`."""
    write_codeowners(tmp_path, {".github/CODEOWNERS": COMMENTS_ONLY})
    assert onboard._codeowners_item(ctx(root=tmp_path, code_owner_review=True)) == NO_OWNERS_ITEM


def test_code_owner_review_over_a_codeowners_with_a_rule_line_cannot_be_checked(tmp_path):
    """Mutation: return the `todo` whatever the file holds."""
    write_codeowners(tmp_path, {".github/CODEOWNERS": COMMENTS_ONLY + "* @o/ops\n"})
    assert onboard._codeowners_item(ctx(root=tmp_path, code_owner_review=True)) == (
        GITHUB_DIR_EXISTS
    )


def test_code_owner_review_with_no_codeowners_is_todo_naming_the_absence(tmp_path):
    """Mutation: keep today's bare `Add one in` line ahead of the code-owner check."""
    assert onboard._codeowners_item(ctx(root=tmp_path, code_owner_review=True)) == (
        "todo",
        CODEOWNERS_ITEM,
        [
            "no `CODEOWNERS` file is in this working tree (`.github/`, the root or `docs/`),",
            "so no path has a code owner and the code-owner review the `pull_request` rule on",
            "`main` requires holds no pull request: GitHub asks an owner only for changed",
            "files an entry owns. Add an entry covering the paths the IaC lives in",
            "(docs/hardening.md #3 to #5).",
        ],
    )


def test_without_code_owner_review_a_comment_only_codeowners_is_as_before(tmp_path):
    """Mutation: drop the `code_owner_review` check, so the file is judged and reported."""
    write_codeowners(tmp_path, {".github/CODEOWNERS": COMMENTS_ONLY})
    assert onboard._codeowners_item(ctx(root=tmp_path)) == GITHUB_DIR_EXISTS


def test_the_first_codeowners_in_github_order_is_the_one_judged(tmp_path):
    """Mutation: read `CODEOWNERS` first in `CODEOWNERS_PATHS`."""
    write_codeowners(tmp_path, {".github/CODEOWNERS": COMMENTS_ONLY, "CODEOWNERS": "* @o/ops\n"})
    assert onboard._codeowners_item(ctx(root=tmp_path, code_owner_review=True)) == NO_OWNERS_ITEM


def test_the_ruleset_reconciler_stores_the_code_owner_flag(monkeypatch):
    """Mutation: unpack the flag into `_` in `_reconcile_ruleset`."""
    rules = [{"type": "pull_request", "parameters": {"require_code_owner_review": True}}]
    monkeypatch.setattr(onboard, "_run", make_gh({RULES: rules}))
    c = ctx()
    onboard._reconcile_ruleset(c)
    assert c["code_owner_review"] is True


LOCK_ITEM = "Provider lock files"


def lock_run(tracked):
    """A fake `_run` answering `git ls-files -z -- ':(top)*.terraform.lock.hcl'` as git does:
    every path in `tracked`, relative to the working directory, each NUL-terminated."""

    def _run(args, secrets=(), stdin=None):
        assert args == ["git", "ls-files", "-z", "--", ":(top)*.terraform.lock.hcl"], args
        return "".join(f"{path}\0" for path in sorted(tracked))

    return _run


def test_the_lock_item_is_ok_when_every_stack_tracks_its_lock(monkeypatch, tmp_path):
    """No lock is on disk: a tracked lock absent from the working tree gets no content verdict.

    Mutation: split the `git ls-files -z` output on a newline, which matches no path. Or
    flag a tracked lock that is not on disk as cache-written.
    """
    monkeypatch.chdir(tmp_path)
    stacks = ["a", "b", "c"]
    tracked = {f"{s}/.terraform.lock.hcl" for s in stacks}
    monkeypatch.setattr(onboard, "_run", lock_run(tracked))
    assert onboard._lock_files_item(ctx(root=tmp_path, stacks=stacks)) == ("ok", LOCK_ITEM, [])


def test_the_lock_item_names_each_stack_without_a_tracked_lock(monkeypatch, tmp_path):
    """Mutation: replace the tracked-file check with `is_file()` on the lock path, which
    reads `c`'s lock on disk as committed although git does not track it. Or drop the item's
    `sorted`, which names `c` before `a`.
    """
    monkeypatch.chdir(tmp_path)
    for s in ("a", "b", "c"):
        (tmp_path / s).mkdir()
        (tmp_path / s / ".terraform.lock.hcl").write_text("", encoding="utf-8")
    monkeypatch.setattr(onboard, "_run", lock_run({"b/.terraform.lock.hcl"}))
    assert onboard._lock_files_item(ctx(root=tmp_path, stacks=["c", "b", "a"])) == (
        "todo",
        LOCK_ITEM,
        [
            "2 of 3 stack(s) have no git-tracked `.terraform.lock.hcl`,",
            "so the provider cache serves none of them. Remove any `.gitignore` entry for the",
            "file first, since git refuses to add an ignored path:",
            "  a",
            "  c",
            "In each, run `tofu init -backend=false`, then",
            "`tofu providers lock -platform=linux_amd64`, and commit the file.",
        ],
    )


def test_the_lock_item_names_ten_stacks_and_counts_the_rest(monkeypatch, tmp_path):
    """Mutation: drop the ten-path cap, which names all twelve."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(onboard, "_run", lock_run(set()))
    stacks = [f"s{i:02}" for i in range(12)]
    assert onboard._lock_files_item(ctx(root=tmp_path, stacks=stacks)) == (
        "todo",
        LOCK_ITEM,
        [
            "12 of 12 stack(s) have no git-tracked `.terraform.lock.hcl`,",
            "so the provider cache serves none of them. Remove any `.gitignore` entry for the",
            "file first, since git refuses to add an ignored path:",
            "  s00",
            "  s01",
            "  s02",
            "  s03",
            "  s04",
            "  s05",
            "  s06",
            "  s07",
            "  s08",
            "  s09",
            "  and 2 more",
            "In each, run `tofu init -backend=false`, then",
            "`tofu providers lock -platform=linux_amd64`, and commit the file.",
        ],
    )


def test_the_lock_item_resolves_stacks_against_the_working_directory(monkeypatch, tmp_path):
    """`terramate list` and `git ls-files` both print paths relative to the directory they
    ran in, so a stack above it matches its lock as `../infra` and is named as printed.

    Mutation: resolve each stack to a root-relative path with `os.path.relpath(cwd / s,
    root)`, which reads `infra`'s tracked lock as missing and names `stacks/app`.
    """
    (tmp_path / "stacks").mkdir()
    monkeypatch.chdir(tmp_path / "stacks")
    monkeypatch.setattr(onboard, "_run", lock_run({"../infra/.terraform.lock.hcl"}))
    assert onboard._lock_files_item(ctx(root=tmp_path, stacks=["app", "../infra"])) == (
        "todo",
        LOCK_ITEM,
        [
            "1 of 2 stack(s) have no git-tracked `.terraform.lock.hcl`,",
            "so the provider cache serves none of them. Remove any `.gitignore` entry for the",
            "file first, since git refuses to add an ignored path:",
            "  app",
            "In each, run `tofu init -backend=false`, then",
            "`tofu providers lock -platform=linux_amd64`, and commit the file.",
        ],
    )


#: Provider blocks shaped as OpenTofu 1.12 writes them: a registry read records both hash
#: kinds, a `tofu init` through `plugin_cache_may_break_dependency_lock_file` one `h1:`.
REGISTRY_NULL = """provider "registry.opentofu.org/hashicorp/null" {
  version = "3.2.4"
  hashes = [
    "h1:AAAA=",
    "h1:BBBB=",
    "zh:1111",
    "zh:2222",
  ]
}
"""
REGISTRY_RANDOM = """provider "registry.opentofu.org/hashicorp/random" {
  version = "3.7.2"
  hashes = [
    "h1:CCCC=",
    "zh:3333",
  ]
}
"""
CACHE_RANDOM = """provider "registry.opentofu.org/hashicorp/random" {
  version = "3.7.2"
  hashes = [
    "h1:CCCC=",
  ]
}
"""
CACHE_WRITTEN_LINES = [
    "1 of 2 stack(s) track a `.terraform.lock.hcl` without the",
    "registry's `zh:` hashes, as a `tofu init` through a plugin cache writes it, so",
    "the runner's provider cache cannot use it:",
    "  b",
    "In each, run `tofu init -backend=false`, then",
    "`tofu providers lock -platform=linux_amd64`, and commit the file.",
]


def write_locks(root, locks):
    for stack, text in locks.items():
        (root / stack).mkdir()
        (root / stack / ".terraform.lock.hcl").write_text(text, encoding="utf-8")
    return lock_run({f"{s}/.terraform.lock.hcl" for s in locks})


def test_a_lock_with_only_h1_hashes_is_flagged(monkeypatch, tmp_path):
    """Mutation: accept a block carrying any `"h1:` entry, which reads `b` as `ok`."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(
        onboard, "_run", write_locks(tmp_path, {"a": REGISTRY_NULL, "b": CACHE_RANDOM})
    )
    assert onboard._lock_files_item(ctx(root=tmp_path, stacks=["a", "b"])) == (
        "todo",
        LOCK_ITEM,
        CACHE_WRITTEN_LINES,
    )


def test_one_cache_written_provider_block_flags_a_mixed_lock(monkeypatch, tmp_path):
    """One cache miss gives a lock whose other blocks came from the registry.

    Mutation: look for `"zh:` in the whole file instead of per `provider` block, which
    reads `b` as `ok`.
    """
    monkeypatch.chdir(tmp_path)
    locks = {"a": REGISTRY_NULL + "\n" + REGISTRY_RANDOM, "b": REGISTRY_NULL + "\n" + CACHE_RANDOM}
    monkeypatch.setattr(onboard, "_run", write_locks(tmp_path, locks))
    assert onboard._lock_files_item(ctx(root=tmp_path, stacks=["a", "b"])) == (
        "todo",
        LOCK_ITEM,
        CACHE_WRITTEN_LINES,
    )


def test_a_registry_written_lock_is_ok(monkeypatch, tmp_path):
    """Mutation: flag a block that carries `"zh:` instead of one that lacks it, which
    flags `a`."""
    monkeypatch.chdir(tmp_path)
    locks = {"a": REGISTRY_NULL + "\n" + REGISTRY_RANDOM}
    monkeypatch.setattr(onboard, "_run", write_locks(tmp_path, locks))
    assert onboard._lock_files_item(ctx(root=tmp_path, stacks=["a"])) == ("ok", LOCK_ITEM, [])


def test_a_missing_lock_and_a_cache_written_one_get_one_sentence_each(monkeypatch, tmp_path):
    """Each sentence names only its own stacks; one remedy serves both.

    Mutation: list the cache-written stacks under the missing-lock sentence, which names
    `b` there and drops the second sentence.
    """
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(onboard, "_run", write_locks(tmp_path, {"b": CACHE_RANDOM}))
    assert onboard._lock_files_item(ctx(root=tmp_path, stacks=["c", "b", "a"])) == (
        "todo",
        LOCK_ITEM,
        [
            "2 of 3 stack(s) have no git-tracked `.terraform.lock.hcl`,",
            "so the provider cache serves none of them. Remove any `.gitignore` entry for the",
            "file first, since git refuses to add an ignored path:",
            "  a",
            "  c",
            "1 of 3 stack(s) track a `.terraform.lock.hcl` without the",
            "registry's `zh:` hashes, as a `tofu init` through a plugin cache writes it, so",
            "the runner's provider cache cannot use it:",
            "  b",
            "In each, run `tofu init -backend=false`, then",
            "`tofu providers lock -platform=linux_amd64`, and commit the file.",
        ],
    )


def test_a_stack_in_two_environments_is_counted_once(monkeypatch, tmp_path, capsys):
    """The item names each managed stack once, whatever the number of environments tagging it.

    Mutation: build `ctx["stacks"]` from the `stacks_by_env` values without deduplicating,
    which lists `a` twice.
    """
    membership = (
        {"dev-eu": ["a", "b"], "dev-us": ["a"]},
        {"a": ["env/dev-eu", "env/dev-us"], "b": ["env/dev-eu"]},
    )
    dev_us = {
        "repos/o/r/environments/dev-us": ABSENT,
        "repos/o/r/environments/dev-us-plan": ABSENT,
        "repos/o/r/environments/dev-us-apply": ABSENT,
        "repos/o/r/environments/dev-us-apply/deployment-branch-policies": ABSENT,
    }
    run_main(monkeypatch, tmp_path, dev_us, ["--dry-run"], membership=membership)
    items = checklist_items(checklist_of(capsys.readouterr().out))
    assert items[LOCK_ITEM] == (
        "todo",
        [
            "2 of 2 stack(s) have no git-tracked `.terraform.lock.hcl`,",
            "so the provider cache serves none of them. Remove any `.gitignore` entry for the",
            "file first, since git refuses to add an ignored path:",
            "  a",
            "  b",
            "In each, run `tofu init -backend=false`, then",
            "`tofu providers lock -platform=linux_amd64`, and commit the file.",
        ],
    )


def test_the_lock_item_names_managed_stacks_only(monkeypatch, tmp_path, capsys):
    """An untagged stack is never planned, so its lock file is not this run's to ask for.

    Mutation: build `ctx["stacks"]` from `tags_by_stack`, which names `b` too.
    """
    membership = ({"dev-eu": ["a"]}, {"a": ["env/dev-eu"], "b": []})
    run_main(monkeypatch, tmp_path, {}, ["--dry-run"], membership=membership)
    items = checklist_items(checklist_of(capsys.readouterr().out))
    assert items[LOCK_ITEM] == (
        "todo",
        [
            "1 of 1 stack(s) have no git-tracked `.terraform.lock.hcl`,",
            "so the provider cache serves none of them. Remove any `.gitignore` entry for the",
            "file first, since git refuses to add an ignored path:",
            "  a",
            "In each, run `tofu init -backend=false`, then",
            "`tofu providers lock -platform=linux_amd64`, and commit the file.",
        ],
    )


def test_onboard_scans_the_whole_tree_with_the_env_tag_check_on(monkeypatch):
    """Mutation: `_env_membership` passes `check_names=False`."""
    calls = []

    def membership(all_stacks=False, base="", check_names=True):
        calls.append({"all_stacks": all_stacks, "base": base, "check_names": check_names})
        return {}, {}

    monkeypatch.setattr(onboard.bm, "env_membership", membership)
    onboard._env_membership()
    assert calls == [{"all_stacks": True, "base": "", "check_names": True}]


def test_an_untagged_stack_is_adopted_through_the_real_membership(monkeypatch, tmp_path, capsys):
    """`onboard` scans the whole tree through build-matrix's own `env_membership`: an
    untagged stack beside a tagged one is named in the notice, and the run goes on.

    Mutation: restore the refusal of an untagged stack in build-matrix's `env_membership`.
    """
    monkeypatch.setattr(onboard.bm, "_list_stacks", lambda all_stacks, base: ["a", "b"])
    monkeypatch.setattr(onboard.bm, "all_tags", lambda: {"a": ["env/dev-eu"], "b": []})
    _, exc = run_main(monkeypatch, tmp_path, {}, ["--dry-run"], membership=None)
    assert exc.code == 0
    assert (
        "::notice::1 stack(s) carry neither an env/* tag nor shipmate/local "
        "and are not managed by shipmate: b" in capsys.readouterr().out.splitlines()
    )


PRDO_ROUTES = {
    "repos/o/r/environments/prdo": ABSENT,
    "repos/o/r/environments/prdo-plan": ABSENT,
    "repos/o/r/environments/prdo-apply": ABSENT,
    "repos/o/r/environments/prdo-apply/deployment-branch-policies": ABSENT,
}


def test_a_table_entry_no_stack_tags_is_named_on_the_table_item(monkeypatch, tmp_path, capsys):
    """The union provisions a mistyped entry too, so the table item names it. env-config's
    unused-entry warning stays silent: it says to remove an entry the docs ask the consumer to
    declare before tagging.

    Mutation: drop the table-only detail line -- the item has no details.
    Mutation: restore a `len(untagged) == 1` branch with its own wording -- the lines differ.
    Mutation: pass `tagged` to `_table_item`'s `ec.validate` again -- the warning prints.
    """
    write_table(tmp_path, "  prdo:\n    vars: {TF_VAR_env: prdo}\n")
    run_main(monkeypatch, tmp_path, PRDO_ROUTES, ["--dry-run"])
    out = capsys.readouterr().out
    assert checklist_items(checklist_of(out))["`.github/shipmate-config.yml`"] == (
        "ok",
        [
            "Provisioned for prdo, which no stack tags yet: the first pull request tagging a",
            "stack into an environment deploys under its protection. Fix a misspelled name in",
            "its entry.",
        ],
    )
    assert not [ln for ln in out.splitlines() if ln.startswith("::warning::")]


def _table_only_detail(*names):
    """`_table_item`'s detail for a tagged `dev-eu` plus table-only `names`."""
    entries = "".join(f"  {n}:\n    vars: {{TF_VAR_env: {n}}}\n" for n in ("dev-eu", *names))
    table = ec.parse_table(f"layout: tf_vars\nenvironments:\n{entries}")
    verdict, _, details = onboard._table_item(ctx(table=table, envs=sorted(["dev-eu", *names])))
    assert verdict == "ok"
    return details


@pytest.mark.parametrize(
    ("names", "sentence"),
    [
        (
            ("production-eu-central",),
            (
                "Provisioned for production-eu-central, which no stack tags yet: the first pull "
                "request tagging a stack into an environment deploys under its protection. Fix a "
                "misspelled name in its entry."
            ),
        ),
        (
            ("prdo", "production-eu-central", "qa"),
            (
                "Provisioned for prdo, production-eu-central, qa, which no stack tags yet: the "
                "first "
                "pull request tagging a stack into an environment deploys under its protection. "
                "Fix a misspelled name in its entry."
            ),
        ),
    ],
    ids=["one", "several"],
)
def test_the_table_only_detail_wraps_the_whole_sentence_at_80(names, sentence):
    """`one` and `several` count the table-only names; both render the one wording.

    Mutation: restore a `len(untagged) == 1` branch with its own wording -- `one` reddens.
    Mutation: `width=100` -- both redden."""
    details = _table_only_detail(*names)
    assert all(len(line) <= 80 for line in details)
    assert " ".join(details) == sentence


@pytest.mark.parametrize("layout", ["workspace", "folder"])
def test_a_table_declaring_no_environments_is_ok(layout):
    """Only `tf_vars` needs an entry per environment; the other layouts may declare none.

    Mutation: read `ctx["table"]["environments"]` by subscript -- `KeyError`.
    """
    table = ec.parse_table(f"layout: {layout}\n")
    assert onboard._table_item(ctx(table=table)) == ("ok", "`.github/shipmate-config.yml`", [])


def test_a_table_whose_entries_are_all_tagged_has_no_detail():
    """Mutation: name every environment, tagged or not -- `dev-eu` is listed."""
    table = ec.parse_table(
        "layout: tf_vars\n\nenvironments:\n  dev-eu:\n    vars: {TF_VAR_env: dev-eu}\n"
    )
    assert onboard._table_item(ctx(table=table)) == ("ok", "`.github/shipmate-config.yml`", [])


def test_a_table_entry_is_provisioned_before_any_stack_tags_it(monkeypatch, tmp_path, capsys):
    """It is provisioned before the first pull request tagging a stack into it merges.
    Otherwise `verify-environments` refuses its apply on a missing `<env>-apply`, and a
    `split: false` entry's bare binding has no deployment branch policy.

    Mutation: derive `envs` from `stacks_by_env` alone.
    """
    (tmp_path / ".github").mkdir()
    (tmp_path / ".github" / "shipmate-config.yml").write_text(
        "layout: tf_vars\n\nenvironments:\n  prod:\n    vars: {TF_VAR_env: prod}\n",
        encoding="utf-8",
        newline="\n",
    )
    routes = {k.replace("prdo", "prod"): v for k, v in PRDO_ROUTES.items()}
    _, exc = run_main(monkeypatch, tmp_path, routes, ["--dry-run"], membership=({}, {}))
    assert exc.code == 0
    assert "environments: prod" in capsys.readouterr().out.splitlines()
    assert _would_create("prod") == ["prod-plan", "prod-apply", "prod-apply branch policy"]


def test_no_tagged_stack_and_no_table_binds_nothing(monkeypatch, tmp_path, capsys):
    """Mutations: print the empty join, `environments: `; label the second line `shared:`."""
    _, exc = run_main(monkeypatch, tmp_path, {}, ["--dry-run"], membership=({}, {"a": []}))
    assert exc.code == 0
    lines = capsys.readouterr().out.splitlines()
    assert "environments: (none)" in lines
    assert "shared (split: false): (none)" in lines


UNMANAGED_ITEM = "unmanaged stacks"
STACK_TAGS_ITEM = "stack tags"


def test_an_untagged_stack_is_listed_and_the_run_exits_0(monkeypatch, tmp_path, capsys):
    """Mutation: `_unmanaged_item` also calls `report("differs", ...)` -- the run exits 2."""
    membership = ({"dev-eu": ["a"]}, {"a": ["env/dev-eu"], "b": []})
    _, exc = run_main(monkeypatch, tmp_path, {}, ["--dry-run"], membership=membership)
    assert exc.code == 0
    assert checklist_items(checklist_of(capsys.readouterr().out))[UNMANAGED_ITEM] == (
        "todo",
        [
            "1 stack(s) carry neither an `env/*` tag nor `shipmate/local`:",
            "  b",
            "shipmate runs no stack without an `env/*` tag. A stack kept out on purpose",
            "carries `shipmate/local`.",
        ],
    )


def test_a_local_stack_is_not_listed_as_unmanaged():
    """Mutation: list `bm.unmanaged_stacks` unfiltered -- `a` is named and counted."""
    tags_by_stack = {"a": ["shipmate/local"], "b": []}
    assert onboard._unmanaged_item(ctx(tags_by_stack=tags_by_stack)) == (
        "todo",
        UNMANAGED_ITEM,
        [
            "1 stack(s) carry neither an `env/*` tag nor `shipmate/local`:",
            "  b",
            "shipmate runs no stack without an `env/*` tag. A stack kept out on purpose",
            "carries `shipmate/local`.",
        ],
    )


def test_only_local_stacks_report_no_unmanaged_stack():
    """Mutation: list `bm.unmanaged_stacks` unfiltered -- the item is `todo`."""
    tags_by_stack = {"a": ["shipmate/local"], "c": ["env/dev-eu"]}
    assert onboard._unmanaged_item(ctx(tags_by_stack=tags_by_stack)) == (
        "ok",
        UNMANAGED_ITEM,
        [],
    )


def test_more_than_ten_unmanaged_stacks_name_ten_and_count_the_rest():
    """Mutation: `_stack_list`'s slice `[:10]` to `[:11]` -- `s10` is named."""
    tags_by_stack = {f"s{i:02}": [] for i in range(12)}
    assert onboard._unmanaged_item(ctx(tags_by_stack=tags_by_stack)) == (
        "todo",
        UNMANAGED_ITEM,
        [
            "12 stack(s) carry neither an `env/*` tag nor `shipmate/local`:",
            *[f"  s{i:02}" for i in range(10)],
            "  and 2 more",
            "shipmate runs no stack without an `env/*` tag. A stack kept out on purpose",
            "carries `shipmate/local`.",
        ],
    )


def test_a_stack_with_two_workload_tags_is_a_stack_tags_line(monkeypatch, tmp_path, capsys):
    """`full_tree` collects the refusal into `ctx["tree_errors"]` and drops only that stack's
    cells, so `b`'s workload gap is still checked.

    Mutations: call `full_tree` without the errors list -- the tree is lost and `b`'s line is
    gone; that and remove the `ec._gather` wrapper -- the refusal raises into `main`.
    """
    (tmp_path / ".github").mkdir()
    (tmp_path / ".github" / "shipmate-config.yml").write_text(
        "layout: tf_vars\n\nidentities:\n  dev:\n    aws:\n      region: eu-west-1\n"
        "      apply: arn:aws:iam::111111111111:role/apply\n\n"
        "environments:\n  dev-eu:\n    vars: {TF_VAR_env: dev-eu}\n    identity: dev\n"
        "    workloads: [core]\n",
        encoding="utf-8",
        newline="\n",
    )
    membership = (
        {"dev-eu": ["a", "b"]},
        {"a": ["env/dev-eu", "workload/x", "workload/y"], "b": ["env/dev-eu", "workload/net"]},
    )
    _, exc = run_main(monkeypatch, tmp_path, {}, ["--dry-run"], membership=membership)
    assert exc.code == 0
    assert checklist_items(checklist_of(capsys.readouterr().out))[STACK_TAGS_ITEM] == (
        "todo",
        [
            (
                "stack 'a' carries 2 workload tags (workload/x, workload/y), and a stack carries "
                "at "
                "most one `workload/<name>` tag. Keep one in the stack's `tags` and remove the "
                "rest."
            ),
            (
                "1 cell(s) carry a workload tag their environment's workloads list does not name: "
                "b in dev-eu (workload/net; dev-eu lists core). A listed workload is the only one "
                "the default branch grants a credential to. Retag the stack, or add the workload "
                "to environments.<env>.workloads in .github/shipmate-config.yml on the default "
                "branch, which is where this table is read from: merge it there on its own pull "
                "request first."
            ),
            "`environments.dev-eu.workloads` lists core, which no stack in dev-eu tags. Tag a",
            "stack with each, or remove it from the list.",
        ],
    )


def test_a_slug_collision_is_a_stack_tags_line(monkeypatch, tmp_path, capsys):
    """`guard_slug_collisions` raises after the per-stack collection, so the tree is lost and
    the workload-gap check is skipped.

    Mutation: remove the `ec._gather` wrapper around `full_tree` in `main` -- the refusal
    raises into `main`.
    """
    membership = ({"dev-eu": ["a/b", "a-b"]}, {"a/b": ["env/dev-eu"], "a-b": ["env/dev-eu"]})
    _, exc = run_main(monkeypatch, tmp_path, {}, ["--dry-run"], membership=membership)
    assert exc.code == 0
    assert checklist_items(checklist_of(capsys.readouterr().out))[STACK_TAGS_ITEM] == (
        "todo",
        [
            (
                "a-b, a/b all map to the plan artifact 'plan.dev-eu.a-b': distinct stack paths "
                "sharing one artifact name would make an apply download another stack's plan. "
                "Rename one so the path->'-' slug is unique."
            )
        ],
    )


def _listing(**workloads):
    """A table whose entries each name an identity and list `workloads[env]`."""
    return {
        "layout": "folder",
        "identities": {
            "dev": {"aws": {"region": "eu-west-1", "apply": "arn:aws:iam::111111111111:role/apply"}}
        },
        "environments": {
            env: {"identity": "dev", "workloads": names} for env, names in workloads.items()
        },
    }


def test_a_cell_whose_workload_its_list_does_not_name_is_listed():
    """Mutation: drop the `refuse_workload_gaps` call from `_stack_tags_item` -- `ok`."""
    context = ctx(
        table=_listing(**{"dev-eu": ["core"]}),
        cells=[{"stack": "a", "environment": "dev-eu", "workload": "net"}],
        tagged={"dev-eu": frozenset({"core", "net"})},
    )
    assert onboard._stack_tags_item(context) == (
        "todo",
        STACK_TAGS_ITEM,
        [
            (
                "1 cell(s) carry a workload tag their environment's workloads list does not name: "
                "a in dev-eu (workload/net; dev-eu lists core). A listed workload is the only one "
                "the default branch grants a credential to. Retag the stack, or add the workload "
                "to environments.<env>.workloads in .github/shipmate-config.yml on the default "
                "branch, which is where this table is read from: merge it there on its own pull "
                "request first."
            )
        ],
    )


def test_a_listed_workload_no_stack_in_its_environment_tags_is_listed():
    """`api` is tagged, but only on a `dev-us` stack.

    Mutation: `untagged_workloads` diffs against the workloads tagged anywhere in the tree
    instead of `tagged[env]` -- `ok`.
    """
    context = ctx(
        table=_listing(**{"dev-eu": ["api"], "dev-us": ["api"]}),
        tagged={"dev-eu": frozenset(), "dev-us": frozenset({"api"})},
    )
    assert onboard._stack_tags_item(context) == (
        "todo",
        STACK_TAGS_ITEM,
        [
            "`environments.dev-eu.workloads` lists api, which no stack in dev-eu tags. Tag a",
            "stack with each, or remove it from the list.",
        ],
    )


def test_a_needs_predecessor_no_entry_declares_and_no_stack_tags_is_todo():
    """`staging` is a declared, untagged entry: the provisioned-ahead order, already the
    `ok` provisioned line. `stagng` is neither an entry nor tagged, so it orders nothing while
    reading as ordering, and the item is `todo`.

    Mutations: pass only the tagged set to `stale_needs` -- `staging` is named too; return
    `ok` for the stale-needs case.
    """
    table = {
        "layout": "folder",
        "environments": {"prod": {"needs": ["staging", "stagng"]}, "staging": {}},
    }
    context = ctx(table=table, envs=["prod", "staging"], tagged={"prod": frozenset()})
    assert onboard._table_item(context) == (
        "todo",
        "`.github/shipmate-config.yml`",
        [
            "Provisioned for staging, which no stack tags yet: the first pull request tagging",
            "a stack into an environment deploys under its protection. Fix a misspelled name",
            "in its entry.",
            "`needs` names stagng, which no entry declares and no stack tags, so it orders",
            "nothing. If a name is a typo, fix it.",
        ],
    )


def test_onboard_and_env_config_share_one_table_rule(monkeypatch):
    """Both items render what env-config's functions return.

    Mutation: a local copy of either rule in onboard -- the sentinel is not shown.
    """
    monkeypatch.setattr(onboard.ec, "untagged_workloads", lambda table, tagged: [("e", ["SEN"])])
    monkeypatch.setattr(onboard.ec, "stale_needs", lambda table, envs: ["SENTINEL"])
    context = ctx(table={"layout": "folder", "environments": {"dev-eu": {}}})
    assert onboard._stack_tags_item(context)[2] == [
        "`environments.e.workloads` lists SEN, which no stack in e tags. Tag a stack with",
        "each, or remove it from the list.",
    ]
    assert onboard._table_item(context)[2] == [
        "`needs` names SENTINEL, which no entry declares and no stack tags, so it orders",
        "nothing. If a name is a typo, fix it.",
    ]


def test_a_plan_environment_with_a_branch_policy_reports_no_protection_rules(monkeypatch):
    """GitHub synthesizes a `branch_policy` protection rule for any environment that has
    a deployment branch policy. Counted, it makes every policy-carrying plan environment
    report protection rules (branch_policy) -- false, because a branch policy
    refuses the cell rather than delaying it, and it names a rule the consumer cannot
    find in the UI.

    Mutation: remove `- {"branch_policy"}` from `_shipmate.approval_rules`, which turns the
    plan environment's `ok` line into a `differs` line.
    """
    fake = make_gh(
        {
            "repos/o/r/environments/dev-eu": SystemExit("gh: Not Found (HTTP 404)"),
            "repos/o/r/environments/dev-eu-plan": {
                "deployment_branch_policy": CUSTOM_POLICY,
                "protection_rules": [{"type": "branch_policy"}],
            },
            "repos/o/r/environments/dev-eu-apply": {"deployment_branch_policy": CUSTOM_POLICY},
            "repos/o/r/environments/dev-eu-apply/deployment-branch-policies": {
                "total_count": 1,
                "branch_policies": [{"name": "main"}],
            },
        }
    )
    monkeypatch.setattr(onboard, "_run", fake)
    onboard._reconcile_envs(ctx())
    assert onboard.REPORT == [
        ("ok", "dev-eu-plan", ""),
        ("ok", "dev-eu-apply", ""),
        ("ok", "dev-eu-apply branch policy", "main"),
    ]


def test_a_bare_env_alongside_only_a_plan_env_is_reported_as_unused(monkeypatch):
    """The half-migrated repository: `dev-eu` and `dev-eu-plan`, no `dev-eu-apply`. The
    probe reads the unused naming alone, so it refuses on `dev-eu` without ever looking
    at the half that is there -- and the remedy it names is deleting `dev-eu`, never the
    `dev-eu-plan` the engine binds.

    Mutation: probe the bound naming instead of the unused one
    (`env in ctx["shared"]` in place of `env not in ctx["shared"]` in `_naming_conflict`'s
    comprehension). It still refuses, on `dev-eu-plan`, and tells the operator to
    delete an environment the engine binds -- which the recorded reads and the message
    below both catch.
    """
    fake = make_gh(
        {
            "repos/o/r/environments/dev-eu": {"deployment_branch_policy": CUSTOM_POLICY},
            # Routed though a conforming run never reads them, for the mutation above.
            "repos/o/r/environments/dev-eu-plan": {"deployment_branch_policy": None},
            "repos/o/r/environments/dev-eu-apply": SystemExit("gh: Not Found (HTTP 404)"),
            "repos/o/r/environments/dev-eu-apply/deployment-branch-policies": {
                "total_count": 0,
                "branch_policies": [],
            },
        }
    )
    monkeypatch.setattr(onboard, "_run", fake)
    context = ctx()
    onboard._reconcile_envs(context)
    assert fake.calls == [["gh", "api", "repos/o/r/environments/dev-eu"]]
    assert onboard.REPORT == [SPLIT_CONFLICT]
    assert context["unresolved"] == {"dev-eu"}


def test_split_false_reports_the_unused_naming_too(monkeypatch):
    """Running once without `split: false` and once with it produces all three environments.
    The second run must not silently bind the bare one: nothing binds the pair under
    `split: false`, so the probe runs there as well.

    Mutation: guard the probe with `if env not in ctx["shared"]`, which reconciles
    `dev-eu` and reports nothing.
    """
    fake = make_gh(
        {
            "repos/o/r/environments/dev-eu": {"deployment_branch_policy": CUSTOM_POLICY},
            "repos/o/r/environments/dev-eu-plan": {"deployment_branch_policy": None},
            "repos/o/r/environments/dev-eu-apply": {"deployment_branch_policy": CUSTOM_POLICY},
            "repos/o/r/environments/dev-eu/deployment-branch-policies": {
                "total_count": 1,
                "branch_policies": [{"name": "main"}],
            },
        }
    )
    monkeypatch.setattr(onboard, "_run", fake)
    onboard._reconcile_envs(ctx(shared={"dev-eu"}))
    assert fake.calls == [
        ["gh", "api", "repos/o/r/environments/dev-eu-plan"],
        ["gh", "api", "repos/o/r/environments/dev-eu-apply"],
    ]
    assert onboard.REPORT == [SHARED_CONFLICT]


def test_a_shared_environment_carrying_protection_rules_is_reported(monkeypatch):
    """A shared env is one bare environment on both paths, so a required reviewer there
    gates the plan cells and every drift sweep covering it too -- GitHub has no per-job filter.
    `doctor` warns on it under the `shared` role; under the `apply` role the same rules are
    the reviewer gate. The `differs` line replaces the `ok` the conforming branch policy
    would otherwise print, so the environment is not reported both ways.

    Mutations: pass `"apply"` instead of `role` to `_env_shape_findings` for a shared
    environment, which loses the `differs` line; drop the `not drift` gate on the
    `ok`, which prints `ok dev-eu` ahead of the `differs` line.
    """
    fake = make_gh(
        {
            "repos/o/r/environments/dev-eu": {
                "deployment_branch_policy": CUSTOM_POLICY,
                "protection_rules": [
                    {"type": "branch_policy"},
                    {"type": "required_reviewers"},
                    {"type": "wait_timer"},
                ],
            },
            "repos/o/r/environments/dev-eu-plan": SystemExit("gh: Not Found (HTTP 404)"),
            "repos/o/r/environments/dev-eu-apply": SystemExit("gh: Not Found (HTTP 404)"),
            "repos/o/r/environments/dev-eu/deployment-branch-policies": {
                "total_count": 1,
                "branch_policies": [{"name": "main"}],
            },
        }
    )
    monkeypatch.setattr(onboard, "_run", fake)
    onboard._reconcile_envs(ctx(shared={"dev-eu"}))
    assert fake.calls == [
        ["gh", "api", "repos/o/r/environments/dev-eu-plan"],
        ["gh", "api", "repos/o/r/environments/dev-eu-apply"],
        ["gh", "api", "repos/o/r/environments/dev-eu"],
        ["gh", "api", "repos/o/r/environments/dev-eu/deployment-branch-policies"],
    ]
    assert onboard.REPORT == [
        ("differs", "dev-eu", SHARED_RULES_WARNING),
        ("ok", "dev-eu branch policy", "main"),
    ]
    assert onboard._exit_code() == 2


def test_a_split_apply_environments_reviewers_are_not_reported(monkeypatch):
    """Required reviewers on `<env>-apply` are the reviewer gate docs/hardening.md row 6
    asks for, not drift: only a *shared* bare environment's rules stall the plan path.

    Mutation: pass `"plan"` instead of `role` to `_env_shape_findings` for an apply
    environment; the reviewers then raise the plan protection-rules WARNING as a `differs`
    line.
    """
    fake = make_gh(
        {
            "repos/o/r/environments/dev-eu": SystemExit("gh: Not Found (HTTP 404)"),
            "repos/o/r/environments/dev-eu-plan": {"deployment_branch_policy": None},
            "repos/o/r/environments/dev-eu-apply": {
                "deployment_branch_policy": CUSTOM_POLICY,
                "protection_rules": [{"type": "required_reviewers"}],
            },
            "repos/o/r/environments/dev-eu-apply/deployment-branch-policies": {
                "total_count": 1,
                "branch_policies": [{"name": "main"}],
            },
        }
    )
    monkeypatch.setattr(onboard, "_run", fake)
    onboard._reconcile_envs(ctx())
    assert onboard.REPORT == [
        ("ok", "dev-eu-plan", ""),
        ("ok", "dev-eu-apply", ""),
        ("ok", "dev-eu-apply branch policy", "main"),
    ]
    assert onboard._exit_code() == 0


def test_a_shared_environment_with_only_a_branch_policy_is_ok(monkeypatch):
    """On a shared environment a deployment branch policy is a real control and having no
    approval rules is the only shape available; `doctor` notes both and warns on neither,
    so the run stays `ok` and exits 0.

    Mutation: drop the `level == dr.WARNING` filter in `_reconcile_env`, which turns both
    NOTICEs into `differs` lines.
    """
    fake = make_gh(
        {
            "repos/o/r/environments/dev-eu": {
                "deployment_branch_policy": CUSTOM_POLICY,
                "protection_rules": [{"type": "branch_policy"}],
            },
            "repos/o/r/environments/dev-eu-plan": SystemExit("gh: Not Found (HTTP 404)"),
            "repos/o/r/environments/dev-eu-apply": SystemExit("gh: Not Found (HTTP 404)"),
            "repos/o/r/environments/dev-eu/deployment-branch-policies": {
                "total_count": 1,
                "branch_policies": [{"name": "main"}],
            },
        }
    )
    monkeypatch.setattr(onboard, "_run", fake)
    onboard._reconcile_envs(ctx(shared={"dev-eu"}))
    assert onboard.REPORT == [("ok", "dev-eu", ""), ("ok", "dev-eu branch policy", "main")]
    assert onboard._exit_code() == 0


def test_a_plan_environment_with_a_policy_and_protection_rules_reports_the_rules(monkeypatch):
    """The protection rules are the one WARNING: the branch policy beside them adds no
    `differs` line.

    Mutation: restore doctor's plan-role WARNING on a branch policy, which adds a second
    `differs` line.
    """
    fake = make_gh(
        {
            "repos/o/r/environments/dev-eu": SystemExit("gh: Not Found (HTTP 404)"),
            "repos/o/r/environments/dev-eu-plan": {
                "deployment_branch_policy": CUSTOM_POLICY,
                "protection_rules": [
                    {"type": "branch_policy"},
                    {"type": "required_reviewers"},
                    {"type": "wait_timer"},
                ],
            },
            "repos/o/r/environments/dev-eu-apply": {"deployment_branch_policy": CUSTOM_POLICY},
            "repos/o/r/environments/dev-eu-apply/deployment-branch-policies": {
                "total_count": 1,
                "branch_policies": [{"name": "main"}],
            },
        }
    )
    monkeypatch.setattr(onboard, "_run", fake)
    onboard._reconcile_envs(ctx())
    assert onboard.REPORT == [
        ("differs", "dev-eu-plan", PLAN_RULES_WARNING),
        ("ok", "dev-eu-apply", ""),
        ("ok", "dev-eu-apply branch policy", "main"),
    ]
    assert onboard._exit_code() == 2


def test_a_shared_environment_absent_on_read_is_created(monkeypatch):
    """A fresh shared environment has no payload to judge: it is created with its branch
    policy and no shape finding is computed for it.

    Mutation: drop the `data is not None` guard on the `_env_shape_findings` call, which
    hands it `None` and raises.
    """
    absent = SystemExit("gh: Not Found (HTTP 404)")
    fake = make_gh(
        {
            "repos/o/r/environments/dev-eu": absent,
            "repos/o/r/environments/dev-eu-plan": absent,
            "repos/o/r/environments/dev-eu-apply": absent,
            "repos/o/r/environments/dev-eu/deployment-branch-policies": {
                "total_count": 0,
                "branch_policies": [],
            },
        }
    )
    monkeypatch.setattr(onboard, "_run", fake)
    onboard._reconcile_envs(ctx(shared={"dev-eu"}))
    assert [(verb, subject) for verb, subject, _detail in onboard.REPORT] == [
        ("create", "dev-eu"),
        ("create", "dev-eu branch policy"),
    ]


def test_an_agreeing_or_absent_app_id_passes():
    """The agreeing case is built with `"".join`, so the two equal values are distinct
    objects: `"111"` twice is one interned literal, and an identity comparison would pass
    over it.

    Mutation: compare with `is` rather than `==`.
    """
    onboard._refuse_diverging_app_id("".join("111"), {"SHIPMATE_APP_ID": "111"})
    onboard._refuse_diverging_app_id("222", {})
    assert onboard.REPORT == []


DRIFT_ITEM = "drift sweeps"
_FIXTURES = pathlib.Path(__file__).parent / "fixtures"
# Byte-for-byte copies of committed blobs (`git cat-file blob`), LF: repo-example-stacks
# `.github/workflows/drift-dev-eu.yml` at a76bffa and repo-example-folders
# `.github/workflows/drift.yml` at e432598.
STACKS_DRIFT = (_FIXTURES / "drift-stacks-dev-eu.yml").read_bytes()
FOLDERS_DRIFT = (_FIXTURES / "drift-folders.yml").read_bytes()
NO_DRIFT_FILE = [
    "Add one workflow file per drift sweep from the `shipmate drift` fence in",
    "docs/getting-started.md, under any name in `.github/workflows/`, with the same",
    "pin as `shipmate.yml`. Without one, no stack is checked for drift (docs/drift.md).",
]
DRIFT_CALL = "    uses: ship-iac/shipmate/.github/workflows/drift.yml@main\n"


def _read_line(*names):
    return (
        f"Read {', '.join(names)} in this working tree; a drift run reads the default "
        "branch's copy."
    )


def _drift_job(with_lines=""):
    """A minimal workflow file whose one job calls engine `drift.yml`."""
    return f"on:\n  workflow_dispatch:\njobs:\n  drift:\n{DRIFT_CALL}{with_lines}"


#: A table every drift test's `ctx()` validates against; a drift run refuses without one.
DRIFT_TABLE = {"layout": "folder", "environments": {"dev-eu": {}, "dev-us": {}}}


def _drift_ctx(tmp_path, files, **over):
    """`ctx` rooted at `tmp_path`, with `files` ({name: bytes or str}) in its workflows and
    `DRIFT_TABLE` unless `over` names a table."""
    workflows = tmp_path / ".github" / "workflows"
    workflows.mkdir(parents=True)
    for name, body in files.items():
        data = body if isinstance(body, bytes) else body.encode("utf-8")
        (workflows / name).write_bytes(data)
    return ctx(root=tmp_path, **{"table": DRIFT_TABLE, **over})


def test_an_absent_table_leaves_coverage_uncomputed(tmp_path):
    """A drift run reads the table before any cell and refuses when it is absent.

    Mutation: drop the absent-table blocker from `_coverage_blockers` -- `ok`.
    """
    cells, tags = _tree(("a", "dev-eu"))
    context = _drift_ctx(
        tmp_path, {"drift.yml": FOLDERS_DRIFT}, table=None, cells=cells, tags_by_stack=tags
    )
    assert onboard._drift_sweeps_item(context) == (
        "cannot check",
        DRIFT_ITEM,
        [
            "Coverage was not computed:",
            (
                "  `.github/shipmate-config.yml` is absent, and a drift run refuses without it; "
                "see "
                "its item."
            ),
            _read_line("drift.yml"),
        ],
    )


def _tree(*cells):
    """(cells, tags_by_stack) for `(stack, env)` pairs, each stack tagged with its envs."""
    tags = {}
    for stack, env in cells:
        tags.setdefault(stack, []).append(f"env/{env}")
    return (
        [{"stack": s, "environment": e, "workload": ""} for s, e in cells],
        tags,
    )


def test_a_cell_outside_every_drift_query_is_listed(tmp_path):
    """The `repo-example-stacks` file sweeps `env/dev-eu`; the `dev-us` cell is in no sweep.

    Mutation: `covered &= ...` in place of `covered |= ...` -- the dev-eu cell is listed too.
    """
    cells, tags = _tree(("a", "dev-eu"), ("a", "dev-us"))
    context = _drift_ctx(
        tmp_path, {"drift-dev-eu.yml": STACKS_DRIFT}, cells=cells, tags_by_stack=tags
    )
    assert onboard._drift_sweeps_item(context) == (
        "todo",
        DRIFT_ITEM,
        [
            "1 cell(s) no drift file sweeps:",
            "  a (dev-us)",
            "Widen a `tags` query, or add a drift file for them.",
            _read_line("drift-dev-eu.yml"),
        ],
    )


def test_a_drift_file_without_tags_sweeps_every_cell(tmp_path):
    """The `repo-example-folders` file carries no `tags`, which `filter_cells` reads as every
    cell.

    Mutation: skip a file whose query is empty (`if not query: continue`) -- both cells are
    listed.
    """
    cells, tags = _tree(("a", "dev-eu"), ("b", "dev-us"))
    context = _drift_ctx(tmp_path, {"drift.yml": FOLDERS_DRIFT}, cells=cells, tags_by_stack=tags)
    assert onboard._drift_sweeps_item(context) == ("ok", DRIFT_ITEM, [_read_line("drift.yml")])


def test_the_drift_query_is_parsed_by_build_matrix(tmp_path, monkeypatch):
    """Pinned by identity: the item shows what `build-matrix`'s `_parse_tag_query` raises.

    Mutation: a local copy of `_parse_tag_query` (and the `filter_cells` calling it) in
    onboard -- the sentinel is not shown.
    """

    def sentinel(query):
        raise SystemExit("::error::SENTINEL")

    monkeypatch.setattr(onboard.bm, "_parse_tag_query", sentinel)
    cells, tags = _tree(("a", "dev-eu"))
    context = _drift_ctx(
        tmp_path, {"drift-dev-eu.yml": STACKS_DRIFT}, cells=cells, tags_by_stack=tags
    )
    assert onboard._drift_sweeps_item(context)[2][0] == "drift-dev-eu.yml: SENTINEL"


@pytest.mark.parametrize(
    ("count", "expected"),
    [
        (256, ("ok", DRIFT_ITEM, [_read_line("drift.yml")])),
        (
            257,
            (
                "todo",
                DRIFT_ITEM,
                [
                    (
                        "drift.yml: 257 plan cells exceeds the GitHub Actions matrix limit of 256. "
                        "A drift sweep is one matrix; split it across more drift files, each "
                        "calling "
                        "drift.yml with a narrower `tags` query (docs/drift.md)."
                    ),
                    "257 cell(s) no drift file sweeps:",
                    *[f"  s{i:03} (dev-eu)" for i in range(10)],
                    "  and 247 more",
                    "Widen a `tags` query, or add a drift file for them.",
                    _read_line("drift.yml"),
                ],
            ),
        ),
    ],
)
def test_a_sweep_above_the_matrix_limit_is_listed(tmp_path, count, expected):
    """Both boundaries, through `build-matrix`'s own `cap_cells`. A sweep above the limit
    refuses before any cell plans, so it covers none of its cells.

    Mutations: `> MATRIX_LIMIT + 1` in `cap_cells` -- 257 is `ok`; `>= MATRIX_LIMIT` -- 256
    is listed; count the cells before `cap_cells` -- 257 lists no uncovered cell.
    """
    cells, tags = _tree(*[(f"s{i:03}", "dev-eu") for i in range(count)])
    context = _drift_ctx(tmp_path, {"drift.yml": FOLDERS_DRIFT}, cells=cells, tags_by_stack=tags)
    assert onboard._drift_sweeps_item(context) == expected


def test_a_dead_clause_and_an_empty_sweep_are_each_listed(tmp_path):
    """`filter_cells`' own notices, one line each, its `::notice::` prefix removed. The block
    value `env/dev-eu,env/ghost` is one OR query, comma included.

    `dead.yaml` pins the second suffix a workflow file may carry.

    Mutations: drop the captured-notice lines -- `ok`; drop `".yaml"` from `_drift_files`'
    suffixes -- `dead.yaml` is not read.
    """
    cells, tags = _tree(("a", "dev-eu"))
    files = {
        "dead.yaml": _drift_job("    with:\n      tags: env/dev-eu,env/ghost\n"),
        "ghost.yml": _drift_job("    with:\n      tags: env/ghost\n"),
    }
    context = _drift_ctx(tmp_path, files, cells=cells, tags_by_stack=tags)
    assert onboard._drift_sweeps_item(context) == (
        "todo",
        DRIFT_ITEM,
        [
            (
                "dead.yaml: the drift tags query 'env/dev-eu,env/ghost' has clause(s) matching no "
                "cell: env/ghost. No stack carries: env/ghost. Tags match in their on-disk form, "
                "such as 'env/dev-eu'."
            ),
            (
                "ghost.yml: the drift tags query 'env/ghost' matches no stack x environment cell, "
                "so this sweep is empty. No stack carries: env/ghost. Tags match in their on-disk "
                "form, such as 'env/dev-eu'."
            ),
            _read_line("dead.yaml", "ghost.yml"),
        ],
    )


def test_a_tree_error_leaves_coverage_uncomputed(tmp_path):
    """A two-tag stack's cells are dropped from the tree and a slug collision loses it, so
    either makes coverage unknowable rather than a list of falsely uncovered cells.

    Mutation: drop the `tree_errors` condition (`elif False:`) -- the two-tag case reports
    `ok` over a tree missing a stack.
    """
    cells, tags = _tree(("a", "dev-eu"))
    two_tags = _drift_ctx(
        tmp_path,
        {"drift.yml": FOLDERS_DRIFT},
        cells=cells,
        tags_by_stack=tags,
        tree_errors=["::error::stack 'b' carries 2 workload tags"],
    )
    assert onboard._drift_sweeps_item(two_tags) == (
        "cannot check",
        DRIFT_ITEM,
        [
            "Coverage was not computed:",
            "  a stack with two `workload/*` tags has its cells dropped; see `stack tags`.",
            _read_line("drift.yml"),
        ],
    )
    collided = {**two_tags, "cells": None, "tree_errors": ["::error::a-b, a/b all map"]}
    assert onboard._drift_sweeps_item(collided) == (
        "cannot check",
        DRIFT_ITEM,
        [
            "Coverage was not computed:",
            "  a slug collision loses the tree; see `stack tags`.",
            _read_line("drift.yml"),
        ],
    )


def test_a_commented_out_drift_call_is_no_drift_file(tmp_path):
    """A commented-out call sweeps nothing. Documents the parser's behaviour, no mutation: a
    comment never reaches the parsed document."""
    text = "on:\n  workflow_dispatch:\njobs:\n  drift:\n  #" + DRIFT_CALL[3:]
    context = _drift_ctx(tmp_path, {"drift.yml": text})
    assert onboard._drift_sweeps_item(context) == ("todo", DRIFT_ITEM, NO_DRIFT_FILE)


def test_a_workflow_file_that_is_not_utf8_is_cannot_check(tmp_path):
    """It may call `drift.yml`, so coverage is unknown rather than a crash with exit 1.

    Mutation: drop the `UnicodeDecodeError` handler -- the item raises.
    """
    cells, tags = _tree(("a", "dev-eu"))
    files = {"drift.yml": FOLDERS_DRIFT, "latin.yml": b"name: caf\xe9\n"}
    context = _drift_ctx(tmp_path, files, cells=cells, tags_by_stack=tags)
    assert onboard._drift_sweeps_item(context) == (
        "cannot check",
        DRIFT_ITEM,
        [
            "Coverage was not computed:",
            "  latin.yml: it is not UTF-8 text, so it was not read.",
            _read_line("drift.yml", "latin.yml"),
        ],
    )


def test_another_repositorys_drift_yml_is_no_drift_file(tmp_path):
    """Mutation: drop the repository from `doctor._engine_calls`' pattern -- the file is read
    as a sweep of every cell."""
    text = _drift_job().replace("ship-iac/shipmate", "other/tools")
    context = _drift_ctx(tmp_path, {"drift.yml": text})
    assert onboard._drift_sweeps_item(context) == ("todo", DRIFT_ITEM, NO_DRIFT_FILE)


def test_tags_outside_the_drift_job_are_not_the_query(tmp_path):
    """An `on: push: tags:` filter and another job's `with: tags:` are not the drift job's
    `with.tags`.

    Mutation: read `with.tags` from the last job (`dr._jobs(dr._mapping(doc))[-1][1]`) in
    `_drift_file` -- `env/x` matches no cell, `todo`.
    """
    text = (
        "on:\n  push:\n    tags: [v1]\njobs:\n  drift:\n"
        + DRIFT_CALL
        + "    with:\n      tags: env/dev-eu\n"
        + "  build:\n    uses: ./.github/workflows/build.yml\n    with:\n      tags: env/x\n"
    )
    cells, tags = _tree(("a", "dev-eu"))
    context = _drift_ctx(tmp_path, {"drift.yml": text}, cells=cells, tags_by_stack=tags)
    assert onboard._drift_sweeps_item(context) == ("ok", DRIFT_ITEM, [_read_line("drift.yml")])


@pytest.mark.parametrize(
    ("with_lines", "expected"),
    [
        ("    with: { runs_on: ubuntu-slim, tags: env/dev-eu }\n", ("env/dev-eu", "")),
        (
            '    with: { tags: "env/dev-eu,env/dev-us", runs_on: x }\n',
            ("env/dev-eu,env/dev-us", ""),
        ),
        ("    with:\n      tags: 'env/dev-eu:workload/app'\n", ("env/dev-eu:workload/app", "")),
        ("    with:\n      tags: env/dev-eu,env/dev-us\n", ("env/dev-eu,env/dev-us", "")),
        ("    with:\n      tags: >-\n        env/dev-eu\n", ("env/dev-eu", "")),
        (
            "    with:\n      tags: ${{ inputs.tags }}\n",
            (None, "its `tags` is a `${{ }}` expression, which only a run resolves"),
        ),
        ("    with:\n      runs_on: ubuntu-slim\n", ("", "")),
        ("    with:\n      tags: [env/a, env/b]\n", (None, "its `tags` is not a single value")),
    ],
    ids=[
        "flow",
        "flow-quoted-comma",
        "block-quoted",
        "block",
        "folded",
        "expression",
        "no-key",
        "not-a-scalar",
    ],
)
def test_the_drift_query_is_read_from_the_calling_jobs_with(tmp_path, with_lines, expected):
    """`jobs.<drift job>.with.tags`, whatever its form; a `build` job ahead of the drift job
    hands its own workflow a `tags` input that is not the query.

    Mutations: read `with.tags` from the first job (`dr._jobs(dr._mapping(doc))[0][1]`) in
    `_drift_file` -- every row reads `env/build`; drop the `${{` test -- `expression` is a
    query.
    """
    text = (
        "on:\n  workflow_dispatch:\njobs:\n  build:\n    uses: ./.github/workflows/build.yml\n"
        "    with:\n      tags: env/build\n  drift:\n" + DRIFT_CALL + with_lines
    )
    path = tmp_path / "drift.yml"
    path.write_text(text, encoding="utf-8", newline="\n")
    assert onboard._drift_file(path) == ("drift.yml", *expected)


def test_an_alias_graph_as_the_tags_query_is_read_in_bounded_time(tmp_path):
    """Nine nested aliases of nine items expand to 9**9 leaves; the query is refused as not a
    single value without being turned into text.

    Mutation: drop the `dr._scalar(tags) is None` refusal in `_drift_query` -- `str(tags)`
    walks every leaf and the bound fails; run it under `timeout 120`."""
    graph = "x-graph:\n  a0: &a0 [x, x, x, x, x, x, x, x, x]\n" + "".join(
        f"  a{i}: &a{i} [{', '.join([f'*a{i - 1}'] * 9)}]\n" for i in range(1, 9)
    )
    path = tmp_path / "drift.yml"
    path.write_text(graph + _drift_job("    with:\n      tags: *a8\n"), encoding="utf-8")
    start = time.monotonic()
    assert onboard._drift_file(path) == ("drift.yml", None, "its `tags` is not a single value")
    assert time.monotonic() - start < 2


def test_a_drift_finding_is_listed_and_the_run_exits_0(monkeypatch, tmp_path, capsys):
    """Mutation: the item calls `report("differs", ...)` on a finding -- the run exits 2."""
    (tmp_path / ".github" / "workflows").mkdir(parents=True)
    (tmp_path / ".github" / "shipmate-config.yml").write_text(
        "layout: folder\n\nenvironments:\n  dev-eu: {}\n", encoding="utf-8", newline="\n"
    )
    (tmp_path / ".github" / "workflows" / "ghost.yml").write_text(
        _drift_job("    with:\n      tags: env/ghost\n"), encoding="utf-8", newline="\n"
    )
    _, exc = run_main(monkeypatch, tmp_path, {}, ["--dry-run"])
    assert exc.code == 0
    assert checklist_items(checklist_of(capsys.readouterr().out))[DRIFT_ITEM] == (
        "todo",
        [
            (
                "ghost.yml: the drift tags query 'env/ghost' matches no stack x environment cell, "
                "so this sweep is empty. No stack carries: env/ghost. Tags match in their on-disk "
                "form, such as 'env/dev-eu'."
            ),
            "1 cell(s) no drift file sweeps:",
            "  stacks/app (dev-eu)",
            "Widen a `tags` query, or add a drift file for them.",
            _read_line("ghost.yml"),
        ],
    )


def test_a_workflow_file_that_does_not_parse_is_cannot_check(tmp_path):
    """It may be a drift file, so coverage is unknown: the parser's message names why.

    Mutation: return None (no drift file) for a file that does not parse -- `ok`.
    """
    cells, tags = _tree(("a", "dev-eu"))
    files = {"broken.yml": "jobs:\n  a: 1\n  a: 2\n", "drift.yml": FOLDERS_DRIFT}
    context = _drift_ctx(tmp_path, files, cells=cells, tags_by_stack=tags)
    assert onboard._drift_sweeps_item(context) == (
        "cannot check",
        DRIFT_ITEM,
        [
            "Coverage was not computed:",
            "  broken.yml: it does not parse as YAML: duplicate key 'a' (line 3, column 3).",
            _read_line("broken.yml", "drift.yml"),
        ],
    )


def test_a_file_calling_drift_yml_twice_is_cannot_check(tmp_path):
    """One job's query alone would be read, and the second job's would go unread.

    Mutation: `len(calls) > 2` for `len(calls) > 1` in `_drift_file` -- the first job's query
    alone is read and the item is `ok`.
    """
    text = _drift_job("    with:\n      tags: env/dev-eu\n") + "  second:\n" + DRIFT_CALL
    cells, tags = _tree(("a", "dev-eu"))
    context = _drift_ctx(tmp_path, {"drift.yml": text}, cells=cells, tags_by_stack=tags)
    assert onboard._drift_sweeps_item(context) == (
        "cannot check",
        DRIFT_ITEM,
        [
            "Coverage was not computed:",
            "  drift.yml: it calls `drift.yml` more than once.",
            _read_line("drift.yml"),
        ],
    )


def test_a_sweep_runs_the_detect_chain_through_build_matrix(tmp_path, monkeypatch):
    """`_sweep` calls `build-matrix`'s `select_cells` and `check_cells`, each once, and no other
    part of the chain, so a refusal added inside either helper reaches onboard and detect alike.
    `test_build_matrix.py` pins detect's side.

    Mutation: inline `filter_cells`, `cap_cells`, `stamp_rows` and `refuse_workload_gaps` back
    into `_sweep` -- nothing is recorded.
    """
    calls = record_calls(monkeypatch, onboard.bm, "select_cells", "check_cells")
    cells, tags = _tree(("a", "dev-eu"), ("b", "dev-us"))
    context = _drift_ctx(tmp_path, {}, cells=cells, tags_by_stack=tags)
    assert onboard._sweep(context, "drift.yml", "env/dev-eu") == ([], {("a", "dev-eu")})
    assert [name for name, _, _ in calls] == ["select_cells", "check_cells"]
    assert calls[1][1][0] == [{"stack": "a", "environment": "dev-eu", "workload": ""}]


def test_a_sweep_refusing_a_workload_gap_covers_no_cell(tmp_path):
    """A drift detect runs `stamp_rows` and `refuse_workload_gaps` on its kept cells, and the
    gap refuses the whole sweep, so the folders file sweeps nothing here.

    Mutation: drop the `refuse_workload_gaps` call from `build-matrix`'s `check_cells` -- `ok`.
    """
    cells = [{"stack": "a", "environment": "dev-eu", "workload": "net"}]
    context = _drift_ctx(
        tmp_path,
        {"drift.yml": FOLDERS_DRIFT},
        table=_listing(**{"dev-eu": ["core"]}),
        cells=cells,
        tags_by_stack={"a": ["env/dev-eu", "workload/net"]},
        tagged={"dev-eu": frozenset({"net"})},
    )
    assert onboard._drift_sweeps_item(context) == (
        "todo",
        DRIFT_ITEM,
        [
            (
                "drift.yml: 1 cell(s) carry a workload tag their environment's workloads list does "
                "not name: a in dev-eu (workload/net; dev-eu lists core). A listed workload is the "
                "only one the default branch grants a credential to. Retag the stack, or add the "
                "workload "
                "to environments.<env>.workloads in .github/shipmate-config.yml on the default "
                "branch, "
                "which is where this table is read from: merge it there on its own pull request "
                "first."
            ),
            "1 cell(s) no drift file sweeps:",
            "  a (dev-eu)",
            "Widen a `tags` query, or add a drift file for them.",
            _read_line("drift.yml"),
        ],
    )


def test_a_table_failing_validation_leaves_coverage_uncomputed(tmp_path):
    """A drift detect refuses on it before any cell runs.

    Mutation: drop the `ec.validate` check from `_coverage_blockers` -- `ok`.
    """
    table = ec.parse_table("layout: tf_vars\n\nenvironments:\n  dev-eu:\n    split: true\n")
    cells, tags = _tree(("a", "dev-eu"))
    context = _drift_ctx(
        tmp_path, {"drift.yml": FOLDERS_DRIFT}, table=table, cells=cells, tags_by_stack=tags
    )
    assert onboard._drift_sweeps_item(context) == (
        "cannot check",
        DRIFT_ITEM,
        [
            "Coverage was not computed:",
            "  `.github/shipmate-config.yml` fails validation; see its item.",
            _read_line("drift.yml"),
        ],
    )


def test_an_unreadable_workflow_file_or_directory_is_cannot_check(tmp_path, monkeypatch):
    """An `OSError` comes after the run's writes, so it must not stop the run with exit 1.

    Python 3.11-3.13 re-raise a `stat` `PermissionError` from `is_dir` and `is_file`, so
    those calls sit inside the same handlers.

    Mutations: drop the `OSError` handler in `_drift_file`, or move its `is_file` call out of
    the `try` -- the item raises `PermissionError`; drop the one around `iterdir`, or move the
    `is_dir` call out of it -- the same.
    """
    context = _drift_ctx(tmp_path, {"drift.yml": FOLDERS_DRIFT, "locked.yml": b"x\n"})
    real = pathlib.Path.read_text

    def read_text(self, *args, **kwargs):
        if self.name == "locked.yml":
            raise PermissionError(13, "Permission denied")
        return real(self, *args, **kwargs)

    locked = [
        "Coverage was not computed:",
        "  locked.yml: it could not be read: [Errno 13] Permission denied.",
    ]
    monkeypatch.setattr(pathlib.Path, "read_text", read_text)
    assert onboard._drift_sweeps_item(context)[2][:2] == locked
    monkeypatch.undo()
    real_is_file = pathlib.Path.is_file

    def is_file(self):
        if self.name == "locked.yml":
            raise PermissionError(13, "Permission denied")
        return real_is_file(self)

    monkeypatch.setattr(pathlib.Path, "is_file", is_file)
    assert onboard._drift_sweeps_item(context)[2][:2] == locked
    monkeypatch.undo()

    def denied(self):
        raise PermissionError(13, "Permission denied")

    listed = (
        "cannot check",
        DRIFT_ITEM,
        [
            "Coverage was not computed:",
            "  .github/workflows/: it could not be listed: [Errno 13] Permission denied.",
            _read_line(".github/workflows/"),
        ],
    )
    for method in ("iterdir", "is_dir"):
        monkeypatch.setattr(pathlib.Path, method, denied)
        assert onboard._drift_sweeps_item(context) == listed, method
        monkeypatch.undo()


ORG_INSTALLATIONS = "https://github.com/organizations/o/settings/installations"
APP_ITEM_JWT = "Reading `repos/o/r/installation` needs an App JWT, which this run"
APP_ITEM_PAT = "The add-repository endpoint accepts PAT-classic tokens only, so it stays a UI step."


@pytest.mark.parametrize(
    ("in_organization", "lines"),
    [
        (
            True,
            [
                APP_ITEM_JWT,
                "does not hold. Check it, or add the repository, at",
                ORG_INSTALLATIONS,
                "under the App's `Configure` button, in `Repository access`.",
                APP_ITEM_PAT,
            ],
        ),
        (
            False,
            [
                APP_ITEM_JWT,
                "does not hold. Check it, or add the repository, at",
                "https://github.com/settings/installations",
                "under the App's `Configure` button, in `Repository access`.",
                APP_ITEM_PAT,
            ],
        ),
        (
            None,
            [
                APP_ITEM_JWT,
                (
                    "does not hold. Check it, or add the repository, under the App's Configure "
                    "button"
                ),
                "in the owning organization's or account's GitHub Apps settings.",
                APP_ITEM_PAT,
            ],
        ),
    ],
    ids=["organization", "personal", "unknown"],
)
def test_the_installation_link_follows_the_owner(in_organization, lines):
    """Mutations, each red: use the personal link whenever `in_organization` is falsy (the
    unknown case); always print the organization link (the personal case)."""
    assert onboard._app_item(ctx(in_organization=in_organization)) == (
        "cannot check",
        "o/r in the App installation's repository selection",
        lines,
    )
