"""Engine `comment-ops.yml`: the dispatch runs only after the authorization step said yes.

The job's two steps are one gate and one privileged action.
`scripts/authorize` writes `head_sha`, `environment` and a verdict of `false` on the same run,
and the verb comes from the parse step
either way -- so a refused `shipmate apply` carries everything a dispatch needs. If the `if:` on
the dispatch step is lost, any commenter's apply reaches the apply path with an App token. The
authorization decision is made exactly once, in the first step, and read exactly once, here.
"""

from _loader import (
    ENGINE_ENVIRONMENT,
    WORKFLOWS,
    local_action,
    step_using,
    workflow_jobs,
    workflow_yaml,
)

WF = WORKFLOWS / "comment-ops.yml"


def test_the_workflow_declares_one_optional_input_and_one_secret():
    """Mutation: add any other `workflow_call` input, or make the secret `required: true` --
    which fails at load time for every consumer scoping the key to an environment."""
    call = workflow_yaml(WF)["on"]["workflow_call"]
    assert call["inputs"] == {
        "runs_on": {"required": False, "default": "ubuntu-26.04-arm", "type": "string"}
    }
    assert call["secrets"] == {"SHIPMATE_APP_PRIVATE_KEY": {"required": False}}


def test_only_human_pull_request_comments_naming_shipmate_are_handled():
    """issue_comment fires on issues too. Without the pull-request clause every issue comment in
    the repository spins a job binding `shipmate-engine`. Issues and pull requests share one
    number sequence, so the `pulls/<n>` read 404s and the command refuses -- cost and
    pending-deployment noise, not an escalation. The bot and `contains` clauses skip the
    runner for comments the step guard and the parser would ignore anyway. Mutations: drop the
    bot clause; drop the `contains` clause; `contains` -> `startsWith`, which misses a command
    that follows other lines."""
    assert workflow_jobs(WF)["ops"]["if"] == (
        "${{ github.event.issue.pull_request"
        " && !endsWith(github.event.comment.user.login, '[bot]')"
        " && contains(github.event.comment.body, 'shipmate') }}"
    )


def test_the_ops_job_stops_at_30_minutes():
    """Mutations: drop `timeout-minutes`; set it to 5."""
    assert workflow_jobs(WF)["ops"]["timeout-minutes"] == 30


def test_the_dispatch_step_runs_only_when_the_guard_authorized():
    """Mutation: delete the dispatch step's `if:`, or change `'true'` to `'false'`."""
    assert (
        step_using(WF, "ops", "actions/dispatch")["if"]
        == "${{ steps.authz.outputs.authorized == 'true' }}"
    )


def test_the_guard_step_runs_before_the_dispatch_step():
    """Mutation: swap the two steps. A dispatch reading a not-yet-produced output gets the empty
    string, which the `== 'true'` comparison rejects -- but only by accident; the order is the
    property."""
    uses = [str(s.get("uses", "")).split("@")[0] for s in workflow_jobs(WF)["ops"]["steps"]]
    assert uses == [
        local_action("comment-ops"),
        local_action("dispatch"),
    ]


def test_every_job_declares_its_own_permissions():
    """Whole map, so the single job is pinned too. A callee's permissions cap at the caller's
    job block; granting less kills the run at load time with no job and no log, so the shim's
    block must match this set exactly.

    Mutations: drop `issues: write`, and the reaction and refusal comment fail; delete the whole
    block, and the job silently gets the empty floor.
    """
    assert {j: v.get("permissions") for j, v in workflow_jobs(WF).items()} == {
        "ops": {
            "contents": "read",
            "issues": "write",
            "pull-requests": "write",
            "actions": "read",
        }
    }


def test_every_job_binds_the_engine_environment():
    """Whole map: binding the environment is what supplies the App key, so a job that lost the
    binding cannot mint a token and every `shipmate apply` comment dies quietly.

    Mutation: delete the `environment:`.
    """
    bound = {j: v.get("environment") for j, v in workflow_jobs(WF).items()}
    assert bound == {"ops": ENGINE_ENVIRONMENT}


def test_the_authz_step_passes_this_whole_with_block():
    """Hand-written. This is the deciding step, so every input here is a security input.
    `comment-user` twice over: it is the `[bot]` loop guard's only subject, and it is the login
    whose repository permission authorizes an apply.

    Mutations: delete `comment-user`, and the loop guard sees an empty login, never matches
    `*[bot]`, and shipmate's own help output re-triggers the command grammar; rewire it to a
    constant privileged login, and every commenter's `shipmate apply` passes the permission
    check; add an `exempt-envs` input back, and the gate settings acquire a second source that a
    repository variable can set without a pull request. `github-vars` is not that: it resolves
    only the `{vars: NAME}` references the file itself names, so the file still chooses;
    delete it, and a file holding a reference refuses every apply and unlock.
    """
    assert step_using(WF, "ops", "actions/comment-ops")["with"] == {
        "app-id": "${{ vars.SHIPMATE_APP_ID }}",
        "private-key": "${{ secrets.SHIPMATE_APP_PRIVATE_KEY }}",
        "comment-body": "${{ github.event.comment.body }}",
        "comment-user": "${{ github.event.comment.user.login }}",
        "comment-id": "${{ github.event.comment.id }}",
        "pr-number": "${{ github.event.issue.number }}",
        "github-vars": "${{ toJSON(vars) }}",
    }


def test_the_dispatch_step_passes_this_whole_with_block():
    """Hand-written.

    Mutations: `ref: ${{ github.event.pull_request.head.sha }}`; drop `comment-id`, and no
    dispatched run can claim its comment.
    """
    assert step_using(WF, "ops", "actions/dispatch")["with"] == {
        "app-id": "${{ vars.SHIPMATE_APP_ID }}",
        "private-key": "${{ secrets.SHIPMATE_APP_PRIVATE_KEY }}",
        "verb": "${{ steps.authz.outputs.verb }}",
        "environment": "${{ steps.authz.outputs.environment }}",
        "ref": "${{ steps.authz.outputs.head-sha }}",
        "pr-number": "${{ github.event.issue.number }}",
        "comment-id": "${{ github.event.comment.id }}",
    }
