"""`scripts/drift-close` against a fake GitHub, and the action and workflow steps that run it.

Threat model: accidental regression. A dropped stop condition closes a pull request whose
environment does not match git; a dropped re-read leaves a push on a closed pull request.
"""

import json
import re

import _shipmate
import pytest
from _loader import (
    action_steps,
    action_yaml,
    load_script,
    local_action,
    workflow_jobs,
)

_HEAD = "df148592137074dd47f043a225f9ff859175ed6b"
_MOVED = "1" * 40
_REPO = "acme/demo"
_REF = "shipmate/drift/dev-eu/1234567890-1"
_BOT = {"login": "shipmate-test[bot]"}
_OWN = 7777
_PULL = f"repos/{_REPO}/pulls/7"
_PATCH = ["gh", "api", "-X", "PATCH", _PULL, "-f"]
_COMMENT = [
    "gh",
    "api",
    f"repos/{_REPO}/issues/7/comments",
    "-f",
    "body=`dev-eu` matches git again.",
]


def _pull(**changes):
    return {
        "state": "open",
        "user": _BOT,
        "changed_files": 0,
        "head": {"sha": _HEAD, "ref": _REF, "repo": {"full_name": _REPO}},
        "base": {"ref": "main", "repo": {"default_branch": "main"}},
        **changes,
    }


def _head(**changes):
    return {**_pull()["head"], **changes}


def _gate(state="success", run_id=_OWN):
    return {
        "context": "shipmate / gate",
        "state": state,
        "description": "all applies complete, nothing left to apply",
        "target_url": f"https://github.com/{_REPO}/actions/runs/{run_id}",
        "id": 5,
        "creator": 306306466,
    }


def _apply_run(id_, *, pr=7, verb="apply", actor=_BOT):
    return {
        "id": id_,
        "display_title": f"shipmate \u00b7 {verb} pr={pr} ref={_HEAD} comment=11",
        "event": "workflow_dispatch",
        "actor": actor,
        "status": "in_progress",
    }


class _GitHub:
    """A `run` answering each `gh` call from its fields and recording every call but the reads.
    `pulls` are the pull request's successive reads, the last one repeated. `runs` is the
    `in_progress` listing, whose `total_count` is `total`, by default its length. A call holding a
    string of `fail` exits non-transiently."""

    def __init__(self):
        self.pulls, self.gates = [_pull()], [_gate()]
        self.runs, self.total = [_apply_run(_OWN)], None
        self.fail, self.writes = (), []

    def __call__(self, args, stdin="", **_):
        assert args[:2] == ["gh", "api"], args
        if any(needle in " ".join(args) for needle in self.fail):
            raise SystemExit(f"command failed (1): {' '.join(args[:3])}\nHTTP 403")
        if args == ["gh", "api", _PULL]:
            pull = self.pulls.pop(0) if len(self.pulls) > 1 else self.pulls[0]
            return json.dumps(pull)
        if args == ["gh", "api", "users/shipmate-test%5Bbot%5D"]:
            return json.dumps({"id": 306306466})
        if args[2:4] == ["--paginate", f"repos/{_REPO}/commits/{_HEAD}/statuses?per_page=100"]:
            return "".join(json.dumps(g) + "\n" for g in self.gates)
        if listed := re.search(r"/shipmate\.yml/runs\?.*status=(\w+)", args[2]):
            rows = self.runs if listed[1] == "in_progress" else []
            total = len(rows) if self.total is None or not rows else self.total
            return json.dumps({"total_count": total, "workflow_runs": rows})
        self.writes.append(args)
        return "{}"


@pytest.fixture
def github(monkeypatch):
    for name, value in {
        "GITHUB_REPOSITORY": _REPO,
        "GITHUB_RUN_ID": str(_OWN),
        "SHIPMATE_PR_NUMBER": "7",
        "SHIPMATE_HEAD_SHA": _HEAD,
        "SHIPMATE_APP_SLUG": "shipmate-test",
    }.items():
        monkeypatch.setenv(name, value)
    gh = _GitHub()
    monkeypatch.setattr(_shipmate, "run", gh)
    return gh


def _main(monkeypatch, *argv):
    """Run a fresh `drift-close`; its caches must not outlive one test's GitHub."""
    monkeypatch.setattr("sys.argv", ["drift-close", *argv])
    load_script("drift-close").main()


def test_a_green_drift_pull_request_is_closed_with_one_comment(github, monkeypatch, capsys):
    """The one listed live apply run is this run's own, whose id is an int where
    `GITHUB_RUN_ID` is a str. Mutation: compare the ids as listed with the str -- red (stops)."""
    _main(monkeypatch)
    assert github.writes == [[*_PATCH, "state=closed"], _COMMENT]
    assert capsys.readouterr() == ("", "")


_STOPS = {
    "closed": ({"pulls": [_pull(state="closed")]}, "it is not open"),
    "another branch": (
        {"pulls": [_pull(head=_head(ref="feat/x"))]},
        "it is not a drift pull request",
    ),
    "a changed file": ({"pulls": [_pull(changed_files=1)]}, "it is not a drift pull request"),
    "another author": (
        {"pulls": [_pull(user={"login": "octocat"})]},
        "the shipmate App did not open it",
    ),
    "a moved head": ({"pulls": [_pull(head=_head(sha=_MOVED))]}, "its head moved"),
    "no gate": ({"gates": []}, "its gate is not green"),
    "a pending gate": ({"gates": [_gate("pending"), _gate()]}, "its gate is not green"),
    "another run's gate": (
        {"gates": [_gate(run_id=_OWN - 1), _gate()]},
        "another run wrote its green gate",
    ),
    "a short listing": ({"total": 2}, "its live apply runs could not all be listed"),
    "a failed listing": (
        {"fail": ("status=queued",)},
        "its live apply runs could not all be listed",
    ),
    "another live apply": (
        {"runs": [_apply_run(_OWN), _apply_run(_OWN + 1)]},
        "another apply run of it is live",
    ),
}


@pytest.mark.parametrize("case", sorted(_STOPS))
def test_each_condition_alone_leaves_the_pull_request_open(github, monkeypatch, capsys, case):
    """Everything but the one condition would close it. Mutations, each red on its own case: drop
    the state check; drop `is_drift_pull`; drop `is_ours`; drop the head check; drop the gate
    state check; drop the gate run check; drop the `complete` check; drop `counted=True` (a short
    listing); drop the live-run check."""
    fields, reason = _STOPS[case]
    for name, value in fields.items():
        setattr(github, name, value)
    _main(monkeypatch)
    assert github.writes == []
    assert capsys.readouterr().out == f"::notice::pull request #7 is not closed: {reason}\n"


def test_a_live_run_that_is_no_apply_of_it_by_the_app_does_not_stop_the_close(github, monkeypatch):
    """A run a person dispatched applies nothing: its review refuses it. Mutation: drop `by_app`
    from the live-run check -- red."""
    github.runs += [_apply_run(_OWN + 1, pr=8), _apply_run(_OWN + 2, actor={"login": "octocat"})]
    _main(monkeypatch)
    assert github.writes == [[*_PATCH, "state=closed"], _COMMENT]


@pytest.mark.parametrize(
    "after",
    [_pull(state="closed", head=_head(sha=_MOVED)), _pull(state="closed", changed_files=2)],
    ids=["the head moved", "a file changed"],
)
def test_a_push_during_the_close_reopens_the_pull_request(github, monkeypatch, capsys, after):
    """Mutations: skip the second read; drop either half of its check -- each red."""
    github.pulls.append(after)
    _main(monkeypatch)
    assert github.writes == [[*_PATCH, "state=closed"], [*_PATCH, "state=open"]]
    assert capsys.readouterr() == (
        "",
        "::warning::pull request #7 is open again: a push arrived while it was being closed\n",
    )


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        (
            {"SHIPMATE_APP_SLUG": ""},
            (
                "::error::SHIPMATE_APP_SLUG is empty; gate-status reads only the gate statuses "
                "the shipmate App created and cannot tell which those are"
            ),
        ),
        (
            {"SHIPMATE_HEAD_SHA": "main"},
            "::error::SHIPMATE_HEAD_SHA must be a 40-char lowercase hex SHA (got: 'main')",
        ),
    ],
)
def test_an_unusable_environment_refuses_before_any_write(github, monkeypatch, changes, message):
    """Mutations: drop the empty-slug refusal -- red (stops as another author's, exit 0); drop
    `validate_head_sha` -- red."""
    for name, value in changes.items():
        monkeypatch.setenv(name, value)
    with pytest.raises(SystemExit) as exc:
        _main(monkeypatch)
    assert (exc.value.code, github.writes) == (message, [])


def test_a_failed_close_is_an_error_and_posts_no_comment(github, monkeypatch):
    """Mutation: swallow the failed PATCH -- red."""
    github.fail = ("PATCH",)
    with pytest.raises(SystemExit) as exc:
        _main(monkeypatch)
    assert exc.value.code == "::error::command failed (1): gh api -X\nHTTP 403"
    assert github.writes == []


def test_an_unreadable_answer_is_an_error(github, monkeypatch):
    """Mutation: drop the `except` in `main` -- red (`AttributeError`)."""
    github.pulls = [[]]
    with pytest.raises(SystemExit) as exc:
        _main(monkeypatch)
    assert exc.value.code == (
        "::error::GitHub's answer on pull request #7 is unreadable: "
        "AttributeError(\"'list' object has no attribute 'get'\")"
    )


def _action_steps(run_name, run, env, **permissions):
    """A mint-and-run composite's whole step list."""
    return [
        {
            "name": "Verify the App key arrived",
            "uses": "$/actions/verify-app-key",
            "with": {"app-id": "${{ inputs.app-id }}", "private-key": "${{ inputs.private-key }}"},
        },
        {
            "name": "Mint App installation token",
            "id": "token",
            "uses": "actions/create-github-app-token@f418cff399f7aef4c2f0ad47e25ca7a6abbdd6fc",
            "with": {
                "client-id": "${{ inputs.app-id }}",
                "private-key": "${{ inputs.private-key }}",
                **permissions,
            },
        },
        {
            "name": run_name,
            "shell": "bash",
            "env": {
                "GH_TOKEN": "${{ steps.token.outputs.token }}",
                "SHIPMATE_PR_NUMBER": "${{ inputs.pr-number }}",
                "SHIPMATE_HEAD_SHA": "${{ inputs.head-sha }}",
                **env,
            },
            "run": run,
        },
    ]


_INPUTS = {"pr-number", "head-sha", "app-id", "private-key"}


def test_the_close_action_runs_the_script_with_its_inputs():
    """Mutations: drop `SHIPMATE_APP_SLUG`; drop `permission-statuses`; drop the `head-sha`
    input -- each red."""
    assert action_steps("drift-close") == _action_steps(
        "Close the drift pull request",
        'exec python3 "$GITHUB_ACTION_PATH/../../scripts/drift-close"',
        {"SHIPMATE_APP_SLUG": "${{ steps.token.outputs.app-slug }}"},
        **{
            "permission-pull-requests": "write",
            "permission-statuses": "read",
            "permission-actions": "read",
        },
    )
    assert set(action_yaml("drift-close")["inputs"]) == _INPUTS


#: `(head branch, pull request number, head SHA)` as each workflow's `summary` reads them.
_CLOSERS = {
    "plan.yml": (
        "needs.facts.outputs.head-ref",
        "needs.facts.outputs.pr-number",
        "needs.facts.outputs.head-sha",
    ),
    "apply-run.yml": ("needs.review.outputs.head_ref", "inputs.pr_number", "inputs.ref"),
}


@pytest.mark.parametrize("workflow", sorted(_CLOSERS))
def test_the_close_is_the_last_step_of_each_summary_and_fails_no_job(workflow):
    """`success()` skips it after a failed gate write. Attempts of a run share its id, so a re-run
    cannot prove it wrote the green gate. Mutations: drop `success()`, `run_attempt` or
    `startsWith`; drop `continue-on-error`; add a step after it -- each red."""
    ref, number, sha = _CLOSERS[workflow]
    assert workflow_jobs(workflow)["summary"]["steps"][-1] == {
        "name": "Close a drift pull request whose gate is green",
        "if": (
            "${{ success() && github.run_attempt == '1' && "
            f"startsWith({ref}, 'shipmate/drift/') }}}}"
        ),
        "uses": local_action("drift-close"),
        "continue-on-error": True,
        "timeout-minutes": 3,
        "with": {
            "pr-number": f"${{{{ {number} }}}}",
            "head-sha": f"${{{{ {sha} }}}}",
            "app-id": "${{ vars.SHIPMATE_APP_ID }}",
            "private-key": "${{ secrets.SHIPMATE_APP_PRIVATE_KEY }}",
        },
    }
