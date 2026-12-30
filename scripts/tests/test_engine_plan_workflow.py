"""Engine `plan.yml`: the wiring a consumer's wrapper used to own.

Five `shipmate doctor` probes and four docs-snippet guards existed because a consumer wrapper
could wire a constant where a fact belongs -- `head-repo: ${{ github.repository }}` states the
safe answer for every run, fork pull requests included, and nothing else in the system can see
it. The wiring is engine YAML now, SHA-pinned and reviewed, so the checks move here.

Every assertion is a whole hand-written value against parsed output. A key-set test
passes an entry whose expression was mistyped; a substring test is satisfied by a comment.
"""

import re

import pytest
from _loader import (
    ENGINE_ENVIRONMENT,
    WORKFLOWS,
    checkouts,
    evaluate,
    local_action,
    secrets_refs,
    step_using,
    strings,
    workflow_jobs,
    workflow_yaml,
)

WF = WORKFLOWS / "plan.yml"


def test_the_workflow_call_inputs_are_exactly_these():
    """Mutation: re-declare `state_suffix: { required: true, type: string }`."""
    assert workflow_yaml(WF)["on"]["workflow_call"]["inputs"] == {
        "runs_on": {"required": False, "default": "ubuntu-26.04-arm", "type": "string"},
    }


def test_the_workflow_call_secrets_are_exactly_these():
    """`required: true` on any of the three would fail at load time: consumers scope the two
    engine keys to an environment rather than the repository, and a consumer who forwards no
    secrets of their own holds no `SHIPMATE_SECRETS` to pass at all."""
    assert workflow_yaml(WF)["on"]["workflow_call"]["secrets"] == {
        "SHIPMATE_APP_PRIVATE_KEY": {"required": False},
        "SHIPMATE_ENCRYPTION_KEY": {"required": False},
        "SHIPMATE_SECRETS": {"required": False},
    }


def test_every_job_declares_its_own_permissions():
    """Mutation: `permissions: { checks: write }` on `progress` -- red."""
    jobs = workflow_jobs(WF)
    assert {j: v.get("permissions") for j, v in jobs.items()} == {
        "claim": {},
        "facts": {"pull-requests": "read"},
        "draft": {"pull-requests": "read"},
        "retarget": {},
        "progress": {},
        "defer": {},
        "defer-auto": {},
        "detect": {"contents": "read", "pull-requests": "read"},
        "plan": {"contents": "read", "id-token": "write"},
        "publish": {"contents": "read"},
        "summary": {"contents": "read"},
        "gate-hold": {},
        "outcome": {},
    }


def test_these_jobs_resolve_pull_request_facts_with_these_inputs():
    """`facts` produces what `summary` publishes on; `draft`, `defer` and `detect` each read
    their own, so none waits for `facts`, and `plan` and `summary` publish only when `detect`'s
    head is `facts`'s. Mutations: add a second `actions/pr-facts` step to `detect`; drop
    `refuse-fork` from `detect`'s or `defer`'s; drop `strict-draft` from `draft`'s; drop the
    `head-ref` or `base-ref` line from `facts`'s outputs."""
    producers = [
        (job_id, s.get("id"), s.get("with"))
        for job_id, job in workflow_jobs(WF).items()
        for s in (job.get("steps") or [])
        if "actions/pr-facts" in str(s.get("uses", ""))
    ]
    assert producers == [
        ("facts", "facts", None),
        ("draft", "facts", {"strict-draft": "true"}),
        ("defer", "facts", {"refuse-fork": "true"}),
        ("detect", "facts", {"refuse-fork": "true"}),
    ]
    assert workflow_jobs(WF)["facts"]["outputs"] == {
        "head-sha": "${{ steps.facts.outputs.head-sha }}",
        "head-repo": "${{ steps.facts.outputs.head-repo }}",
        "head-ref": "${{ steps.facts.outputs.head-ref }}",
        "base-ref": "${{ steps.facts.outputs.base-ref }}",
        "pr-number": "${{ steps.facts.outputs.pr-number }}",
        "is-draft": "${{ steps.facts.outputs.is-draft }}",
        "on-demand": "${{ steps.facts.outputs.on-demand }}",
    }


def test_build_matrix_reads_detects_own_facts_and_states_no_constant():
    """The half that matters more than the summary call's: a wrong value here passes the fork
    refusal itself. Mutation: `head-repo: ${{ github.repository }}`. Mutation: drop the
    `base-ref` line -- build-matrix refuses every plan. Mutation: drop the `head-ref` line -- a
    drift pull request plans no cell and greens its gate. Mutation: read `needs.facts.outputs`
    (`detect` no longer needs `facts`, so every value reads empty)."""
    assert step_using(WF, "detect", "actions/build-matrix")["with"] == {
        "base-ref": "${{ steps.facts.outputs.base-ref }}",
        "head-repo": "${{ steps.facts.outputs.head-repo }}",
        "head-sha": "${{ steps.facts.outputs.head-sha }}",
        "head-ref": "${{ steps.facts.outputs.head-ref }}",
        "github-vars": "${{ toJSON(vars) }}",
        "tools": "${{ steps.setup.outputs.tools }}",
    }


def test_the_plan_workflow_never_sets_sweep():
    """`sweep: "true"` skips build-matrix's head-repository and head-commit refusals.
    drift.yml is required to carry it; a plan workflow must never. Mutation: add the key."""
    for job in workflow_jobs(WF).values():
        for step in job.get("steps") or []:
            assert "sweep" not in (step.get("with") or {})


def test_every_checkout_takes_the_head_its_job_planned():
    """Both jobs that check out, every checkout compared whole and in order: `detect` its own
    `pr-facts` head, `plan` the `facts` head, which its `if:` requires equal. plan-cell refuses a
    checkout that is not `expected-head`, so its cell and its checkout must agree; `detect` has
    no such refusal, and a `github.sha` there builds the matrix from default-branch content while
    build-matrix's own refusals still pass, because they read `detect`'s own facts.
    `fetch-depth: 0` is load-bearing in `detect` only: without the full history
    `terramate list --changed` and `lost_env_tags`' `git diff` find nothing and report it as no
    change. `plan` diffs nothing.
    `filter: blob:none` keeps that history and fetches file contents on demand.
    `persist-credentials: false` keeps the job token out of the git config of a checkout whose
    pull request code `plan` then runs; `detect` runs none of it.

    Mutations: `ref: ${{ github.sha }}` on `detect`, the same on `plan`, `fetch-depth` deleted
    from `detect`, `filter` deleted from `detect`, `fetch-depth: 0` added to `plan`,
    `persist-credentials` deleted from `plan`, and `persist-credentials: false` added to
    `detect`.
    """
    head = "${{ needs.facts.outputs.head-sha }}"
    # PyYAML gives the int 0, not "0".
    expected = {
        "detect": {
            "ref": "${{ steps.facts.outputs.head-sha }}",
            "fetch-depth": 0,
            "filter": "blob:none",
        },
        "plan": {"ref": head, "persist-credentials": False},
    }
    for job_id, with_block in expected.items():
        got = [s.get("with") for s in checkouts(workflow_jobs(WF)[job_id]["steps"])]
        assert got == [with_block], job_id


def test_the_cell_binds_the_environment_detect_resolved():
    """Hand-written whole value: no environment name in workflow YAML. Mutation: replace it
    with a literal `dev-eu`.
    """
    assert workflow_jobs(WF)["plan"]["environment"] == "${{ matrix.env_binding }}"


def test_the_cell_job_name_is_the_cell_grammar():
    """`summary-comment` and `gate-state` name a plan cell's check by
    `apply-gate.plan_check_name`, `plan / <env> / <stack>`, which exists only while this
    job's `name:` renders `<env> / <stack>`. Mutation: swap the two matrix keys."""
    assert workflow_jobs(WF)["plan"]["name"] == "${{ matrix.environment }} / ${{ matrix.stack }}"


def test_the_cell_passes_this_whole_with_block():
    """The whole mapping against a hand-written constant, not the keys this file happens to
    reason about elsewhere: a key checked one at a time relocates the hole to whichever key is
    not named, and a dropped `with:` line reaches a composite action as the empty string rather
    than as an error. plan-cell refuses an empty `expected-head` and an empty
    `encryption-key`, but only once a run reaches the cell.

    Mutations: `encryption-key` deleted, `expected-head: ${{ github.sha }}`, and `slug`
    deleted.
    """
    assert step_using(WF, "plan", "actions/plan-cell")["with"] == {
        "tf-vars": "${{ toJSON(matrix.tf_vars) }}",
        "github-vars": "${{ toJSON(vars) }}",
        "consumer-secrets": "${{ secrets.SHIPMATE_SECRETS }}",
        "stack": "${{ matrix.stack }}",
        "slug": "${{ matrix.slug }}",
        "env": "${{ matrix.environment }}",
        "expected-head": "${{ needs.facts.outputs.head-sha }}",
        "encryption-key": "${{ secrets.SHIPMATE_ENCRYPTION_KEY }}",
    }


def test_the_cell_job_references_exactly_these_secrets():
    """The plan job runs pull request code, so every secret it references reaches that code.
    Every string of the whole job is walked, and within each only its `${{ }}` expressions; the
    App key's absence is `test_cells_hold_no_app_key.py`'s.

    Mutations: a job-level `env: { K: ${{ secrets.SHIPMATE_VARS }} }`; a plan-cell input
    `${{ toJSON(secrets) }}`; a plan-cell input `${{ secrets['SHIPMATE_VARS'] }}`.
    """
    assert secrets_refs(workflow_jobs(WF)["plan"]) == [
        "secrets.SHIPMATE_ENCRYPTION_KEY",
        "secrets.SHIPMATE_SECRETS",
    ]


def test_the_workflow_reads_the_event_payload_only_to_start_a_job():
    """`pr-facts` produces every pull-request fact a job acts on, and a fact read from the
    payload beside it is a second producer of the same fact. This file answers to whatever
    trigger its caller declares -- a `workflow_dispatch` run's payload carries no
    `github.event.pull_request` at all, so every expression reading it renders empty, and an
    empty checkout `ref` plans the dispatch ref while an empty `head-repo` refuses `summary`.
    Both fail toward a green gate over a pull request nobody planned.

    The shim owns the one read that has to exist -- the concurrency group, where `needs` is not
    in scope -- so each job's reads are compared whole rather than per expression. `claim` runs
    before `facts` exists and reads the dispatch's own `comment_id`, which no pull request
    holds, and its `pr_number` only to address the not-started reply; under
    `pull_request_target` both read empty and the job skips. `outcome` reads `pr_number` only to
    address its reply when `facts` failed, and only for a run whose `claim` validated that
    number. `facts`, `detect` and `outcome` read `comment_id` for the claim gate's bypass, which
    admits a run that carries none. `defer` and `defer-auto` read `action`, the trigger's
    activity type, which no pull request fact carries. The draft flag decides only whether
    `draft`, `defer` and `detect` start, read through `toJSON` because GitHub's `==` reads a
    null flag equal to `false`; each started job reads its facts from `pr-facts`. `defer` also
    compares the head repository's id with this repository's, only to keep a fork out of
    `shipmate-engine`. `retarget` reads the same start facts, the trigger's `changes.base`, and
    the payload's head SHA where `summary` reads `facts`': `needs` would delay the hold by
    `facts`' run, and the hold must land before `summary`'s, as early as possible. It starts only
    on `pull_request_target` and attempt 1, so the payload is present and is the event's; a hold
    on a head a later push left is on a commit no merge reads.

    Mutations: `env: { PR: ${{ github.event.pull_request.number }} }` on the `detect` job;
    `github.event.inputs.ref` added to `claim`'s `with:` or to `outcome`'s.
    """
    found = {
        job_id: sorted({m for s in strings(job) for m in re.findall(r"github\.event\.[\w.]*", s)})
        for job_id, job in workflow_jobs(WF).items()
    }
    assert found == {
        "claim": ["github.event.inputs.comment_id", "github.event.inputs.pr_number"],
        "facts": ["github.event.inputs.comment_id"],
        "draft": ["github.event.pull_request.draft"],
        "retarget": [
            "github.event.action",
            "github.event.changes.base",
            "github.event.pull_request.draft",
            "github.event.pull_request.head.repo.id",
            "github.event.pull_request.head.sha",
            "github.event.repository.id",
        ],
        "progress": [],
        "defer": [
            "github.event.action",
            "github.event.pull_request.draft",
            "github.event.pull_request.head.repo.id",
            "github.event.repository.id",
        ],
        "defer-auto": ["github.event.action"],
        "detect": ["github.event.inputs.comment_id", "github.event.pull_request.draft"],
        "plan": [],
        "publish": [],
        "summary": [],
        "gate-hold": [],
        "outcome": ["github.event.inputs.comment_id", "github.event.inputs.pr_number"],
    }, f"plan.yml reads the event payload: {found}"


#: Both gated jobs' whole `if:`, hand-written rather than read back from the file, as
#: `test_engine_drift_workflow.py` pins drift's pair. A substring check over either survives
#: `||` -> `&&`, which keeps every word and inverts the gate.
#: The head-match predicate: `detect` planned the head and base branch `facts` names, and that
#: head is known. `plan`, `publish`, `summary` and `gate-hold` must carry it identically.
HEAD_MATCH = (
    "needs.facts.outputs.head-sha != '' && "
    "needs.detect.outputs.head_sha == needs.facts.outputs.head-sha && "
    "needs.detect.outputs.base_ref == needs.facts.outputs.base-ref"
)
_GATED_IF = {
    "detect": (
        "${{ !cancelled() && (needs.claim.outputs.state == 'owned' || "
        "github.event.inputs.comment_id == '') && needs.defer.outputs.run == '' && "
        "(github.event_name == 'workflow_dispatch' || "
        "(toJSON(github.event.pull_request.draft) == 'false' && "
        "needs.draft.result == 'skipped') || (needs.draft.result == 'success' && "
        "needs.draft.outputs.is_draft == 'false')) }}"
    ),
    "plan": (
        "${{ !cancelled() && needs.detect.result == 'success' && "
        f"needs.detect.outputs.empty == 'false' && {HEAD_MATCH} }}}}"
    ),
}
#: Every `if:` carrying `HEAD_MATCH`, whole.
_HEAD_MATCH_IF = {
    "plan": _GATED_IF["plan"],
    "publish": (
        "${{ !cancelled() && github.event_name == 'pull_request_target' && "
        "github.run_attempt == '1' && needs.facts.outputs.head-repo != '' && "
        "needs.facts.outputs.head-repo == github.repository && "
        "!startsWith(needs.facts.outputs.head-ref, 'shipmate/drift/') && "
        "needs.detect.result == 'success' && needs.detect.outputs.empty == 'false' && "
        f"{HEAD_MATCH} && needs.detect.outputs.count < 20 && "
        "fromJSON(needs.detect.outputs.count) <= fromJSON(needs.detect.outputs.max_parallel) && "
        'contains(fromJSON(\'["ubuntu-latest", "ubuntu-24.04", "ubuntu-24.04-arm", '
        '"ubuntu-26.04", "ubuntu-26.04-arm"]\'), inputs.runs_on) }}'
    ),
    "summary": (
        "${{ !cancelled() && needs.facts.outputs.head-repo != '' && "
        "needs.facts.outputs.head-repo == github.repository && needs.defer.outputs.run == '' && "
        "needs.publish.outputs.published != github.run_attempt && "
        f"(needs.detect.result != 'success' || ({HEAD_MATCH})) }}}}"
    ),
    "gate-hold": (
        "${{ !cancelled() && (needs.summary.result == 'cancelled' || "
        "needs.summary.result == 'failure' || (needs.summary.result == 'skipped' && "
        "needs.facts.result == 'success' && "
        f"needs.detect.result == 'success' && !({HEAD_MATCH}))) }}}}"
    ),
}


def test_the_detect_and_plan_jobs_carry_exactly_these_gates():
    """Mutations, each reddening only its own case: drop `detect`'s `workflow_dispatch` clause,
    and a `shipmate plan` on a draft skips `detect` and `plan`, so the plan a person asked for
    never runs; turn any `||` into `&&`;
    invert `plan`'s `empty` comparison, and a pull request with changed stacks plans no cell
    while the gate greens over it; replace either `!cancelled()` with nothing (the implicit
    `success()` reads every ancestor, so an autoplan's skipped `claim` would skip both); drop
    `plan`'s `result == 'success'` clause (a failed `detect` would start the cells); drop
    `detect`'s claim clause (a second run of one comment plans again); drop `detect`'s
    `needs.defer.outputs.run == ''` (a ready run plans the head an earlier autoplan published).

    `facts` and `summary` are absent by design: `test_claim_wiring.py` owns `facts`'s gate, and
    `test_summary_workflow_guards.py` owns `summary`'s. The job-id list there is what fails when
    a fourth gated job appears.
    """
    jobs = workflow_jobs(WF)
    assert {j: " ".join(jobs[j]["if"].split()) for j in _GATED_IF} == _GATED_IF


#: Every plan job's whole `needs`, hand-written; None where the job declares none.
_NEEDS = {
    "claim": None,
    "facts": ["claim"],
    "draft": None,
    "retarget": None,
    "progress": ["facts"],
    "defer": None,
    "defer-auto": ["facts", "defer", "detect"],
    "detect": ["claim", "draft", "defer"],
    "plan": ["facts", "detect"],
    "publish": ["facts", "draft", "defer", "detect", "retarget"],
    "summary": ["facts", "draft", "defer", "detect", "plan", "retarget", "publish"],
    "gate-hold": ["facts", "detect", "summary", "retarget"],
    "outcome": ["claim", "facts", "summary"],
}


def test_the_plan_jobs_wait_for_exactly_these_jobs():
    """Every job of `plan.yml` and its whole `needs`, so an added or renamed job is red too.
    `detect` and `summary` wait for `defer` and `draft`, and no job waits for `progress`, which
    starts the plan run check.

    Mutations: drop `defer` from `detect`'s `needs`; drop it from `summary`'s (either then reads
    `needs.defer.outputs.run` as empty and plans); drop `draft` from either (its result reads
    empty, so `detect` never starts on a draft and `summary` reads a failed draft read); re-add
    `needs: facts` to `defer`, or `facts` to `detect`'s (each waits for `facts` again); add
    `progress` to `detect`'s, `summary`'s, `outcome`'s or `defer-auto`'s; add `retarget` to
    `facts`'s -- each red."""
    jobs = workflow_jobs(WF)
    assert {j: jobs[j].get("needs") for j in jobs} == _NEEDS


def test_the_defer_job_is_wired_exactly():
    """Only on a ready-for-review autoplan of a non-draft payload whose head repository is this
    one, so a fork never enters `shipmate-engine`; its first step refuses any other head
    repository before the App key is used. Mutations: drop the id clause; drop the `pr-facts`
    step (a case-only mismatch reaches `plan-defer`); re-add
    `needs: facts`; drop the `ready_for_review` clause (every autoplan reads); drop the draft
    clause; pass `head-sha: ${{ github.sha }}`; drop the `auto` output (`defer-auto` reads it
    empty and starts on a published `no`)."""
    assert workflow_jobs(WF)["defer"] == {
        "if": (
            "${{ github.event_name == 'pull_request_target' && "
            "github.event.action == 'ready_for_review' && "
            "toJSON(github.event.pull_request.draft) == 'false' && "
            "github.event.pull_request.head.repo.id == github.event.repository.id }}"
        ),
        "runs-on": "ubuntu-slim",
        "environment": ENGINE_ENVIRONMENT,
        "permissions": {},
        "outputs": {
            "run": "${{ steps.defer.outputs.run }}",
            "auto": "${{ steps.defer.outputs.auto }}",
        },
        "steps": [
            {"id": "facts", "uses": local_action("pr-facts"), "with": {"refuse-fork": "true"}},
            {
                "id": "defer",
                "uses": local_action("plan-defer"),
                "with": {
                    "head-sha": "${{ steps.facts.outputs.head-sha }}",
                    "pr-number": "${{ steps.facts.outputs.pr-number }}",
                    "app-id": "${{ vars.SHIPMATE_APP_ID }}",
                    "private-key": "${{ secrets.SHIPMATE_APP_PRIVATE_KEY }}",
                },
            },
        ],
    }


#: The comment above `defer-auto`'s `continue-on-error`, which the parsed file drops.
_DEFER_AUTO_WHY = """\
    # Only a failed `verify-app-key` or `python-yaml` step fails this job (the latter replies
    # under `auto` `yes`); a failed decision or dispatch warns or replies and ends it `success`.
    # `continue-on-error` keeps the run `success`, which `_deferred_run` needs to read past.
    continue-on-error: true
"""


def test_the_defer_auto_job_is_wired_exactly():
    """It holds the App key only on the first attempt of a same-repository ready-for-review
    autoplan whose `defer` named an earlier plan run, and it never fails the run.

    Mutations: drop `github.run_attempt == '1'` (a re-run dispatches again); drop the
    `github.event_name` clause; drop the head-repo clause (the key reaches a fork's ready run);
    change `needs.defer.outputs.run != ''` to `==`; drop `continue-on-error` (a failed dispatch
    fails the run, and `_deferred_run` stops reading it past); drop its comment; drop `detect` from
    `needs` (the auto run can read `detect` pending and the run as not deferred); compare
    `needs.defer.outputs.auto == 'yes'` (an empty or `unread` answer skips the decision); drop the
    `auto` clause (a published `no` still starts it); drop the `== 'yes' ||` half (an ordinary pull
    request on a drift-named branch loses its auto apply); drop the `startsWith` half (an ordinary
    branch's `unread` answer skips the decision); drop the `auto-change` input. The `!cancelled()`
    lead lets it run past the `detect` that a deferring run skips."""
    assert workflow_jobs(WF)["defer-auto"] == {
        "needs": ["facts", "defer", "detect"],
        "if": (
            "${{ !cancelled() && github.event_name == 'pull_request_target' && "
            "github.event.action == 'ready_for_review' && github.run_attempt == '1' && "
            "needs.facts.result == 'success' && needs.facts.outputs.is-draft == 'false' && "
            "needs.facts.outputs.head-repo == github.repository && "
            "needs.defer.result == 'success' && needs.defer.outputs.run != '' && "
            "needs.defer.outputs.auto != 'no' && (needs.defer.outputs.auto == 'yes' || "
            "!startsWith(needs.facts.outputs.head-ref, 'shipmate/drift/')) }}"
        ),
        "runs-on": "ubuntu-slim",
        "environment": ENGINE_ENVIRONMENT,
        "permissions": {},
        "continue-on-error": True,
        "steps": [
            {
                "uses": local_action("auto-dispatch"),
                "with": {
                    "deferred-to": "${{ needs.defer.outputs.run }}",
                    "head-sha": "${{ needs.facts.outputs.head-sha }}",
                    "pr-number": "${{ needs.facts.outputs.pr-number }}",
                    "app-id": "${{ vars.SHIPMATE_APP_ID }}",
                    "private-key": "${{ secrets.SHIPMATE_APP_PRIVATE_KEY }}",
                    "github-vars": "${{ toJSON(vars) }}",
                    "auto-change": "${{ needs.defer.outputs.auto }}",
                },
            }
        ],
    }
    assert WF.read_text(encoding="utf-8").count(_DEFER_AUTO_WHY) == 1


def test_the_draft_job_is_wired_exactly():
    """It re-reads only a draft payload's flag, on an autoplan, and a failed or unreadable read
    fails it with no output rather than keeping the payload's `true`. Mutations: drop
    `strict-draft`; drop the `toJSON` draft clause (every autoplan waits for the API read);
    `permissions: {}` (the read fails); bind `shipmate-engine`."""
    assert workflow_jobs(WF)["draft"] == {
        "if": (
            "${{ github.event_name == 'pull_request_target' && "
            "toJSON(github.event.pull_request.draft) == 'true' }}"
        ),
        "runs-on": "ubuntu-slim",
        "permissions": {"pull-requests": "read"},
        "outputs": {"is_draft": "${{ steps.facts.outputs.is-draft }}"},
        "steps": [
            {"id": "facts", "uses": local_action("pr-facts"), "with": {"strict-draft": "true"}}
        ],
    }


def test_the_retarget_job_is_wired_exactly():
    """A base-branch change of a ready same-repository pull request writes this run's publish hold
    on the payload head before anything plans, in the head's gate-writer queue, and has no
    `needs`, so it starts beside `facts`. A failed write fails the run: no
    `continue-on-error`, since it is a gate write. `summary` and `gate-hold` wait for it, and
    their `!cancelled()` lead keeps a skipped or failed `retarget` from skipping them.

    Mutations: drop the concurrency group; add `continue-on-error: true`; drop `mode:
    publishing`; pass `head-sha: ${{ needs.facts.outputs.head-sha }}`; drop the
    `changes.base` clause."""
    assert workflow_jobs(WF)["retarget"] == {
        "if": (
            "${{ github.event_name == 'pull_request_target' && "
            "github.event.action == 'edited' && github.event.changes.base && "
            "toJSON(github.event.pull_request.draft) == 'false' && "
            "github.event.pull_request.head.repo.id == github.event.repository.id && "
            "github.run_attempt == '1' }}"
        ),
        "runs-on": "ubuntu-slim",
        "environment": ENGINE_ENVIRONMENT,
        "permissions": {},
        "concurrency": {
            "group": "shipmate-gate-${{ github.event.pull_request.head.sha }}",
            "cancel-in-progress": False,
            "queue": "max",
        },
        "steps": [
            {
                "uses": local_action("gate-refresh"),
                "with": {
                    "head-sha": "${{ github.event.pull_request.head.sha }}",
                    "app-id": "${{ vars.SHIPMATE_APP_ID }}",
                    "private-key": "${{ secrets.SHIPMATE_APP_PRIVATE_KEY }}",
                    "mode": "publishing",
                },
            }
        ],
    }


#: A base-branch change of a ready same-repository pull request, on attempt 1.
_RETARGET = {
    "github.event_name": "pull_request_target",
    "github.event.action": "edited",
    "github.event.changes.base": {"ref": {"from": "main"}, "sha": {"from": "a" * 40}},
    "github.event.pull_request.draft": False,
    "github.event.pull_request.head.repo.id": 1,
    "github.event.repository.id": 1,
    "github.run_attempt": "1",
}


@pytest.mark.parametrize(
    ("ctx", "expected"),
    [
        pytest.param(_RETARGET, True, id="base-change"),
        pytest.param({**_RETARGET, "github.event.changes.base": None}, False, id="title-edit"),
        pytest.param({**_RETARGET, "github.event.pull_request.draft": True}, False, id="draft"),
        pytest.param({**_RETARGET, "github.event.pull_request.draft": None}, False, id="null"),
        pytest.param({**_RETARGET, "github.event.pull_request.head.repo.id": 2}, False, id="fork"),
        pytest.param({**_RETARGET, "github.run_attempt": "2"}, False, id="re-run"),
        pytest.param({**_RETARGET, "github.event.action": "synchronize"}, False, id="push"),
    ],
)
def test_retarget_starts_only_on_a_base_change_of_a_ready_same_repository_pull_request(
    ctx, expected
):
    """`retarget`'s `if:`, evaluated with GitHub's loose `==`; truthiness, as GitHub reads it,
    since a null `changes.base` ends the `&&` chain on that null. Mutations: drop the
    `run_attempt` clause -- `re-run` red; drop the head repository id clause -- `fork` red;
    compare `github.event.pull_request.draft == false` -- `null` red, because GitHub reads a
    null flag equal to `false`; drop the `changes.base` clause -- `title-edit` red."""
    assert bool(evaluate(workflow_jobs(WF)["retarget"]["if"], ctx)) is expected


def test_plan_publish_summary_and_gate_hold_carry_one_head_match():
    """The four `if:`s, whole, each built on the one hand-written `HEAD_MATCH`. Mutations: drop
    `head-sha != ''` from any one; drop the head-match clause from `summary`; drop the base
    clause from any one; turn `gate-hold`'s `!(...)` into `(...)`; drop `gate-hold`'s
    `needs.facts.result` clause; drop any one clause of `publish`'s; compare `published` with `''`.
    `publish`'s `empty == 'false'` also keeps an empty plan from `await-cells`, which fails on
    one. `evaluate` knows no `<`, `<=` or `contains`, so that `if:` is compared only as text."""
    jobs = workflow_jobs(WF)
    assert {j: " ".join(jobs[j]["if"].split()) for j in _HEAD_MATCH_IF} == _HEAD_MATCH_IF


#: An autoplan of a non-draft payload: `claim` and `draft` skipped, nothing deferred.
_AUTOPLAN = {
    "cancelled()": False,
    "github.event_name": "pull_request_target",
    "github.event.action": "synchronize",
    "github.event.pull_request.draft": False,
    "github.event.pull_request.head.repo.fork": False,
    "github.event.pull_request.head.repo.id": 1,
    "github.event.repository.id": 1,
    "github.event.inputs.comment_id": None,
    "needs.claim.outputs.state": "",
    "needs.defer.outputs.run": "",
    "needs.draft.result": "skipped",
    "needs.draft.outputs.is_draft": "",
}
#: A ready-for-review click on a same-repository, non-draft payload.
_READY = {**_AUTOPLAN, "github.event.action": "ready_for_review"}
#: A draft payload: `draft` ran and re-read the flag.
_DRAFT = {**_AUTOPLAN, "github.event.pull_request.draft": True}
#: A commented plan whose claim this run owns. A dispatch carries no pull request payload.
_COMMENTED = {
    **_AUTOPLAN,
    "github.event_name": "workflow_dispatch",
    "github.event.pull_request.draft": None,
    "github.event.pull_request.head.repo.fork": None,
    "github.event.pull_request.head.repo.id": None,
    "github.event.inputs.comment_id": "42",
    "needs.claim.outputs.state": "owned",
}


@pytest.mark.parametrize(
    ("ctx", "expected"),
    [
        pytest.param(_AUTOPLAN, True, id="non-draft"),
        pytest.param({**_AUTOPLAN, "github.event.pull_request.draft": None}, False, id="null"),
        pytest.param(
            {**_DRAFT, "needs.draft.result": "success", "needs.draft.outputs.is_draft": "false"},
            True,
            id="draft-read-ready",
        ),
        pytest.param(
            {**_DRAFT, "needs.draft.result": "success", "needs.draft.outputs.is_draft": "true"},
            False,
            id="draft-read-draft",
        ),
        pytest.param({**_DRAFT, "needs.draft.result": "failure"}, False, id="draft-read-failed"),
        pytest.param({**_DRAFT, "needs.draft.result": "success"}, False, id="draft-read-empty"),
        pytest.param({**_AUTOPLAN, "needs.draft.result": "failure"}, False, id="non-draft-failed"),
        pytest.param(_COMMENTED, True, id="dispatch-owned"),
        pytest.param({**_COMMENTED, "needs.claim.outputs.state": "taken"}, False, id="taken"),
        pytest.param({**_AUTOPLAN, "needs.defer.outputs.run": "9"}, False, id="deferred"),
    ],
)
def test_detect_starts_on_these_runs(ctx, expected):
    """`detect`'s `if:`, evaluated with GitHub's loose `==`. Mutation: compare
    `github.event.pull_request.draft == false` instead of through `toJSON` -- `null` red,
    because GitHub reads a null flag equal to `false`."""
    assert evaluate(workflow_jobs(WF)["detect"]["if"], ctx) is expected


@pytest.mark.parametrize(
    ("ctx", "expected"),
    [
        pytest.param({**_READY}, True, id="ready"),
        pytest.param(
            {**_READY, "github.event.pull_request.head.repo.fork": True},
            True,
            id="forked-consumer",
        ),
        pytest.param(
            {
                **_READY,
                "github.event.pull_request.head.repo.fork": True,
                "github.event.pull_request.head.repo.id": 2,
            },
            False,
            id="fork",
        ),
        pytest.param(
            {
                **_READY,
                "github.event.pull_request.head.repo.fork": None,
                "github.event.pull_request.head.repo.id": None,
            },
            False,
            id="fork-null",
        ),
        pytest.param(
            {
                **_AUTOPLAN,
                "github.event.action": "ready_for_review",
                "github.event.pull_request.draft": None,
            },
            False,
            id="null",
        ),
        pytest.param(_AUTOPLAN, False, id="push"),
        pytest.param(_COMMENTED, False, id="dispatch"),
    ],
)
def test_defer_starts_only_on_a_ready_click_from_the_payload(ctx, expected):
    """It names an earlier run of the head from the payload alone, with no wait for `facts`, and
    a fork's click, or one whose head repository is gone (`fork-null`), never enters
    `shipmate-engine`. A same-repository click in a consumer that is itself a fork
    (`forked-consumer`) reads `head.repo.fork` true and still starts it. Mutations: compare
    `github.event.pull_request.draft == false` -- `null` red; drop the id clause -- `fork` and
    `fork-null` red; restore `toJSON(github.event.pull_request.head.repo.fork) == 'false'` --
    `forked-consumer` red."""
    assert evaluate(workflow_jobs(WF)["defer"]["if"], ctx) is expected


_DRAFT_TEXT = (
    "could not re-read whether the pull request is a draft; push again or comment shipmate plan"
)


def _summary_inputs(ctx):
    """`summary`'s `is-draft`, `detect-result` and `detect-refusal` inputs, evaluated."""
    step = step_using(WF, "summary", "actions/summary")["with"]
    return tuple(evaluate(step[k], ctx) for k in ("is-draft", "detect-result", "detect-refusal"))


def _draft_read(result, is_draft="", *, facts="false", detect="success", refusal=""):
    return {
        "needs.draft.result": result,
        "needs.draft.outputs.is_draft": is_draft,
        "needs.facts.outputs.is-draft": facts,
        "needs.detect.result": detect,
        "needs.detect.outputs.refusal": refusal,
    }


@pytest.mark.parametrize(
    ("ctx", "expected"),
    [
        pytest.param(_draft_read("skipped"), ("false", "success", ""), id="skipped"),
        pytest.param(
            _draft_read("skipped", detect="failure", refusal="fmt"),
            ("false", "failure", "fmt"),
            id="skipped-refused",
        ),
        pytest.param(
            _draft_read("success", "true", detect="skipped"),
            ("true", "skipped", ""),
            id="draft-ready-after-read",
        ),
        pytest.param(
            _draft_read("success", "false", facts="true"),
            ("false", "success", ""),
            id="draft-read-ready",
        ),
        pytest.param(
            _draft_read("failure", facts="true", detect="skipped"),
            ("", "failure", _DRAFT_TEXT),
            id="failure",
        ),
        pytest.param(
            _draft_read("cancelled", detect="skipped"),
            ("", "failure", _DRAFT_TEXT),
            id="cancelled",
        ),
        pytest.param(
            _draft_read("success", detect="skipped"),
            ("", "failure", _DRAFT_TEXT),
            id="success-empty",
        ),
    ],
)
def test_summary_follows_the_draft_read_and_fails_closed_without_one(ctx, expected):
    """`draft-ready-after-read`: a ready click between the `draft` and `facts` reads; `summary`
    follows `draft` (a draft hold), never `facts`. A `draft` that ran and left no answer is a
    failed detect with its own refusal. Mutations: the positive `D && refusal || text` form of
    `detect-refusal` (`skipped` red: an empty refusal falls through to the draft text);
    `is-draft` falling back to `facts` on a failed `draft` (`failure` red); `is-draft` reading
    `facts` first (`draft-ready-after-read` red)."""
    assert _summary_inputs(ctx) == expected


_SHA_A, _SHA_B = "a" * 40, "b" * 40


@pytest.mark.parametrize(
    ("facts_head", "detect_head", "detect_ref", "publishes"),
    [
        pytest.param("", "", "main", False, id="both-empty"),
        pytest.param(_SHA_A, "", "main", False, id="detect-empty"),
        pytest.param("", _SHA_A, "main", False, id="facts-empty"),
        pytest.param(_SHA_A, _SHA_A, "main", True, id="equal"),
        pytest.param(_SHA_A, _SHA_B, "main", False, id="different"),
        pytest.param(_SHA_A, _SHA_A, "release", False, id="other-base-ref"),
    ],
)
def test_only_the_head_both_jobs_read_publishes(facts_head, detect_head, detect_ref, publishes):
    """A commanded plan whose head or base branch moved between `facts` and `detect`, or a
    re-run of failed jobs whose `facts` names a newer head or base branch than the carried
    `detect`: no cell plans, `summary` skips, `gate-hold` runs with its two gate steps skipped,
    so only its mismatch notice and its plan run check ending run (on `facts`' head), and
    `outcome` replies. Mutations: drop `head-sha != ''` from `plan`'s `if:` (`both-empty` red);
    drop the head-match clause from `summary`'s (`different` red); drop `gate-hold`'s
    skipped-summary clause (`different` red); drop the base-ref clause from all three `if:`s
    (`other-base-ref` red)."""
    jobs = workflow_jobs(WF)
    ctx = {
        **_COMMENTED,
        "github.repository": "acme/demo",
        "needs.facts.outputs.head-repo": "acme/demo",
        "needs.facts.outputs.head-sha": facts_head,
        "needs.facts.outputs.base-ref": "main",
        "needs.facts.outputs.on-demand": "true",
        "needs.facts.result": "success",
        "needs.detect.result": "success",
        "needs.detect.outputs.empty": "false",
        "needs.detect.outputs.head_sha": detect_head,
        "needs.detect.outputs.base_ref": detect_ref,
        "needs.publish.outputs.published": "",
        "github.run_attempt": "1",
    }
    plans, summarizes = (evaluate(jobs[j]["if"], ctx) for j in ("plan", "summary"))
    ctx |= {
        "needs.summary.result": "success" if summarizes else "skipped",
        "needs.summary.outputs.superseded": "",
        "needs.summary.outputs.upsert": "created" if summarizes else "",
    }
    holds = evaluate(jobs["gate-hold"]["if"], ctx)
    steps = [evaluate(s["if"], ctx) for s in jobs["gate-hold"]["steps"][:3]]
    assert (plans, summarizes, holds, steps, evaluate(jobs["outcome"]["if"], ctx)) == (
        publishes,
        publishes,
        not publishes,
        [False, False, not publishes],
        not publishes,
    )


@pytest.mark.parametrize(
    ("published", "attempt", "runs"),
    [
        pytest.param("1", "1", False, id="published"),
        pytest.param("", "1", True, id="skipped-stopped-failed-or-lost"),
        pytest.param("1", "2", True, id="carried-over-by-a-re-run"),
        pytest.param("", "2", True, id="re-run-of-all-jobs"),
    ],
)
def test_summary_runs_unless_publish_published_in_this_attempt(published, attempt, runs):
    """And a `summary` skipped for that reason starts no `gate-hold`: the gate it would hold is this
    plan's final one. Mutation: `needs.publish.outputs.published == ''` -- the carried-over row
    red."""
    jobs = workflow_jobs(WF)
    ctx = {
        "cancelled()": False,
        "github.repository": "acme/demo",
        "github.run_attempt": attempt,
        "needs.publish.outputs.published": published,
        "needs.defer.outputs.run": "",
        "needs.facts.result": "success",
        "needs.facts.outputs.head-repo": "acme/demo",
        "needs.facts.outputs.head-sha": _SHA_A,
        "needs.facts.outputs.base-ref": "main",
        "needs.detect.result": "success",
        "needs.detect.outputs.head_sha": _SHA_A,
        "needs.detect.outputs.base_ref": "main",
    }
    assert evaluate(jobs["summary"]["if"], ctx) is runs
    ctx["needs.summary.result"] = "success" if runs else "skipped"
    assert evaluate(jobs["gate-hold"]["if"], ctx) is False


def test_gate_hold_skips_beside_a_failed_facts():
    """A failed `facts` leaves no head, so `summary` skips beside a `detect` that succeeded; with
    no check to end and no gate to write, `gate-hold` must not enter `shipmate-engine`.
    Mutation: drop `needs.facts.result == 'success'` from `gate-hold`'s `if:`."""
    ctx = {
        "cancelled()": False,
        "needs.summary.result": "skipped",
        "needs.facts.result": "failure",
        "needs.facts.outputs.head-sha": "",
        "needs.facts.outputs.base-ref": "",
        "needs.detect.result": "success",
        "needs.detect.outputs.head_sha": _SHA_A,
        "needs.detect.outputs.base_ref": "main",
    }
    assert evaluate(workflow_jobs(WF)["gate-hold"]["if"], ctx) is False


@pytest.mark.parametrize(
    ("upsert", "replies"), [("created", False), ("moved", False), ("retargeted", True)]
)
def test_a_retargeted_commanded_plan_replies_that_it_posted_nothing(upsert, replies):
    """A commanded plan that found the pull request on another base branch wrote nothing, so the
    commenter hears why from the retargeted reply; the log names the new base. Mutation: add
    `&& needs.summary.outputs.upsert != 'retargeted'` to `outcome`'s `if:` -- the `retargeted`
    row red."""
    ctx = {
        "cancelled()": False,
        "github.repository": "acme/demo",
        "github.event.inputs.comment_id": "11",
        "needs.claim.outputs.state": "owned",
        "needs.facts.result": "success",
        "needs.facts.outputs.on-demand": "true",
        "needs.facts.outputs.head-repo": "acme/demo",
        "needs.summary.outputs.superseded": "",
        "needs.summary.outputs.upsert": upsert,
    }
    assert bool(evaluate(workflow_jobs(WF)["outcome"]["if"], ctx)) is replies
