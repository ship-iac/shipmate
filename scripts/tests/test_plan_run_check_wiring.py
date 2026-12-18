"""The `shipmate / plan run` check's wiring in `plan.yml` and `actions/summary`.

`progress` starts the check on a dispatched plan of a same-repository head, beside `detect`.
`summary`'s last step completes it with the conclusion the summary action's final step
decided; when `summary` failed, was cancelled or skipped on a head or base mismatch, `gate-hold`'s
last step completes it `failure`. No job waits for `progress`, and no job runs after the plan
jobs to finish it.
Threat model: accidental regression -- a clause of the eligibility checks dropped, a job moved
onto the critical path, a grant widened, a conclusion that defaults to `success`. Jobs, steps
and expressions are compared whole against hand-written constants; the `if:`s are also
evaluated over fixtures by `evaluate`, a strict translator for the operators they use.
"""

import json
import os
import re

import pytest
from _loader import (
    ENGINE_ENVIRONMENT,
    action_steps,
    bash_only,
    github_outputs,
    run_step,
    step_by,
    workflow_jobs,
)

#: Decision of a dispatched plan of a same-repository head, shared by both jobs.
PREDICATE = (
    "!cancelled() && github.event_name == 'workflow_dispatch' && "
    "needs.facts.result == 'success' && needs.facts.outputs.head-repo != '' && "
    "needs.facts.outputs.head-repo == github.repository"
)
PROGRESS_IF = "${{ " + PREDICATE + " }}"
#: The finishers' shared checks: the predicate without `progress`'s `!cancelled()`.
SHARED = PREDICATE.removeprefix("!cancelled() && ")
KEY = {
    "app-id": "${{ vars.SHIPMATE_APP_ID }}",
    "private-key": "${{ secrets.SHIPMATE_APP_PRIVATE_KEY }}",
}
FINISH = "End the plan run check"

PROGRESS = {
    "needs": ["facts"],
    "if": PROGRESS_IF,
    "runs-on": "ubuntu-slim",
    "environment": ENGINE_ENVIRONMENT,
    "permissions": {},
    "continue-on-error": True,
    "steps": [
        {
            "uses": "$/actions/apply-run-check",
            "timeout-minutes": 1,
            "with": {
                "mode": "start",
                "kind": "plan",
                "head-sha": "${{ needs.facts.outputs.head-sha }}",
                **KEY,
            },
        }
    ],
}

#: `upsert-comment` prints `created` or `updated` only after a write; every other `upsert`
#: (`hold` mode's empty one included) means no plan comment was written.
UNPOSTED = '${{ !contains(fromJSON(\'["created", "updated"]\'), steps.summary.outputs.upsert) }}'

#: `summary`'s last step: runs only while the job succeeds (no status function).
SUMMARY_FINISH = {
    "name": FINISH,
    "if": "${{ " + SHARED + " }}",
    "uses": "$/actions/apply-run-check",
    "continue-on-error": True,
    "timeout-minutes": 1,
    "with": {
        "mode": "finish",
        "kind": "plan",
        "head-sha": "${{ needs.facts.outputs.head-sha }}",
        "conclusion": "${{ steps.summary.outputs.run-conclusion }}",
        "superseded": "${{ steps.summary.outputs.run-superseded }}",
        "unposted": UNPOSTED,
        **KEY,
    },
}

#: `gate-hold`'s last step: the job runs only after `summary` failed, was cancelled or skipped on
#: a head or base mismatch.
GATE_HOLD_FINISH = {
    "name": FINISH,
    "if": "${{ always() && " + SHARED + " }}",
    "uses": "$/actions/apply-run-check",
    "continue-on-error": True,
    "timeout-minutes": 1,
    "with": {
        "mode": "finish",
        "kind": "plan",
        "head-sha": "${{ needs.facts.outputs.head-sha }}",
        "conclusion": "failure",
        "unpublished": "true",
        **KEY,
    },
}

_TOKEN = re.compile(
    r"\s*(?:(?P<lit>'[^']*')|(?P<op>==|!=|&&|\|\||!|\(|\))|(?P<name>[A-Za-z_][\w.-]*)(?P<call>\(\))?)"
)
_OPS = {"&&": " and ", "||": " or ", "==": " == ", "!=": " != ", "(": "(", ")": ")"}


def _piece(m, rest, ctx):
    """The Python text for token `m`, followed by `rest` of the expression."""
    if m["lit"] is not None:
        return m["lit"]
    if m["op"] == "!":
        if not _TOKEN.match(rest)["call"]:
            raise ValueError(f"'!' before a non-call at {rest!r}")
        return " not "
    if m["op"] is not None:
        return _OPS[m["op"]]
    if m["call"]:
        if m["name"] not in ("always", "cancelled"):
            raise ValueError(f"unknown function {m['name']}")
        return "True" if m["name"] == "always" else repr(bool(ctx.get("cancelled")))
    return repr(ctx.get(m["name"], ""))


def evaluate(expr, ctx, ancestors):
    """`expr`, one `${{ }}` expression, evaluated over `ctx`, a map of dotted context paths
    (a missing one reads as `''`, as GitHub reads a missing property), and `ancestors`, every
    ancestor job's result. `cancelled()` reads `ctx["cancelled"]`. With no status function in
    `expr`, GitHub's implicit `success()` over every ancestor joins it. Strict: any token
    outside this set, or a `!` not before a function call, raises."""
    body = expr.strip()
    assert body.startswith("${{") and body.endswith("}}"), expr
    body, pos, out = body[3:-2].strip(), 0, []
    while pos < len(body):
        m = _TOKEN.match(body, pos)
        if m is None or m.end() == pos:
            raise ValueError(f"unknown token at {body[pos:]!r}")
        pos = m.end()
        out.append(_piece(m, body[pos:], ctx))
    value = eval("".join(out), {"__builtins__": {}})  # noqa: S307 -- only literals and operators
    if re.search(r"\b(always|cancelled)\(\)", body):
        return value
    return all(r == "success" for r in ancestors.values()) and value


#: A commentless dispatched plan (the summary's replan): `claim` skipped, `facts` succeeded.
REPLAN = {
    "github.event_name": "workflow_dispatch",
    "github.repository": "acme/demo",
    "needs.facts.result": "success",
    "needs.facts.outputs.head-repo": "acme/demo",
}
REPLAN_ANCESTORS = {"claim": "skipped", "facts": "success"}


def test_the_progress_job_is_whole():
    """Mutations: drop the head-repo clause; `continue-on-error: false`; `permissions: {checks:
    write}`; `mode: finish`; restore the `check-id` output -- each red."""
    assert workflow_jobs("plan.yml")["progress"] == PROGRESS


def test_no_job_finishes_the_check_after_the_plan_jobs():
    """A finalizer job keeps every dispatched run live one job longer. Mutation: restore a
    `progress-end` job -- red."""
    assert list(workflow_jobs("plan.yml")) == [
        "claim",
        "facts",
        "draft",
        "retarget",
        "progress",
        "defer",
        "defer-auto",
        "detect",
        "plan",
        "summary",
        "gate-hold",
        "outcome",
    ]


def test_summary_finishes_the_check_last():
    """Mutations: `always() && ` in the `if:`; drop `continue-on-error`; `conclusion: success`;
    move the step before the auto environment steps; drop `unposted` -- each red."""
    assert workflow_jobs("plan.yml")["summary"]["steps"][-1] == SUMMARY_FINISH


@pytest.mark.parametrize(
    ("upsert", "unposted"),
    [
        ("created", False),
        ("updated", False),
        ("failed", True),
        ("list-failed", True),
        ("head-failed", True),
        ("moved", True),
        ("retargeted", True),
        ("closed", True),
        ("skipped", True),
        ("", True),
    ],
)
def test_summary_finish_says_unposted_unless_the_comment_was_written(upsert, unposted):
    """GitHub's `contains` over an array compares each element whole, ignoring case. Mutations:
    the failure-list form `contains(fromJSON('["failed", "list-failed", "head-failed"]'), ...)`
    -- every row red, the empty one included; drop `updated` from the list -- the second."""
    expr = workflow_jobs("plan.yml")["summary"]["steps"][-1]["with"]["unposted"]
    m = re.fullmatch(
        r"\$\{\{ !contains\(fromJSON\('(.*)'\), steps\.summary\.outputs\.upsert\) \}\}", expr
    )
    assert m, expr
    assert all(w.lower() != upsert.lower() for w in json.loads(m[1])) is unposted


def test_gate_hold_finishes_the_check_last_with_failure():
    """Mutations: drop `always()`; drop the `event_name` clause; `conclusion: neutral` -- each
    red."""
    assert workflow_jobs("plan.yml")["gate-hold"]["steps"][-1] == GATE_HOLD_FINISH


@pytest.mark.parametrize(
    ("ctx", "ancestors", "expected"),
    [
        (REPLAN, REPLAN_ANCESTORS, True),
        ({**REPLAN, "cancelled": True}, REPLAN_ANCESTORS, False),
        ({**REPLAN, "github.event_name": "pull_request_target"}, REPLAN_ANCESTORS, False),
        ({**REPLAN, "needs.facts.outputs.head-repo": "fork/demo"}, REPLAN_ANCESTORS, False),
        ({**REPLAN, "needs.facts.outputs.head-repo": ""}, REPLAN_ANCESTORS, False),
        ({**REPLAN, "needs.facts.result": "failure"}, REPLAN_ANCESTORS, False),
    ],
)
def test_a_commentless_dispatch_starts_the_check_and_nothing_else_does(ctx, ancestors, expected):
    """A replan skips `claim`, an ancestor, so an implicit `success()` would skip `progress`.
    Mutations: drop `!cancelled()` -- the first case; drop the `event_name` clause -- the
    third; drop the head-repo equality -- the fourth."""
    assert evaluate(workflow_jobs("plan.yml")["progress"]["if"], ctx, ancestors) is expected


@pytest.mark.parametrize(
    ("job", "ctx", "steps", "expected"),
    [
        ("summary", REPLAN, "success", True),
        ("summary", REPLAN, "failure", False),
        ("summary", {**REPLAN, "github.event_name": "pull_request_target"}, "success", False),
        ("summary", {**REPLAN, "needs.facts.outputs.head-repo": "fork/demo"}, "success", False),
        ("gate-hold", REPLAN, "failure", True),
        ("gate-hold", {**REPLAN, "github.event_name": "pull_request_target"}, "success", False),
        ("gate-hold", {**REPLAN, "needs.facts.result": "failure"}, "success", False),
    ],
)
def test_each_finisher_runs_only_on_a_dispatched_plan(job, ctx, steps, expected):
    """`steps` is the earlier steps' status, which a step's implicit `success()` reads.
    `summary`'s finisher skips after a failed step, `gate-hold`'s runs after one (a failed hold
    write). Mutations: `always() && ` on `summary`'s -- the second case; drop `always()` on
    `gate-hold`'s -- the fifth; drop either `event_name` clause -- the third or sixth."""
    step = workflow_jobs("plan.yml")[job]["steps"][-1]
    assert evaluate(step["if"], ctx, {"earlier steps": steps}) is expected


def test_nothing_on_the_critical_or_publication_path_waits_for_the_check():
    """Mutations: add `progress` to `detect.needs`; add it to `summary.needs` or
    `outcome.needs` -- each red."""
    jobs = workflow_jobs("plan.yml")
    assert {j: jobs[j]["needs"] for j in ("detect", "plan", "summary", "gate-hold", "outcome")} == {
        "detect": ["claim", "draft", "defer"],
        "plan": ["facts", "detect"],
        "summary": ["facts", "draft", "defer", "detect", "plan", "retarget"],
        "gate-hold": ["facts", "detect", "summary", "retarget"],
        "outcome": ["claim", "facts", "summary"],
    }


DECIDE = "Decide the plan run check's conclusion"

#: `(superseded, upsert, comment mode, gate outcome) -> (conclusion, superseded)`, one row per
#: precedence rule and one overlap. A failed publication step fails the job, and `gate-hold`
#: ends the check.
TABLE = [
    (("true", "", "", "skipped"), ("neutral", "true")),
    (("", "moved", "post", "skipped"), ("neutral", "true")),
    (("", "retargeted", "held", "skipped"), ("neutral", "true")),
    (("", "closed", "held", "skipped"), ("neutral", "true")),
    (("", "created", "held", "success"), ("failure", "false")),
    (("", "", "hold", "success"), ("failure", "false")),
    (("", "created", "post", "success"), ("success", "false")),
    (("", "skipped", "nothing-changed", "success"), ("success", "false")),
    (("", "", "", ""), ("neutral", "false")),
    (("", "failed", "post", "skipped"), ("neutral", "false")),
    (("", "created", "post", "failure"), ("neutral", "false")),
    (("true", "", "held", ""), ("neutral", "true")),
]


def test_the_decision_step_is_last_and_always_runs():
    """Mutations: drop `always()`; move the step before `Dispatch an auto apply` -- red."""
    assert action_steps("summary")[-1]["name"] == DECIDE
    step = step_by("summary", name=DECIDE)
    assert step["id"] == "runcheck"
    assert step["if"] == "${{ always() }}"
    assert step["env"] == {
        "SUPERSEDED": "${{ steps.hold.outputs.superseded }}",
        "UPSERT": "${{ steps.upsert.outputs.result }}",
        "MODE": "${{ steps.gate.outputs.comment_mode }}",
        "GATE": "${{ steps.final.outcome }}",
    }


def test_the_decision_reads_publication_steps_that_exist():
    """`GATE` reads `steps.final.outcome`; an id that no step carries reads empty, and a
    published plan would read `neutral`. Mutation: drop `id: final` -- red."""
    assert step_by("summary", id="final")["name"] == "Create/refresh gate"


@bash_only
@pytest.mark.parametrize(("given", "expected"), TABLE)
def test_the_run_conclusion_takes_the_first_matching_rule(tmp_path, given, expected):
    """Superseded, then held, then published; anything else is `neutral`, never `success`.
    Mutations: `success` as the default -- the ninth to eleventh rows; test held before
    superseded -- the third, fourth and twelfth; drop the `moved` clause -- the second; drop the
    `retargeted` or `closed` clause -- the third or fourth (`conclusion=failure`,
    `superseded=false`); drop `hold` -- the sixth."""
    names = ("SUPERSEDED", "UPSERT", "MODE", "GATE")
    out = tmp_path / "github_output"
    env = {**os.environ, **dict(zip(names, given, strict=True)), "GITHUB_OUTPUT": str(out)}
    proc = run_step(tmp_path, step_by("summary", name=DECIDE)["run"], env)
    assert (proc.returncode, proc.stderr) == (0, "")
    assert github_outputs(out) == dict(zip(("conclusion", "superseded"), expected, strict=True))
