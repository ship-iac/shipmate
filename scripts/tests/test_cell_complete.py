"""`scripts/apply-complete own` and `actions/cell-complete`, which a cell's `save` job runs to
complete that cell's apply checks `success` once its `apply` job succeeded and its state step
saved the state.

Threat model: an accidental edit that writes another outcome than `success`, drops the job link
or the record title, accepts check ids or a job id `apply` (pull-request code) could have
shaped, lets a refused decision end the job green, or lets a failed check read or write end it
green without the `unwritten` flag the stage's `complete` reads. Whole values against hand-written
constants.
"""

import io
import json
import os

import _shipmate
import pytest
from _loader import (
    API_VERSION_ARGS,
    ENGINE,
    action_steps,
    action_yaml,
    bash_only,
    evaluate,
    load_script,
    local_action,
    run_with_gh_recorder,
    workflow_jobs,
)

ac = load_script("apply-complete")
pc = load_script("patch-checks")

RUN_URL = "https://github.com/acme/demo/actions/runs/999"
JOB = "140089314582"
SUCCESS = {"status": "completed", "conclusion": "success", "details_url": f"{RUN_URL}/job/{JOB}"}
APP = "shipmate / apply / dev-eu / stacks/app"
ARABIC_INDIC_12 = chr(0x661) + chr(0x662)
#: Two cells whose names differ only in case, in two waves: GitHub's expression lookups ignore
#: case, and `toJSON(fromJSON(x))` merges such keys.
BY_WAVE = {
    "L0-W0": {
        "shipmate / apply / dev-eu / stacks/App": [11, 12],
        "shipmate / apply / dev-eu / stacks/dns": [5],
    },
    "L0-W1": {"shipmate / apply / dev-eu / stacks/app": [21]},
}


@pytest.fixture(autouse=True)
def _run_env(monkeypatch):
    monkeypatch.setenv("GITHUB_REPOSITORY", "acme/demo")
    monkeypatch.setenv("GITHUB_SERVER_URL", "https://github.com")
    monkeypatch.setenv("GITHUB_RUN_ID", "999")


def _own(capsys, stack, by_wave=BY_WAVE, job=JOB):
    ac.main(["own", json.dumps(by_wave, indent=2), stack, "dev-eu", job])
    out, err = capsys.readouterr()
    assert err == ""
    return [json.loads(line) for line in out.splitlines()]


def _refusal(capsys, by_wave_json, stack="stacks/app", job=JOB):
    with pytest.raises(SystemExit) as exc:
        ac.main(["own", by_wave_json, stack, "dev-eu", job])
    assert capsys.readouterr().out == ""
    return str(exc.value)


def test_own_prints_one_success_entry_per_id_linked_to_the_apply_job(capsys):
    """A `None` title restores the record title. Mutations: link the run page without
    `/job/<id>`; print `conclusion: neutral`."""
    assert _own(capsys, "stacks/App") == [
        {"id": 11, "body": SUCCESS, "title": None},
        {"id": 12, "body": SUCCESS, "title": None},
    ]


def test_own_matches_the_cell_by_exact_name_in_any_wave(capsys):
    """`stacks/App` and `stacks/app` each get only their own ids. Mutations: compare names
    case-folded (both cells match twice and refuse); search `L0-W0` alone (`stacks/app` is
    not found)."""
    found = {s: [e["id"] for e in _own(capsys, s)] for s in ("stacks/App", "stacks/app")}
    assert found == {"stacks/App": [11, 12], "stacks/app": [21]}


@pytest.mark.parametrize(
    ("by_wave", "count"),
    [({"L0-W0": {}}, 0), ({"L0-W0": {APP: [1]}, "L0-W1": {APP: [2]}}, 2)],
    ids=["absent", "in-two-waves"],
)
def test_own_refuses_a_cell_in_no_wave_or_in_two(capsys, by_wave, count):
    """Mutation: take the first wave that lists the name (`len(found) < 1` refuses only an
    absent one) -- the duplicate writes `[1]`."""
    assert _refusal(capsys, json.dumps(by_wave)) == (
        f"::error::{APP} is listed in {count} waves of by_wave, not one"
    )


@pytest.mark.parametrize("by_wave", ["", "null", "[]", '"x"'])
def test_own_refuses_a_by_wave_that_is_no_object(capsys, by_wave):
    """Mutation: drop the `isinstance(by_wave, dict)` check (`[]` reads as listing nothing,
    `null` raises AttributeError)."""
    assert _refusal(capsys, by_wave) == "::error::by_wave is not a JSON object of waves"


@pytest.mark.parametrize("ids", [None, [], {}, 11, ["11"], [True], [0], [11, None]])
def test_own_refuses_ids_that_are_not_a_non_empty_list_of_ids(capsys, ids):
    """Mutations: drop the `ids and` clause (`[]` writes nothing and passes); drop `i > 0`
    (`[0]` passes)."""
    assert _refusal(capsys, json.dumps({"L0-W0": {APP: ids}})) == (
        f"::error::the apply-check ids of {APP} are not a non-empty list of ids"
    )


@pytest.mark.parametrize("job", ["", "12a", "1 2", "-1", ARABIC_INDIC_12, "1" * 21])
def test_own_refuses_a_job_id_that_is_not_1_to_20_digits(capsys, job):
    """`apply` runs pull-request code, and the id is bound into a link. Mutation:
    `job_id.isdigit()` for `is_run_id` (Arabic-Indic digits and 21 digits pass)."""
    assert _refusal(capsys, json.dumps(BY_WAVE), job=job) == (
        "::error::the apply job id is not 1 to 20 digits"
    )


@pytest.fixture
def patch(monkeypatch):
    """`patch-checks` in this process with retry sleeps skipped. Every check reads titled
    `Failed: boom` with the record title `+1 ~0 -0`; pull request 7 reads merged. Returns
    `(gets, patches, fail)`: the GET paths, each PATCH's `(path, body)`, and the check ids whose
    PATCH fails."""
    monkeypatch.setattr(_shipmate, "_sleep", lambda _s: None)
    gets, patches, fail = [], [], set()
    check = {
        "status": "queued",
        "external_id": json.dumps({"plan_run": "1", "title": "+1 ~0 -0"}),
        "output": {"title": "Failed: boom", "summary": "plan"},
    }

    def run(args, secrets=(), stdin=None):
        if len(args) == 3:
            gets.append(args[2])
            return json.dumps({"merged": True} if "/pulls/" in args[2] else check)
        patches.append((args[4], json.loads(stdin)))
        if args[4].rsplit("/", 1)[1] in fail:
            raise SystemExit(f"command failed (1): {' '.join(args)}\ngh: Forbidden (HTTP 403)")
        return "{}"

    monkeypatch.setattr(pc, "run", run)
    return gets, patches, fail


def _write(monkeypatch, capsys, entries):
    lines = "".join(json.dumps(e) + "\n" for e in entries)
    monkeypatch.setattr(pc.sys, "stdin", io.StringIO(lines))
    pc.main()
    capsys.readouterr()


RESTORED = {**SUCCESS, "output": {"title": "+1 ~0 -0", "summary": "plan"}}


@pytest.mark.parametrize(
    ("deploy", "pr", "attempt", "pr_read"),
    [
        ("true", "7", "1", []),
        ("false", "7", "1", ["repos/acme/demo/pulls/7"]),
        ("false", "7", "2", []),
        ("false", "", "1", []),
    ],
    ids=["deploy", "merged-pull-request", "re-run", "no-pull-request"],
)
def test_the_entries_complete_each_check_with_its_record_title_on_every_path(
    monkeypatch, capsys, patch, deploy, pr, attempt, pr_read
):
    """A merge deploy, a pre-merge run whose pull request merged, and a pre-merge re-run each
    still write a `success`, replacing the `Failed:` title with the record title. Mutations:
    `own` prints entries with no `title` key (no read, the `Failed:` title stays); `own` prints
    `status: in_progress` (a merged or re-run pre-merge run drops it)."""
    gets, patches, _ = patch
    monkeypatch.setenv("SHIPMATE_DEPLOY", deploy)
    monkeypatch.setenv("SHIPMATE_PR_NUMBER", pr)
    monkeypatch.setenv("GITHUB_RUN_ATTEMPT", attempt)
    _write(monkeypatch, capsys, _own(capsys, "stacks/App"))
    checks = ["repos/acme/demo/check-runs/11", "repos/acme/demo/check-runs/12"]
    assert (gets, patches) == (pr_read + checks, [(c, RESTORED) for c in checks])


def test_a_write_that_fails_stops_and_fails(monkeypatch, capsys, patch):
    """Mutation: `continue` past a failed PATCH in `patch-checks.write` (12 is written, no
    failure)."""
    _, patches, fail = patch
    fail.add("11")
    monkeypatch.setenv("SHIPMATE_DEPLOY", "true")
    monkeypatch.setenv("GITHUB_RUN_ATTEMPT", "1")
    entries = _own(capsys, "stacks/App")
    with pytest.raises(SystemExit) as exc:
        _write(monkeypatch, capsys, entries)
    assert str(exc.value).startswith("::error::failed to write apply check 11\n")
    assert [p for p, _ in patches] == ["repos/acme/demo/check-runs/11"]


_WITH_KEY = {"app-id": "${{ inputs.app-id }}", "private-key": "${{ inputs.private-key }}"}

#: The action's steps, whole: the key check, the decision, the mint, the write. A missing key or
#: a refused decision fails before the mint; only the write is soft.
STEPS = [
    {
        "name": "Verify the App key arrived",
        "uses": local_action("verify-app-key"),
        "with": _WITH_KEY,
    },
    {
        "name": "Decide the cell's writes",
        "shell": "bash",
        "env": {
            "BY_WAVE": "${{ inputs.by-wave }}",
            "STACK": "${{ inputs.stack }}",
            "ENV_NAME": "${{ inputs.environment }}",
            "APPLY_JOB_ID": "${{ inputs.apply-job-id }}",
        },
        "run": (
            "set -euo pipefail\n"
            'python3 "$GITHUB_ACTION_PATH/../../scripts/apply-complete" own \\\n'
            '  "$BY_WAVE" "$STACK" "$ENV_NAME" "$APPLY_JOB_ID" > "$RUNNER_TEMP/cell-writes.jsonl"\n'
        ),
    },
    {
        "name": "Mint App installation token",
        "id": "token",
        "uses": "actions/create-github-app-token@f418cff399f7aef4c2f0ad47e25ca7a6abbdd6fc",
        "with": {
            "client-id": "${{ inputs.app-id }}",
            "private-key": "${{ inputs.private-key }}",
            "permission-checks": "write",
            "permission-pull-requests": "read",
        },
    },
    {
        "name": "Write the cell's apply checks",
        "id": "write",
        "shell": "bash",
        "env": {
            "GH_TOKEN": "${{ steps.token.outputs.token }}",
            "SHIPMATE_DEPLOY": "${{ inputs.deploy }}",
            "SHIPMATE_PR_NUMBER": "${{ inputs.pr-number }}",
            "SHIPMATE_SOFT_WRITE": "true",
        },
        "run": (
            "set -euo pipefail\n"
            'python3 "$GITHUB_ACTION_PATH/../../scripts/patch-checks" '
            '< "$RUNNER_TEMP/cell-writes.jsonl"\n'
        ),
    },
]


def test_the_steps_are_exactly_these():
    """Mutations: drop `SHIPMATE_PR_NUMBER` from the write step; write with `github.token`; add
    `continue-on-error: true` to the write or the decide step; pass the job id as `BY_WAVE`; move
    the mint first; drop `SHIPMATE_SOFT_WRITE`; set it on the decide step instead."""
    assert action_steps("cell-complete") == STEPS


def test_the_action_outputs_only_the_write_steps_flag():
    """Mutation: map `unwritten` from `steps.token.outputs.unwritten`."""
    outputs = action_yaml("cell-complete")["outputs"]
    assert outputs == {
        "unwritten": {
            "description": (
                "`shipmate-check-write-failed` when a check read or write failed after the "
                "decision, or a check read answered no check object; the action then succeeds and "
                "the stage's `complete` writes the check. Empty otherwise."
            ),
            "value": "${{ steps.write.outputs.unwritten }}",
        }
    }


@bash_only
@pytest.mark.parametrize(
    ("by_wave", "refusal"),
    [
        ('{"L0-W0": {}}', f"::error::{APP} is listed in 0 waves of by_wave, not one"),
        ("", "::error::by_wave is not a JSON object of waves"),
    ],
    ids=["no-wave", "lost-by-wave"],
)
def test_the_action_steps_fail_on_refused_ids_and_flag_a_failed_write(tmp_path, by_wave, refusal):
    """The two `run:` bodies and the write step's own `SHIPMATE_SOFT_WRITE`, as the runner runs
    them. A refused decision, a lost `by_wave` included, fails the step and writes no flag; a
    failed check read exits 0 with the flag. Mutations: append `|| true` to the decide step's
    `apply-complete` line (the refusal exits 0); drop `SHIPMATE_SOFT_WRITE` from the write step
    (exit 1, no flag)."""
    runner_temp = tmp_path / "runner"
    runner_temp.mkdir()
    output = tmp_path / "github-output"
    output.write_text("", encoding="utf-8")
    env = {
        **os.environ,
        "GH_TOKEN": "x",
        "GITHUB_REPOSITORY": "acme/demo",
        "GITHUB_SERVER_URL": "https://github.com",
        "GITHUB_RUN_ID": "999",
        "GITHUB_RUN_ATTEMPT": "1",
        "SHIPMATE_DEPLOY": "true",
        "SHIPMATE_PR_NUMBER": "",
        "GITHUB_ACTION_PATH": (ENGINE / "actions" / "cell-complete").as_posix(),
        "GITHUB_OUTPUT": output.as_posix(),
        "RUNNER_TEMP": runner_temp.as_posix(),
    }
    steps = action_steps("cell-complete")
    decide, write = steps[1], steps[3]
    literal = {k: v for k, v in write["env"].items() if "${{" not in v}
    cell = {**env, "STACK": "stacks/app", "ENV_NAME": "dev-eu", "APPLY_JOB_ID": JOB}
    refused, _ = run_with_gh_recorder(tmp_path, decide["run"], {**cell, "BY_WAVE": by_wave})
    assert (refused.returncode, refused.stderr.strip(), output.read_text(encoding="utf-8")) == (
        1,
        refusal,
        "",
    )
    decided, _ = run_with_gh_recorder(
        tmp_path, decide["run"], {**cell, "BY_WAVE": json.dumps({"L0-W0": {APP: [11]}})}
    )
    assert decided.returncode == 0, decided.stderr
    failed, calls = run_with_gh_recorder(
        tmp_path, write["run"], {**env, **literal}, write_rc=1, write_stderr="boom"
    )
    assert (failed.returncode, calls, output.read_text(encoding="utf-8")) == (
        0,
        [["api", "repos/acme/demo/check-runs/11", *API_VERSION_ARGS]],
        "unwritten=shipmate-check-write-failed\n",
    ), failed.stderr


def test_the_flag_patch_checks_writes_is_the_one_the_stage_repairs_on(
    monkeypatch, capsys, patch, tmp_path
):
    """`patch-checks` in soft mode over a failed PATCH; the value it writes, read back from
    `GITHUB_OUTPUT`, makes `stage.yml` `complete`'s `repair` true, and an empty one false; its
    `if:` holds the arm comparing `unwritten` with `UNWRITTEN`. Mutation: change `UNWRITTEN` in
    `patch-checks` only, or the literal in `complete`'s `if:` only."""
    _, _, fail = patch
    fail.add("11")
    output = tmp_path / "github-output"
    output.write_text("", encoding="utf-8")
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    monkeypatch.setenv("SHIPMATE_SOFT_WRITE", "true")
    monkeypatch.setenv("SHIPMATE_DEPLOY", "true")
    monkeypatch.setenv("GITHUB_RUN_ATTEMPT", "1")
    _write(monkeypatch, capsys, _own(capsys, "stacks/App"))
    name, value = output.read_text(encoding="utf-8").rstrip("\n").split("=", 1)
    job = workflow_jobs("stage.yml")["complete"]
    (complete,) = [s for s in job["steps"] if "with" in s and "repair" in s["with"]]
    repair = complete["with"]["repair"]
    assert name == "unwritten"
    assert [evaluate(repair, {"needs.cell.outputs.unwritten": v}) for v in (value, "")] == [
        True,
        False,
    ]
    assert f"needs.cell.outputs.unwritten == '{pc.UNWRITTEN}'" in job["if"]
