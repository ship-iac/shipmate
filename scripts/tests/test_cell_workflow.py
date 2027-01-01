"""`cell.yml`, the called workflow that runs one cell, and `stage.yml`'s `cell` job that calls it.

Threat model: an accidental edit that (a) lets the job that runs pull-request code write the
cache or hold the App key, or the job that confirms the state run pull-request code;
(b) skips `save` after an `apply` that may have changed the state; (c) feeds `save` another
value than the `apply` job's state output or job id; (d) lets the stage pass the cell another
row's environment or stack, which the concurrency group and the steps read, or another value
than the unparsed `by_wave`, or runs the cells after a refused or cancelled `entry`, or an early
cell's checkout before its stage is released; (e) lets
`save` write the check before its state step succeeded, or after an `apply` that did not
succeed; (f) lets `save` post a result comment on a re-run attempt, before its check write
succeeded, or outside `strict` mode, or lets `posted` read anything but that
post's own evidence; (g) fails `save` over a confirmed state at the check write, lets a refused
decision green `save`, or loses the `unwritten` flag on its way to the stage's `complete`.
Whole parsed values against hand-written constants; the reply payload and the reply steps' `if:`s
are also evaluated.
"""

import json
import re

import pytest
from _loader import evaluate, load_script, local_action, workflow_jobs, workflow_yaml
from _shipmate import selected_stage

ag = load_script("apply-gate")

CELL_WITH = {
    "cell": "${{ toJSON(matrix) }}",
    "environment": "${{ matrix.environment }}",
    "stack": "${{ matrix.stack }}",
    "head_sha": "${{ inputs.head_sha }}",
    "runs_on": "${{ inputs.runs_on }}",
    "tools": "${{ inputs.tools }}",
    "pr_number": "${{ inputs.pr_number }}",
    "auto": "${{ inputs.auto }}",
    "provenance_run": "${{ inputs.provenance_run }}",
    "base_sha": "${{ inputs.base_sha }}",
    # Unparsed: an expression lookup ignores case, so `save` matches the check name exactly.
    "by_wave": "${{ needs.entry.outputs.by_wave }}",
    "reply": "${{ inputs.reply }}",
    "early": "${{ inputs.early }}",
}
#: The App key passes through: with an empty literal, `save` did not receive shipmate-engine's key
#: (sample run 45911273841).
CELL_SECRETS = {
    "SHIPMATE_ENCRYPTION_KEY": "${{ secrets.SHIPMATE_ENCRYPTION_KEY }}",
    "SHIPMATE_SECRETS": "${{ secrets.SHIPMATE_SECRETS }}",
    "SHIPMATE_APP_PRIVATE_KEY": "${{ secrets.SHIPMATE_APP_PRIVATE_KEY }}",
}
#: `stage.yml`'s whole `cell` job. A calling job takes no `runs-on`, `environment`, `concurrency`
#: or `cache-mode`. The cells run once `entry` released the stage, or,
#: with `early`, at once: `entry` is skipped then, and each cell waits for `entry-beside` itself.
CELL_JOB = {
    "needs": ["entry"],
    "if": (
        "${{ !cancelled() && (needs.entry.result == 'success' || "
        "inputs.early && needs.entry.result == 'skipped') }}"
    ),
    "uses": "./.github/workflows/cell.yml",
    "permissions": {
        "contents": "read",
        "actions": "read",
        "checks": "read",
        "pull-requests": "read",
        "id-token": "write",
    },
    "strategy": {
        "fail-fast": False,
        "matrix": {"include": "${{ fromJSON(inputs.level_waves)[inputs.key] }}"},
    },
    "name": "${{ matrix.environment }} / ${{ matrix.stack }}",
    "with": CELL_WITH,
    "secrets": CELL_SECRETS,
}

#: Each `save` reply step's `if:`: a first attempt's applied cell whose check `save` completed,
#: neither failed nor flagged unwritten.
#: `inputs.reply` leads: GitHub short-circuits `&&`, and `fromJSON('')` fails the step.
_REPLY_IF = (
    "inputs.reply != '' && github.run_attempt == '1' && needs.apply.result == 'success' && "
    "steps.complete.outcome == 'success' && steps.complete.outputs.unwritten == ''"
)
_DOWNLOAD = "actions/download-artifact@9000827ccba6bdab643e8b6fd33ac0654aef8333"
#: The `save` steps that post a one-cell run's result comment, by name.
REPLY_STEPS = (
    "Download apply cell summaries for the result comment",
    "Download the apply report for the result comment",
    "Post the result comment of a one-cell run",
)

SAVE = {
    "needs": ["apply"],
    "if": "${{ always() }}",
    "runs-on": "${{ inputs.runs_on }}",
    "cache-mode": "read",
    "permissions": {"actions": "read", "checks": "read"},
    "environment": {"name": "shipmate-engine", "deployment": False},
    "outputs": {
        "posted": "${{ steps.reply.outputs.posted }}",
        "unwritten": "${{ steps.complete.outputs.unwritten }}",
    },
    "steps": [
        {
            "name": "Confirm the cell's state",
            "uses": local_action("state-confirm"),
            "with": {
                "job-id": "${{ job.check_run_id }}",
                "stack": "${{ inputs.stack }}",
                "environment": "${{ inputs.environment }}",
                "state": "${{ needs.apply.outputs.state }}",
            },
        },
        {
            "name": "Read this cell's check ids",
            "id": "snap",
            "if": "${{ inputs.early && needs.apply.result == 'success' }}",
            "uses": local_action("apply-snapshot"),
            "with": {
                "mode": "applied",
                "head-sha": "${{ inputs.head_sha }}",
                "waves-json": (
                    '${{ format(\'{{"cell":[{{"stack":{0},"environment":{1},"plan_run_id":{2},'
                    '"plan_sha256":{3}}}]}}\', toJSON(inputs.stack), toJSON(inputs.environment), '
                    "toJSON(fromJSON(inputs.cell).plan_run_id), "
                    "toJSON(fromJSON(inputs.cell).plan_sha256)) }}"
                ),
                "app-id": "${{ vars.SHIPMATE_APP_ID }}",
            },
        },
        {
            "name": "Complete this cell's apply check",
            "id": "complete",
            "if": "${{ needs.apply.result == 'success' }}",
            "uses": local_action("cell-complete"),
            "with": {
                "by-wave": "${{ steps.snap.outputs.by_wave || inputs.by_wave }}",
                "stack": "${{ inputs.stack }}",
                "environment": "${{ inputs.environment }}",
                "apply-job-id": "${{ needs.apply.outputs.job_id }}",
                "app-id": "${{ vars.SHIPMATE_APP_ID }}",
                "private-key": "${{ secrets.SHIPMATE_APP_PRIVATE_KEY }}",
            },
        },
        {
            "name": REPLY_STEPS[0],
            "if": f"${{{{ {_REPLY_IF} }}}}",
            "continue-on-error": True,
            "timeout-minutes": 1,
            "uses": _DOWNLOAD,
            "with": {
                "pattern": "apply-summary.*",
                "path": "${{ runner.temp }}/reply/cells",
                "github-token": "${{ github.token }}",
                "merge-multiple": False,
            },
        },
        {
            "name": REPLY_STEPS[1],
            "if": f"${{{{ {_REPLY_IF} && fromJSON(inputs.reply).report != '' }}}}",
            "continue-on-error": True,
            "timeout-minutes": 1,
            "uses": _DOWNLOAD,
            "with": {
                "name": "${{ fromJSON(inputs.reply).report }}",
                "path": "${{ runner.temp }}/reply/apply-report",
            },
        },
        {
            "name": REPLY_STEPS[2],
            "id": "reply",
            "if": f"${{{{ {_REPLY_IF} }}}}",
            "continue-on-error": True,
            "timeout-minutes": 3,
            "uses": local_action("apply-summary"),
            "with": {
                "dir": "${{ runner.temp }}/reply",
                "strict": "true",
                "pr-number": "${{ inputs.pr_number }}",
                "head-sha": "${{ inputs.head_sha }}",
                "environment": "${{ fromJSON(inputs.reply).environment }}",
                "cells": "${{ toJSON(fromJSON(inputs.reply).cells) }}",
                "results": "success",
                "auto": "${{ fromJSON(inputs.reply).auto }}",
                "app-id": "${{ vars.SHIPMATE_APP_ID }}",
                "private-key": "${{ secrets.SHIPMATE_APP_PRIVATE_KEY }}",
            },
        },
    ],
}

#: `apply`'s first step, whole. A key from the apply environment or a repository or organization
#: secret would otherwise sit beside pull-request code.
REFUSE_KEY = {
    "name": "Refuse an apply job that holds the App key",
    "env": {
        "KEY": "${{ secrets.SHIPMATE_APP_PRIVATE_KEY }}",
        "BINDING": "${{ fromJSON(inputs.cell).env_binding }}",
    },
    "run": (
        'if [ -n "$KEY" ]; then\n'
        '  echo "::error::SHIPMATE_APP_PRIVATE_KEY reaches pull-request code in this apply job: '
        "the environment $BINDING, or a repository or organization secret, holds it; delete it "
        'there and keep the key only on shipmate-engine"\n'
        "  exit 1\n"
        "fi\n"
    ),
}
#: `apply`'s step that holds an early cell until its stage is released, whole.
WAIT = {
    "name": "Wait for the stage's release",
    "if": "${{ inputs.early }}",
    "uses": local_action("await-release"),
    "with": {
        "job-id": "${{ job.check_run_id }}",
        "environment": "${{ inputs.environment }}",
        "stack": "${{ inputs.stack }}",
    },
}
#: `apply`'s steps in order, by name or action, each with its `if:`.
APPLY_ORDER = [
    ("Refuse an apply job that holds the App key", None),
    (local_action("setup"), "${{ inputs.early }}"),
    ("Wait for the stage's release", "${{ inputs.early }}"),
    ("Pre-apply check", None),
    ("actions/checkout", None),
    (local_action("setup"), "${{ !inputs.early }}"),
    ("Configure cloud credentials", None),
    (
        "Apply the cell",
        "${{ !cancelled() && (success() || steps.pre-apply.outcome == 'failure') }}",
    ),
]


def test_the_stage_calls_the_cell_with_one_block():
    """The cells wait for `entry`, or, with `early`, for `entry-beside`'s release step.

    Mutations: `needs: []`; `stack: ${{ matrix.environment }}`; add `cache-mode: read` to `cell`;
    `by_wave: ${{ toJSON(fromJSON(needs.entry.outputs.by_wave)) }}` (re-serializing merges names
    differing only in case); drop `by_wave`; the empty literal `""` for the App key, which left
    `save` without the key in sample run 45911273841; drop `!cancelled() &&` from `if:`; restore
    `|| needs.entry.result == 'skipped' && inputs.by_wave != ''` in it; drop `reply`; drop
    `early`; add `entry-beside` to `needs`."""
    assert workflow_jobs("stage.yml")["cell"] == CELL_JOB


@pytest.mark.parametrize(
    ("early", "entry", "cancelled", "starts"),
    [
        (False, "success", False, True),
        (False, "skipped", False, False),
        (False, "failure", False, False),
        (False, "cancelled", False, False),
        (True, "skipped", False, True),
        (True, "skipped", True, False),
        (True, "failure", False, False),
        (False, "success", True, False),
    ],
)
def test_a_cell_starts_after_a_skipped_entry_only_with_early(early, entry, cancelled, starts):
    """Mutations: drop `inputs.early &&` from `if:`; accept any result; drop `!cancelled() &&`."""
    ctx = {"inputs.early": early, "needs.entry.result": entry, "cancelled()": cancelled}
    assert evaluate(workflow_jobs("stage.yml")["cell"]["if"], ctx) is starts


def test_the_cell_takes_early_and_needs_no_by_wave():
    """Mutations: default `early` to `true`, and a caller that passes none waits for a job that
    does not run; make `by_wave` required."""
    inputs = workflow_yaml("cell.yml")["on"]["workflow_call"]["inputs"]
    assert (inputs["early"], inputs["by_wave"]) == (
        {"required": False, "type": "boolean", "default": False},
        {"required": False, "type": "string", "default": ""},
    )


def test_the_save_job_is_whole():
    """The state step's name is `apply-gate.STATE_STEP`, and the check write runs only after it
    succeeded (no status function) and only when `apply` succeeded. Mutations: `if: success()`
    on the job; bind `${{ fromJSON(inputs.cell).env_binding }}`; add an `actions/checkout`
    step; read `state` from `needs.apply.outputs.digest`; `always() &&` on the write step's
    `if:`; swap the state step and the check write. The reply
    steps post only on a first attempt, in `strict` mode, from files under `$RUNNER_TEMP/reply`,
    never failing `save`: drop `github.run_attempt == '1'` from the post's `if:`; `strict: "false"`;
    `dir: .`; drop the post's `continue-on-error`; read `posted` from `steps.complete`. A failed
    check write is flagged, never swallowed: add `continue-on-error: true` to the write (a refused
    decision greens `save` without the flag) or to the state step (an unconfirmed state must fail
    `save`); read `unwritten` from `steps.complete.outcome`. An early cell's check
    ids are read after the state is confirmed and with no key: move the `snap` step first; drop its
    `if:`; drop `mode`, or pass `recover`; add `continue-on-error: true` to it; drop
    `steps.snap.outputs.by_wave ||` from the write; drop `checks: read`."""
    assert workflow_jobs("cell.yml")["save"] == SAVE


@pytest.mark.parametrize(
    "stack", ["stacks/a", 'a"b', "a{0}}b{", "a\\b"], ids=["plain", "quote", "braces", "backslash"]
)
def test_save_snapshots_its_own_cell(stack):
    """The `snap` step's input, evaluated, then through the snapshot to the ids the check write
    reads. Mutations: write `"{0}"` with `inputs.stack` for its `toJSON` (`quote`, `backslash`);
    swap `plan_run_id` and `plan_sha256`."""
    record = {"plan_run_id": "7", "plan_sha256": "d" * 64}
    (step,) = [s for s in workflow_jobs("cell.yml")["save"]["steps"] if s.get("id") == "snap"]
    text = evaluate(
        step["with"]["waves-json"],
        {
            "inputs.stack": stack,
            "inputs.environment": "dev",
            "inputs.cell": json.dumps({"stack": stack, "tf_vars": {"x": "y"}, **record}),
        },
    )
    waves = selected_stage(text, "", "")
    assert waves == {"cell": [{"stack": stack, "environment": "dev", **record}]}
    name = ag.check_name(stack, "dev")
    body = json.dumps({"plan_run": "7", "plan_sha256": "d" * 64, "pr": "5"})
    run = {"name": name, "id": 3, "app": {"id": 1}, "external_id": body, "status": "in_progress"}
    snap = load_script("apply-snapshot")
    by_wave = json.dumps(snap.by_wave(waves, snap.snapshot(waves, [run], "1", "applied")))
    assert load_script("apply-complete")._cell_ids(by_wave, name) == [3]


def test_the_cell_outputs_the_posted_and_unwritten_flags_of_save():
    """The stage reads both as `needs.cell.outputs`. Mutation: read `unwritten` from
    `jobs.save.outputs.posted`."""
    assert workflow_yaml("cell.yml")["on"]["workflow_call"]["outputs"] == {
        "posted": {"value": "${{ jobs.save.outputs.posted }}"},
        "unwritten": {"value": "${{ jobs.save.outputs.unwritten }}"},
    }


def test_the_state_steps_name_is_the_one_apply_gate_reads():
    """Mutation: rename the state step `Confirm the state` in `cell.yml` (and in `SAVE`)."""
    assert workflow_jobs("cell.yml")["save"]["steps"][0]["name"] == ag.STATE_STEP


def test_the_apply_job_refuses_the_app_key_first():
    """Only the tools and the wait may come between the refusal and the pre-apply check. Mutations:
    move the refusal after `Pre-apply check`; drop `exit 1`; `-z` for `-n`; add
    `continue-on-error: true` to it; move the wait behind the checkout; move
    `Configure cloud credentials` before the wait; drop either `setup`'s `if:`."""
    steps = workflow_jobs("cell.yml")["apply"]["steps"]
    order = [(s.get("name") or s["uses"].split("@")[0], s.get("if")) for s in steps]
    assert (steps[0], order) == (REFUSE_KEY, APPLY_ORDER)


def test_an_early_cell_waits_with_this_step():
    """Mutations: another action under the name; pass `github.run_id` as `job-id`; swap
    `environment` and `stack`."""
    (wait,) = [
        s for s in workflow_jobs("cell.yml")["apply"]["steps"] if s.get("name") == WAIT["name"]
    ]
    assert wait == WAIT


def test_no_apply_step_continues_on_error():
    """A failed wait, or any other failed step, must stop the job. Mutation:
    `continue-on-error: true` on the wait."""
    job = workflow_jobs("cell.yml")["apply"]
    assert [s for s in [job, *job["steps"]] if "continue-on-error" in s] == []


def test_a_refused_key_or_a_failed_wait_skips_the_apply_step():
    """`Pre-apply check` has no `if:`, so GitHub's implicit `success()` skips it after the
    refusal or the wait fails, and `Apply the cell` does not run. Mutations: add
    `if: ${{ always() }}` to `Pre-apply check`; `== 'skipped'` for `== 'failure'` in the apply
    step's `if:`."""
    steps = {s.get("name"): s for s in workflow_jobs("cell.yml")["apply"]["steps"]}
    assert "if" not in steps["Pre-apply check"]
    py = (
        steps["Apply the cell"]["if"]
        .removeprefix("${{")
        .removesuffix("}}")
        .replace("!cancelled()", "True")
        .replace("success()", "False")
        .replace("steps.pre-apply.outcome", "'skipped'")
        .replace("&&", " and ")
        .replace("||", " or ")
    )
    assert re.fullmatch(r"(?:\s|True|False|and|or|==|[()]|'[a-z]*')*", py), py
    # The fullmatch above admits only literals and operators.
    assert eval(py, {"__builtins__": {}}) is False  # noqa: S307


def test_the_apply_job_outputs_its_cells_state_and_its_job_id():
    """Mutations: read `state` from `steps.handoff.outputs.state` (no such step in the job);
    `job_id` from `github.run_id`."""
    apply = workflow_jobs("cell.yml")["apply"]
    (cell,) = [s for s in apply["steps"] if s.get("id") == "cell"]
    assert (apply["outputs"], cell["uses"]) == (
        {"state": "${{ steps.cell.outputs.state }}", "job_id": "${{ job.check_run_id }}"},
        local_action("apply-cell"),
    )


_CELLS = '[{"stack":"stacks/a","environment":"dev"}]'
_REPORT = "apply-report-1-0123456789abcdef"


def _reply(one_cell="true", environment="", cells=_CELLS, report=_REPORT, auto=False):
    """`apply-run.yml`'s `waves.with.reply`, evaluated as GitHub supplies its arguments."""
    return evaluate(
        workflow_jobs("apply-run.yml")["waves"]["with"]["reply"],
        {
            "needs.detect.outputs.one_cell": one_cell,
            "inputs.environment": environment,
            "needs.detect.outputs.cells": cells,
            "needs.detect.outputs.report_artifact": report,
            "inputs.auto": auto,
        },
    )


_PAYLOAD = {"environment": "", "cells": json.loads(_CELLS), "report": _REPORT, "auto": False}


@pytest.mark.parametrize(
    ("given", "changed"),
    [
        ({}, {}),
        ({"auto": True}, {"auto": True}),
        ({"environment": 'dev"eu'}, {"environment": 'dev"eu'}),
        ({"report": ""}, {"report": ""}),
        ({"cells": ""}, {"cells": []}),
    ],
    ids=["bare", "auto", "quote", "no-report", "no-cells"],
)
def test_a_one_cell_run_hands_save_this_reply(given, changed):
    """An unwritten `cells` reads `[]`, which `apply-comment ready` refuses. Mutations: drop
    `toJSON` around `inputs.environment` (`quote` red); drop `|| '[]'` (`no-cells` red);
    `inputs.auto` without `toJSON` (`auto` red: the evaluator's `format` takes strings only)."""
    assert json.loads(_reply(**given)) == {**_PAYLOAD, **changed}


@pytest.mark.parametrize("one_cell", ["false", ""])
def test_any_other_run_hands_save_no_reply(one_cell):
    """Mutation: drop `needs.detect.outputs.one_cell == 'true' &&` -- red."""
    assert _reply(one_cell=one_cell) == ""


def _reply_steps_run(attempt="1", apply="success", complete="success", unwritten="", **reply):
    """Each reply step's `if:`, in `REPLY_STEPS` order, evaluated over `_reply(**reply)`."""
    steps = {s.get("name"): s for s in workflow_jobs("cell.yml")["save"]["steps"]}
    ctx = {
        "inputs.reply": _reply(**reply),
        "github.run_attempt": attempt,
        "needs.apply.result": apply,
        "steps.complete.outcome": complete,
        "steps.complete.outputs.unwritten": unwritten,
    }
    return [evaluate(steps[name]["if"], ctx) for name in REPLY_STEPS]


@pytest.mark.parametrize(
    ("case", "expected"),
    [
        ({}, [True, True, True]),
        ({"report": ""}, [True, False, True]),
        ({"one_cell": "false"}, [False, False, False]),
        ({"attempt": "2"}, [False, False, False]),
        ({"apply": "failure"}, [False, False, False]),
        ({"complete": "failure"}, [False, False, False]),
        ({"unwritten": "shipmate-check-write-failed"}, [False, False, False]),
    ],
    ids=[
        "one-cell",
        "no-report",
        "no-reply",
        "re-run",
        "apply-failed",
        "check-not-written",
        "check-flagged",
    ],
)
def test_save_posts_only_a_first_attempts_completed_one_cell_reply(case, expected):
    """An empty `reply` (a run of more than one cell) skips every step before any
    `fromJSON`, which fails on `''`. Mutations: drop `inputs.reply != '' &&` from the report
    download's `if:` (`no-reply` red, `fromJSON('')` raises) or from the post's (`no-reply` red);
    drop `&& fromJSON(inputs.reply).report != ''` (`no-report` red); drop
    `github.run_attempt == '1' &&` from a download's `if:` (`re-run` red); drop
    `&& steps.complete.outputs.unwritten == ''` from the post's `if:` (`check-flagged` red)."""
    assert _reply_steps_run(**case) == expected


@pytest.mark.parametrize("auto", [True, False])
def test_the_post_reads_the_environment_cells_and_auto_of_the_run(auto):
    """The comment says auto as `summary`'s does. Mutations: `auto: ${{ inputs.auto }}` in the
    post's `with:` (red, not in the reply); `toJSON(inputs.environment)` for
    `toJSON(inputs.auto)` in the payload -- red."""
    (post,) = [s for s in workflow_jobs("cell.yml")["save"]["steps"] if s.get("id") == "reply"]
    ctx = {"inputs.reply": _reply(environment="dev-eu", auto=auto)}
    given = {k: evaluate(post["with"][k], ctx) for k in ("environment", "cells", "auto")}
    given["cells"] = json.loads(given["cells"])
    assert given == {"environment": "dev-eu", "cells": json.loads(_CELLS), "auto": auto}


_FLAG_LOST_CHECK = {
    "id": 1,
    "name": "shipmate / apply / dev / a",
    "status": "in_progress",
    "conclusion": None,
}


def test_a_lost_flag_leaves_the_cells_check_open_to_the_gates():
    """A flag GitHub dropped (masked as a secret's value) reads empty: `complete` does not repair,
    so the cell's check stays `in_progress` under this run, and the apply gate reads it not done
    rather than green. Mutation: count `in_progress` as done in `apply-gate._is_done`."""
    (step,) = [
        s for s in workflow_jobs("stage.yml")["complete"]["steps"] if "repair" in s.get("with", {})
    ]
    ctx = {
        "needs.cell.outputs.unwritten": "",
        "needs.entry.result": "success",
        "needs.entry.outputs.phase": "releasing",
        "needs.entry-beside.result": "skipped",
        "needs.entry-beside.outputs.phase": "",
    }
    repair = evaluate(step["with"]["repair"], ctx)
    assert (repair, ag.done_names([_FLAG_LOST_CHECK])) == (False, set())
