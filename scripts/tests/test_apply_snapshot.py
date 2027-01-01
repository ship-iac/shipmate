import io
import json
import os

import pytest
from _loader import (
    ACTIONS,
    API_VERSION_ARGS,
    action_yaml,
    bash_only,
    load_script,
    run_with_gate_gh,
    step_by,
)

apply_snapshot = load_script("apply-snapshot")
apply_complete = load_script("apply-complete")

PLAN_RUN = "7"
DIGEST = "e" * 64
PR = "12"
OTHER_PR = "13"


def row(stack, env):
    """A wave row as detect writes it, applying plan run `PLAN_RUN` with digest `DIGEST`."""
    return {"stack": stack, "environment": env, "plan_run_id": PLAN_RUN, "plan_sha256": DIGEST}


WAVES = {
    "L0-W0": [row("stacks/dns", "dev-eu")],
    "L0-W1": [row("stacks/app", "dev-eu")],
    "L0-W2": [],
}


APP_ID = 111222  # arbitrary: the engine repo is public, no real ids in fixtures
OTHER_APP_ID = 333444


def _job(jid, name, conclusion, steps=()):
    status = "in_progress" if conclusion is None else "completed"
    return {
        "id": jid,
        "name": name,
        "status": status,
        "conclusion": conclusion,
        "run_attempt": 1,
        "started_at": f"2026-11-20T10:00:{jid % 60:02d}Z",
        "steps": list(steps),
        "html_url": "u" if jid == 9 else f"https://gh/job/{jid}",
    }


#: A stage completion job's listing: itself, `apply / run / waves / L0-W0 / complete` (id 900),
#: and the `dns` / `dev` cell's `apply` (id 9, its apply step ran) and `save`, both succeeded.
STAGE_PATH = "apply / run / waves / L0-W0"
JOBS = [
    _job(900, f"{STAGE_PATH} / complete", None),
    _job(
        9,
        f"{STAGE_PATH} / dev / dns / apply",
        "success",
        [
            {"name": "Pre-apply check", "conclusion": "success"},
            {"name": "Apply the cell", "conclusion": "success"},
        ],
    ),
    _job(10, f"{STAGE_PATH} / dev / dns / save", "success"),
]


def check(name, cid, app_id=APP_ID, **record):
    """An App check run whose record names `PLAN_RUN`, `DIGEST` and pull request `PR`, `record`
    over them."""
    body = {"plan_run": PLAN_RUN, "plan_sha256": DIGEST, "pr": PR, **record}
    return {"name": name, "id": cid, "app": {"id": app_id}, "external_id": json.dumps(body)}


def test_maps_each_cell_to_its_app_authored_check_ids():
    runs = [
        check("shipmate / apply / dev-eu / stacks/dns", 1),
        check("shipmate / apply / dev-eu / stacks/app", 2),
        check("stacks/dns / dev-eu", 3),
    ]
    out = apply_snapshot.snapshot(WAVES, runs, APP_ID)
    assert out == {
        "shipmate / apply / dev-eu / stacks/dns": [1],
        "shipmate / apply / dev-eu / stacks/app": [2],
    }


def test_ignores_same_name_checks_authored_by_another_identity():
    runs = [
        check("shipmate / apply / dev-eu / stacks/dns", 1),
        check("shipmate / apply / dev-eu / stacks/dns", 99, app_id=OTHER_APP_ID),
        check("shipmate / apply / dev-eu / stacks/app", 2),
    ]
    out = apply_snapshot.snapshot(WAVES, runs, APP_ID)
    assert out["shipmate / apply / dev-eu / stacks/dns"] == [1]


def test_keeps_every_pre_existing_duplicate_for_a_cell():
    runs = [
        check("shipmate / apply / dev-eu / stacks/dns", 1),
        check("shipmate / apply / dev-eu / stacks/dns", 5),
        check("shipmate / apply / dev-eu / stacks/app", 2),
    ]
    out = apply_snapshot.snapshot(WAVES, runs, APP_ID)
    assert out["shipmate / apply / dev-eu / stacks/dns"] == [1, 5]


#: The refusal for `stacks/app` with no matching unfinished check, hand-written.
_NONE_APP = (
    "::error::no App-authored apply check named 'shipmate / apply / dev-eu / stacks/app' that is "
    f"not yet completed and records plan run {PLAN_RUN} with its plan-text digest on the head SHA "
    "before apply; this cell would apply with nothing to complete afterwards, stranding its "
    "check pending. Re-plan."
)


def test_a_completed_duplicate_is_dropped_and_the_open_one_kept():
    """A later write would relink or retitle a completed check; an `in_progress` one, a dead
    run's flip, is still pending. Mutations: keep every id, whatever its status -> dns maps to
    [1, 5]; keep only `queued` ids -> app has none and the run refuses."""
    runs = [
        {**check("shipmate / apply / dev-eu / stacks/dns", 1), "status": "queued"},
        {**check("shipmate / apply / dev-eu / stacks/dns", 5), "status": "completed"},
        {**check("shipmate / apply / dev-eu / stacks/app", 2), "status": "in_progress"},
    ]
    assert apply_snapshot.snapshot(WAVES, runs, APP_ID) == {
        "shipmate / apply / dev-eu / stacks/dns": [1],
        "shipmate / apply / dev-eu / stacks/app": [2],
    }


def test_a_cell_whose_only_check_is_completed_fails_the_whole_run():
    """Mutation: keep every id, whatever its status -> no refusal."""
    runs = [
        check("shipmate / apply / dev-eu / stacks/dns", 1),
        {**check("shipmate / apply / dev-eu / stacks/app", 2), "status": "completed"},
    ]
    with pytest.raises(SystemExit) as exc:
        apply_snapshot.snapshot(WAVES, runs, APP_ID)
    assert str(exc.value) == _NONE_APP


def test_a_single_cell_with_no_apply_check_fails_the_whole_run():
    # Excluding the cell instead would let it apply for real with no id for the trailing
    # completer to PATCH: its check stays pending forever, the gate stays pending with it, and a
    # re-run hits the exact-plan stale-plan fail-safe against the state that cell already
    # advanced. This runs pre-flight, before its stage, so failing costs the run but applies none.
    with pytest.raises(SystemExit) as exc:
        apply_snapshot.snapshot(WAVES, [check("shipmate / apply / dev-eu / stacks/dns", 1)], APP_ID)
    assert "shipmate / apply / dev-eu / stacks/app" in str(exc.value)
    assert str(exc.value).startswith("::error::")


def test_a_cell_whose_only_check_belongs_to_another_identity_fails_too():
    # A forged same-name check is not a check this run can complete.
    runs = [
        check("shipmate / apply / dev-eu / stacks/dns", 1),
        check("shipmate / apply / dev-eu / stacks/app", 99, app_id=OTHER_APP_ID),
    ]
    with pytest.raises(SystemExit) as exc:
        apply_snapshot.snapshot(WAVES, runs, APP_ID)
    assert "shipmate / apply / dev-eu / stacks/app" in str(exc.value)


def test_a_run_where_no_cell_has_a_check_fails_loudly():
    # A whole-run signal: a wrong head SHA, no plan, a misconfigured App id. The strict per-cell
    # check needs no separate whole-run branch, because the first wanted cell already fails it.
    with pytest.raises(SystemExit) as exc:
        apply_snapshot.snapshot(WAVES, [check("stacks/dns / dev-eu", 3)], APP_ID)
    assert "shipmate / apply / dev-eu / stacks/dns" in str(exc.value)


def test_an_empty_wave_set_needs_no_checks():
    assert apply_snapshot.snapshot({"L0-W0": [], "L0-W1": None}, [], APP_ID) == {}


def test_an_empty_app_id_refuses_before_any_check_is_read(monkeypatch):
    """An unset App id is refused as the misconfiguration it is, not reported as a missing
    check on every cell.

    Mutation: filter on `(c.get("app") or {}).get("id") == app_id` inline in `snapshot` instead
    of calling `ag.from_app` -- the run fails with the no-check message, not this one."""
    monkeypatch.setenv("SHIPMATE_APP_ID", "")
    monkeypatch.setenv("SHIPMATE_WAVES_JSON", json.dumps(WAVES))
    stdin = "\n".join(
        json.dumps(check(n, i))
        for i, n in enumerate(
            ("shipmate / apply / dev-eu / stacks/dns", "shipmate / apply / dev-eu / stacks/app")
        )
    )
    monkeypatch.setattr(apply_snapshot.sys, "stdin", io.StringIO(stdin))
    with pytest.raises(SystemExit) as exc:
        apply_snapshot.main()
    assert str(exc.value) == (
        "::error::SHIPMATE_APP_ID is empty; set the SHIPMATE_APP_ID repo/org "
        "variable to the shipmate App id (see docs/github-app.md)."
    )


def test_an_empty_app_id_is_reported_before_malformed_input(monkeypatch):
    """Mutation: delete the early `ag.from_app([], app_id)` call from `main` -- the waves JSON is
    parsed first and a `JSONDecodeError` escapes instead."""
    monkeypatch.setenv("SHIPMATE_APP_ID", "")
    monkeypatch.setenv("SHIPMATE_WAVES_JSON", "{not json")
    monkeypatch.setattr(apply_snapshot.sys, "stdin", io.StringIO("{not json either"))
    with pytest.raises(SystemExit) as exc:
        apply_snapshot.main()
    assert str(exc.value) == (
        "::error::SHIPMATE_APP_ID is empty; set the SHIPMATE_APP_ID repo/org "
        "variable to the shipmate App id (see docs/github-app.md)."
    )


_HEAD = "d" * 40
_LISTING_FAILED = (
    f"::error::could not list the check runs on {_HEAD}; the step log names the cause\n"
)


@bash_only
@pytest.mark.parametrize(
    ("checks_rc", "expected_rc", "expected_stdout"),
    [(0, 0, ""), (1, 1, _LISTING_FAILED)],
    ids=["listed", "failed"],
)
def test_a_failed_listing_fails_the_snapshot_step(
    tmp_path, checks_rc, expected_rc, expected_stdout
):
    """An empty wave set needs no check, so the listing is the step's only way to fail; the
    `listed` case is the control. Mutations: delete the failed listing's `exit 1` -> `failed`
    exits 0; delete its `::error::` line -> `failed` prints nothing on stdout; list through
    `checks "$HEAD_SHA" '.check_runs[]'` again -> the `--paginate` call is sent; delete its
    `refusal=` line -> `failed` writes no refusal, so `lock`'s `refusal` output and the result
    comment name no cause."""
    proc, calls = run_with_gate_gh(
        tmp_path,
        step_by("apply-snapshot", id="snap")["run"],
        _snap_env(tmp_path),
        sha=_HEAD,
        checks_rc=checks_rc,
    )
    assert (proc.returncode, proc.stdout) == (expected_rc, expected_stdout), proc.stderr
    written = (tmp_path / "out.txt").read_text(encoding="utf-8")
    refused = "refusal=" + expected_stdout.removeprefix("::error::")
    assert written == ('by_wave={"L0-W0": {}}\n' if checks_rc == 0 else refused)
    assert calls == [_APP_PAGE]


#: The counted, App-filtered first page `gate-status app-checks` reads.
_APP_PAGE = [
    "api",
    f"repos/acme/demo/commits/{_HEAD}/check-runs?filter=all&app_id={APP_ID}&per_page=100&page=1",
    *API_VERSION_ARGS,
]


@bash_only
def test_a_short_listing_refuses_the_snapshot(tmp_path):
    """The stub's one page counts a row it does not return, so the counted listing fails the
    step and writes the refusal. Mutation: list through `checks "$HEAD_SHA" '.check_runs[]'`
    again -> the `--paginate` listing is answered and `by_wave` is written."""
    proc, calls = run_with_gate_gh(
        tmp_path,
        step_by("apply-snapshot", id="snap")["run"],
        _snap_env(tmp_path),
        sha=_HEAD,
        checks_jq=".check_runs[]",
        checks_total=1,
    )
    assert (proc.returncode, proc.stdout) == (1, _LISTING_FAILED), proc.stderr
    written = (tmp_path / "out.txt").read_text(encoding="utf-8")
    assert written == "refusal=" + _LISTING_FAILED.removeprefix("::error::")
    assert calls == [_APP_PAGE] * 3


@bash_only
def test_a_script_refusal_writes_the_refusal_output(tmp_path):
    """A cell with no check refuses through the step and writes its text as `refusal`, which
    `lock` folds into its own. Mutation: drop `refusal_output=True` from the script's
    `run_annotated` -> no output written."""
    env = {
        **_snap_env(tmp_path),
        "SHIPMATE_WAVES_JSON": json.dumps({"L0-W1": WAVES["L0-W1"]}),
    }
    proc, _ = run_with_gate_gh(
        tmp_path, step_by("apply-snapshot", id="snap")["run"], env, sha=_HEAD
    )
    assert proc.returncode == 1, proc.stderr
    written = (tmp_path / "out.txt").read_text(encoding="utf-8")
    assert written == "refusal=" + _NONE_APP.removeprefix("::error::") + "\n"


def test_the_action_declares_exactly_these_outputs():
    """Mutations: delete the `refusal` output; wire `by_wave` to `steps.snap.outputs.snapshot`;
    add back a `snapshot` output -> red."""
    assert action_yaml(ACTIONS / "apply-snapshot" / "action.yml")["outputs"] == {
        "by_wave": {
            "description": (
                "JSON object mapping each stage key snapshotted to the pre-existing "
                "apply-check ids of that stage's cells; `{}` for an empty stage. Over 120,000 "
                "UTF-8 bytes the step refuses and writes none. With `recover`, a completed cell "
                "maps to the ids of its older open duplicates, or to `[]`."
            ),
            "value": "${{ steps.snap.outputs.by_wave }}",
        },
        "refusal": {
            "description": (
                "The first error of the `::error::` message that failed the step, without the "
                "prefix, its lines joined into one; empty when the step raised none. Set although "
                "the step fails. Branch-controlled text (it can name a stack path), so a reader "
                "passes it through `env:`."
            ),
            "value": "${{ steps.snap.outputs.refusal }}",
        },
    }


def _snap_env(tmp_path):
    return {
        **os.environ,
        "GH_TOKEN": "x",
        "HEAD_SHA": _HEAD,
        "SHIPMATE_WAVES_JSON": '{"L0-W0": []}',
        "SHIPMATE_APP_ID": str(APP_ID),
        "GITHUB_ACTION_PATH": str(ACTIONS / "apply-snapshot"),
        "GITHUB_REPOSITORY": "acme/demo",
        "GITHUB_OUTPUT": str(tmp_path / "out.txt"),
        "RUNNER_TEMP": str(tmp_path),
    }


_EIGHT_WAVES = {
    "L0-W0": [row("dns", "dev")],
    "L0-W1": [row("app", "dev"), row("web", "dev")],
    **{f"L0-W{n}": [] for n in range(2, 8)},
}
_EIGHT_SNAPSHOT = {
    "shipmate / apply / dev / dns": [1],
    "shipmate / apply / dev / app": [2, 5],
    "shipmate / apply / dev / web": [3],
}


def test_by_wave_slices_the_snapshot_per_wave():
    """Mutations: put the whole snapshot under every key -> L0-W0 holds L0-W1's cells; drop the
    keys whose stage is empty -> L0-W2..L0-W7 are missing."""
    assert apply_snapshot.by_wave(_EIGHT_WAVES, _EIGHT_SNAPSHOT) == {
        "L0-W0": {"shipmate / apply / dev / dns": [1]},
        "L0-W1": {"shipmate / apply / dev / app": [2, 5], "shipmate / apply / dev / web": [3]},
        "L0-W2": {},
        "L0-W3": {},
        "L0-W4": {},
        "L0-W5": {},
        "L0-W6": {},
        "L0-W7": {},
    }


def test_a_wave_slice_reads_no_later_wave_as_unmatched():
    """L0-W0's completion runs before L0-W1 has a job in the listing. Mutation: `classify` walks
    every key of `by_wave` instead of those of its wave results -> L0-W1's cells read
    unresolved."""
    by_wave = apply_snapshot.by_wave(_EIGHT_WAVES, _EIGHT_SNAPSHOT)
    assert apply_complete.classify(by_wave, {"L0-W0": "success"}, JOBS, STAGE_PATH, 1) == (
        [
            {
                "check": "shipmate / apply / dev / dns",
                "ids": [1],
                "conclusion": "success",
                "job_id": 9,
                "url": "u",
            }
        ],
        [],
    )


def test_main_writes_only_the_per_wave_slices(monkeypatch, tmp_path, capsys):
    """Mutations: write the snapshot unsliced as `by_wave` -> its line holds the whole snapshot;
    write a `snapshot` output too -> an extra line."""
    waves = {"L0-W0": [row("dns", "dev")], "L0-W1": []}
    out = tmp_path / "out.txt"
    monkeypatch.setenv("SHIPMATE_APP_ID", str(APP_ID))
    monkeypatch.setenv("SHIPMATE_WAVES_JSON", json.dumps(waves))
    monkeypatch.setenv("GITHUB_OUTPUT", str(out))
    stdin = io.StringIO(json.dumps(check("shipmate / apply / dev / dns", 1)))
    monkeypatch.setattr(apply_snapshot.sys, "stdin", stdin)
    apply_snapshot.main()
    assert out.read_text(encoding="utf-8") == (
        'by_wave={"L0-W0": {"shipmate / apply / dev / dns": [1]}, "L0-W1": {}}\n'
    )
    assert capsys.readouterr() == ("", "")


def test_only_a_check_recording_the_rows_plan_is_collected():
    """An older unfinished check records the row's plan; a newer unfinished behind check of the
    same name, published after detect, records another run and no digest: only the older id is
    collected, so the wave's success never completes the behind check.

    Mutation: collect by name only -- `[1, 2]`, red.
    Mutation: collect a check whose record carries no `behind` -- the other-run row's id is
    collected, red."""
    runs = [
        check("shipmate / apply / dev-eu / stacks/dns", 1),
        check(
            "shipmate / apply / dev-eu / stacks/dns", 2, plan_run="8", plan_sha256=None, behind=True
        ),
        check("shipmate / apply / dev-eu / stacks/app", 3),
        check("shipmate / apply / dev-eu / stacks/app", 4, plan_run="8"),
    ]
    assert apply_snapshot.snapshot(WAVES, runs, APP_ID) == {
        "shipmate / apply / dev-eu / stacks/dns": [1],
        "shipmate / apply / dev-eu / stacks/app": [3],
    }


@pytest.mark.parametrize(
    "record",
    [
        pytest.param({"plan_run": "8"}, id="other-run"),
        pytest.param({"plan_sha256": "f" * 64}, id="other-digest"),
        pytest.param({"plan_run": "8", "plan_sha256": None, "behind": True}, id="behind"),
        pytest.param({"plan_run": "6"}, id="older-run"),
    ],
)
def test_a_cell_with_only_a_check_of_another_plan_refuses_before_the_stage(record):
    """An older plan's check is collected only beside a matching one, never in its place.

    Mutation: warn and skip the cell instead of refusing -- no refusal, red.
    Mutation: let an older run's check keep the cell from refusing -- older-run, red."""
    runs = [
        check("shipmate / apply / dev-eu / stacks/dns", 1),
        check("shipmate / apply / dev-eu / stacks/app", 2, **record),
    ]
    with pytest.raises(SystemExit) as exc:
        apply_snapshot.snapshot(WAVES, runs, APP_ID)
    assert str(exc.value) == _NONE_APP


@pytest.mark.parametrize("mode", ["before", "applied"])
@pytest.mark.parametrize("newer", ["behind", "newer-plan"])
def test_a_check_published_after_detect_is_never_completed_by_the_older_apply(newer, mode):
    """Detect bound plan run `PLAN_RUN`; a behind check, or a newer plan's check, of the same
    name lands before the snapshot. The wave succeeds and `apply-complete` writes only to the
    bound check's id.

    Mutation: collect by name only, in every mode or in `applied` alone -- the newer check's id is
    written `success`, red."""
    waves = {"L0-W0": [row("dns", "dev")]}
    extra = (
        {"plan_run": "8", "plan_sha256": None, "behind": True}
        if newer == "behind"
        else {"plan_run": "8"}
    )
    runs = [
        check("shipmate / apply / dev / dns", 1),
        check("shipmate / apply / dev / dns", 2, **extra),
    ]
    by_wave = apply_snapshot.by_wave(waves, apply_snapshot.snapshot(waves, runs, APP_ID, mode))
    rows, _ = apply_complete.classify(by_wave, {"L0-W0": "success"}, JOBS, STAGE_PATH, 1)
    writes = [w for r in rows for w in apply_complete.writes(r, "acme/demo")]
    assert [w["id"] for w in writes] == [1]


@pytest.mark.parametrize("mode", ["before", "applied"])
def test_an_older_plans_unfinished_duplicate_is_collected_and_completed(mode):
    """Run 6's unfinished check of the cell is superseded by this apply of run 7, so it is
    collected beside run 7's and completed with it; run 8's check, run 6's behind check and run
    6's check of another pull request are not collected.

    Mutation: collect none of the older checks (`_older` answers False) -- id 1 is left, red.
    Mutation: collect a newer run's check too (`!=` for `<`) -- id 3 is collected, red.
    Mutation: collect every unfinished check in `applied` -- ids 3 to 5 are collected, red.
    Mutation: drop the `pr` equality -- id 5 is collected, red."""
    waves = {"L0-W0": [row("dns", "dev")]}
    behind = {"plan_run": "6", "plan_sha256": None, "behind": True}
    runs = [
        check("shipmate / apply / dev / dns", 1, plan_run="6", plan_sha256="f" * 64),
        check("shipmate / apply / dev / dns", 2),
        check("shipmate / apply / dev / dns", 3, plan_run="8"),
        check("shipmate / apply / dev / dns", 4, **behind),
        check("shipmate / apply / dev / dns", 5, plan_run="6", plan_sha256="f" * 64, pr=OTHER_PR),
    ]
    snap = apply_snapshot.snapshot(waves, runs, APP_ID, mode)
    assert snap == {"shipmate / apply / dev / dns": [1, 2]}
    rows, _ = apply_complete.classify(
        apply_snapshot.by_wave(waves, snap), {"L0-W0": "success"}, JOBS, STAGE_PATH, 1
    )
    writes = [w for r in rows for w in apply_complete.writes(r, "acme/demo")]
    assert [w["id"] for w in writes] == [1, 2]


@pytest.mark.parametrize(
    ("own_pr", "older_pr"),
    [(None, None), ("", ""), (PR, None)],
    ids=["null", "empty", "older-null"],
)
def test_an_older_check_without_the_same_valid_pr_is_not_collected(own_pr, older_pr):
    """The matching check's `pr` must be a pull-request number and the older check's equal to
    it.

    Mutation: test `is not None` instead of `isinstance` and `is_pr_number` -- empty, red.
    Mutation: drop that validation -- null, red.
    Mutation: drop the `pr` equality -- older-null, red."""
    waves = {"L0-W0": [row("dns", "dev")]}
    runs = [
        check("shipmate / apply / dev / dns", 1, plan_run="6", pr=older_pr),
        check("shipmate / apply / dev / dns", 2, pr=own_pr),
    ]
    assert apply_snapshot.snapshot(waves, runs, APP_ID) == {"shipmate / apply / dev / dns": [2]}


def test_each_unfinished_check_is_decoded_once(monkeypatch):
    """Mutation: decode again when collecting (`_records(decoded(c) or {}, plan)` over the
    unfinished checks) -- ids 2 and 4 are decoded twice and id 1 three times, red."""
    seen = []
    real = apply_snapshot.decoded

    def counting(run):
        seen.append(run["id"])
        return real(run)

    monkeypatch.setattr(apply_snapshot, "decoded", counting)
    runs = [
        check("shipmate / apply / dev-eu / stacks/dns", 1, plan_run="6"),
        check("shipmate / apply / dev-eu / stacks/dns", 2),
        {**check("shipmate / apply / dev-eu / stacks/dns", 3), "status": "completed"},
        check("shipmate / apply / dev-eu / stacks/app", 4),
    ]
    assert apply_snapshot.snapshot(WAVES, runs, APP_ID) == {
        "shipmate / apply / dev-eu / stacks/dns": [1, 2],
        "shipmate / apply / dev-eu / stacks/app": [4],
    }
    assert seen == [1, 2, 4]


@pytest.mark.parametrize(
    ("plan_run", "other_run", "expected"),
    [("10", "9", [1, 2]), ("9", "10", [1])],
    ids=["run-10", "run-9"],
)
def test_plan_runs_compare_as_numbers(plan_run, other_run, expected):
    """Mutation: compare the `_plan_run` strings without `int` -- both cases red."""
    waves = {"L0-W0": [{**row("dns", "dev"), "plan_run_id": plan_run}]}
    runs = [
        check("shipmate / apply / dev / dns", 1, plan_run=plan_run),
        check("shipmate / apply / dev / dns", 2, plan_run=other_run),
    ]
    assert apply_snapshot.snapshot(waves, runs, APP_ID) == {
        "shipmate / apply / dev / dns": expected
    }


#: Two stages; only `L0-W0`'s cell has an apply check.
_STAGES = {"L0-W0": [row("dns", "dev")], "L0-W1": [row("app", "dev")]}

_NO_STAGE = (
    "::error::stage `L0-W9` is none of the 2 stages in the wave matrices, so it cannot be "
    "checked alone; refusing to continue."
)


def _main_env(monkeypatch, tmp_path, key, raw=None, stage=""):
    """`main`'s environment and stdin over `raw` (default `_STAGES`), called by `stage`; the
    listing holds `dns`'s check. Returns the `GITHUB_OUTPUT` path."""
    out = tmp_path / "out.txt"
    monkeypatch.setenv("SHIPMATE_APP_ID", str(APP_ID))
    monkeypatch.setenv("SHIPMATE_WAVES_JSON", json.dumps(_STAGES) if raw is None else raw)
    monkeypatch.setenv("SHIPMATE_STAGE_KEY", key)
    monkeypatch.setenv("SHIPMATE_STAGE", stage)
    monkeypatch.setenv("GITHUB_OUTPUT", str(out))
    stdin = io.StringIO(json.dumps(check("shipmate / apply / dev / dns", 1)))
    monkeypatch.setattr(apply_snapshot.sys, "stdin", stdin)
    return out


def _run_main(monkeypatch, tmp_path, key, raw=None, stage=""):
    out = _main_env(monkeypatch, tmp_path, key, raw, stage)
    apply_snapshot.main()
    return out.read_text(encoding="utf-8")


def test_a_stage_key_snapshots_only_that_stage(monkeypatch, tmp_path):
    """The sibling stage's cell has no check, so only a narrowed snapshot passes. Mutation:
    ignore `SHIPMATE_STAGE_KEY` and snapshot the whole map -- the sibling refuses, red."""
    assert _run_main(monkeypatch, tmp_path, "L0-W0") == (
        'by_wave={"L0-W0": {"shipmate / apply / dev / dns": [1]}}\n'
    )


def test_a_stage_key_the_map_lacks_refuses(monkeypatch, tmp_path):
    """Mutation: fall back to the whole map for a key it lacks -- the sibling's missing check
    refuses instead, red."""
    with pytest.raises(SystemExit) as exc:
        _run_main(monkeypatch, tmp_path, "L0-W9")
    assert str(exc.value) == _NO_STAGE


def test_the_waves_json_input_names_the_projection():
    """Mutation: restore `levels` in the description -- red."""
    action = action_yaml(ACTIONS / "apply-snapshot" / "action.yml")
    assert action["inputs"]["waves-json"] == {
        "description": (
            "JSON object mapping each stage key to its cell rows, such as one element of "
            "detect's `projections`."
        ),
        "required": True,
    }


def test_the_key_input_is_declared_exactly():
    """Mutation: reword the description -- red."""
    action = action_yaml(ACTIONS / "apply-snapshot" / "action.yml")
    assert action["inputs"]["key"] == {
        "description": (
            "One stage key of `waves-json` to snapshot alone; empty snapshots every stage. A key "
            "the map lacks refuses."
        ),
        "required": False,
        "default": "",
    }


#: `L0-W0` holds no cell; `L0-W1` holds `dns`, whose check `_run_main` lists.
_LEVEL = {"L0-W0": [], "L0-W1": [row("dns", "dev")]}


@pytest.mark.parametrize(
    ("raw", "stage", "refusal"),
    [
        (
            "",
            "",
            (
                "::error::the wave matrices did not parse as JSON (Expecting value: line 1 "
                "column 1 (char 0)), so no cell could be checked; refusing to continue."
            ),
        ),
        (
            "{}",
            "",
            (
                "::error::the wave matrices hold no stage, so no cell could be checked; this is a "
                "malformed hand-off rather than an empty run; refusing to continue."
            ),
        ),
        (
            json.dumps(_LEVEL),
            "L0-W0",
            (
                "::error::stage `L0-W0` holds no cell in the wave matrices, so it cannot be "
                "checked; this is a malformed hand-off rather than an empty run; refusing to "
                "continue."
            ),
        ),
    ],
    ids=["empty", "no-stage", "empty-stage"],
)
def test_a_stage_map_without_the_calling_stage_refuses(monkeypatch, tmp_path, raw, stage, refusal):
    """Mutations: drop `selected_stage`'s `{}` refusal -- `no-stage` snapshots `{}`, red; test
    `stage in waves` alone -- `empty-stage` passes, red; read no `SHIPMATE_STAGE` -- `empty-stage`
    passes, red."""
    with pytest.raises(SystemExit) as exc:
        _run_main(monkeypatch, tmp_path, "", raw, stage)
    assert str(exc.value) == refusal


def test_a_stage_map_with_an_empty_stage_passes_when_no_stage_calls(monkeypatch, tmp_path):
    """The first-stage and `lock` forms. Mutation: refuse any empty stage -- red."""
    assert _run_main(monkeypatch, tmp_path, "", json.dumps(_LEVEL)) == (
        'by_wave={"L0-W0": {}, "L0-W1": {"shipmate / apply / dev / dns": [1]}}\n'
    )


def test_a_projected_row_without_its_digest_refuses(monkeypatch, tmp_path):
    """The listed check records plan run `PLAN_RUN`. Mutation: `_records` returns
    `record.get("plan_run") == plan[0]`, dropping `all(plan)` and the digest -- the row
    snapshots, red. Dropping only the digest keeps `all(plan)`, which still refuses the row."""
    cell = {k: v for k, v in row("dns", "dev").items() if k != "plan_sha256"}
    with pytest.raises(SystemExit) as exc:
        _run_main(monkeypatch, tmp_path, "", json.dumps({"L0-W0": [cell]}), "L0-W0")
    assert str(exc.value) == (
        "::error::no App-authored apply check named 'shipmate / apply / dev / dns' that is not "
        "yet completed and records plan run 7 with its plan-text digest on the head SHA before "
        "apply; this cell would apply with nothing to complete afterwards, stranding its check "
        "pending. Re-plan."
    )


def test_the_projection_detect_writes_carries_the_plan_fields(monkeypatch, tmp_path):
    """Fed from `waves.stage_outputs`, not a literal row. Mutation: drop `plan_sha256` from
    `waves.PROJECTED` -- the row matches no check and refuses, red."""
    wv = load_script("waves")
    cell = {**row("dns", "dev"), "env_binding": "dev-apply"}
    tags = {"dns": ["env/dev"]}
    out = wv.stage_outputs({}, {"dns": set()}, [cell], tags, wv.cell_levels({}, tags))
    projection = json.loads(out["projections"])[0]
    assert _run_main(monkeypatch, tmp_path, "", projection, "L0-W0") == (
        'by_wave={"L0-W0": {"shipmate / apply / dev / dns": [1]}}\n'
    )


def _sized(monkeypatch, tmp_path, size):
    """Run the script's entry point, `run_annotated` included, over one cell whose snapshot
    serializes to `size` bytes; returns what it wrote to `GITHUB_OUTPUT`."""
    name = "shipmate / apply / dev / dns"
    pad = size - len(json.dumps({"L0-W0": {name: [""]}}))
    monkeypatch.setattr(apply_snapshot, "snapshot", lambda *_: {name: ["x" * pad]})
    out = _main_env(monkeypatch, tmp_path, "", json.dumps({"L0-W0": [row("dns", "dev")]}))
    apply_snapshot.run_annotated(apply_snapshot.main, refusal_output=True)
    return out.read_text(encoding="utf-8")


def test_a_snapshot_at_the_env_limit_publishes(monkeypatch, tmp_path):
    """Mutation: refuse at `CELLS_ENV_LIMIT - 1` (`>=`) -- red."""
    assert _sized(monkeypatch, tmp_path, 120_000) == (
        'by_wave={"L0-W0": {"shipmate / apply / dev / dns": ["' + "x" * 119_951 + '"]}}\n'
    )


def test_a_snapshot_over_the_env_limit_refuses_and_writes_only_the_refusal(monkeypatch, tmp_path):
    """Mutations: drop the size check -- `by_wave` written, red; write `by_wave` before the
    check -- `by_wave=` precedes the refusal, red."""
    reason = (
        "the snapshot of 1 cells is 120001 bytes (> 120000), past what one environment variable "
        "carries, so this step writes no snapshot."
    )
    with pytest.raises(SystemExit) as exc:
        _sized(monkeypatch, tmp_path, 120_001)
    assert exc.value.code == 1
    assert (tmp_path / "out.txt").read_text(encoding="utf-8") == f"refusal={reason}\n"


def test_the_stage_input_is_declared_exactly():
    """Mutation: reword the description -- red."""
    action = action_yaml(ACTIONS / "apply-snapshot" / "action.yml")
    assert action["inputs"]["stage"] == {
        "description": (
            "The calling stage's key; refuses unless `waves-json` holds it with at least one "
            "cell. Empty where no single stage calls (the `lock` job, a cell's `save`)."
        ),
        "required": False,
        "default": "",
    }


def test_the_mode_input_is_declared_exactly():
    """Mutation: default to `recover` -- red."""
    action = action_yaml(ACTIONS / "apply-snapshot" / "action.yml")
    assert action["inputs"]["mode"] == {
        "description": (
            "`before`: the cells have not applied. `applied`: they have, in this run; the App key "
            "is neither checked nor used. `recover`: some may have; a cell whose check of this "
            "plan is `completed` with `success` is kept instead of refused. Any other value "
            "refuses."
        ),
        "required": False,
        "default": "before",
    }


_DNS = "shipmate / apply / dev / dns"

#: The refusal for `dns` with no usable check, in `applied` and `recover`, hand-written.
_NONE_AFTER = (
    f"::error::no App-authored apply check named '{_DNS}' that is not yet completed and records "
    f"plan run {PLAN_RUN} with its plan-text digest on the head SHA, so no check of this cell can "
    "be completed here. Comment `shipmate plan`; a cell that applied then plans no change."
)
_NONE_BEFORE = _NONE_APP.replace("dev-eu / stacks/app", "dev / dns")


def _done(cid, app_id=APP_ID, conclusion="success", **record):
    return {
        **check(_DNS, cid, app_id, **record),
        "status": "completed",
        "conclusion": conclusion,
    }


def _run_mode(monkeypatch, tmp_path, mode, runs):
    """`main` in `mode` over the one cell `dns` and the check runs `runs`; the `by_wave` line."""
    out = _main_env(monkeypatch, tmp_path, "L0-W0")
    monkeypatch.setenv("SHIPMATE_SNAPSHOT_MODE", mode)
    stdin = io.StringIO("\n".join(json.dumps(r) for r in runs))
    monkeypatch.setattr(apply_snapshot.sys, "stdin", stdin)
    apply_snapshot.main()
    return out.read_text(encoding="utf-8")


@pytest.mark.parametrize(("mode", "refusal"), [("before", _NONE_BEFORE), ("applied", _NONE_AFTER)])
def test_a_completed_cell_refuses_outside_recover(monkeypatch, tmp_path, mode, refusal):
    """Mutations: accept a completed check in every mode -- both red; use one refusal text for
    every mode -- one red."""
    with pytest.raises(SystemExit) as exc:
        _run_mode(monkeypatch, tmp_path, mode, [_done(1)])
    assert str(exc.value) == refusal


@pytest.mark.parametrize("mode", ["", "Recover", "after"])
def test_an_unknown_mode_refuses(monkeypatch, tmp_path, mode):
    """The cell has an open check, so nothing else refuses. Mutation: drop the mode check --
    red."""
    with pytest.raises(SystemExit) as exc:
        _run_mode(monkeypatch, tmp_path, mode, [check(_DNS, 1)])
    assert str(exc.value) == (
        f"::error::the snapshot mode must be before, applied or recover (got: {mode!r})"
    )


@pytest.mark.parametrize("done", [[], [_done(1)]], ids=["open-only", "beside-completed"])
@pytest.mark.parametrize("mode", ["before", "applied", "recover"])
def test_an_open_check_of_the_plan_decides_in_every_mode(monkeypatch, tmp_path, mode, done):
    """Mutations: let only a completed check decide in `recover` -- its open-only case refuses,
    red; list the completed check too -- the beside-completed cases, red."""
    runs = [*done, check(_DNS, 2)]
    assert _run_mode(monkeypatch, tmp_path, mode, runs) == (
        f'by_wave={{"L0-W0": {{"{_DNS}": [2]}}}}\n'
    )


@pytest.mark.parametrize(
    ("others", "ids"),
    [
        ([], []),
        ([check(_DNS, 2, plan_run="6")], [2]),
        ([check(_DNS, 2, plan_run="6"), check(_DNS, 3, plan_run="8")], [2]),
        ([check(_DNS, 3, plan_run="8")], []),
    ],
    ids=["alone", "older-open", "older-and-newer-open", "newer-open"],
)
def test_recover_keeps_a_completed_cell_with_its_older_open_duplicates(
    monkeypatch, tmp_path, others, ids
):
    """Mutations: leave the cell out of the snapshot -- red; map it to `[]` always -- the
    older-open cases, red; list every open check of the name -- the newer-open cases, red."""
    assert _run_mode(monkeypatch, tmp_path, "recover", [_done(1), *others]) == (
        f'by_wave={{"L0-W0": {{"{_DNS}": {ids}}}}}\n'
    )


@pytest.mark.parametrize(
    "run",
    [
        pytest.param(_done(1, plan_run="6"), id="other-run"),
        pytest.param(_done(1, plan_sha256="f" * 64), id="other-digest"),
        pytest.param(_done(1, conclusion="neutral"), id="other-conclusion"),
        pytest.param(_done(1, app_id=OTHER_APP_ID), id="other-app"),
        pytest.param({**_done(1), "name": "shipmate / apply / dev / app"}, id="other-cell"),
        pytest.param(check(_DNS, 1, plan_run="6"), id="only-older-open"),
    ],
)
def test_recover_refuses_without_a_success_of_this_plan(monkeypatch, tmp_path, run):
    """Mutations, each red on the case it names: accept a completed check of any plan; test the
    run alone; accept any conclusion; read the listing instead of the App's checks; ignore the
    check's name; let an older plan's open check keep the cell."""
    with pytest.raises(SystemExit) as exc:
        _run_mode(monkeypatch, tmp_path, "recover", [run])
    assert str(exc.value) == _NONE_AFTER


def test_a_kept_cell_without_ids_decides_its_siblings_and_writes_nothing():
    """`dns` applied and has no open check; `app` was cancelled, and `web` is not listed yet.
    `dns`'s job shows that the matrix expanded, so `web` stays unresolved.

    Mutation: `classify` skips a cell without ids -- `dns` has no row, red."""
    jobs = [
        *JOBS,
        _job(11, f"{STAGE_PATH} / dev / app / apply", "cancelled"),
        _job(12, f"{STAGE_PATH} / dev / app / save", "success"),
    ]
    app, web = "shipmate / apply / dev / app", "shipmate / apply / dev / web"
    by_wave = {"L0-W0": {_DNS: [], app: [2], web: [3]}}
    rows, unresolved = apply_complete.classify(by_wave, {"L0-W0": "cancelled"}, jobs, STAGE_PATH, 1)
    assert [(r["check"], r["conclusion"], r.get("unlisted")) for r in rows] == [
        (app, "cancelled", None),
        (_DNS, "success", None),
        (web, None, True),
    ]
    assert unresolved == ["dev / web"]
    writes = [w for r in apply_complete.merge(rows) for w in apply_complete.writes(r, "acme/demo")]
    assert writes == [{"id": 2, "body": {"status": "queued"}, "title": "Cancelled"}]
