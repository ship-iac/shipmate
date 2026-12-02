"""The `shipmate / plan run` check's wiring in `plan.yml` and `actions/summary`.

`progress` starts the check on a dispatched plan of a same-repository head, beside `detect`, and
`progress-end` completes it last, from the conclusion `summary`'s final step decided. Nothing on
the publication path waits for either. Threat model: accidental regression -- a clause of the
eligibility predicate dropped, a job moved onto the critical path, a grant widened, a conclusion
that defaults to `success`. Jobs and expressions are compared whole against hand-written
constants; the two `if:`s and the conclusion expressions are also evaluated over fixtures by
`evaluate`, a strict translator for the operators they use.
"""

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
PROGRESS_END_IF = (
    "${{ always() && "
    + PREDICATE.removeprefix("!cancelled() && ")
    + " && needs.progress.outputs.check-id != '' }}"
)
CONCLUSION = (
    "${{ needs.summary.result == 'success' && needs.summary.outputs.run-conclusion || "
    "(needs.summary.result == 'cancelled' || needs.summary.result == 'skipped') && 'cancelled' "
    "|| 'failure' }}"
)
SUPERSEDED = (
    "${{ needs.summary.result == 'success' && needs.summary.outputs.run-superseded == 'true' }}"
)
KEY = {
    "app-id": "${{ vars.SHIPMATE_APP_ID }}",
    "private-key": "${{ secrets.SHIPMATE_APP_PRIVATE_KEY }}",
}

PROGRESS = {
    "needs": ["facts"],
    "if": PROGRESS_IF,
    "runs-on": "ubuntu-slim",
    "environment": ENGINE_ENVIRONMENT,
    "permissions": {},
    "continue-on-error": True,
    "outputs": {"check-id": "${{ steps.check.outputs.check-id }}"},
    "steps": [
        {
            "id": "check",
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

PROGRESS_END = {
    "needs": ["facts", "progress", "summary", "gate-hold", "outcome"],
    "if": PROGRESS_END_IF,
    "runs-on": "ubuntu-slim",
    "environment": ENGINE_ENVIRONMENT,
    "permissions": {},
    "continue-on-error": True,
    "steps": [
        {
            "uses": "$/actions/apply-run-check",
            "timeout-minutes": 1,
            "with": {
                "mode": "finish",
                "kind": "plan",
                "head-sha": "${{ needs.facts.outputs.head-sha }}",
                "check-id": "${{ needs.progress.outputs.check-id }}",
                "conclusion": CONCLUSION,
                "superseded": SUPERSEDED,
                **KEY,
            },
        }
    ],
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
    write}`; `mode: finish`; drop the `check-id` output -- each red."""
    assert workflow_jobs("plan.yml")["progress"] == PROGRESS


def test_the_progress_end_job_is_whole():
    """Mutations: drop the `check-id` mapping; finish on an autoplan (drop the `event_name`
    clause); drop `gate-hold` from `needs`; `conclusion: success` -- each red."""
    assert workflow_jobs("plan.yml")["progress-end"] == PROGRESS_END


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
    ("check_id", "cancelled", "expected"),
    [("500", False, True), ("", False, False), ("500", True, True)],
)
def test_the_finalizer_runs_only_for_a_started_check(check_id, cancelled, expected):
    """`gate-hold` and `outcome` skip on a published plan, so the finalizer needs a status
    function, and a cancelled run (a push's autoplan cancels a dispatched plan) still completes
    its check. Mutations: drop the `check-id` clause -- the second case; drop `always()` -- the
    first; add `!cancelled()` -- the third."""
    ctx = {**REPLAN, "needs.progress.outputs.check-id": check_id, "cancelled": cancelled}
    ancestors = {
        **REPLAN_ANCESTORS,
        "progress": "success",
        "summary": "success",
        "gate-hold": "skipped",
        "outcome": "skipped",
    }
    assert evaluate(workflow_jobs("plan.yml")["progress-end"]["if"], ctx, ancestors) is expected


@pytest.mark.parametrize(
    ("result", "conclusion", "superseded", "expected"),
    [
        ("success", "success", "false", ("success", False)),
        ("success", "neutral", "true", ("neutral", True)),
        ("success", "failure", "false", ("failure", False)),
        ("success", "", "", ("failure", False)),
        ("cancelled", "", "", ("cancelled", False)),
        ("failure", "success", "true", ("failure", False)),
        ("skipped", "", "", ("cancelled", False)),
    ],
)
def test_the_finalizer_conclusion_follows_summary(result, conclusion, superseded, expected):
    """Never `success` unless `summary` succeeded and decided it, and `superseded` is always
    `true` or `false`, which `apply-run-check` requires. Under the finalizer's `if:` (a
    dispatch, `facts` succeeded, a same-repository head) `summary`'s own `if:` is
    `!cancelled()` and clauses that hold, so it skips only in a cancelled run: `skipped` reads
    `cancelled`. Mutations, by row: drop the `cancelled` result -- the fifth; drop the `skipped`
    result -- the seventh; `|| 'success'` as the default -- the fourth and sixth; read
    `run-superseded` without the summary result -- the sixth."""
    ctx = {
        "needs.summary.result": result,
        "needs.summary.outputs.run-conclusion": conclusion,
        "needs.summary.outputs.run-superseded": superseded,
    }
    step = workflow_jobs("plan.yml")["progress-end"]["steps"][0]["with"]
    got = tuple(evaluate(step[k], ctx, {}) for k in ("conclusion", "superseded"))
    assert got == expected


def test_nothing_on_the_critical_or_publication_path_waits_for_the_check():
    """Mutations: add `progress` to `detect.needs`; add it to `summary.needs`; add
    `progress-end` to `outcome.needs` -- each red."""
    jobs = workflow_jobs("plan.yml")
    assert {j: jobs[j]["needs"] for j in ("detect", "plan", "summary", "gate-hold", "outcome")} == {
        "detect": ["facts", "defer"],
        "plan": ["facts", "detect"],
        "summary": ["facts", "defer", "detect", "plan"],
        "gate-hold": ["facts", "summary"],
        "outcome": ["claim", "facts", "summary"],
    }


DECIDE = "Decide the plan run check's conclusion"

#: `(superseded, upsert, comment mode, apply checks outcome, gate outcome) -> (conclusion,
#: superseded)`, one row per precedence rule and two overlaps.
TABLE = [
    (("true", "", "", "skipped", "skipped"), ("neutral", "true")),
    (("", "moved", "post", "skipped", "skipped"), ("neutral", "true")),
    (("", "created", "held", "success", "success"), ("failure", "false")),
    (("", "", "hold", "success", "success"), ("failure", "false")),
    (("", "created", "post", "failure", "skipped"), ("failure", "false")),
    (("", "created", "post", "success", "failure"), ("failure", "false")),
    (("", "created", "post", "success", "success"), ("success", "false")),
    (("", "skipped", "nothing-changed", "success", "success"), ("success", "false")),
    (("", "", "", "", ""), ("neutral", "false")),
    (("", "failed", "post", "skipped", "skipped"), ("neutral", "false")),
    (("true", "", "held", "", ""), ("neutral", "true")),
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
        "CHECKS": "${{ steps.checks.outcome }}",
        "GATE": "${{ steps.final.outcome }}",
    }


@bash_only
@pytest.mark.parametrize(("given", "expected"), TABLE)
def test_the_run_conclusion_takes_the_first_matching_rule(tmp_path, given, expected):
    """Superseded, then held, then a failed publication step, then published; anything else is
    `neutral`, never `success`. Mutations: `success` as the default -- the ninth and tenth
    rows; test held before superseded -- the eleventh; drop the `moved` clause -- the second;
    drop `hold` -- the fourth."""
    names = ("SUPERSEDED", "UPSERT", "MODE", "CHECKS", "GATE")
    out = tmp_path / "github_output"
    env = {**os.environ, **dict(zip(names, given, strict=True)), "GITHUB_OUTPUT": str(out)}
    proc = run_step(tmp_path, step_by("summary", name=DECIDE)["run"], env)
    assert (proc.returncode, proc.stderr) == (0, "")
    assert github_outputs(out) == dict(zip(("conclusion", "superseded"), expected, strict=True))
