"""`scripts/drift-close` against a fake GitHub, and the action and workflow steps that run it.

Threat model: accidental regression. A dropped stop condition closes a pull request whose
environment does not match git; a dropped re-read leaves a push on a closed pull request.
"""

import json

import _shipmate
import pytest
from _detect_fixtures import plan_listing_urls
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
    "body=Closed: this pull request has nothing left to apply for `dev-eu`.",
]


_BASED = f"repos/{_REPO}/pulls?state=open&base={_REF.replace('/', '%2F')}&per_page=100"
_APPLIED = '{"data":{"updateRefs":{"clientMutationId":null}}}'
_DELETE = {
    "repo": "R_1",
    "updates": [
        {"name": f"refs/heads/{_REF}", "beforeOid": _HEAD, "afterOid": "0" * 40, "force": False}
    ],
}


#: The App's bot user, and the repository's `--jq .node_id`.
_STATIC = {"users/shipmate-test%5Bbot%5D": '{"id": 306306466}', f"repos/{_REPO}": "R_1\n"}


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
    `pulls` are the pull request's successive reads, the last one repeated. `runs` is the recent
    runs' listing, whose `total_count` is `total`, by default its length; the older runs' listings
    are empty. A call holding a string of `fail` exits non-transiently. `refs` is the drift
    branch's listing, `answer` what `updateRefs` prints, each item of a list once and the last
    repeated, `sent` each body it was sent. `static[_BASED]` lists the open pull requests on the
    drift branch as a base."""

    def __init__(self):
        self.pulls, self.gates = [_pull()], [_gate()]
        self.runs, self.total = [_apply_run(_OWN)], None
        self.fail, self.writes = (), []
        self.refs, self.answer, self.sent = [], [_APPLIED], []
        self.static = {**_STATIC, _BASED: "[]"}

    def __call__(self, args, stdin="", **_):
        assert args[:2] == ["gh", "api"], args
        if any(needle in " ".join(args) for needle in self.fail):
            raise SystemExit(f"command failed (1): {' '.join(args[:3])}\nHTTP 403")
        if args == ["gh", "api", _PULL]:
            pull = self.pulls.pop(0) if len(self.pulls) > 1 else self.pulls[0]
            return json.dumps(pull)
        if args[2] in self.static:
            return self.static[args[2]]
        if args[2:4] == ["--paginate", f"repos/{_REPO}/commits/{_HEAD}/statuses?per_page=100"]:
            return "".join(json.dumps(g) + "\n" for g in self.gates)
        if args[2] in (listings := plan_listing_urls(_REPO)):
            rows = self.runs if args[2] == listings[0] else []
            total = len(rows) if self.total is None or not rows else self.total
            return json.dumps({"total_count": total, "workflow_runs": rows})
        if args[2] == f"repos/{_REPO}/git/matching-refs/heads/{_REF}":
            return json.dumps(self.refs)
        if args == ["gh", "api", "graphql", "-H", "Content-Type: application/json", "--input", "-"]:
            self.sent.append(json.loads(stdin)["variables"])
            return self._updated()
        assert "-f" in args, f"unexpected read: {args}"
        self.writes.append(args)
        return "{}"

    def _updated(self):
        answer = self.answer.pop(0) if len(self.answer) > 1 else self.answer[0]
        if isinstance(answer, SystemExit):
            raise answer
        return answer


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
@pytest.mark.parametrize("argv", [(), ("delete-branch",)], ids=["close", "delete-branch"])
def test_an_unusable_environment_refuses_before_any_write(
    github, monkeypatch, changes, message, argv
):
    """Mutations: drop the empty-slug refusal -- red (stops as another author's, exit 0); drop
    `validate_head_sha` -- red."""
    for name, value in changes.items():
        monkeypatch.setenv(name, value)
    with pytest.raises(SystemExit) as exc:
        _main(monkeypatch, *argv)
    assert (exc.value.code, github.writes, github.sent) == (message, [], [])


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


def test_an_unknown_argument_refuses(github, monkeypatch):
    """Mutation: run `close` on any argument -- red."""
    with pytest.raises(SystemExit) as exc:
        _main(monkeypatch, "delete")
    assert (exc.value.code, github.writes) == ("::error::usage: drift-close [delete-branch]", [])


def test_a_closed_drift_pull_requests_branch_is_deleted_at_the_events_head(
    github, monkeypatch, capsys
):
    """A pull request on another base does not count: GitHub ignores a filter it cannot read.
    Mutations: send a zero `beforeOid`; drop the base name compare -- each red."""
    github.pulls, github.static[_BASED] = [_pull(state="closed")], '[{"base": {"ref": "main"}}]'
    _main(monkeypatch, "delete-branch")
    assert (github.sent, github.writes) == ([_DELETE], [])
    assert capsys.readouterr() == ("", "")


@pytest.mark.parametrize(
    ("pull", "based", "reason"),
    [
        (_pull(), [], "the pull request is not closed"),
        (_pull(state="closed", changed_files=1), [], "it is not a drift pull request"),
        (_pull(state="closed", head=_head(ref="feat/x")), [], "it is not a drift pull request"),
        (
            _pull(state="closed", user={"login": "octocat"}),
            [],
            "the shipmate App did not open it",
        ),
        (_pull(state="closed", head=_head(sha=_MOVED)), [], "its head moved"),
        (_pull(state="closed"), [{"base": {"ref": _REF}}], "an open pull request is based on it"),
    ],
    ids=["reopened", "a changed file", "another branch", "a person's", "a moved head", "a base"],
)
def test_any_other_pull_request_keeps_its_branch(github, monkeypatch, capsys, pull, based, reason):
    """Mutations: drop the state check; drop `is_drift_pull`; drop `is_ours`; drop the head check;
    drop the base check -- each red."""
    github.pulls, github.static[_BASED] = [pull], json.dumps(based)
    _main(monkeypatch, "delete-branch")
    assert github.sent == []
    assert capsys.readouterr().out == (
        f"::notice::the branch of pull request #7 is kept: {reason}\n"
    )


def _listed(sha, ref=_REF):
    return {"ref": f"refs/heads/{ref}", "object": {"type": "commit", "sha": sha}}


_REFUSED = '{"data":{"updateRefs":null},"errors":[{"message":"Something went wrong"}]}'
_LIMITED = SystemExit("command failed (1): gh api graphql\ngh: exceeded a secondary rate limit")


@pytest.mark.parametrize(
    "refs",
    [
        [],
        # The listing is a prefix match, so another branch can stand in it.
        [_listed(_HEAD, f"{_REF}0")],
        [_listed(_MOVED)],
    ],
    ids=["absent", "absent beside a longer name", "moved"],
)
def test_a_failed_delete_of_a_branch_that_is_gone_or_moved_succeeds(github, monkeypatch, refs):
    """GitHub may have deleted the branch at the merge. Mutation: return the failure whatever the
    ref holds -- red (sleeps unpatched)."""
    github.pulls, github.answer, github.refs = [_pull(state="closed")], [_REFUSED], refs
    _main(monkeypatch, "delete-branch")
    assert github.sent == [_DELETE]


@pytest.mark.parametrize(
    ("answer", "waits"),
    [(_REFUSED, [2]), (_LIMITED, [60])],
    ids=["an untyped error", "the secondary rate limit"],
)
def test_a_failed_delete_of_a_branch_still_at_its_head_is_sent_again(
    github, monkeypatch, sleeps, answer, waits
):
    """A rate-limited call is not read back. Mutations: return after one failure; drop
    `rate_limit_wait`; read back after a rate limit -- each red."""
    github.pulls, github.answer = [_pull(state="closed")], [answer, _APPLIED]
    github.refs = [] if answer is _LIMITED else [_listed(_HEAD)]
    _main(monkeypatch, "delete-branch")
    assert (github.sent, sleeps) == ([_DELETE, _DELETE], waits)


def test_a_pull_request_reopened_before_the_next_send_keeps_its_branch(
    github, monkeypatch, sleeps, capsys
):
    """Mutation: read the pull request once, before the loop -- red."""
    github.pulls, github.answer = [_pull(state="closed"), _pull()], [_REFUSED]
    github.refs = [_listed(_HEAD)]
    _main(monkeypatch, "delete-branch")
    assert (github.sent, sleeps) == ([_DELETE], [2])
    assert capsys.readouterr().out == (
        "::notice::the branch of pull request #7 is kept: the pull request is not closed\n"
    )


def test_a_delete_refused_every_time_is_an_error(github, monkeypatch, sleeps):
    """Mutation: drop the `raise` -- red."""
    github.pulls, github.answer = [_pull(state="closed")], [_REFUSED]
    github.refs = [_listed(_HEAD)]
    with pytest.raises(SystemExit) as exc:
        _main(monkeypatch, "delete-branch")
    assert str(exc.value.code).startswith("::error::updateRefs answered ")
    assert (github.sent, sleeps) == ([_DELETE] * 6, [2, 5, 10, 20, 30])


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
            "uses": "actions/create-github-app-token@acaece7d8da19e4b5d04e168913c70a76932682e",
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


def test_the_branch_delete_action_runs_the_subcommand_with_its_inputs():
    """Mutations: drop `delete-branch`; drop `permission-contents` -- each red."""
    assert action_steps("drift-branch-delete") == _action_steps(
        "Delete the drift branch",
        'exec python3 "$GITHUB_ACTION_PATH/../../scripts/drift-close" delete-branch',
        {"SHIPMATE_APP_SLUG": "${{ steps.token.outputs.app-slug }}"},
        **{"permission-contents": "write", "permission-pull-requests": "read"},
    )
    assert set(action_yaml("drift-branch-delete")["inputs"]) == _INPUTS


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
