"""`apply-run.yml`'s `lock` job acquires every cell the run applies, before the first stage, once
`review` and `detect` read the same decision, unless the run is one lane: then `lock` skips and
`waves` hands lane 0's first `entry` the cells and both decisions (`scripts/lock-handoff`). It
then verifies the first env-level's environments and snapshots lane 0's first level as a
refusal-only pre-flight. It flips no check and outputs no snapshot: every lane's first stage
releases itself.

Threat model: accidental regression in the job's wiring. A dropped `cells` input leaves the
cells applying unlocked; a dropped `environment` leaves the mint with no App key; an
`always()` `if:` acquires after `detect` failed; a compare that goes case-insensitive, accepts
an empty decision or moves after `lock-acquire` locks on a decision that changed. A pre-flight
after the snapshot, or one reading another level than the first, refuses on the wrong checks. A
release restored to `lock` flips checks before `waves` loads, so a load failure strands them
`in_progress` with no job left to return them. A widened token reaches more than the three actions
need. The job is compared whole against a hand-written constant and the compare step executed;
`DOWNSTREAM_NEEDS` in `test_apply_dispatch_actor_guard.py` pins that `lock` needs `review` and
`detect`, `waves` needs `lock`, and `summary` needs exactly `review`, `detect`, `lock` and
`waves`; `test_matrix_max_parallel_guard.py` pins the `waves` call's whole `with`. The handoff
expression and the refusal chain back to `summary` are evaluated as read from the files;
`actions/lock-handoff`'s step and outputs are compared whole.
"""

import json
import os

import pytest
import test_lock_handoff as tlh
from _loader import (
    ENGINE_ENVIRONMENT,
    action_yaml,
    bash_only,
    evaluate,
    load_script,
    run_step,
    workflow_jobs,
    workflow_yaml,
)

_MATCH_RUN = (
    "set -euo pipefail\n"
    'if [[ -z "$REVIEW" || -z "$DETECT" || "$REVIEW" != "$DETECT" ]]; then\n'
    "  msg=\"the review decision changed while this run started (review read '$REVIEW', "
    "detect read '$DETECT'); comment the same apply command again (after an automatic apply, "
    "\\`shipmate apply\\`, which can also apply other environments' pending cells)\"\n"
    '  echo "refusal=$msg" >> "$GITHUB_OUTPUT"\n'
    '  echo "::error::$msg"\n'
    "  exit 1\n"
    "fi\n"
)

#: Lane 0's first level's env projection, as detect wrote it.
FIRST_WAVES = "${{ fromJSON(needs.detect.outputs.projections)[0] }}"
NOT_EMPTY = "${{ needs.detect.outputs.empty != 'true' }}"
APP_KEY = {
    "app-id": "${{ vars.SHIPMATE_APP_ID }}",
    "private-key": "${{ secrets.SHIPMATE_APP_PRIVATE_KEY }}",
}

LOCK_JOB = {
    "needs": ["review", "detect"],
    "if": (
        "${{ !failure() && !cancelled() && needs.review.outputs.admitted == 'true' "
        "&& needs.detect.outputs.lock_in_entry != 'true' }}"
    ),
    "runs-on": "${{ inputs.runs_on }}",
    "timeout-minutes": 30,
    "environment": ENGINE_ENVIRONMENT,
    "permissions": {"actions": "read", "checks": "read"},
    "outputs": {
        "refusal": (
            "${{ steps.match.outputs.refusal || steps.l.outputs.refusal || "
            "steps.verify.outputs.refusal || steps.snap.outputs.refusal }}"
        ),
        "refused_by_rule": "${{ steps.l.outputs.refused_by_rule }}",
    },
    "steps": [
        {
            "id": "match",
            "shell": "bash",
            "env": {
                "REVIEW": "${{ needs.review.outputs.decision }}",
                "DETECT": "${{ needs.detect.outputs.decision }}",
            },
            "run": _MATCH_RUN,
        },
        {
            "id": "l",
            "name": "Acquire the cell locks",
            "uses": "$/actions/lock-acquire",
            "with": {
                "cells": "${{ needs.detect.outputs.cells }}",
                "pr-number": "${{ inputs.pr_number }}",
                **APP_KEY,
            },
        },
        {
            "id": "verify",
            "if": NOT_EMPTY,
            "uses": "$/actions/verify-environments",
            "with": {"bindings": "${{ needs.detect.outputs.bindings }}"},
        },
        {
            "id": "snap",
            "if": NOT_EMPTY,
            "uses": "$/actions/apply-snapshot",
            "with": {
                "head-sha": "${{ needs.detect.outputs.head_sha }}",
                "waves-json": FIRST_WAVES,
                **APP_KEY,
            },
        },
    ],
}


def test_the_lock_job_acquires_every_cell_with_the_engine_key():
    """`match` is the first step, so a changed decision refuses before any lock is taken; the
    pre-flight of the run's first env-level across lanes and lane 0's first-level snapshot follow
    `lock-acquire`, in that order, and nothing follows them.

    Mutations: drop `cells` from `lock-acquire`; pre-flight lane 0's first level's env projection as
    `waves-json` in place of `bindings`; remove `environment`; `if:` to `always()`; move `verify`
    after `snap`; snapshot `projections)[1]`; `permissions: { actions: read, checks: write }`; drop
    the `admitted` clause from `if:`, so a `taken` run locks; drop the `lock_in_entry` clause, so a
    one-lane run locks twice; drop the `l` step's name, which the release benchmark reads; re-add
    the `apply-release` release step after `snap`; re-add the
    `by_wave: ${{ steps.snap.outputs.by_wave }}` output."""
    assert workflow_jobs("apply-run.yml")["lock"] == LOCK_JOB


def _match(tmp_path, review, detect):
    """Run `lock`'s `match` step; return (exit code, stdout, outputs)."""
    (step,) = [s for s in workflow_jobs("apply-run.yml")["lock"]["steps"] if s.get("id") == "match"]
    out_file = tmp_path / "github_output"
    out_file.write_text("", encoding="utf-8")
    env = {**os.environ, "GITHUB_OUTPUT": str(out_file), "REVIEW": review, "DETECT": detect}
    proc = run_step(tmp_path, step["run"], env)
    return proc.returncode, proc.stdout, out_file.read_text(encoding="utf-8")


@bash_only
def test_one_decision_read_twice_passes(tmp_path):
    """Mutation: `==` for `!=` in the compare."""
    assert _match(tmp_path, "APPROVED", "APPROVED") == (0, "", "")


@bash_only
@pytest.mark.parametrize(
    ("review", "detect"),
    [("APPROVED", "approved"), ("", ""), ("APPROVED", ""), ("NONE", "APPROVED"), ("APPROVED", "*")],
)
def test_two_differing_or_empty_reads_refuse(tmp_path, review, detect):
    """Literal, case-sensitive and non-empty.

    Mutations: drop the empty check -- red on `''`/`''`; compare `${REVIEW,,}` -- red on the
    case pair; unquote the right side -- red on `*`."""
    said = (
        f"the review decision changed while this run started (review read '{review}', detect "
        f"read '{detect}'); comment the same apply command again (after an automatic "
        "apply, `shipmate apply`, which can also apply other environments' pending cells)"
    )
    assert _match(tmp_path, review, detect) == (1, f"::error::{said}\n", f"refusal={said}\n")


#: The whole `outputs:` of `actions/lock-acquire/action.yml`, hand-written.
_LOCK_ACQUIRE_OUTPUTS = {
    "refusal": {
        "description": (
            "The first error of the `::error::` message that failed the step (whatever its "
            "cause, a failed API call included), without the prefix, its lines joined into one, "
            "followed, when the acquisition left a cell lock, by each lock left and the remedy, "
            "within 4,000 characters; empty when the step raised none. Set although the step "
            "fails. Branch-controlled text "
            "(it can name a stack path), so a reader passes it through `env:`."
        ),
        "value": "${{ steps.a.outputs.refusal }}",
    },
    "refused_by_rule": {
        "description": (
            "`true` when the step failed because another pull request or an unknown holder locks "
            "a cell; empty otherwise, a failed API call or a refusal whose rollback failed "
            "included. Set although the step fails."
        ),
        "value": "${{ steps.a.outputs.refused_by_rule }}",
    },
}


def test_the_lock_acquire_action_declares_exactly_these_outputs():
    """Mutations: delete the `refused_by_rule` output; read it from `steps.l` for `steps.a`;
    read `refusal` from `steps.l`."""
    assert action_yaml("lock-acquire")["outputs"] == _LOCK_ACQUIRE_OUTPUTS


def test_the_lock_acquire_step_passes_exactly_this_env():
    """`SHIPMATE_APP_ID` filters the merged head's pending checks in the close check.
    Mutation: drop `SHIPMATE_APP_ID` from the step's `env`."""
    (step,) = [s for s in action_yaml("lock-acquire")["runs"]["steps"] if s.get("id") == "a"]
    assert step["env"] == {
        "GH_TOKEN": "${{ steps.token.outputs.token }}",
        "SHIPMATE_CELLS": "${{ inputs.cells }}",
        "SHIPMATE_PR_NUMBER": "${{ inputs.pr-number }}",
        "SHIPMATE_APP_ID": "${{ inputs.app-id }}",
    }


#: `actions/lock-handoff/action.yml`'s whole `inputs:`, `outputs:` and its one step, hand-written.
_LOCK_HANDOFF_INPUTS = {
    "lock": {
        "description": (
            "The stage's lock handoff. `lock-job` when the run's `lock` job holds the locks; a "
            "JSON object `{cells, review, detect}` when this stage acquires them; empty on every "
            "stage but a lane's first."
        ),
        "required": False,
        "default": "",
    },
    "n": {"description": "The stage's position in its lane, from 0.", "required": True},
    "counts": {
        "description": (
            "JSON list of each of the run's stages' cell counts; the handoff's `cells` must "
            "number their sum."
        ),
        "required": True,
    },
}
_LOCK_HANDOFF_OUTPUTS = {
    "cells": {
        "description": (
            "JSON list of `{stack, environment}` the stage acquires before it releases; empty "
            "when it acquires nothing."
        ),
        "value": "${{ steps.h.outputs.cells }}",
    },
    "refusal": {
        "description": (
            "The refusal that failed the step, on one line; empty when it passed. Set although the "
            "step fails."
        ),
        "value": "${{ steps.h.outputs.refusal }}",
    },
}
_LOCK_HANDOFF_STEPS = [
    {
        "name": "Check the lock handoff",
        "id": "h",
        "shell": "bash",
        "env": {
            "SHIPMATE_LOCK": "${{ inputs.lock }}",
            "SHIPMATE_STAGE_N": "${{ inputs.n }}",
            "SHIPMATE_STAGE_COUNTS": "${{ inputs.counts }}",
        },
        "run": 'python3 "$GITHUB_ACTION_PATH/../../scripts/lock-handoff"',
    }
]


def test_the_lock_handoff_action_passes_its_inputs_and_outputs_whole():
    """A broken `cells` output skips `acquire`, so a one-lane run releases unlocked. Mutations:
    `value: ${{ steps.h.outputs.cell }}` on `cells`; re-declare a `deploy` input."""
    action = action_yaml("lock-handoff")
    assert (action["inputs"], action["outputs"], action["runs"]) == (
        _LOCK_HANDOFF_INPUTS,
        _LOCK_HANDOFF_OUTPUTS,
        {"using": "composite", "steps": _LOCK_HANDOFF_STEPS},
    )


def _waves_lock(lock_in_entry, cells, review="APPROVED", detect="APPROVED"):
    """`waves.with.lock` from `apply-run.yml`, evaluated as GitHub supplies its arguments."""
    return evaluate(
        workflow_jobs("apply-run.yml")["waves"]["with"]["lock"],
        {
            "needs.detect.outputs.lock_in_entry": lock_in_entry,
            "needs.detect.outputs.cells": cells,
            "needs.review.outputs.decision": review,
            "needs.detect.outputs.decision": detect,
        },
    )


@pytest.mark.parametrize("decision", ["APPROVED", ""])
def test_the_lock_handoff_detect_measures_is_the_text_the_waves_call_builds(decision):
    """`apply-detect` refuses an oversized handoff by measuring `waves.lock_handoff`. Mutation: a
    space after `"cells":` in `lock_handoff` -- red."""
    cells = json.dumps(
        [
            {"stack": "stacks/a", "environment": "dev-eu"},
            {"stack": "stacks/b", "environment": "dev-eu"},
        ]
    )
    assert _waves_lock("true", cells, decision, decision) == load_script("waves").lock_handoff(
        cells, decision
    )


def test_the_evaluator_knows_these_functions():
    """Literal cases for what the handoff, refusal and reply checks lean on. Mutations: let
    `format` keep a lone brace; make `startsWith` case-sensitive; make `fromJSON('')` read
    `{}`; `toJSON` of `true` as `"True"`; drop the property skip from the `!` check."""
    assert evaluate("${{ format('{{a{0}}}{1}', 'x', 'y') }}", {}) == "{ax}y"
    with pytest.raises(ValueError, match="invalid format string"):
        evaluate("${{ format('{a{0}}', 'x') }}", {})
    assert evaluate("${{ toJSON(x) }}", {"x": 'A"b'}) == '"A\\"b"'
    assert evaluate("${{ startsWith(x, 'ab') && !startsWith(x, 'b') }}", {"x": "ABc"})
    assert evaluate("${{ fromJSON(x).a }}", {"x": '{"a": "b"}'}) == "b"
    with pytest.raises(json.JSONDecodeError):
        evaluate("${{ fromJSON(x).a }}", {"x": ""})
    assert evaluate("${{ toJSON(x) }}", {"x": True}) == "true"
    with pytest.raises(AssertionError):
        evaluate("${{ !fromJSON(x).a == 'b' }}", {"x": '{"a": "b"}'})


@pytest.mark.parametrize("literal", ["'it''s'", "'a\\nb'"], ids=["doubled-quote", "backslash"])
def test_the_evaluator_refuses_a_literal_python_reads_otherwise(literal):
    """GitHub reads `'it''s'` as `it's` and a backslash as itself; Python `eval` reads
    `its` and an escape. Mutations: drop the adjacent-literal check (`doubled-quote` red);
    drop the backslash check (`backslash` red)."""
    with pytest.raises(ValueError, match="literal"):
        evaluate(f"${{{{ x == {literal} }}}}", {"x": "it's"})


@pytest.mark.parametrize(
    ("expr", "ctx", "expected"),
    [
        pytest.param("x == false", {"x": None}, True, id="null-false"),
        pytest.param("x == ''", {"x": None}, True, id="null-empty"),
        pytest.param("x == ''", {"x": 0}, True, id="zero-empty"),
        pytest.param("x == '1'", {"x": True}, True, id="true-one"),
        pytest.param("x == 'a'", {"x": "A"}, True, id="case-eq"),
        pytest.param("x != 'a'", {"x": "A"}, False, id="case-ne"),
        pytest.param("x == false", {"x": "false"}, False, id="false-string"),
        pytest.param("x == true", {"x": "true"}, False, id="true-string"),
        pytest.param("x == y", {"x": {}, "y": {}}, False, id="object"),
        pytest.param("toJSON(x) == 'null'", {"x": None}, True, id="tojson-null"),
        pytest.param("toJSON(x) == 'false'", {"x": None}, False, id="tojson-null-not-false"),
        pytest.param(
            "needs.a.outputs.head-sha == 'b'", {"needs.a.outputs.head-sha": "b"}, True, id="hyphen"
        ),
        pytest.param(
            "!cancelled() && x == 'a'", {"cancelled()": False, "x": "a"}, True, id="running"
        ),
        pytest.param(
            "!cancelled() && x == 'a'", {"cancelled()": True, "x": "a"}, False, id="cancelled"
        ),
        pytest.param("always() && x == 'a'", {"x": "a"}, True, id="always"),
        pytest.param("!always()", {}, False, id="not-always"),
    ],
)
def test_the_evaluator_compares_as_github_does(expr, ctx, expected):
    """GitHub's `==` compares operands of two types as numbers (null, false and '' are 0, a
    non-numeric string NaN), strings ignoring case, and an object only to itself. Mutations:
    Python's `==` (`null-false` through `case-ne`, and `object`); a case-sensitive string
    compare (`case-eq`, `case-ne`); read '' as NaN (`null-empty`, `zero-empty`); read a
    non-numeric string as 0 (`false-string`); compare objects by value (`object`); drop `-`
    from the name token (`hyphen`); `cancelled()` always false (`cancelled`); drop `always` from
    `_FUNCTIONS` (`always`, `not-always`: an unknown name); `always()` false (`always`,
    `not-always`)."""
    assert evaluate(f"${{{{ {expr} }}}}", ctx) is expected


_CELLS_TEXT = json.dumps(tlh.CELLS, separators=(",", ":"))


def test_a_one_lane_run_hands_its_first_entry_the_cells_and_both_decisions(tmp_path):
    """Mutations: rename `review` to `decision` in the format string -- red; write
    the format string with single braces -- red, `format` rejects it."""
    lock = _waves_lock("true", _CELLS_TEXT)
    assert lock == f'{{"cells":{_CELLS_TEXT},"review":"APPROVED","detect":"APPROVED"}}'
    tlh._assert_passes(tmp_path, lock, {"cells": _CELLS_TEXT}, counts="[3]")


def test_a_one_lane_handoff_without_cells_refuses(tmp_path):
    """An unwritten `cells` renders `"cells":,`, which is no JSON."""
    lock = _waves_lock("true", "")
    assert lock == '{"cells":,"review":"APPROVED","detect":"APPROVED"}'
    r, outputs = tlh._run(tmp_path, lock, counts="[3]")
    assert (r.returncode, outputs) == (1, {"refusal": tlh.NOT_THE_OBJECT})


@pytest.mark.parametrize("lock_in_entry", ["false", ""])
def test_a_run_the_lock_job_locked_hands_on_lock_job(tmp_path, lock_in_entry):
    """Mutation: `|| ''` for `|| 'lock-job'` -- red, and the first stage refuses no handoff."""
    lock = _waves_lock(lock_in_entry, _CELLS_TEXT)
    assert lock == "lock-job"
    tlh._assert_passes(tmp_path, lock, {}, counts="[3]")


@pytest.mark.parametrize("lock_in_entry", ["true", "false", ""])
@pytest.mark.parametrize("cells", [_CELLS_TEXT, ""])
@pytest.mark.parametrize("decision", ["APPROVED", ""])
def test_the_handoff_is_never_empty(lock_in_entry, cells, decision):
    """An empty `lock` refuses at a first stage; it must never be what `waves` passes."""
    assert _waves_lock(lock_in_entry, cells, decision, decision) != ""


_HANDOFF = json.dumps({"cells": tlh.CELLS, "review": "APPROVED", "detect": "APPROVED"})
_VERIFY_REFUSAL = "the environment dev-eu-apply does not exist"
_ACQUIRE_REFUSAL = "dev-eu is not an environment name"
_SNAP_REFUSAL = f"could not list the check runs on {'a' * 40}; the step log names the cause"


def _entry_refusal(lock, **refusals):
    step_refusals = {
        f"steps.{s}.outputs.refusal": refusals.get(s, "")
        for s in ("handoff", "acquire", "verify", "snap")
    }
    return evaluate(
        workflow_jobs("stage.yml")["entry"]["outputs"]["refusal"],
        {"inputs.lock": lock, **step_refusals},
    )


def _call_output(workflow, name, ctx):
    return evaluate(workflow_yaml(workflow)["on"]["workflow_call"]["outputs"][name]["value"], ctx)


def _stage_output(name, output, value):
    """`stage.yml`'s output `name` when one `entry` job wrote `value` to its `output` and the other
    was skipped, the same whichever ran."""
    jobs = ("entry", "entry-beside")
    empty = {f"jobs.{job}.outputs.{output}": "" for job in jobs}
    first, second = (
        _call_output("stage.yml", name, {**empty, f"jobs.{job}.outputs.{output}": value})
        for job in jobs
    )
    assert first == second
    return first


def _summary_with(name, ctx):
    (step,) = [
        s
        for s in workflow_jobs("apply-run.yml")["summary"]["steps"]
        if str(s.get("uses", "")).endswith("/actions/apply-summary")
    ]
    return evaluate(step["with"][name], ctx)


def test_an_acquiring_entrys_refusal_reaches_the_summary():
    """A one-lane run's `lock` job skips, so its refusal reads empty and the first entry's reaches
    `apply-summary`'s `lock-refusal`, which `test_apply_comment.py` renders in the comment.

    This test evaluates each workflow's own output expressions, chained entry to stage to lane to
    waves to summary. The hop through matrix-called reusable workflows is not modelled here; it
    is platform evidence, probed on repo-example-stacks: a failed matrix leg's `workflow_call`
    output reaches the caller through three levels (run 48010348519), and an earlier succeeding
    leg that writes nothing does not blank it (run 48021568084).

    Mutations: drop the `waves` fallback from `summary`'s `lock-refusal` -- red; drop
    `|| jobs.entry-beside.outputs.refusal` from `stage.yml`'s output -- red; read
    `jobs.stage.outputs.refusal` in `lane.yml`'s output -- red."""
    entry = _entry_refusal(_HANDOFF, verify=_VERIFY_REFUSAL)
    assert entry == _VERIFY_REFUSAL
    assert _summary_lock_refusal(entry) == _VERIFY_REFUSAL


def _summary_lock_refusal(entry):
    """`summary`'s `lock-refusal` after a skipped `lock` job, from an `entry` refusal."""
    stage = _stage_output("entry_refusal", "refusal", entry)
    lane = _call_output("lane.yml", "entry_refusal", {"jobs.stage.outputs.entry_refusal": stage})
    waves = _call_output("waves.yml", "entry_refusal", {"jobs.lane.outputs.entry_refusal": lane})
    summary = {"needs.lock.outputs.refusal": "", "needs.waves.outputs.entry_refusal": waves}
    return _summary_with("lock-refusal", summary)


def test_a_first_stage_with_no_handoff_shows_its_refusal_in_the_summary(tmp_path):
    """An empty `lock` at stage 0 is no JSON, yet the handoff's own refusal still reaches
    `lock-refusal`. Mutation: gate `steps.handoff.outputs.refusal` on
    `startsWith(inputs.lock, '{')` with the others -- red."""
    r, outputs = tlh._run(tmp_path, "")
    assert (r.returncode, outputs) == (1, {"refusal": tlh.NO_HANDOFF})
    assert _summary_lock_refusal(_entry_refusal("", handoff=tlh.NO_HANDOFF)) == tlh.NO_HANDOFF


def test_an_acquiring_entrys_rule_refusal_reaches_the_summary():
    """Mutation: drop the `waves` fallback from `summary`'s `refused-by-rule` -- red."""
    entry = evaluate(
        workflow_jobs("stage.yml")["entry"]["outputs"]["refused_by_rule"],
        {"steps.acquire.outputs.refused_by_rule": "true"},
    )
    stage = _stage_output("entry_refused_by_rule", "refused_by_rule", entry)
    lane = _call_output(
        "lane.yml", "entry_refused_by_rule", {"jobs.stage.outputs.entry_refused_by_rule": stage}
    )
    waves = _call_output(
        "waves.yml", "entry_refused_by_rule", {"jobs.lane.outputs.entry_refused_by_rule": lane}
    )
    summary = {
        "needs.detect.outputs.refused_by_rule": "",
        "needs.lock.outputs.refused_by_rule": "",
        "needs.waves.outputs.entry_refused_by_rule": waves,
    }
    assert _summary_with("refused-by-rule", summary) == "true"


def test_a_non_acquiring_entrys_own_step_refusals_stay_out():
    """A non-acquiring stage's acquire and verify refusals are not lock refusals.
    Mutations: move `steps.verify.outputs.refusal` out of the `startsWith(inputs.lock, '{')`
    guard -- red; move `steps.acquire.outputs.refusal` out of it -- red."""
    assert _entry_refusal("lock-job", verify=_VERIFY_REFUSAL) == ""
    assert _entry_refusal("", verify=_VERIFY_REFUSAL) == ""
    assert _entry_refusal("lock-job", acquire=_ACQUIRE_REFUSAL) == ""
    assert _entry_refusal("", acquire=_ACQUIRE_REFUSAL) == ""


def test_a_later_stages_snapshot_refusal_reaches_the_summary():
    """A later stage's `snap` refusal reaches `entry_refusal`, whatever its `lock`.
    Mutation: put `steps.snap.outputs.refusal` back under the `startsWith(inputs.lock, '{')`
    guard -- red."""
    assert _entry_refusal("", snap=_SNAP_REFUSAL) == _SNAP_REFUSAL
    assert _entry_refusal("lock-job", snap=_SNAP_REFUSAL) == _SNAP_REFUSAL
    assert _entry_refusal(_HANDOFF, snap=_SNAP_REFUSAL) == _SNAP_REFUSAL
    assert _summary_lock_refusal(_entry_refusal("", snap=_SNAP_REFUSAL)) == _SNAP_REFUSAL


@bash_only
@pytest.mark.parametrize(("review", "detect"), [("APPROVED", "approved"), ("", "APPROVED")])
def test_the_match_step_and_the_handoff_refuse_with_one_text(tmp_path, review, detect):
    """The `lock` job's `match` step and `scripts/lock-handoff` hold the same refusal; a run
    refuses with it whichever job compares. Mutation: reword either copy -- red."""
    _, _, match_outputs = _match(tmp_path, review, detect)
    _, handoff_outputs = tlh._run(tmp_path, tlh._lock(review=review, detect=detect))
    assert match_outputs == f"refusal={handoff_outputs['refusal']}\n"
