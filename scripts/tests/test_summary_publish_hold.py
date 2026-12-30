"""The summary job publishes no apply check another run owns, and holds the gate before it
publishes any.

`gate-refresh` greens an absent gate or a final `pending` one once every published apply check is
complete. A summary job that dies between its first apply-check POST and `Create/refresh gate` would
therefore let an apply of the published cells green the gate and merge the unpublished ones. `Hold
the gate while apply checks publish` writes this run's `pending` publish hold first (`gate-status
publishing`), which `gate-refresh` refuses to green. When the plan job was cancelled after that
hold, `Create/refresh gate` writes no final gate and turns the publish hold `failure` (`gate-status
end`).

First it reads the pull request (`gate-status moved`): on a head the pull request has left it
writes nothing and sets `superseded` and `moved`; a failed read warns and continues the publish on
this run's head.
Before the hold it refuses, writing nothing, when a newer plan run of the head holds the gate
anywhere in its status history or published an apply check, so an older run (a first attempt or a
re-run) never replaces a newer run's gate or checks. That refusal ends the step green with a notice
and sets `superseded`, which every write step's `if:` reads, so a refused re-run's `summary` ends
green. A failed read of either, or a failed
`pending-checks`, holds whether or not a cell summary was downloaded: a hold is always safe, and a
failed download leaves no cell summary over planned cells.

`Create apply checks` runs after the plan comment write, so a failed `post` or `nothing-changed`
comment write publishes no apply check. With nothing in `bodies.jsonl` it reads nothing;
otherwise it runs `gate-status refuse-newer` first and refuses, writing nothing, over a newer
run's hold: `gate-hold` writes outside the job's concurrency group, after the hold step's read.
`Create/refresh gate` runs `gate-status refuse-newer` again before its final write and refuses,
writing nothing, over a newer run's hold. It skips its self-refresh when this run published a queued
check, which cannot be done yet.

The steps run for real, in order, with `_loader.write_python3_shim`'s `python3` running the real
`gate-status` and `pending-checks`, and a bash `gh` keyed on the whole argv of every call it
accepts. A failed step ends the sequence, as it skips the later default-`success()` steps on a
runner.
"""

import json
import os
import shlex
import types

import pytest
from _loader import (
    ACTIONS,
    API_VERSION_ARGS,
    action_steps,
    action_yaml,
    bash_only,
    evaluate,
    fail_script,
    github_outputs,
    load_script,
    read_calls,
    run_lines,
    run_step,
    status_argv,
    step_by,
    write_python3_shim,
    write_stub,
)
from _shipmate import json_or_none

ag = load_script("apply-gate")

HEAD_SHA = "a" * 40
RUN_ID = "42"
APP_ID = "4242"
HOLD = "Hold the gate while apply checks publish"
CREATE = "Create apply checks (pending / no-changes)"
UPSERT = "Write the plan comment"
GATE = "Create/refresh gate"
BUILD = "Build comment + gate state"
DECIDE = "Decide gate state and comment mode"
MINT = "Mint App installation token"
ENDED = "Wait for the cell jobs to end"
STOPPED = "Say that the run stopped before it published"
AUTO = "Decide whether to dispatch an auto apply"
HOLD_DESCRIPTION = (
    "re-plan this pull request (comment shipmate plan or push): "
    "its plan run ended before writing a final gate"
)
PUBLISH_HOLD = (
    "Plan run 42 holds this while it publishes; "
    "if that run has ended, re-plan (comment shipmate plan or push)"
)
STATUSES_JQ = ".[] | {context, state, description, target_url, id, creator: .creator.id}"
REFRESH_CHECKS_JQ = ".check_runs[] | {name, status, conclusion, started_at, id, app: {id: .app.id}}"
STATUSES_LIST = [
    "api",
    "--paginate",
    f"repos/acme/demo/commits/{HEAD_SHA}/statuses?per_page=100",
    "--jq",
    STATUSES_JQ,
    *API_VERSION_ARGS,
]
#: `gate-status`'s App bot user lookup, once per process before its first statuses read.
USER_READ = ["api", "users/shipmate-test%5Bbot%5D", *API_VERSION_ARGS]
APPLY_LIST = [
    "api",
    f"repos/acme/demo/commits/{HEAD_SHA}/check-runs?filter=all&app_id={APP_ID}&per_page=100&page=1",
    *API_VERSION_ARGS,
]


def _status_post(state, description, run_id=RUN_ID):
    run_url = f"https://github.com/acme/demo/actions/runs/{run_id}"
    return status_argv(HEAD_SHA, run_url, state, description)


HOLD_POST = _status_post("failure", HOLD_DESCRIPTION)
#: `gate-status moved`'s one read, the first call of a hold step that reaches the API.
PULL_READ = ["api", "repos/acme/demo/pulls/7", *API_VERSION_ARGS]
LISTING_FAILED = (
    f"::error::could not list the check runs on {HEAD_SHA}; the step log names the cause"
)
PUBLISH_HOLD_POST = _status_post("pending", PUBLISH_HOLD)
#: `gate-status refuse-newer`'s whole refusal, the one message of both steps' newer-run check.
REFUSED = (
    f"::error::plan run 50 holds the gate of {HEAD_SHA} and is newer than this run ({RUN_ID}); "
    "this run stops without writing its final gate. Re-plan this pull request (comment shipmate "
    "plan or push) if that run did not finish.\n"
)

# Records every call's argv one line per argument, then the stdin of a call holding `--input -`,
# then a `--` line. FAKE_FAIL_CHECK fails that check-runs POST (1-based); pipeline members run in
# subshells, so its counter lives in a file. The pull request's comment listing is empty and exits
# FAKE_COMMENTS_RC. The pull request read answers head FAKE_PULL_HEAD with exit FAKE_PULL_RC. The
# jobs of this run's first attempt answer FAKE_JOBS, and the head's autoplan listing is empty.
GH_STUB = (
    """\
printf '%s\\n' "$@" >> "$CALLS"
if [[ " $* " == *" --input - "* ]]; then cat >> "$CALLS"; printf '\\n' >> "$CALLS"; fi
printf -- '--\\n' >> "$CALLS"
version="""
    + shlex.quote(" ".join(API_VERSION_ARGS))
    + """
head="repos/acme/demo/commits/$FAKE_SHA"
checks="api --paginate $head/check-runs?filter=all&per_page=100 --jq"
app_checks="api $head/check-runs?filter=all&app_id=$SHIPMATE_APP_ID&per_page=100&page=1"
if [ "$*" = "api users/shipmate-test%5Bbot%5D $version" ]; then
  echo '{"id": 306306466, "login": "shipmate-test[bot]"}'
elif [ "$*" = "api --paginate $head/statuses?per_page=100 --jq $FAKE_STATUSES_JQ $version" ]; then
  printf '%s' "$FAKE_STATUSES"
  exit "$FAKE_STATUSES_RC"
elif [ "$*" = "$app_checks $version" ]; then
  printf '%s' "$FAKE_APPLY_CHECKS"
  exit "$FAKE_APPLY_RC"
elif [ "$*" = "$checks $FAKE_REFRESH_JQ $version" ]; then
  printf '%s' "$FAKE_REFRESH_CHECKS"
elif [ "$*" = "api repos/acme/demo/pulls/7 $version" ]; then
  printf '{"head": {"sha": "%s"}, "draft": false, "state": "open", "base": {"ref": "main"}}\\n' \\
    "$FAKE_PULL_HEAD"
  exit "$FAKE_PULL_RC"
elif [ "$1 $2" = "api repos/acme/demo/statuses/$FAKE_SHA" ]; then
  echo '{}'
  exit "$FAKE_STATUS_POST_RC"
elif [ "$1 $2 $5" = "api --paginate repos/acme/demo/issues/7/comments?per_page=100" ]; then
  exit "$FAKE_COMMENTS_RC"
elif [ "$1 $2 $3" = "api repos/acme/demo/issues/7/comments -F" ]; then
  echo '{"id": 99, "user": {"login": "shipmate-test[bot]"}}'
elif [ "$*" = "$checks .check_runs[] | {name, html_url, id, conclusion} $version" ]; then
  :
elif [ "$*" = "api -i repos/acme/demo/actions/runs/42/attempts/1/jobs?per_page=100 $version" ]; then
  printf 'HTTP/2.0 200 OK\\n\\n%s' "$FAKE_JOBS"
elif [[ "$*" == "api --paginate repos/acme/demo/actions/workflows/shipmate.yml/runs?"* ]]; then
  :
elif [ "$*" = "api repos/acme/demo/check-runs --input - $version" ]; then
  n=$(( $(cat "$COUNT" 2>/dev/null || echo 0) + 1 ))
  echo "$n" > "$COUNT"
  [ "$n" != "$FAKE_FAIL_CHECK" ]
else
  printf 'unexpected gh call: %s\\n' "$*" >&2
  exit 1
fi
"""
)


def _gate(state, run, description=""):
    return json.dumps(
        {
            "context": "shipmate / gate",
            "state": state,
            "description": description,
            "target_url": f"https://github.com/acme/demo/actions/runs/{run}",
            "id": 1,
            "creator": 306306466,
        }
    )


def _record(cid, slug, plan_run, status="completed"):
    return json.dumps(
        {
            "name": f"shipmate / apply / dev / stacks/{slug}",
            "status": status,
            "conclusion": "success" if status == "completed" else None,
            "id": cid,
            "app": {"id": int(APP_ID)},
            "external_id": json.dumps({"plan_run": plan_run}),
        }
    )


def _lines(*items):
    return "".join(f"{i}\n" for i in items)


def _page(lines, total=None):
    """The check runs `lines` as the counted listing's one page, advertising `total` rows, by
    default those it holds."""
    rows = [json.loads(line) for line in lines.splitlines()]
    return json.dumps({"total_count": len(rows) if total is None else total, "check_runs": rows})


def _write_cells(tmp_path, *slugs):
    for slug in slugs:
        d = tmp_path / "cells" / f"cell-summary.dev.stacks-{slug}"
        d.mkdir(parents=True)
        cell = {"stack": f"stacks/{slug}", "environment": "dev", "changed": True}
        (d / "cell.json").write_text(json.dumps(cell), encoding="utf-8")
        (d / "plan.txt").write_bytes(b"plan\n")


def _check_post(slug, cells):
    """The whole POST argv and body pending-checks emits for a changed cell `slug` of a run that
    planned `cells` cells."""
    body = {
        "name": f"shipmate / apply / dev / stacks/{slug}",
        "head_sha": HEAD_SHA,
        "status": "queued",
        "external_id": json.dumps(
            {
                "plan_run": RUN_ID,
                # sha256 of b"plan\n", computed once off the tree.
                "plan_sha256": "1b4025dc7b8d27cf38df85e77b20ed44a00851a2c28b338560560d85deded8e3",
                "pr": "7",
                # The first 8 hex of sha256(b"main"), computed once off the tree.
                "base": "0d6e4079",
                "cells": cells,
                "action": "synchronize",
                "title": "+? ~? -?",
            },
            separators=(",", ":"),
        ),
        "output": {"title": "+? ~? -?", "summary": "```diff\nplan\n```"},
    }
    return [
        "api",
        "repos/acme/demo/check-runs",
        "--input",
        "-",
        *API_VERSION_ARGS,
        json.dumps(body),
    ]


def _outputs(tmp_path):
    """The step outputs as a dict, `{}` when no step wrote any: `github_outputs` raises on an
    absent file."""
    path = tmp_path / "github_output"
    return github_outputs(path) if path.exists() else {}


def _run(
    tmp_path,
    *,
    statuses="",
    statuses_rc=0,
    apply_checks="",
    apply_total=None,
    apply_rc=0,
    status_post_rc=0,
    fail_check=0,
    steps=(HOLD, CREATE),
    refresh_checks=None,
    head=HEAD_SHA,
    pull_head=HEAD_SHA,
    pull_rc=0,
    plan_result="success",
    planned_cells=None,
    run_id=RUN_ID,
    moved=None,
    behind='{"base":"main","tip":"","since":"","commits":{},"cells":[]}',
    gate_behind="0",
    state="pending",
    detect_result="success",
    pending_rc=None,
    early="",
):
    """`planned_cells=None` reports as many planned cells as the test wrote cell summaries.

    `apply_total` is the check count the hold step's listing advertises (`_page`). `run_id` is for
    HOLD-only runs: the CREATE fakes and `FAKE_REFRESH_CHECKS` stay keyed to run
    42, and a `run_id` below 42 beside a run-42 hold (a `failure` gate) in `statuses` makes
    `refuse-newer` supersede the run. `moved=(rc, stderr, stdout)` replaces `gate-status moved`
    with a stub that prints them and exits `rc`."""
    if planned_cells is None:
        planned_cells = str(len(list((tmp_path / "cells").rglob("cell.json"))))
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    write_python3_shim(bin_dir)
    if pending_rc is not None:
        fail_script(bin_dir, "pending-checks", pending_rc)
    if moved is not None:
        rc, stderr, stdout = moved
        fail_script(bin_dir, "gate-status", rc, stderr, subcommand="moved", stdout=stdout)
    write_stub(bin_dir, "gh", GH_STUB)
    calls = tmp_path / "calls"
    payload = tmp_path / "event.json"
    payload.write_text(json.dumps({"action": "synchronize"}), encoding="utf-8")
    env = {
        **os.environ,
        "GITHUB_EVENT_PATH": str(payload),
        "PATH": f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}",
        "GH_TOKEN": "x",
        "SHIPMATE_HEAD_SHA": head,
        "SHIPMATE_PR_NUMBER": "7",
        "SHIPMATE_APP_ID": APP_ID,
        "SHIPMATE_APP_SLUG": "shipmate-test",
        "SHIPMATE_PLAN_RESULT": plan_result,
        "PLAN_RESULT": plan_result,
        "SHIPMATE_PLANNED_CELLS": planned_cells,
        "SHIPMATE_BEHIND": behind,
        "HEAD_SHA": HEAD_SHA,
        "STATE": state,
        "DESCRIPTION": "waiting",
        "MODE": "post",
        "BEHIND": gate_behind,
        "PR": "7",
        "BASE_REF": "main",
        "DOCTOR_WARNED": "false",
        "UNMANAGED": "false",
        "LOST": "false",
        "ON_DEMAND": "false",
        "GITHUB_REPOSITORY": "acme/demo",
        "GITHUB_SERVER_URL": "https://github.com",
        "GITHUB_RUN_ID": run_id,
        "GITHUB_OUTPUT": str(tmp_path / "github_output"),
        "GITHUB_ACTION_PATH": str(ACTIONS / "summary"),
        "CALLS": str(calls),
        "COUNT": str(tmp_path / "count"),
        "FAKE_SHA": HEAD_SHA,
        "FAKE_PULL_HEAD": pull_head,
        "FAKE_PULL_RC": str(pull_rc),
        "FAKE_STATUSES_JQ": STATUSES_JQ,
        "FAKE_REFRESH_JQ": REFRESH_CHECKS_JQ,
        "FAKE_STATUSES": statuses,
        "FAKE_STATUSES_RC": str(statuses_rc),
        "FAKE_APPLY_CHECKS": _page(apply_checks, apply_total),
        "FAKE_APPLY_RC": str(apply_rc),
        # By default a queued apply check: refresh leaves the gate as it is.
        "FAKE_REFRESH_CHECKS": refresh_checks or _lines(_record(1, "a", RUN_ID, status="queued")),
        "FAKE_STATUS_POST_RC": str(status_post_rc),
        "FAKE_FAIL_CHECK": str(fail_check),
        "FAKE_COMMENTS_RC": "1",
    }
    # The hold step's env comes from its YAML, each expression answered from these params; one
    # missing here raises, so a dropped or rebound env line reaches the tests.
    answers = {
        "${{ steps.token.outputs.token }}": "x",
        "${{ inputs.head-sha }}": head,
        "${{ inputs.pr-number }}": "7",
        "${{ inputs.app-id }}": APP_ID,
        "${{ inputs.detect-result }}": detect_result,
        "${{ inputs.plan-result }}": plan_result,
        "${{ inputs.planned-cells }}": planned_cells,
        "${{ inputs.planned-cell-names }}": "",
        "${{ inputs.behind }}": behind,
        "${{ inputs.base-ref }}": "main",
        "${{ steps.token.outputs.app-slug }}": "shipmate-test",
        "${{ inputs.early }}": early,
    }
    hold_env = {k: v for k, v in env.items() if not k.startswith("SHIPMATE_") and k != "GH_TOKEN"}
    hold_env |= {k: answers[v] for k, v in step_by("summary", name=HOLD)["env"].items()}
    codes, stderr, stdout = [], "", ""
    for name in steps:
        step_env = hold_env if name == HOLD else env
        proc = run_step(tmp_path, step_by("summary", name=name)["run"], step_env)
        codes.append(proc.returncode)
        stderr += proc.stderr
        stdout += proc.stdout
        if proc.returncode != 0:
            break
    return codes, read_calls(calls), stderr, stdout


@bash_only
def test_the_hold_is_written_before_any_apply_check(tmp_path):
    """`APPLY_LIST` pins the hold's whole projection, and `PUBLISH_HOLD_POST` the publish hold's
    whole POST, `state=pending` included. Mutations: `hold "Plan run $GITHUB_RUN_ID holds this
    while it publishes; ..."` in place of `publishing` -> `state=failure`; move the hold below
    the publish loop -> the hold follows the checks; drop the `refuse-newer` read -> the statuses
    listing is missing; drop `external_id` from the projection -> an unexpected listing call;
    `hold "$ended"` in place of `publishing` -> every publish-hold test red; post `pending` from
    `gate-status hold` -> every hold test red; write `superseded=true` on every path, or drop
    `held=true` -> the output differs."""
    _write_cells(tmp_path, "a", "b")
    codes, calls, _, _ = _run(tmp_path)
    assert codes == [0, 0]
    assert (tmp_path / "github_output").read_text(encoding="utf-8") == "held=true\n"
    assert calls == [
        PULL_READ,
        USER_READ,
        STATUSES_LIST,
        APPLY_LIST,
        PUBLISH_HOLD_POST,
        USER_READ,
        STATUSES_LIST,
        _check_post("a", 2),
        _check_post("b", 2),
    ]


@bash_only
def test_publish_hold_fits_the_status_description_limit(tmp_path):
    """A 19-digit run id leaves the whole publish hold within `gate-status post`'s 140-character
    cut, so the remedy survives. Mutation: lengthen the text past 140 in both `gate-status`'s
    `PUBLISH_HOLD` and `description` -> the post cuts it and the whole-argv comparison fails."""
    run_id = "1" * 19
    description = (
        f"Plan run {run_id} holds this while it publishes; "
        "if that run has ended, re-plan (comment shipmate plan or push)"
    )
    _write_cells(tmp_path, "a")
    codes, calls, _, _ = _run(tmp_path, steps=(HOLD,), run_id=run_id)
    assert codes == [0]
    assert calls[-1] == _status_post("pending", description, run_id)


@bash_only
def test_a_failed_plan_job_holds_and_publishes_no_check(tmp_path):
    """Two cells summarized under a failed plan job: the hold is written and no apply check is
    posted, so an apply has nothing to apply. Mutation: skip the gap check in
    `pending-checks` (`gap = None`) -> both check-runs POSTs follow the hold."""
    _write_cells(tmp_path, "a", "b")
    codes, calls, _, _ = _run(tmp_path, plan_result="failure")
    assert codes == [0, 0]
    assert calls == [PULL_READ, USER_READ, STATUSES_LIST, APPLY_LIST, PUBLISH_HOLD_POST]


@bash_only
def test_a_failed_check_post_fails_the_step_and_stops_publishing(tmp_path):
    """Mutation: catch the failure in `create-checks`' loop and `continue` -> exit 0 and the
    third check posts."""
    _write_cells(tmp_path, "a", "b", "c")
    codes, calls, _, _ = _run(tmp_path, fail_check=2)
    assert codes == [0, 1]
    assert calls == [
        PULL_READ,
        USER_READ,
        STATUSES_LIST,
        APPLY_LIST,
        PUBLISH_HOLD_POST,
        USER_READ,
        STATUSES_LIST,
        _check_post("a", 3),
        _check_post("b", 3),
    ]


@bash_only
def test_a_post_failing_mid_publish_leaves_a_run_the_apply_refuses(tmp_path):
    """Two cells, the second POST fails: the one published check, read back as a listing
    returns it, makes run 42 incomplete. The failed POST is recorded too, so it is dropped.
    Mutation: drop `cells` from `pending-checks`' `body` record -> `(1, ())`."""
    _write_cells(tmp_path, "a", "b")
    codes, calls, _, _ = _run(tmp_path, fail_check=2)
    assert codes == [0, 1]
    posts = [json.loads(c[-1]) for c in calls if c[:2] == ["api", "repos/acme/demo/check-runs"]]
    listing = [
        json.dumps(
            {
                "name": p["name"],
                "id": i,
                "app": {"id": int(APP_ID)},
                "external_id": p["external_id"],
            }
        )
        for i, p in enumerate(posts[:-1], 1)
    ]
    assert ag.incomplete_runs(listing, APP_ID) == {"42": (1, (2,), False)}


@bash_only
def test_no_planned_cell_writes_no_hold(tmp_path):
    """No publish hold, so no `held` output either. Mutations: replace the cells test with
    `true` -> the hold is written; move `echo "held=true"` below the `fi` -> an output file."""
    codes, calls, _, _ = _run(tmp_path)
    assert codes == [0, 0]
    assert calls == [PULL_READ, USER_READ, STATUSES_LIST, APPLY_LIST]
    assert not (tmp_path / "github_output").exists()


@bash_only
def test_a_re_run_that_publishes_nothing_still_holds(tmp_path):
    """Every cell's check is this run's (one completed by an apply since, one queued and possibly
    mid-apply): nothing is republished, and the hold stands until the final gate write.
    Mutation: hold only when `bodies.jsonl` is non-empty (`[ -s bodies.jsonl ]`) -> no hold."""
    _write_cells(tmp_path, "a", "b")
    checks = _lines(_record(1, "a", RUN_ID), _record(2, "b", RUN_ID, status="queued"))
    codes, calls, _, _ = _run(tmp_path, apply_checks=checks)
    assert codes == [0, 0]
    assert calls == [PULL_READ, USER_READ, STATUSES_LIST, APPLY_LIST, PUBLISH_HOLD_POST]


@bash_only
def test_a_failed_hold_write_publishes_no_check(tmp_path):
    """Mutation: append `|| true` to the publish hold -> the hold step passes and the checks post
    over no hold."""
    _write_cells(tmp_path, "a", "b")
    codes, calls, _, _ = _run(tmp_path, status_post_rc=1)
    assert codes == [1]
    assert calls == [PULL_READ, USER_READ, STATUSES_LIST, APPLY_LIST, PUBLISH_HOLD_POST]


@bash_only
def test_the_final_gate_write_replaces_the_hold_and_skips_the_refresh(tmp_path):
    """This run published a queued check, so the refresh is skipped, even with a listing that
    lags the POST and shows only an older run's completed check of the same name.
    Mutations: run `Create/refresh gate`'s held-read for every mode (`[ "$MODE" = "draft" ]` ->
    `true`) -> it reads the hold, keeps it, and never writes the final gate; drop the queued-body
    skip -> the refresh lists the checks and greens the gate."""
    _write_cells(tmp_path, "a")
    codes, calls, _, _ = _run(
        tmp_path, steps=(HOLD, CREATE, GATE), refresh_checks=_lines(_record(1, "a", "41"))
    )
    assert codes == [0, 0, 0]
    assert calls == [
        PULL_READ,
        USER_READ,
        STATUSES_LIST,
        APPLY_LIST,
        PUBLISH_HOLD_POST,
        USER_READ,
        STATUSES_LIST,
        _check_post("a", 1),
        USER_READ,
        STATUSES_LIST,
        _status_post("pending", "waiting"),
    ]


@bash_only
def test_a_newer_runs_hold_refuses_the_final_write(tmp_path):
    """A newer same-head run held the gate after this run's publish hold (its summary ended
    `cancelled` and the run was not cancelled, for example at a full gate-writer queue for the
    head). Mutation:
    `refuse-newer ... || exit 1` -> `|| true` -> a `pending` POST buries the hold."""
    codes, calls, stderr, _ = _run(tmp_path, statuses=_lines(_gate("failure", 50)), steps=(GATE,))
    assert (codes, calls, stderr) == ([1], [USER_READ, STATUSES_LIST], REFUSED)


def _write_bodies(tmp_path, text):
    (tmp_path / "bodies.jsonl").write_text(text, encoding="utf-8")


@bash_only
def test_a_newer_runs_hold_refuses_the_apply_checks(tmp_path):
    """A newer same-head run held the gate while this run wrote its comment.
    Mutation: delete the `refuse-newer` line in `Create apply checks` -- the check POST follows."""
    _write_bodies(tmp_path, '{"name": "shipmate / apply / dev / stacks/a"}\n')
    codes, calls, stderr, _ = _run(tmp_path, statuses=_lines(_gate("failure", 50)), steps=(CREATE,))
    assert (codes, calls, stderr) == ([1], [USER_READ, STATUSES_LIST], REFUSED)


@bash_only
def test_nothing_to_publish_reads_nothing(tmp_path):
    """A held, draft or nothing-changed run passes this step whatever the statuses API does.
    Mutation: drop the `[ -s bodies.jsonl ] || exit 0` guard -- the failed read fails the step."""
    _write_bodies(tmp_path, "")
    codes, calls, _, _ = _run(tmp_path, statuses_rc=1, steps=(CREATE,))
    assert (codes, calls) == ([0], [])


@bash_only
def test_a_failed_comment_write_stops_the_job_before_any_apply_check(tmp_path):
    """The hold, apply-check, comment and gate steps in the order the action file gives them:
    a `post` run whose comment listing fails publishes no apply check and writes no final gate,
    because a failed step skips the default-`success()` steps after it.
    Mutation: move `Create apply checks` back above the mirror step -- its POST follows the hold."""
    _write_cells(tmp_path, "a")
    (tmp_path / "comment.md").write_text("<!-- shipmate:summary -->\n", encoding="utf-8")
    wanted = {HOLD, CREATE, UPSERT, GATE}
    steps = tuple(s["name"] for s in action_steps("summary") if s.get("name") in wanted)
    codes, calls, _, _ = _run(tmp_path, steps=steps)
    assert (codes, calls) == (
        [0, 1],
        [
            PULL_READ,
            USER_READ,
            STATUSES_LIST,
            APPLY_LIST,
            PUBLISH_HOLD_POST,
            [
                "api",
                "--paginate",
                "--jq",
                (
                    '.[] | select(.user.type == "Bot") | '
                    '{id, node_id, login: .user.login, head: ((.body // "")[0:64])}'
                ),
                "repos/acme/demo/issues/7/comments?per_page=100",
                *API_VERSION_ARGS,
            ],
        ],
    )


@bash_only
def test_a_failed_read_before_the_final_write_writes_nothing(tmp_path):
    """Mutation: `refuse-newer ... || exit 1` -> `|| true` -> a `pending` POST."""
    codes, calls, _, _ = _run(tmp_path, statuses_rc=1, steps=(GATE,))
    assert (codes, calls) == ([1], [USER_READ, STATUSES_LIST])


CANCELLED_END = (
    "re-plan this pull request (comment shipmate plan or push): "
    "its plan job was cancelled before it published"
)


@bash_only
def test_a_cancelled_plan_job_ends_this_runs_publish_hold(tmp_path):
    """Empty `STATE` (the plan job was cancelled) after the hold step wrote a publish hold:
    `gate-status end` turns it `failure`. Mutation: drop the `end` call -> no read, no POST."""
    _write_cells(tmp_path, "a")
    statuses = _lines(_gate("pending", RUN_ID, PUBLISH_HOLD))
    codes, calls, _, _ = _run(
        tmp_path, statuses=statuses, steps=(HOLD, GATE), state="", plan_result="cancelled"
    )
    assert (codes, calls) == (
        [0, 0],
        [
            *ONE_CELL_RUN[:5],
            USER_READ,
            STATUSES_LIST,
            _status_post("failure", CANCELLED_END),
        ],
    )


@bash_only
def test_a_cancelled_re_run_ends_an_earlier_attempts_publish_hold(tmp_path):
    """This attempt wrote no publish hold (`held` unset), but an earlier attempt of the run did,
    and it is the newest gate: `end` turns it `failure`. Mutation: call `end` only when `held`
    is `true` -> no read, no POST."""
    statuses = _lines(_gate("pending", RUN_ID, PUBLISH_HOLD))
    codes, calls, _, _ = _run(
        tmp_path, statuses=statuses, steps=(GATE,), state="", plan_result="cancelled"
    )
    assert (codes, calls) == (
        [0],
        [USER_READ, STATUSES_LIST, _status_post("failure", CANCELLED_END)],
    )


@bash_only
def test_a_cancelled_plan_job_with_no_publish_hold_writes_nothing(tmp_path):
    """The newest gate is an older run's final `pending`, not this run's publish hold: `end`
    reads it and writes nothing. Mutation: `post ... failure` in place of `end` -> a POST."""
    statuses = _lines(_gate("pending", 41, "waiting"))
    codes, calls, _, _ = _run(
        tmp_path, statuses=statuses, steps=(GATE,), state="", plan_result="cancelled"
    )
    assert (codes, calls) == ([0], [USER_READ, STATUSES_LIST])


@bash_only
def test_a_failed_end_fails_the_gate_step(tmp_path):
    """A failed statuses read writes nothing and fails the step, so any publish hold on the head
    stays for `refresh` to refuse. Mutation: `end ... || true` -> the step passes."""
    codes, calls, _, _ = _run(
        tmp_path, statuses_rc=1, steps=(GATE,), state="", plan_result="cancelled"
    )
    assert (codes, calls) == ([1], [USER_READ, STATUSES_LIST])


NEWER_CHECK = (
    "::error::plan run 50, newer than this run (42), published apply checks on this head "
    "(shipmate / apply / dev / stacks/a); this run publishes nothing over them. That run's summary "
    "writes the gate; if it did not finish, re-plan this pull request (comment shipmate "
    "plan or push).\n"
)


@bash_only
@pytest.mark.parametrize("cells", [("a",), ()], ids=["cells", "zero-cells"])
@pytest.mark.parametrize("newest", ["pending", "success"])
def test_a_newer_runs_apply_check_refuses_before_any_write(tmp_path, newest, cells):
    """A newer run published a check but its gate reads `pending` or `success`, no hold. The step
    ends green with the refusal as a notice and sets `superseded`, whatever this run's cell count.
    Mutations: write the publish hold before `pending-checks` -> a hold POST; exit pending-checks'
    refusal 1 (`NEWER_RUN = 1`) -> a hold POST; `superseded pending.err` -> `exit 1` -> `[1]`;
    run `pending-checks` only when `$cells` is non-empty -> the zero-cells cases lose the notice."""
    _write_cells(tmp_path, *cells)
    codes, calls, stderr, _ = _run(
        tmp_path,
        statuses=_lines(_gate(newest, 50)),
        apply_checks=_lines(_record(1, "a", "50")),
        steps=(HOLD,),
    )
    assert (codes, calls, stderr) == (
        [0],
        [PULL_READ, USER_READ, STATUSES_LIST, APPLY_LIST],
        _notice(NEWER_CHECK),
    )
    assert (tmp_path / "github_output").read_text(encoding="utf-8") == "superseded=true\n"


@bash_only
@pytest.mark.parametrize(
    "statuses",
    [
        _lines(_gate("failure", 50)),
        # This run's own hold, written after a failed read, on top of the newer run's.
        _lines(_gate("failure", RUN_ID), _gate("failure", 50), _gate("pending", 41)),
    ],
    ids=["newer-hold", "behind-own-hold"],
)
def test_a_newer_runs_hold_refuses_before_any_write(tmp_path, statuses):
    """The step ends green with the refusal as a notice and sets `superseded`.
    Mutations: read only the newest gate in `newer_hold` -> `behind-own-hold` publishes;
    `[ "$rc" = 4 ]` -> `[ "$rc" = 3 ]` -> both hold (a status POST); `superseded refuse.err` ->
    `exit 1` -> `[1]`."""
    _write_cells(tmp_path, "a")
    codes, calls, stderr, _ = _run(tmp_path, statuses=statuses, steps=(HOLD,))
    assert (codes, calls, stderr) == ([0], [PULL_READ, USER_READ, STATUSES_LIST], _notice(REFUSED))
    assert (tmp_path / "github_output").read_text(encoding="utf-8") == "superseded=true\n"


def _notice(error):
    assert error.startswith("::error::")
    return "::notice::" + error.removeprefix("::error::")


NOT_SUPERSEDED = "${{ steps.hold.outputs.superseded != 'true' }}"
NOT_MOVED = (
    "${{ steps.hold.outputs.superseded != 'true' && steps.upsert.outputs.result != 'moved' && "
    "steps.upsert.outputs.result != 'retargeted' && "
    "steps.upsert.outputs.result != 'closed' }}"
)
#: Every step after the hold, by name (or `uses` for the unnamed one), to its whole `if:`.
LATER_STEP_IFS = {
    "Mirror this run's per-cell plan checks onto the head": (
        "${{ inputs.on-demand == 'true' && inputs.early != 'true' && "
        "steps.hold.outputs.superseded != 'true' }}"
    ),
    "$/actions/plan-doctor": (
        "${{ steps.hold.outputs.superseded != 'true' && inputs.doctor-warned == '' }}"
    ),
    "Mark cells another pull request holds": (
        "${{ steps.hold.outputs.superseded != 'true' && inputs.planned-cell-names != '' }}"
    ),
    "Build comment + gate state": NOT_SUPERSEDED,
    "Decide gate state and comment mode": NOT_SUPERSEDED,
    ENDED: "${{ steps.hold.outputs.superseded != 'true' && inputs.early == 'true' }}",
    STOPPED: (
        "${{ always() && inputs.early == 'true' && steps.hold.outputs.superseded != 'true' && "
        "steps.ended.outcome != 'success' }}"
    ),
    UPSERT: NOT_SUPERSEDED,
    CREATE: NOT_MOVED,
    GATE: NOT_MOVED,
    "Decide whether to re-run the superseded autoplan": (
        "${{ inputs.on-demand == 'true' && inputs.plan-result == 'success' && "
        "steps.hold.outputs.superseded != 'true' && steps.upsert.outputs.result != 'moved' && "
        "steps.upsert.outputs.result != 'retargeted' && "
        "steps.upsert.outputs.result != 'closed' }}"
    ),
    "Mint the autoplan re-run token": "${{ steps.rerundecide.outputs.run != '' }}",
    "Re-run the superseded autoplan's failed jobs": "${{ steps.rerundecide.outputs.run != '' }}",
    "Check whether the live head needs a plan": (
        "${{ steps.hold.outputs.moved == 'true' || steps.upsert.outputs.result == 'moved' }}"
    ),
    "Mint the plan dispatch token": "${{ steps.livehead.outputs.live != '' }}",
    "Dispatch a plan of the live head": "${{ steps.livehead.outputs.live != '' }}",
    "Decide whether to dispatch an auto apply": NOT_MOVED,
    "Dispatch an auto apply": "${{ steps.autodecide.outputs.envs != '' }}",
    "Decide the plan run check's conclusion": "${{ always() }}",
}


def test_a_superseded_run_skips_every_later_step():
    """The hold step's `exit 0` does not end the composite, so each later step reads `superseded`
    itself and a superseded run writes nothing.
    Mutations: drop the guard from Mirror, Upsert, `Create apply checks` or
    `Create/refresh gate` -> red each; `&&` -> `||` in `Create apply checks`' or
    `Create/refresh gate`'s `if:`; drop the `moved` clause from either; drop the `retargeted` or
    `closed` clause from any of the four publish-path steps; add
    `|| steps.upsert.outputs.result == 'retargeted'` to the live-head check's -> red each."""
    steps = action_steps("summary")
    later = steps[steps.index(step_by("summary", id="hold")) + 1 :]
    assert {s.get("name") or s["uses"]: s.get("if") for s in later} == LATER_STEP_IFS


SUPERSEDED_FUNCTION = [
    "superseded() {",
    "sed 's/^::error::/::notice::/' \"$1\" >&2",
    'echo "superseded=true" >> "$GITHUB_OUTPUT"',
    "exit 0",
    "}",
]


def test_the_hold_step_ends_a_superseded_run_green():
    """Mutations: `if [ "$rc" = 4 ]; then exit 1; fi` back -> red; drop `exit 0` from
    `superseded` -> red."""
    lines = run_lines(step_by("summary", name=HOLD))
    start = lines.index(SUPERSEDED_FUNCTION[0])
    assert lines[start : start + len(SUPERSEDED_FUNCTION)] == SUPERSEDED_FUNCTION
    assert [ln for ln in lines if ln.startswith('if [ "$rc" = ')] == [
        'if [ "$rc" = 4 ]; then superseded refuse.err; fi',
        'if [ "$rc" = 3 ]; then superseded pending.err; fi',
    ]


@bash_only
def test_a_pending_checks_failure_with_cells_holds(tmp_path):
    """Any pending-checks failure but the newer-run refusal holds: here a cell missing its
    `changed`. Mutation: exit before the hold on every non-zero exit (`[ "$rc" = 3 ]` ->
    `[ "$rc" != 0 ]`) -> no POST, and an earlier green stands over the unpublished cells; pass
    that hold the publish text -> red."""
    d = tmp_path / "cells" / "cell-summary.dev.stacks-a"
    d.mkdir(parents=True)
    cell = {"stack": "stacks/a", "environment": "dev"}
    (d / "cell.json").write_text(json.dumps(cell), encoding="utf-8")
    codes, calls, _, _ = _run(tmp_path)
    assert (codes, calls) == ([1], [PULL_READ, USER_READ, STATUSES_LIST, APPLY_LIST, HOLD_POST])


@bash_only
def test_a_failed_statuses_read_holds(tmp_path):
    """Mutations: delete the `hold` call in the `rc != 0` branch after `refuse-newer` -> no
    POST; pass that hold the publish text -> red."""
    _write_cells(tmp_path, "a")
    codes, calls, _, _ = _run(tmp_path, statuses_rc=1)
    assert (codes, calls) == ([1], [PULL_READ, USER_READ, STATUSES_LIST, HOLD_POST])


@bash_only
@pytest.mark.parametrize("status_post_rc", [0, 1], ids=["held", "hold-failed"])
@pytest.mark.parametrize("slugs", [("a",), ()], ids=["cells", "no-cells"])
def test_a_failed_check_listing_holds(tmp_path, slugs, status_post_rc):
    """No cell summary is no proof of no work: a failed download leaves `cells/` empty over
    planned cells. The annotation prints before the hold, so a failed hold write still leaves it.
    Mutations: replace the failed listing's `hold; exit 1` with `true` -> no POST in either case;
    restore the `[ -n "$cells" ]` condition on it -> `no-cells` posts nothing; pass that hold the
    publish text -> red; delete the `::error::` line, or move it after the `hold` -> its absence
    on stdout reddens, `hold-failed` for the move."""
    _write_cells(tmp_path, *slugs)
    codes, calls, _, stdout = _run(tmp_path, apply_rc=1, status_post_rc=status_post_rc)
    assert (codes, calls) == ([1], [PULL_READ, USER_READ, STATUSES_LIST, APPLY_LIST, HOLD_POST])
    assert stdout == f"{LISTING_FAILED}\n"


@bash_only
@pytest.mark.parametrize(
    ("checks", "total", "reads"),
    [
        pytest.param(_lines(_record(1, "a", "41", status="queued")), 2, 3, id="short"),
        pytest.param(_lines(json.dumps({"id": 1})), None, 1, id="malformed-row"),
    ],
)
def test_an_incomplete_check_listing_holds(tmp_path, checks, total, reads):
    """A check the listing leaves out can be an earlier plan's open one, which the final gate would
    then green over. Mutation: list with `gate-status checks` -> no hold, red."""
    codes, calls, _, stdout = _run(tmp_path, apply_checks=checks, apply_total=total)
    listed = [APPLY_LIST] * reads
    assert (codes, calls) == ([1], [PULL_READ, USER_READ, STATUSES_LIST, *listed, HOLD_POST])
    assert stdout == f"{LISTING_FAILED}\n"


@bash_only
def test_a_pending_checks_failure_without_cells_holds(tmp_path):
    """`pending-checks` fails with no cell summary downloaded.
    Mutations: guard that hold with `[ -n "$cells" ]` -> no POST; pass that hold the publish
    text -> red."""
    codes, calls, _, _ = _run(tmp_path, pending_rc=1)
    assert (codes, calls) == ([1], [PULL_READ, USER_READ, STATUSES_LIST, APPLY_LIST, HOLD_POST])


@bash_only
def test_a_malformed_head_fails_the_hold_step_before_any_call(tmp_path):
    """The later steps run only after this one, so it is the head check for all of them. Both
    `refuse-newer` and the `hold` its failure calls refuse the head, so two `::error::` lines.
    Mutation: skip `validate_head_sha` in `gate-status`'s `main` -> the stub records a statuses
    call."""
    _write_cells(tmp_path, "a")
    codes, calls, stderr, _ = _run(tmp_path, head="A" * 40)
    refusal = f"::error::head SHA must be a 40-char lowercase hex SHA (got: {'A' * 40!r})\n"
    assert (codes, calls, stderr) == ([1], [], refusal * 2)


NEWER_HEAD = "b" * 40
MOVED_NOTICE = (
    f"::notice::pull request #7 has moved past {HEAD_SHA}; this run writes no comment, apply "
    "check or gate on it\n"
)


@bash_only
def test_a_moved_head_writes_nothing(tmp_path):
    """A newer run's hold is also on the head: the run still ends green and reads nothing past
    the pull request. Mutation: drop the `moved` call -> the statuses read follows and `moved=true`
    is missing."""
    _write_cells(tmp_path, "a")
    codes, calls, _, stdout = _run(
        tmp_path, pull_head=NEWER_HEAD, statuses=_lines(_gate("failure", 50)), steps=(HOLD,)
    )
    assert (codes, calls, stdout) == ([0], [PULL_READ], MOVED_NOTICE)
    output = (tmp_path / "github_output").read_text(encoding="utf-8")
    assert output == "superseded=true\nmoved=true\n"


#: Today's whole call sequence of a one-cell run, after the one pull request read.
ONE_CELL_RUN = [
    PULL_READ,
    USER_READ,
    STATUSES_LIST,
    APPLY_LIST,
    PUBLISH_HOLD_POST,
    USER_READ,
    STATUSES_LIST,
    _check_post("a", 1),
    USER_READ,
    STATUSES_LIST,
    _status_post("pending", "waiting"),
]


@bash_only
def test_an_unmoved_head_adds_one_read_and_no_write(tmp_path):
    """Mutations: run `moved` twice -> two reads; drop the `moved` call -> no read."""
    _write_cells(tmp_path, "a")
    codes, calls, _, stdout = _run(tmp_path, steps=(HOLD, CREATE, GATE))
    assert (codes, calls, stdout) == ([0, 0, 0], ONE_CELL_RUN, "")
    assert (tmp_path / "github_output").read_text(encoding="utf-8") == "held=true\n"


@bash_only
def test_a_failed_head_read_publishes_as_before(tmp_path):
    """Mutations: treat a failed read as moved (the moved branch's outputs and `exit 0` in the
    failure branch) -> no statuses read, no hold, no check; drop the warning -> no stdout."""
    _write_cells(tmp_path, "a")
    codes, calls, _, stdout = _run(tmp_path, pull_rc=1, steps=(HOLD, CREATE, GATE))
    assert (codes, calls) == ([0, 0, 0], ONE_CELL_RUN)
    assert stdout == (
        "::warning::could not read the head of pull request #7 (command failed (1): gh api "
        f"repos/acme/demo/pulls/7); this run publishes on {HEAD_SHA}\n"
    )


#: Two retries of the pull request read, as `_shipmate.note_retry` prints them.
RETRY_NOTICES = (
    "::notice::command failed (1): gh api repos/acme/demo/pulls/7%0Agh: HTTP 502\n"
    "::notice::command failed (1): gh api repos/acme/demo/pulls/7%0Agh: HTTP 503\n"
)
PULL_FAILED = "command failed (1): gh api repos/acme/demo/pulls/7 | gh: HTTP 503"


@bash_only
def test_a_retried_failed_head_read_warns_on_its_last_line(tmp_path):
    """The retry notices pass through unchanged and only the script's last line enters the
    warning. Mutations: `$(tail -n 1 moved.err)` -> `$(cat moved.err)` -> the warning holds every
    line; move `cat moved.err >&2` after the `fi` -> the notices print twice."""
    _write_cells(tmp_path, "a")
    codes, calls, stderr, stdout = _run(
        tmp_path, steps=(HOLD,), moved=(1, RETRY_NOTICES + PULL_FAILED, "")
    )
    assert (codes, calls, stderr) == ([0], ONE_CELL_RUN[1:5], RETRY_NOTICES)
    assert stdout == (
        f"::warning::could not read the head of pull request #7 ({PULL_FAILED}); "
        f"this run publishes on {HEAD_SHA}\n"
    )


@bash_only
def test_a_recovered_head_read_passes_its_retry_notices_through(tmp_path):
    """Mutation: drop `cat moved.err >&2` -> no stderr."""
    _write_cells(tmp_path, "a")
    codes, calls, stderr, stdout = _run(
        tmp_path, steps=(HOLD,), moved=(0, RETRY_NOTICES.rstrip("\n"), "")
    )
    assert (codes, calls, stderr, stdout) == ([0], ONE_CELL_RUN[1:5], RETRY_NOTICES, "")


@bash_only
def test_a_recovered_read_of_a_moved_head_passes_its_retry_notices_through(tmp_path):
    """Mutation: move `cat moved.err >&2` after the `fi` -> the moved branch's `exit 0` skips
    it and stderr is empty."""
    _write_cells(tmp_path, "a")
    codes, calls, stderr, stdout = _run(
        tmp_path, steps=(HOLD,), moved=(0, RETRY_NOTICES.rstrip("\n"), NEWER_HEAD)
    )
    assert (codes, calls, stderr, stdout) == ([0], [], RETRY_NOTICES, MOVED_NOTICE)
    output = (tmp_path / "github_output").read_text(encoding="utf-8")
    assert output == "superseded=true\nmoved=true\n"


_ONE_BEHIND = json.dumps(
    {
        "base": "main",
        "tip": "c" * 40,
        "since": "d" * 40,
        "commits": {},
        "cells": [
            {"stack": "stacks/a", "environment": "dev", "cause": "conflict", "shas": [], "more": 0}
        ],
    }
)


@bash_only
def test_a_run_of_only_behind_cells_writes_the_publish_hold(tmp_path):
    """No cell summary, one behind cell: its queued check is in `bodies.jsonl`, so the hold step
    writes the publish hold before `Create apply checks` publishes it, and a job dying between
    the two leaves a hold rather than an older green, and sets `held`. Mutation: restore the
    `cell.json`-only condition -- no publish hold, red."""
    codes, calls, _, _ = _run(
        tmp_path, steps=(HOLD,), plan_result="skipped", planned_cells="0", behind=_ONE_BEHIND
    )
    assert codes == [0]
    assert calls == [PULL_READ, USER_READ, STATUSES_LIST, APPLY_LIST, PUBLISH_HOLD_POST]
    assert (tmp_path / "github_output").read_text(encoding="utf-8") == "held=true\n"


_BEHIND_POST = [
    "api",
    "repos/acme/demo/check-runs",
    "--input",
    "-",
    *API_VERSION_ARGS,
    json.dumps(
        {
            "name": "shipmate / apply / dev / stacks/a",
            "head_sha": HEAD_SHA,
            "status": "queued",
            "external_id": (
                '{"plan_run":"42","pr":"7","base":"0d6e4079","cells":1,"action":"synchronize",'
                '"behind":true}'
            ),
            "output": {
                "title": "Behind main: update the branch",
                "summary": "⏪ stacks/a / dev is behind main: the branch conflicts with main. "
                "Update the branch from main.\n\nThis cell is not planned until the branch is "
                "updated from main.",
            },
        }
    ),
]


@bash_only
@pytest.mark.parametrize(
    ("detect_result", "published"),
    [("failure", []), ("success", [USER_READ, STATUSES_LIST, _BEHIND_POST])],
)
def test_a_behind_cell_after_a_failed_detect_keeps_the_publish_hold(
    tmp_path, detect_result, published
):
    """After a failed detect, `pending-checks` withholds the behind cell's check (exit 5) and the
    hold step still writes the publish hold: `gate-hold` turns it `failure` if `summary` stops
    before its final gate write, so no earlier green stands. Mutations: drop the detect check in
    `evidence_gap` -- `failure` posts the check, red; read exit 5 as success without adding it to
    the publish-hold condition -- `failure` writes no publish hold, red; drop
    `SHIPMATE_DETECT_RESULT` from the hold step -- `pending-checks` refuses and `failure` holds,
    red."""
    codes, calls, _, _ = _run(
        tmp_path,
        plan_result="skipped",
        planned_cells="0",
        behind=_ONE_BEHIND,
        detect_result=detect_result,
    )
    assert codes == [0, 0]
    assert calls == [PULL_READ, USER_READ, STATUSES_LIST, APPLY_LIST, PUBLISH_HOLD_POST, *published]
    assert _outputs(tmp_path) == {"held": "true"}


@bash_only
def test_an_empty_detect_result_holds_failure_and_publishes_nothing(tmp_path):
    """A changed cell summary with an empty detect result: `pending-checks` refuses, so the hold
    step writes the `failure` hold and exits 1, before any check, publish hold or gate post.
    Mutation: read an empty value as `success` (`or "success"`) -- the publish hold, the check
    POST and the gate post, red."""
    _write_cells(tmp_path, "a")
    codes, calls, _, _ = _run(tmp_path, steps=(HOLD, CREATE, GATE), detect_result="")
    assert codes == [1]
    assert calls == [PULL_READ, USER_READ, STATUSES_LIST, APPLY_LIST, HOLD_POST]
    assert _outputs(tmp_path) == {}


@bash_only
def test_a_draft_autoplan_writes_no_publish_hold(tmp_path):
    """A skipped detect with no behind value and no cell summary withholds nothing. Mutation: exit
    `WITHHELD` on every non-success detect -- the publish hold, red."""
    codes, calls, _, _ = _run(
        tmp_path,
        steps=(HOLD,),
        detect_result="skipped",
        behind="",
        plan_result="skipped",
        planned_cells="",
    )
    assert codes == [0]
    assert calls == [PULL_READ, USER_READ, STATUSES_LIST, APPLY_LIST]
    assert _outputs(tmp_path) == {}


@bash_only
def test_a_rerun_that_finds_a_cell_behind_replaces_this_runs_earlier_check(tmp_path):
    """Attempt 1 of run 42 published a plan check for `stacks/a` that an apply completed; a
    re-run attempt finds the cell behind and downloads no cell summary. Its behind check is
    published over the completed one and the gate stays pending, never refreshed green over the
    older check.

    Mutation: skip a behind cell whenever this run published its name (`not in done`) -- no
    behind check, red."""
    codes, calls, _, _ = _run(
        tmp_path,
        steps=(HOLD, CREATE, GATE),
        plan_result="skipped",
        planned_cells="0",
        apply_checks=_lines(_record(1, "a", RUN_ID, status="completed")),
        refresh_checks=_lines(_record(1, "a", RUN_ID, status="completed")),
        behind=_ONE_BEHIND,
        gate_behind="1",
    )
    assert codes == [0, 0, 0]
    assert calls == [
        PULL_READ,
        USER_READ,
        STATUSES_LIST,
        APPLY_LIST,
        PUBLISH_HOLD_POST,
        USER_READ,
        STATUSES_LIST,
        _BEHIND_POST,
        USER_READ,
        STATUSES_LIST,
        _status_post("pending", "waiting"),
    ]


@bash_only
def test_the_gate_is_not_refreshed_over_a_behind_cell(tmp_path):
    """A re-run that publishes nothing (its behind check is already on the head) still writes
    the gate pending, and does not refresh it from a listing whose checks read done.

    Mutation: drop `[ "$BEHIND" = "0" ]` from the refresh condition -- the refresh lists the
    checks, red."""
    _write_bodies(tmp_path, "")
    done = _lines(_record(1, "a", RUN_ID, status="completed"))
    codes, calls, _, _ = _run(tmp_path, steps=(GATE,), refresh_checks=done, gate_behind="1")
    assert (codes, calls) == ([0], [USER_READ, STATUSES_LIST, _status_post("pending", "waiting")])


@bash_only
def test_the_final_gate_write_precedes_the_refresh(tmp_path):
    """A pending gate with nothing queued: the pending write precedes the refresh's listing, so
    it replaces this run's publish hold, a `retarget` job's included, before the refresh reads
    the apply checks. Mutation: swap the `post` and `refresh` lines -- the refresh's listing
    comes first, red."""
    _write_bodies(tmp_path, "")
    codes, calls, _, _ = _run(tmp_path, steps=(GATE,))
    assert (codes, calls) == (
        [0],
        [
            USER_READ,
            STATUSES_LIST,
            _status_post("pending", "waiting"),
            [
                "api",
                (
                    f"repos/acme/demo/commits/{HEAD_SHA}/check-runs"
                    f"?filter=all&app_id={APP_ID}&per_page=100&page=1"
                ),
                *API_VERSION_ARGS,
            ],
        ],
    )


def test_the_gate_step_reads_the_behind_count():
    """The refresh runs only on a `0` count, so a step that stops passing it never greens a
    head. Mutation: drop the `BEHIND` line -- red."""
    assert step_by("summary", name=GATE)["env"] == {
        "GH_TOKEN": "${{ steps.token.outputs.token }}",
        "HEAD_SHA": "${{ inputs.head-sha }}",
        "STATE": "${{ steps.gate.outputs.state }}",
        "DESCRIPTION": "${{ steps.gate.outputs.description }}",
        "MODE": "${{ steps.gate.outputs.comment_mode }}",
        "BEHIND": "${{ steps.gate.outputs.behind }}",
        "PLAN_RESULT": "${{ inputs.plan-result }}",
        "SHIPMATE_APP_ID": "${{ inputs.app-id }}",
        "SHIPMATE_APP_SLUG": "${{ steps.token.outputs.app-slug }}",
    }


class _Context(dict):
    """An `evaluate` context in which a step output nobody wrote reads empty, as on a runner."""

    def __contains__(self, key):
        return super().__contains__(key) or key.startswith("steps.")

    def __missing__(self, key):
        if key.startswith("steps."):
            return ""
        raise KeyError(key)


def _writes(calls):
    """The writes among `calls`, in order: a gate as (state, description), an apply check as
    (name, status), a comment as its file."""
    out = []
    for argv in calls:
        if argv[1].startswith("repos/acme/demo/statuses/"):
            fields = dict(a.split("=", 1) for a in argv if "=" in a)
            out.append((fields["state"], fields["description"]))
        elif argv[1] == "repos/acme/demo/check-runs":
            body = json.loads(argv[-1])
            out.append((body["name"], body["status"]))
        elif argv[1] == "repos/acme/demo/issues/7/comments":
            out.append(argv[3].removeprefix("body=@"))
    return out


def _write_summary(directory, env, slug, changed, plan):
    """One cell summary, as a download leaves it in `directory`."""
    directory.mkdir(parents=True)
    cell = {"stack": f"stacks/{slug}", "environment": env, "changed": changed}
    (directory / "cell.json").write_text(json.dumps(cell), encoding="utf-8")
    (directory / "plan.txt").write_text(plan, encoding="utf-8")


def _jobs_page(names, conclusion):
    """The jobs listing of a run whose planned cells, the JSON `names`, all ended `conclusion`;
    no job when `names` does not read."""
    jobs = [
        {
            "name": f"shipmate / plan / {c['environment']} / {c['stack']}",
            "status": "completed",
            "conclusion": conclusion,
            "run_attempt": 1,
        }
        for c in json_or_none(names) or []
    ]
    return json.dumps({"total_count": len(jobs), "jobs": jobs})


#: The steps `_act` runs for real. Every other step the action reaches ends `success`, with the
#: outputs `_act` gives the mint and the doctor step.
_REAL_STEPS = {HOLD, BUILD, DECIDE, ENDED, STOPPED, UPSERT, CREATE, GATE, AUTO}


def _act(
    tmp_path,
    cells,
    names,
    *,
    apply_checks="",
    statuses="",
    job="success",
    doctor=("false", "0"),
    fail=None,
    **inputs,
):
    """`actions/summary` from its first step to its last, in the file's order, each step's `if:` and
    `env:` evaluated from the YAML, and only `always()` steps after a failed one.

    `cells` are the slugs of the downloaded cell summaries, in a directory each, so one can come
    twice; `names` the slugs detect planned. `job` is the conclusion of every planned cell's
    job, `doctor` the doctor step's `warned` and `warnings`, and `fail` names a step that fails
    without running. `inputs`, underscored, override those of a plan of `names` that succeeded.

    Returns `writes`; `calls`, the gh calls; `failed`, the failed step's name or None;
    `outputs`, the action's; `envs`, each step's `env:` by name; `outcomes`, by step name; and
    `log`, what the steps printed."""
    for i, slug in enumerate(cells):
        _write_summary(tmp_path / "cells" / f"cell-summary.{i}", "dev", slug, True, "plan\n")
    planned = [{"environment": "dev", "stack": f"stacks/{s}"} for s in names]
    given = {
        "pr_number": "7",
        "head_sha": HEAD_SHA,
        "base_ref": "main",
        "app_id": APP_ID,
        "detect_result": "success",
        "plan_result": "success",
        "planned_cells": str(len(planned)),
        "planned_cell_names": json.dumps(planned),
        "behind": '{"base":"main","tip":"","since":"","commits":{},"cells":[]}',
        **inputs,
    }
    faked = {
        "token": {"token": "x", "app-slug": "shipmate-test"},
        "doctor": dict(zip(("warned", "warnings"), doctor, strict=True)),
    }
    given_names = given["planned_cell_names"]
    ctx = _Context({"github.event.repository.default_branch": "main"})
    for name, decl in action_yaml("summary")["inputs"].items():
        ctx[f"inputs.{name}"] = given.pop(name.replace("-", "_"), decl.get("default", ""))
    assert given == {}, "an input the action does not declare"
    bin_dir, calls = tmp_path / "bin", tmp_path / "calls"
    bin_dir.mkdir()
    write_python3_shim(bin_dir)
    write_stub(bin_dir, "gh", GH_STUB)
    payload = tmp_path / "event.json"
    payload.write_text(json.dumps({"action": "synchronize"}), encoding="utf-8")
    host = {k: v for k, v in os.environ.items() if not k.startswith("SHIPMATE_")} | {
        "PATH": f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}",
        "PYTHON3_SHIM_NO_SLEEP": "1",
        "GITHUB_EVENT_NAME": "pull_request_target",
        "GITHUB_EVENT_PATH": str(payload),
        "GITHUB_REPOSITORY": "acme/demo",
        "GITHUB_SERVER_URL": "https://github.com",
        "GITHUB_RUN_ID": RUN_ID,
        "GITHUB_RUN_NUMBER": "9",
        "GITHUB_RUN_ATTEMPT": "1",
        "GITHUB_ACTION_PATH": str(ACTIONS / "summary"),
        "CALLS": str(calls),
        "COUNT": str(tmp_path / "count"),
        "FAKE_SHA": HEAD_SHA,
        "FAKE_PULL_HEAD": HEAD_SHA,
        "FAKE_PULL_RC": "0",
        "FAKE_STATUSES_JQ": STATUSES_JQ,
        "FAKE_REFRESH_JQ": REFRESH_CHECKS_JQ,
        "FAKE_STATUSES": statuses,
        "FAKE_STATUSES_RC": "0",
        "FAKE_APPLY_CHECKS": _page(apply_checks),
        "FAKE_APPLY_RC": "0",
        "FAKE_REFRESH_CHECKS": apply_checks,
        "FAKE_STATUS_POST_RC": "0",
        "FAKE_FAIL_CHECK": "0",
        "FAKE_COMMENTS_RC": "0",
        "FAKE_JOBS": _jobs_page(given_names, job),
    }
    run = types.SimpleNamespace(failed=None, envs={}, outcomes={}, log="")
    for i, step in enumerate(action_steps("summary")):
        name, step_id = step.get("name") or step["uses"], step.get("id") or f"unnamed-{i}"
        condition = step.get("if", "${{ true }}")
        if (run.failed and "always()" not in condition) or not evaluate(condition, ctx):
            outcome, outputs = "skipped", {}
        elif name == fail:
            outcome, outputs = "failure", {}
        elif name not in _REAL_STEPS:
            outcome, outputs = "success", faked.get(step_id, {})
        else:
            env = {k: evaluate(v, ctx) if "${{" in v else v for k, v in step.get("env", {}).items()}
            run.envs[name] = env
            output = tmp_path / f"output-{step_id}"
            output.write_text("", encoding="utf-8")
            # The stub names the App's listing by the App id, which not every step's `env:` holds.
            app = {"SHIPMATE_APP_ID": APP_ID} if "SHIPMATE_APP_ID" not in env else {}
            proc = run_step(
                tmp_path, step["run"], {**host, **app, **env, "GITHUB_OUTPUT": str(output)}
            )
            run.log += proc.stdout + proc.stderr
            outcome = "failure" if proc.returncode else "success"
            outputs = github_outputs(output)
        if outcome == "failure":
            run.failed = run.failed or name
        run.outcomes[name] = ctx[f"steps.{step_id}.outcome"] = outcome
        ctx.update({f"steps.{step_id}.outputs.{key}": value for key, value in outputs.items()})
    run.outputs = {
        name: evaluate(decl["value"], ctx)
        for name, decl in action_yaml("summary")["outputs"].items()
    }
    run.calls = read_calls(calls)
    run.writes = _writes(run.calls)
    return run


def _run_action(tmp_path, cells, names, **kwargs):
    """The writes of an `_act` run in which every step passes."""
    run = _act(tmp_path, cells, names, **kwargs)
    assert run.failed is None, f"{run.failed}: {run.log}"
    return run.writes


_HOLDS = ("pending", PUBLISH_HOLD)
_WAITING = (
    "pending",
    "one or more stacks are waiting to be applied; merge is blocked until applies complete",
)
RUN_PAGE = "https://github.com/acme/demo/actions/runs/42"
_BEHIND_GATE = ("pending", "1 cell(s) behind main; update the branch from main")


def _queued(slug):
    return (f"shipmate / apply / dev / stacks/{slug}", "queued")


_B_MISSING = "shipmate / plan / dev / stacks/b has no plan summary; fix its plan or re-plan"
_CELL_MISSING = (
    "re-plan this pull request (comment shipmate plan or push): a planned cell has no plan summary"
)
#: A slug whose cell's text under a failed plan job is one character over the statuses API's 140.
_LONG = "s" * 65


@bash_only
@pytest.mark.parametrize("absent", ["b", _LONG], ids=["short", "long"])
def test_one_cells_summary_twice_does_not_stand_for_another_cells(tmp_path, absent):
    """Two cells planned and two summaries read, both of `stacks/a`: the gate is `failure`, the
    held comment names the cell with none and no apply check is published.

    Mutations: drop `missing` from `pending-checks`' `evidence_gap` call, or
    `SHIPMATE_PLANNED_CELLS_NAMES` from the hold step -- both checks are published, red; drop
    `missing` from `gate-state.decide`'s call -- the gate is pending over comment.md, red; return
    `_missing_description` for a right count -- both red, `long` with no hold."""
    assert _run_action(tmp_path, ["a", "a"], ["a", absent]) == [
        _HOLDS,
        "held.md",
        ("failure", _CELL_MISSING),
    ]
    assert (tmp_path / "held.md").read_text(encoding="utf-8") == (
        "<!-- shipmate:summary -->\n### shipmate plan\n\n"
        f"🔴 the gate is held at [aaaaaaa](https://github.com/acme/demo/commit/{HEAD_SHA}) in "
        f"[run #9]({RUN_PAGE})\n\n"
        f"```\n{_CELL_MISSING}\n```\n\n"
        f'🔴 stacks/{absent} (dev): no plan summary read <a href="{RUN_PAGE}">plan</a>\n\n'
        "Comment `shipmate help` for the available commands."
    )


@bash_only
def test_a_re_run_publishes_the_cell_its_earlier_attempt_did_not(tmp_path):
    """Attempt 1 published `stacks/a` and stopped; both summaries are here, so no cell is
    missing and `stacks/b` gets its check. Mutation: compare the planned names with the cells
    this run has not published (`todo`) -- `stacks/a` reads as missing, nothing published, red."""
    published = _lines(_record(1, "a", RUN_ID))
    assert _run_action(tmp_path, ["a", "b"], ["a", "b"], apply_checks=published) == [
        _HOLDS,
        "comment.md",
        _queued("b"),
        _WAITING,
    ]


@bash_only
@pytest.mark.parametrize(
    ("cells", "names", "inputs", "writes"),
    [
        (
            ["a", "b"],
            ["a", "b"],
            {},
            [_HOLDS, "comment.md", _queued("a"), _queued("b"), _WAITING],
        ),
        (
            ["b"],
            ["b"],
            {"behind": _ONE_BEHIND},
            [_HOLDS, "comment.md", _queued("b"), _queued("a"), _BEHIND_GATE],
        ),
        (
            [],
            [],
            {"behind": _ONE_BEHIND, "plan_result": "skipped"},
            [_HOLDS, "comment.md", _queued("a"), _BEHIND_GATE],
        ),
        (
            ["a"],
            ["a", "b"],
            {"plan_result": "failure"},
            [_HOLDS, "held.md", ("failure", _B_MISSING)],
        ),
        (
            [],
            ["b"],
            {"behind": _ONE_BEHIND, "plan_result": "skipped", "detect_result": "failure"},
            [
                _HOLDS,
                "held.md",
                (
                    "failure",
                    (
                        "change detection did not succeed (failure); fix the shipmate / plan / "
                        "detect job before merging"
                    ),
                ),
            ],
        ),
        (
            [],
            [],
            {
                "behind": "",
                "plan_result": "skipped",
                "detect_result": "skipped",
                "is_draft": "true",
                "planned_cells": "",
                "planned_cell_names": "",
            },
            [
                (
                    "pending",
                    (
                        "the pull request was a draft when this run started, so nothing was "
                        "planned; comment `shipmate plan`, or mark it ready"
                    ),
                )
            ],
        ),
        ([], [], {"plan_result": "skipped"}, [("success", "no pending applies for this PR")]),
        (
            ["a", "a"],
            ["a", "b"],
            {"planned_cell_names": "not json"},
            [_HOLDS, "comment.md", _queued("a"), _queued("a"), _WAITING],
        ),
    ],
    ids=[
        "every-cell",
        "mixed",
        "all-behind",
        "plan-failed",
        "detect-failed",
        "draft",
        "empty",
        "unreadable-names",
    ],
)
def test_the_planned_names_hold_no_other_run(tmp_path, cells, names, inputs, writes):
    """The whole writes of a run whose planned cells each left a summary, or that ends for
    another reason first. A run whose planned names do not read is judged by the count alone.

    Mutations: count a behind cell as planned (`missing` over `names` plus the behind rows) --
    `mixed` and `all-behind` red; return on a gap in `pending-checks` without the `WITHHELD`
    exit -- `detect-failed` red; hold on unreadable names -- `unreadable-names` red."""
    assert _run_action(tmp_path, cells, names, **inputs) == writes


@bash_only
@pytest.mark.parametrize(
    ("early", "post"), [("", HOLD_POST), ("true", PUBLISH_HOLD_POST)], ids=["last", "early"]
)
@pytest.mark.parametrize(
    "failure",
    [{"statuses_rc": 1}, {"apply_rc": 1}, {"pending_rc": 1}],
    ids=["statuses", "check-runs", "pending-checks"],
)
def test_a_failed_read_replaces_an_older_green_gate_in_both_modes(tmp_path, failure, early, post):
    """An older run left the gate green. Started early the cells still run, so the hold is the
    pending publish hold, not a `failure`; the step fails either way.

    Mutations: call `hold` in both modes -- the `early` rows red; call `publishing` in both -- the
    `last` rows red; write nothing when early -- the `early` rows red; drop one `exit 1` -- that
    read's rows red."""
    _write_cells(tmp_path, "a")
    codes, calls, _, _ = _run(
        tmp_path, statuses=_lines(_gate("success", 41)), steps=(HOLD,), early=early, **failure
    )
    posts = [c for c in calls if c[1].startswith("repos/acme/demo/statuses/")]
    assert (codes, posts) == ([1], [post])


@bash_only
@pytest.mark.parametrize(
    ("head", "output"),
    [
        ({"statuses": _lines(_gate("failure", 50))}, "superseded=true\n"),
        ({"apply_checks": _lines(_record(1, "a", "50"))}, "superseded=true\n"),
        ({"pull_head": NEWER_HEAD}, "superseded=true\nmoved=true\n"),
    ],
    ids=["newer-hold", "newer-check", "moved"],
)
def test_an_early_run_that_was_passed_writes_nothing(tmp_path, head, output):
    """A newer run or a moved head ends the step green with no write. Mutation: write the publish
    hold at the top of the step when `SHIPMATE_EARLY` is `true` -- every row red."""
    _write_cells(tmp_path, "a")
    codes, calls, _, _ = _run(tmp_path, steps=(HOLD,), early="true", **head)
    assert (codes, _writes(calls)) == ([0], [])
    assert (tmp_path / "github_output").read_text(encoding="utf-8") == output


_JOBS_READ = [
    "api",
    "-i",
    "repos/acme/demo/actions/runs/42/attempts/1/jobs?per_page=100",
    *API_VERSION_ARGS,
]


@bash_only
def test_an_early_run_publishes_once_the_cells_ended(tmp_path):
    """The wait's read follows the publish hold and precedes every other write. Mutation: drop
    the `ended` step -- no jobs read, red."""
    run = _act(tmp_path, ["a"], ["a"], early="true", auto_envs="[]")
    assert (run.failed, run.outputs["stopped"]) == (None, ""), run.log
    assert run.writes == [_HOLDS, "comment.md", _queued("a"), _WAITING]
    assert run.calls.count(_JOBS_READ) == 1
    assert _writes(run.calls[: run.calls.index(_JOBS_READ)]) == [_HOLDS]


@bash_only
def test_an_early_run_whose_cell_failed_leaves_only_the_publish_hold(tmp_path):
    """The summaries are all here and read as a complete plan; only the job's end refuses.
    Mutation: move the `ended` step behind `Write the plan comment` -- the comment is written,
    red. Mutation: end the `ended` step with `|| true` -- everything is published, red."""
    run = _act(tmp_path, ["a"], ["a"], early="true", job="failure")
    assert (run.failed, run.writes) == (ENDED, [_HOLDS])
    assert run.outputs["stopped"] == "true"


@bash_only
@pytest.mark.parametrize(
    ("inputs", "mode"),
    [
        ({"planned_cells": "2"}, "held"),
        ({"plan_result": "cancelled"}, "hold"),
        ({"detect_result": "skipped", "is_draft": "true"}, "draft"),
    ],
    ids=["held", "hold", "draft"],
)
def test_an_early_run_publishes_no_other_mode(tmp_path, inputs, mode):
    """Every cell's job ended `success`, so only the comment mode stops the run. Mutation: drop
    the mode check -- every row publishes, red."""
    run = _act(tmp_path, ["a"], ["a"], early="true", **inputs)
    assert run.envs[ENDED]["MODE"] == mode
    assert (run.failed, run.writes, run.outputs["stopped"]) == (ENDED, [_HOLDS], "true")
    assert _JOBS_READ not in run.calls


@bash_only
@pytest.mark.parametrize(
    ("mode", "code", "reads"),
    [("post", 0, 1), ("nothing-changed", 0, 1), ("held", 1, 0), ("", 1, 0)],
    ids=["post", "nothing-changed", "held", "empty"],
)
def test_the_wait_starts_only_for_a_mode_that_publishes(tmp_path, mode, code, reads):
    """Mutations: refuse `held`, `hold` and `draft` by name -- `empty` red; admit `post` alone --
    `nothing-changed` red."""
    bin_dir, calls = tmp_path / "bin", tmp_path / "calls"
    bin_dir.mkdir()
    write_python3_shim(bin_dir)
    write_stub(bin_dir, "gh", GH_STUB)
    planned = '[{"environment": "dev", "stack": "stacks/a"}]'
    env = {
        **os.environ,
        "PATH": f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}",
        "PYTHON3_SHIM_NO_SLEEP": "1",
        "GITHUB_ACTION_PATH": str(ACTIONS / "summary"),
        "GITHUB_REPOSITORY": "acme/demo",
        "GITHUB_RUN_ID": RUN_ID,
        "CALLS": str(calls),
        "FAKE_JOBS": _jobs_page(planned, "success"),
        "GH_TOKEN": "x",
        "SHIPMATE_CELLS": planned,
        "MODE": mode,
    }
    proc = run_step(tmp_path, step_by("summary", name=ENDED)["run"], env)
    assert (proc.returncode, read_calls(calls)) == (code, [_JOBS_READ] * reads), proc.stderr


@pytest.mark.parametrize("step_id", ["hold", "gate", "ended"])
def test_a_step_the_publication_depends_on_stops_the_run_when_it_fails(step_id):
    """`_act` ends the run at a failed step and does not read `continue-on-error`, which would let
    a runner go on to publish. Mutation: add `continue-on-error: true` to the step -- its row
    red."""
    assert "continue-on-error" not in step_by("summary", id=step_id)


def test_the_wait_reads_the_planned_cells_and_the_comment_mode():
    """Mutation: bind `SHIPMATE_CELLS` to `inputs.planned-cells`, the count -- red."""
    assert step_by("summary", id="ended")["env"] == {
        "GH_TOKEN": "${{ steps.token.outputs.token }}",
        "SHIPMATE_CELLS": "${{ inputs.planned-cell-names }}",
        "MODE": "${{ steps.gate.outputs.comment_mode }}",
    }


@bash_only
def test_a_run_not_started_early_waits_for_nothing(tmp_path):
    """The cell jobs read as failed, which a wait would stop on. Mutations: drop
    `inputs.early == 'true'` from the `ended` step's `if:` -- red; from the `stopped` step's --
    `stopped` is `true`, red."""
    run = _act(tmp_path, ["a"], ["a"], job="failure", auto_envs="[]")
    assert (run.failed, run.outputs["stopped"]) == (None, ""), run.log
    assert run.writes == [_HOLDS, "comment.md", _queued("a"), _WAITING]
    assert _JOBS_READ not in run.calls


@bash_only
@pytest.mark.parametrize(
    ("step", "stopped"),
    [
        (MINT, "true"),
        (HOLD, "true"),
        (BUILD, "true"),
        (DECIDE, "true"),
        (ENDED, "true"),
        (UPSERT, ""),
        (CREATE, ""),
        (GATE, ""),
    ],
)
def test_stopped_says_that_nothing_after_the_wait_ran(tmp_path, step, stopped):
    """`true` lets the `summary` job start the auto apply this run did not reach; empty when the
    run may have reached it. Mutations: write it for any failed step, at the action's end -- the
    last three rows red; test `steps.ended.outcome == 'failure'` -- the first four red; drop
    `always()` -- the first five red."""
    run = _act(tmp_path, ["a"], ["a"], early="true", fail=step)
    assert (run.failed, run.outputs["stopped"]) == (step, stopped)


@bash_only
def test_a_superseded_early_run_did_not_stop(tmp_path):
    """It ended well with nothing to publish, and starts no wait. Mutation: drop the `superseded`
    clause from the `stopped` step -- red."""
    newer = _lines(_gate("failure", 50))
    run = _act(tmp_path, ["a"], ["a"], early="true", statuses=newer)
    assert (run.failed, run.writes, run.outputs["stopped"]) == (None, [], "")
    assert run.outcomes[ENDED] == "skipped"


@bash_only
@pytest.mark.parametrize(
    ("warned", "warnings", "line"),
    [
        ("false", "0", None),
        ("true", "2", "shipmate doctor found 2 warning(s)"),
        ("true", "0", None),
    ],
)
def test_the_comment_takes_the_doctor_result_await_cells_gave(tmp_path, warned, warnings, line):
    """`await-cells` ran doctor, so `summary` does not; its own doctor step would report nine.
    Mutations: skip the doctor step only on a `true` `doctor-warned` -- the first row red; take
    the given count only when it is not `0` -- the rows with `0` red; swap the two outputs of
    `await-cells` -- red."""
    given = {"steps.doctor.outputs.warned": warned, "steps.doctor.outputs.warnings": warnings}
    outputs = action_yaml("await-cells")["outputs"]
    run = _act(
        tmp_path,
        ["a"],
        ["a"],
        doctor=("true", "9"),
        doctor_warned=evaluate(outputs["warned"]["value"], given),
        doctor_warnings=evaluate(outputs["warnings"]["value"], given),
    )
    assert run.outcomes["$/actions/plan-doctor"] == "skipped"
    assert run.envs[BUILD]["SHIPMATE_DOCTOR_WARNINGS"] == warnings
    assert run.envs[UPSERT]["DOCTOR_WARNED"] == warned
    comment = (tmp_path / "comment.md").read_text(encoding="utf-8")
    assert ("shipmate doctor found" in comment) is (line is not None)
    assert line is None or line in comment


@bash_only
def test_the_doctor_step_runs_when_no_result_is_given(tmp_path):
    """Mutation: drop the `steps.doctor` fallback from `SHIPMATE_DOCTOR_WARNINGS` or
    `DOCTOR_WARNED` -- red."""
    run = _act(tmp_path, ["a"], ["a"], doctor=("true", "9"))
    assert run.envs[BUILD]["SHIPMATE_DOCTOR_WARNINGS"] == "9"
    assert run.envs[UPSERT]["DOCTOR_WARNED"] == "true"


@bash_only
def test_every_reader_takes_the_accepted_download(tmp_path):
    """The first download holds one of two cells, changed, with another plan; the second holds
    both. The check bodies, the comment and the auto decision read the second.

    Mutation: rename the download before the comparison in `wait-cells accept`, so the first
    stays in `cells` -- red. Mutation: `exit "$rc"` on every non-zero exit in `accept-cells` --
    the first call fails, red."""
    planned = json.dumps(
        [{"environment": "dev", "stack": "stacks/a"}, {"environment": "prod", "stack": "stacks/b"}]
    )
    _write_summary(tmp_path / "cells-1" / "a", "dev", "a", True, "+ first\n")
    _write_summary(tmp_path / "cells-2" / "a", "dev", "a", False, "same\n")
    _write_summary(tmp_path / "cells-2" / "b", "prod", "b", True, "+ second\n")
    accept = step_by("accept-cells", id="accept")
    accepted = []
    for source in ("cells-1", "cells-2"):
        output = tmp_path / f"accept-{source}"
        output.write_text("", encoding="utf-8")
        ctx = {"inputs.cells": planned, "inputs.from": source}
        env = {
            **os.environ,
            **{k: evaluate(v, ctx) for k, v in accept["env"].items()},
            "GITHUB_ACTION_PATH": str(ACTIONS / "accept-cells"),
            "GITHUB_OUTPUT": str(output),
        }
        proc = run_step(tmp_path, accept["run"], env)
        assert proc.returncode == 0, proc.stderr
        accepted.append(github_outputs(output))
    assert accepted == [{}, {"accepted": "true"}]
    run = _act(
        tmp_path,
        [],
        [],
        planned_cells="2",
        planned_cell_names=planned,
        auto_envs='["dev", "prod"]',
        early="true",
        auto_settled="true",
    )
    assert run.failed is None, run.log
    bodies = [json.loads(c[-1]) for c in run.calls if c[1] == "repos/acme/demo/check-runs"]
    assert {b["name"]: (b["status"], b["output"]["summary"]) for b in bodies} == {
        "shipmate / apply / dev / stacks/a": (
            "completed",
            "Plan produced no changes for this stack x environment.",
        ),
        "shipmate / apply / prod / stacks/b": ("queued", "```diff\n+ second\n```"),
    }
    comment = (tmp_path / "comment.md").read_text(encoding="utf-8")
    assert ("+ first" in comment, "+ second" in comment) == (False, True)
    auto = github_outputs(tmp_path / "output-autodecide")
    assert auto == {"envs": "prod"}
