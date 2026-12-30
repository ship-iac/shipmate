"""The trusted summary job must refuse forks, and execute no consumer code.

It runs on `pull_request_target`, through the consumer's plan workflow, holding the App key. Two
things keep it safe: its `if:`, and the fact that it executes no consumer repository content. The
job now lives in `plan.yml` alongside two jobs that check out and execute pull-request content --
`detect` and `plan` -- so the job-id list is pinned here too. The job checks out nothing; any
checkout step changes the ordered step list below pins. A bare one takes the default branch, but
one naming the pull request head, or any step executing repository content, would run it beside
the App key.
Every assertion below is on a parsed value -- a whole `if:`/`environment:`/`with:` field --
rather than a substring of the raw file text.
The substring form was proven vacuous: four simultaneous mutations of the summary job (all three
trust guards inverted, `environment: shipmate-engine` commented out, the draft-skip deleted) left
the old suite's `1 failed, 762 passed` unchanged from baseline. A YAML comment or an inverted
operator can contain the same substring as the real guard; it cannot produce the same parsed
value.

A draft is not refused here: it reaches the job, and gate-state writes its gate pending with the
reason.
"""

import re

import pytest
from _loader import (
    ACTIONS,
    ENGINE_ENVIRONMENT,
    WORKFLOWS,
    action_steps,
    action_yaml,
    evaluate,
    load_script,
    local_action,
    step_by,
    workflow_yaml,
)

WF = WORKFLOWS / "plan.yml"
gs = load_script("gate-status")
sc = load_script("summary-comment")

#: Hand-written, never derived from the workflow. A constant lifted out of the file it checks
#: passes whatever the file says.
EXPECTED_IF = (
    "${{ !cancelled() && needs.facts.outputs.head-repo != '' && "
    "needs.facts.outputs.head-repo == github.repository && needs.defer.outputs.run == '' && "
    "needs.publish.outputs.published != github.run_attempt && "
    "(needs.detect.result != 'success' || (needs.facts.outputs.head-sha != '' && "
    "needs.detect.outputs.head_sha == needs.facts.outputs.head-sha && "
    "needs.detect.outputs.base_ref == needs.facts.outputs.base-ref)) }}"
)
#: `draft` evidence: it did not run, or it ran and answered. Its negation fails `detect`.
NO_DRAFT_EVIDENCE = (
    "!(needs.draft.result == 'skipped' || "
    "(needs.draft.result == 'success' && needs.draft.outputs.is_draft != ''))"
)
#: The whole job, as an ordered list of what each step runs: the action it uses, or its
#: `run:` script. A checkout step, another `run:` step, or any extra step at all changes this
#: list, where a substring scan would miss every one of those.
EXPECTED_STEPS = [
    "actions/download-artifact",
    "actions/download-artifact",
    local_action("summary"),
    "true",
    "true",
    local_action("apply-run-check"),
    local_action("drift-close"),
]
#: The two steps after the summary action whose conclusions `gate-status published` reads,
#: hand-written.
EXPECTED_AUTO_STEPS = [
    {
        "name": "An auto environment changed",
        "if": "${{ steps.summary.outputs.auto-change == 'yes' }}",
        "run": "true",
    },
    {
        "name": "No auto environment changed",
        "if": "${{ steps.summary.outputs.auto-change == 'no' }}",
        "run": "true",
    },
]
EXPECTED_SUMMARY_WITH = {
    "pr-number": "${{ needs.facts.outputs.pr-number }}",
    "head-sha": "${{ needs.facts.outputs.head-sha }}",
    "head-ref": "${{ needs.facts.outputs.head-ref }}",
    "base-ref": "${{ needs.facts.outputs.base-ref }}",
    "detect-result": f"${{{{ {NO_DRAFT_EVIDENCE} && 'failure' || needs.detect.result }}}}",
    "detect-refusal": (
        f"${{{{ {NO_DRAFT_EVIDENCE} && 'could not re-read whether the pull request is a draft; "
        "push again or comment shipmate plan' || needs.detect.outputs.refusal }}"
    ),
    "plan-result": "${{ needs.plan.result }}",
    "planned-cells": "${{ needs.detect.outputs.count }}",
    "planned-cell-names": "${{ needs.detect.outputs.cells }}",
    "on-demand": "${{ needs.facts.outputs.on-demand }}",
    "is-draft": (
        "${{ needs.draft.result == 'skipped' && needs.facts.outputs.is-draft || "
        "needs.draft.outputs.is_draft }}"
    ),
    "app-id": "${{ vars.SHIPMATE_APP_ID }}",
    "private-key": "${{ secrets.SHIPMATE_APP_PRIVATE_KEY }}",
    "github-vars": "${{ toJSON(vars) }}",
    "unmanaged-stacks": "${{ needs.detect.outputs.unmanaged }}",
    "lost-env-tags": "${{ needs.detect.outputs.lost }}",
    "env-order": "${{ needs.detect.outputs.env_order }}",
    "command-hints": "${{ needs.detect.outputs.command_hints }}",
    "auto-envs": "${{ needs.detect.outputs.auto_envs }}",
    "targeted-envs": "${{ needs.detect.outputs.targeted_envs }}",
    "behind": "${{ needs.detect.outputs.behind }}",
    "auto-settled": (
        "${{ needs.publish.result == 'skipped' || needs.publish.outputs.stopped == 'true' }}"
    ),
}
#: The action's inputs that only `publish` passes, each optional and empty by default.
EXPECTED_PUBLISH_ONLY_INPUTS = {"early", "doctor-warned", "doctor-warnings"}
_ENGINE_ENV = {
    "SHIPMATE_ENGINE_REPO": "${{ job.workflow_repository }}",
    "SHIPMATE_ENGINE_SHA": "${{ job.workflow_sha }}",
}
_READY = "steps.await.outputs.ready == 'true'"
_SHORT = f"${{{{ {_READY} && steps.first.outputs.accepted != 'true' }}}}"


def _download(name, condition, path):
    return {
        "name": name,
        "if": condition,
        "uses": "actions/download-artifact@9000827ccba6bdab643e8b6fd33ac0654aef8333",
        "continue-on-error": True,
        "timeout-minutes": 1,
        "with": {"pattern": "cell-summary.*", "path": path},
    }


def _accept(name, condition, step_id, path):
    return {
        "name": name,
        "if": condition,
        "id": step_id,
        "uses": local_action("accept-cells"),
        "continue-on-error": True,
        "with": {"cells": "${{ needs.detect.outputs.cells }}", "from": path},
    }


#: The whole `publish` job but its `if:`, hand-written.
EXPECTED_PUBLISH = {
    "needs": ["facts", "draft", "defer", "detect", "retarget"],
    "runs-on": "${{ inputs.runs_on }}",
    "timeout-minutes": 20,
    "concurrency": {
        "group": "shipmate-gate-${{ needs.facts.outputs.head-sha || github.run_id }}",
        "cancel-in-progress": False,
        "queue": "max",
    },
    "environment": ENGINE_ENVIRONMENT,
    "permissions": {"contents": "read"},
    "outputs": {
        "published": "${{ steps.summary.outcome == 'success' && github.run_attempt || '' }}",
        "stopped": (
            "${{ (steps.summary.outcome == 'skipped' || steps.summary.outputs.stopped == 'true') "
            "&& 'true' || '' }}"
        ),
    },
    "steps": [
        {
            "name": "Wait for the plan cell summaries",
            "if": "${{ runner.environment == 'github-hosted' }}",
            "id": "await",
            "uses": local_action("await-cells"),
            "continue-on-error": True,
            "env": _ENGINE_ENV,
            "with": {
                "cells": "${{ needs.detect.outputs.cells }}",
                "head-sha": "${{ needs.facts.outputs.head-sha }}",
                "app-id": "${{ vars.SHIPMATE_APP_ID }}",
                "private-key": "${{ secrets.SHIPMATE_APP_PRIVATE_KEY }}",
                "github-vars": "${{ toJSON(vars) }}",
            },
        },
        _download("Download plan cell summaries", f"${{{{ {_READY} }}}}", "cells-1"),
        _accept("Compare the download with the plan", f"${{{{ {_READY} }}}}", "first", "cells-1"),
        {"name": "Wait before the second download", "if": _SHORT, "run": "sleep 1"},
        _download("Download plan cell summaries again", _SHORT, "cells-2"),
        _accept("Compare the second download with the plan", _SHORT, "second", "cells-2"),
        {
            "uses": local_action("summary"),
            "if": (
                "${{ steps.first.outputs.accepted == 'true' || "
                "steps.second.outputs.accepted == 'true' }}"
            ),
            "id": "summary",
            "continue-on-error": True,
            "env": _ENGINE_ENV,
            "with": {
                **EXPECTED_SUMMARY_WITH,
                "plan-result": "success",
                "early": "true",
                "auto-settled": "true",
                "doctor-warned": "${{ steps.await.outputs.warned }}",
                "doctor-warnings": "${{ steps.await.outputs.warnings }}",
            },
        },
        {
            "name": "An auto environment changed",
            "if": (
                "${{ steps.summary.outcome == 'success' && "
                "steps.summary.outputs.auto-change == 'yes' }}"
            ),
            "run": "true",
        },
        {
            "name": "No auto environment changed",
            "if": (
                "${{ steps.summary.outcome == 'success' && "
                "steps.summary.outputs.auto-change == 'no' }}"
            ),
            "run": "true",
        },
    ],
}
#: `detect`'s whole outputs map: `unmanaged`, `refusal` and `cells` are what the `with:` above
#: passes on; `tools` is the version pair the plan cells install.
EXPECTED_DETECT_OUTPUTS = {
    "head_sha": "${{ steps.facts.outputs.head-sha }}",
    "base_ref": "${{ steps.facts.outputs.base-ref }}",
    "matrix": "${{ steps.matrix.outputs.matrix }}",
    "empty": "${{ steps.matrix.outputs.empty }}",
    "count": "${{ steps.matrix.outputs.count }}",
    "max_parallel": "${{ steps.matrix.outputs.max_parallel }}",
    "command_hints": "${{ steps.matrix.outputs.command_hints }}",
    "auto_envs": "${{ steps.matrix.outputs.auto_envs }}",
    "targeted_envs": "${{ steps.matrix.outputs.targeted_envs }}",
    "unmanaged": "${{ steps.matrix.outputs.unmanaged }}",
    "lost": "${{ steps.matrix.outputs.lost }}",
    "refusal": (
        "${{ steps.facts.outputs.refusal || steps.setup.outputs.refusal"
        " || steps.matrix.outputs.refusal || steps.checks.outputs.refusal }}"
    ),
    "cells": "${{ steps.matrix.outputs.cells }}",
    "env_order": "${{ steps.matrix.outputs.env_order }}",
    "behind": "${{ steps.matrix.outputs.behind }}",
    "tools": "${{ steps.setup.outputs.tools }}",
}
EXPECTED_JOB_IDS = [
    "claim",
    "facts",
    "draft",
    "retarget",
    "progress",
    "defer",
    "defer-auto",
    "detect",
    "plan",
    "publish",
    "summary",
    "gate-hold",
    "outcome",
]


def _summary_job():
    doc = workflow_yaml(WF)
    jobs = doc["jobs"]
    assert list(jobs) == EXPECTED_JOB_IDS, (
        f"plan.yml's jobs are {list(jobs)}; these guards cover only {EXPECTED_JOB_IDS}, and "
        "each job id is also a check-run name segment"
    )
    return jobs["summary"], doc


def test_the_trusted_job_refuses_forks():
    """The whole `if:`, compared as one value.

    Every clause is load-bearing. The decision cannot move to the consumer's file, because
    nothing inspects consumer YAML -- a consumer who dropped a clause would hand a fork an
    App-authored gate and nothing anywhere would notice. The empty-string clause is what makes an
    omitted head repository a refusal instead of a pass. The fork clause guards the App key over
    fork-authored content and yields to no trigger. There is no draft clause: a draft reaches the
    job, and gate-state writes its gate pending with the reason.

    Mutation: restore `&& (needs.facts.outputs.is-draft == 'false' ||
    needs.facts.outputs.on-demand == 'true')`. Mutation: drop `needs.defer.outputs.run == ''` (a
    ready run publishes again over the head an earlier autoplan published). Mutation: drop the
    head-match clause (a run whose `detect` planned another head than `facts` names publishes).
    Mutation: drop the `published` clause (a second comment and gate after every good plan).
    """
    job, _ = _summary_job()
    assert " ".join(job["if"].split()) == EXPECTED_IF


def test_the_trusted_job_binds_the_engine_environment():
    job, _ = _summary_job()
    assert job["environment"] == ENGINE_ENVIRONMENT


def test_the_trusted_job_checks_out_nothing_and_runs_exactly_these_steps():
    """It runs at the default branch holding the App key. A checkout of the pull request head here
    would make it the canonical pull_request_target vulnerability, and so would any step that
    executes repository content by another route, which is why the step list is compared whole:
    any checkout step at all reddens it. Mutation: add an `actions/checkout` step ahead of the
    action."""
    job, _ = _summary_job()
    assert [str(s["uses"]).split("@")[0] if "uses" in s else s["run"] for s in job["steps"]] == (
        EXPECTED_STEPS
    )


def test_the_publish_job_is_wired_exactly():
    """The whole job but its `if:`, which `test_engine_plan_workflow.py` pins. It starts beside the
    cells on `pull_request_target`, holding the App key, so it checks nothing out; it hands
    `actions/summary` what `summary` does, but for the plan's result, `early`, `auto-settled` and
    doctor's answers; and no step runs on a self-hosted runner.

    Mutations: add an `actions/checkout` step; drop the `concurrency` group, `retarget` from
    `needs`, `timeout-minutes`, any step's `if:` or any `continue-on-error`; bind `published` to
    `conclusion`, which reads `success` after a failure; bind `stopped` to `outcome != 'success'`;
    download again into `cells-1`; change one of its inputs; drop `early`."""
    job = dict(_summary_job()[1]["jobs"]["publish"])
    del job["if"]
    assert job == EXPECTED_PUBLISH


@pytest.mark.parametrize(
    ("outcome", "action_stopped", "published", "stopped"),
    [
        pytest.param("success", "", "1", "", id="published"),
        pytest.param("skipped", "", "", "true", id="never-reached"),
        pytest.param("failure", "true", "", "true", id="second-wait-stopped"),
        pytest.param("failure", "", "", "", id="failed-while-publishing"),
        pytest.param("cancelled", "", "", "", id="cancelled-while-publishing"),
    ],
)
def test_publish_reports_what_it_did(outcome, action_stopped, published, stopped):
    """`stopped` needs evidence: a failure that did not say so may have started the auto apply,
    and `summary` then starts none. Mutations: `stopped` as `steps.summary.outcome !=
    'success'` -- both last rows red; `published` as `'true'` -- the first row red."""
    outputs = workflow_yaml(WF)["jobs"]["publish"]["outputs"]
    ctx = {
        "github.run_attempt": "1",
        "steps.summary.outcome": outcome,
        "steps.summary.outputs.stopped": action_stopped,
    }
    assert {k: evaluate(v, ctx) for k, v in outputs.items()} == {
        "published": published,
        "stopped": stopped,
    }


@pytest.mark.parametrize(
    ("result", "stopped", "settled"),
    [
        ("skipped", "", True),
        ("success", "true", True),
        ("success", "", False),
        ("failure", "", False),
        ("cancelled", "", False),
    ],
)
def test_summary_starts_an_auto_apply_only_when_publish_cannot_have(result, stopped, settled):
    """Mutations: drop either half -- the first or second row red; `needs.publish.result !=
    'success'` for the first half -- the last two rows red."""
    ctx = {"needs.publish.result": result, "needs.publish.outputs.stopped": stopped}
    (step,) = [s for s in _summary_job()[0]["steps"] if s.get("id") == "summary"]
    assert evaluate(step["with"]["auto-settled"], ctx) is settled


def test_the_auto_environment_steps_follow_the_summary_action_exactly():
    """`gate-status published` reads each step's conclusion by name, so the names must equal
    `AUTO_STEP_YES` and `AUTO_STEP_NO`. Mutations: rename a step in `plan.yml` only; swap the
    two `if:` values."""
    job, _ = _summary_job()
    assert job["steps"][-4:-2] == EXPECTED_AUTO_STEPS
    assert (gs.AUTO_STEP_YES, gs.AUTO_STEP_NO) == (
        "An auto environment changed",
        "No auto environment changed",
    )


def test_one_pair_of_words_says_whether_an_auto_environment_changed():
    """`summary-comment` writes `yes` or `no`, the `plan.yml` steps compare them,
    `gate-status published` prints them from those steps, `defer-auto` compares both, and
    `actions/auto-dispatch` replies on `yes` in its decision and its failure reply;
    `plan-defer` passes the word on unchanged (`test_plan_defer`). Mutations: rename `no` in
    `_auto_state` only; rename `yes` in the decision's `AUTO_CHANGE` test only; rename `yes`
    in the failure reply's `if:` only."""
    cell = {"environment": "dev-eu", "changed": True}
    written = (sc.auto_change([cell], '["dev-eu"]'), sc.auto_change([cell], "[]"))
    job, doc = _summary_job()
    compared = tuple(s["if"].split("'")[1] for s in job["steps"][-4:-2])

    def state(name):
        return gs._auto_state({"steps": [{"name": name, "conclusion": "success"}]})

    printed = (state(gs.AUTO_STEP_YES), state(gs.AUTO_STEP_NO))
    skipped = re.findall(r"outputs\.auto (..) '(\w+)'", doc["jobs"]["defer-auto"]["if"])
    decide = step_by("auto-dispatch", id="decide")["run"]
    reply_if = step_by("auto-dispatch", name="Reply that the deferred decision failed")["if"]
    replied = (re.findall(r'"\$AUTO_CHANGE" = (\S+) \]', decide), reply_if.split("'")[-2])
    assert (written, compared, printed, skipped, replied) == (
        ("yes", "no"),
        ("yes", "no"),
        ("yes", "no"),
        [("!=", "no"), ("==", "yes")],
        (["yes"], "yes"),
    )


def test_the_workflow_passes_exactly_these_values_to_the_summary_action():
    """Mutation: drop the `is-draft:` line -> gate-state never sees a draft.
    Mutation: drop the `unmanaged-stacks:` line -> the comment never names an unmanaged stack.
    Mutation: drop `detect`'s `unmanaged` output -> the same, silently.
    Mutation: drop the `lost-env-tags:` line -> the comment never names a lost pair.
    Mutation: drop the action's `lost-env-tags` input -> its input names differ.
    Mutation: drop `detect`'s `refusal` output -> the gate never names a detect error.
    Mutation: swap the operands of `detect`'s `refusal` output -> its expression differs.
    Mutation: drop `steps.setup.outputs.refusal ||` from `detect`'s `refusal` output -> a
    setup refusal reaches the gate as the generic text.
    Mutation: drop `steps.facts.outputs.refusal ||` from `detect`'s `refusal` output -> a failed
    pull-request read reaches the gate as `change detection did not succeed`.
    Mutation: move `steps.facts.outputs.refusal` after `steps.setup.outputs.refusal` -> its
    expression differs.
    Mutation: drop the `planned-cell-names:` line -> no cell with no plan summary is ever named.
    Mutation: drop the `env-order:` line -> the comment orders environments by name.
    Mutation: drop the `command-hints:` line, `detect`'s `command_hints` output or the action's
    `command-hints` input -> the comment never shows its command section.
    Mutation: drop the `auto-envs:` line, `detect`'s `auto_envs` output or the action's
    `auto-envs` input -> no auto apply is ever dispatched.
    Mutation: drop the `head-ref:` line or the action's `head-ref` input -> no lock holder is
    ever found stacked on the pull request.
    Mutation: drop the `targeted-envs:` line, `detect`'s `targeted_envs` output or the action's
    `targeted-envs` input -> the commands section offers only the bare `shipmate apply`.
    Mutation: drop `detect`'s `tools` output -> every plan cell's setup refuses.
    Mutation: drop `detect`'s `behind` output, or the `behind:` line -> the summary reads no
    behind cell and holds every gate as an evidence gap.
    Mutation: drop `detect`'s `head_sha` or `base_ref` output -> `plan` and `summary` never
    publish.
    Mutation: pass `is-draft: ${{ needs.facts.outputs.is-draft }}` -> a ready click after the
    `draft` read turns a draft hold into a failure."""
    job, _ = _summary_job()
    call = [s for s in job["steps"] if "actions/summary" in str(s.get("uses", ""))]
    assert len(call) == 1
    assert call[0]["with"] == EXPECTED_SUMMARY_WITH
    declared = action_yaml("summary")["inputs"]
    assert set(declared) == set(EXPECTED_SUMMARY_WITH) | EXPECTED_PUBLISH_ONLY_INPUTS
    for name in EXPECTED_PUBLISH_ONLY_INPUTS | {"auto-settled"}:
        assert {k: v for k, v in declared[name].items() if k != "description"} == {
            "required": False,
            "default": "",
        }
    assert workflow_yaml(WF)["jobs"]["detect"]["outputs"] == EXPECTED_DETECT_OUTPUTS


def _job_step(name):
    job, _ = _summary_job()
    matches = [s for s in job["steps"] if s.get("name") == name]
    assert len(matches) == 1, f"summary job: {len(matches)} steps named {name!r}"
    return matches[0]


#: The whole download step, as parsed. Any extra key reddens the comparison:
#: an `if:` or a `github-token`, which the job's `contents: read` grant would not cover.
EXPECTED_DOWNLOAD_STEP = {
    "name": "Download plan cell summaries",
    "uses": "actions/download-artifact@9000827ccba6bdab643e8b6fd33ac0654aef8333",
    "continue-on-error": True,
    "timeout-minutes": 1,
    "with": {"pattern": "cell-summary.*", "path": "cells"},
}


def test_the_summary_job_always_downloads_and_tolerates_a_failed_or_hung_download():
    """Unconditional, because skipping the download when zero cells were planned makes
    gate-state's "more cells than planned" branch unreachable. `continue-on-error`, because a
    failed or timed-out download must reach gate-state as a shortfall that holds the gate, not end
    the job before any gate is written. `timeout-minutes` ends the 180 s a retried download holds
    the job. `path` is the readers' default directory.

    Mutations: drop `continue-on-error`; drop `timeout-minutes`; change `path`; add
    `github-token`; add `if: ${{ needs.detect.outputs.count != '0' }}`.
    """
    assert _job_step("Download plan cell summaries") == EXPECTED_DOWNLOAD_STEP


#: The whole cell-error download step, as parsed.
EXPECTED_CELL_ERROR_DOWNLOAD_STEP = {
    "name": "Download cell errors",
    "if": "${{ needs.plan.result == 'failure' }}",
    "uses": "actions/download-artifact@9000827ccba6bdab643e8b6fd33ac0654aef8333",
    "continue-on-error": True,
    "timeout-minutes": 1,
    "with": {"pattern": "cell-error.*", "path": "cell-errors"},
}


def test_the_summary_job_downloads_cell_errors_where_the_held_render_reads_them():
    """Reviewer-facing only, so a failed download continues: the gate reads none of it. `path` is
    `cell_errors`' default directory. `plan-cell` uploads a cell error only under `failure()`,
    which fails the plan job. Mutations: drop `continue-on-error`; change `path`; change
    `pattern` to `cell-summary.*`; `if:` to `needs.plan.result != 'success'`."""
    assert _job_step("Download cell errors") == EXPECTED_CELL_ERROR_DOWNLOAD_STEP


def test_no_engine_action_downloads_an_artifact():
    """A composite action's step takes no `timeout-minutes`, so a download there cannot be
    bounded against the 180 s a retried download holds the job (actions/toolkit#2575); every
    download is a workflow job step. Mutation: put `Download plan cell summaries` back inside
    `actions/summary`."""
    downloads = [
        path.parent.name
        for path in sorted(ACTIONS.glob("*/action.yml"))
        for step in action_steps(path)
        if str(step.get("uses", "")).startswith("actions/download-artifact@")
    ]
    assert downloads == []


#: The summary action's whole `outputs:` mapping, hand-written.
EXPECTED_ACTION_OUTPUTS = {
    "upsert": {
        "description": (
            "What `Write the plan comment` did: upsert-comment's one word, `moved` when a "
            "`draft` or `hold` run finds the pull request moved past its head, or `failed` when "
            "the held render or write failed. `retargeted` means the pull request's base branch "
            "is no longer `base-ref`, and `closed` that the pull request is no longer open (closed "
            "or merged); either way this run wrote no comment, apply check or gate. Empty when the "
            "step skipped or exited before writing."
        ),
        "value": "${{ steps.upsert.outputs.result }}",
    },
    "superseded": {
        "description": (
            "`true` when the hold step found the pull request moved past this run's head, or a "
            "newer plan run holding its gate, and this run wrote nothing on the head. Empty "
            "otherwise. A head that moves after that read reports through `upsert` as `moved`."
        ),
        "value": "${{ steps.hold.outputs.superseded }}",
    },
    "auto-change": {
        "description": (
            "`yes` when a changed cell sits in an environment `auto-envs` names, `no` when "
            "`auto-envs` is a list of names and none does, empty when it is empty or not such a "
            "list, or when the run was superseded before it built the comment. The `plan.yml` "
            "steps `An auto environment changed` and `No auto environment changed` publish it as "
            "their conclusions."
        ),
        "value": "${{ steps.build.outputs.auto_change }}",
    },
    "run-conclusion": {
        "description": (
            "The `shipmate / plan run` check's conclusion, decided last whatever failed before "
            "it, first match wins: `neutral` when superseded (`superseded` true, or `upsert` "
            "`moved`, `retargeted` or `closed`); `failure` when the comment mode holds (`held` or "
            "`hold`); `success` when the final gate step succeeded; `neutral` otherwise, never "
            "`success`. `plan.yml` reads it only in a `summary` job that is succeeding; a failed "
            "publication step fails that job, and `gate-hold` ends the check `failure`."
        ),
        "value": "${{ steps.runcheck.outputs.conclusion }}",
    },
    "run-superseded": {
        "description": (
            "`true` when `run-conclusion` is `neutral` for a superseded run, else `false`."
        ),
        "value": "${{ steps.runcheck.outputs.superseded }}",
    },
    "stopped": {
        "description": (
            "`true` when a run started `early` failed before `Write the plan comment`, so it wrote "
            "at most the publish hold and started no auto apply. Empty otherwise, also when it "
            "failed at that step or later."
        ),
        "value": "${{ steps.stopped.outputs.stopped }}",
    },
}


def test_the_summary_action_exposes_the_comment_write_and_the_supersede():
    """Mutation: map `upsert` to `${{ steps.hold.outputs.superseded }}`."""
    assert action_yaml("summary")["outputs"] == EXPECTED_ACTION_OUTPUTS


def test_the_summary_job_passes_the_action_outputs_on():
    """The plan `outcome` job reads both; the plan run check's finisher reads the action's outputs
    in this job. Mutations: drop `superseded`; add `run-conclusion`; drop the step's `id`; move
    the summary action below the two auto environment steps."""
    job, _ = _summary_job()
    assert job["outputs"] == {
        "upsert": "${{ steps.summary.outputs.upsert }}",
        "superseded": "${{ steps.summary.outputs.superseded }}",
    }
    assert [s.get("id") for s in job["steps"]] == [None, None, "summary"] + [None] * 4


#: The `base-ref` input, hand-written.
EXPECTED_BASE_REF_INPUT = {
    "description": (
        "The pull request's base branch name this run planned against (pr-facts' `base-ref`). Read "
        "by `pending-checks` and `upsert-comment --base`. `pending-checks` records its digest on "
        "every apply check, so apply refuses a plan made against another base; when the run "
        "publishes, an empty value fails the step before any apply check is created, and the gate "
        "holds. When the pull request's live base differs from it, this run writes no comment, "
        "apply check or gate (`upsert` is `retargeted`), and on the paths that pass `--head` an "
        "empty value fails the step before any write."
    ),
    "required": False,
    "default": "",
}


def test_the_base_ref_input_is_declared_whole():
    """Mutations: `required: true` (a composite does not enforce it); drop the default; drop the
    empty-value sentence."""
    assert action_yaml("summary")["inputs"]["base-ref"] == EXPECTED_BASE_REF_INPUT


#: The publish-path steps after the comment. `test_a_superseded_run_skips_every_later_step` pins
#: their whole `if:`s.
PUBLISH_IFS = (
    "Create apply checks (pending / no-changes)",
    "Create/refresh gate",
    "Decide whether to re-run the superseded autoplan",
    "Decide whether to dispatch an auto apply",
)
LIVEHEAD = "Check whether the live head needs a plan"


def test_every_upsert_reader_stops_on_closed():
    """A pull request closed or merged before the run's head read gets no apply check, gate,
    re-run or auto apply. Mutation: drop the `closed` clause from any one step's `if:` -- that
    step red."""
    assert {n: _step_runs(n, "closed") for n in PUBLISH_IFS} == dict.fromkeys(PUBLISH_IFS, False)


def _step_runs(name, result):
    """The parsed `if:` of step `name` on a successful on-demand run whose hold step neither
    superseded nor saw a move, and whose upsert printed `result`."""
    ctx = {
        "inputs.on-demand": "true",
        "inputs.plan-result": "success",
        "steps.hold.outputs.superseded": "",
        "steps.hold.outputs.moved": "",
        "steps.upsert.outputs.result": result,
    }
    return bool(evaluate(step_by("summary", name=name)["if"], ctx))


@pytest.mark.parametrize("name", PUBLISH_IFS)
@pytest.mark.parametrize(
    ("result", "runs"), [("created", True), ("moved", False), ("retargeted", False)]
)
def test_a_retargeted_upsert_skips_every_publish_step(name, result, runs):
    """`retargeted` falls through to no publish step. Mutations: restore the 544525ab `if:` (no
    `retargeted` clause) at `Create apply checks`, `Create/refresh gate`, the re-run decision
    or the auto apply decision -- that step's `retargeted` row red."""
    assert _step_runs(name, result) is runs


@pytest.mark.parametrize(
    ("result", "runs"), [("created", False), ("moved", True), ("retargeted", False)]
)
def test_a_retargeted_upsert_does_not_replan_the_live_head(result, runs):
    """The head did not move, so the live-head replan does not run; a re-plan of the new base is
    the base-change run's. Mutation: add `|| steps.upsert.outputs.result == 'retargeted'` to
    `livehead`'s `if:` -- the `retargeted` row red."""
    assert _step_runs(LIVEHEAD, result) is runs
