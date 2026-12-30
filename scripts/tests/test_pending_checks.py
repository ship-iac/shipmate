"""pending-checks: check-run POST bodies from downloaded cell summaries."""

import contextlib
import hashlib
import io
import json
import os
import pathlib

import pytest
from _loader import action_yaml, load_script

pc = load_script("pending-checks")

HEAD = "a" * 40
RUN_ID = "32668143791"
PR = "4217"


# Hand-written: the bytes and the digest below were computed once, off the tree, so an
# assertion cannot be satisfied by the same hashlib call the code under test makes. The
# trailing newline is load-bearing -- it is what a `.strip()` before hashing would drop.
@pytest.fixture(autouse=True)
def _push_event(tmp_path, monkeypatch):
    """A `synchronize` payload at `GITHUB_EVENT_PATH`, so the runner's own never leaks in."""
    payload = tmp_path / "event.json"
    payload.write_text(json.dumps({"action": "synchronize"}), encoding="utf-8")
    monkeypatch.setenv("GITHUB_EVENT_PATH", str(payload))
    return payload


PLAN_A = b"Terraform will perform the following actions:\n\n  # null_resource.a will be created\n"
SHA_A = "4e6d7400bf477bbcb3b78627cecd50f1a4706fa04da5a4f809ae0e1fb3b58704"
PLAN_B = b"No changes. Your infrastructure matches the configuration.\n"
SHA_B = "016cf8c84f06456af2ec0f1866e01c39d69ecd581daddf619528719a31e3dbc8"


@pytest.fixture(autouse=True)
def _plan_run(monkeypatch):
    monkeypatch.setenv("GITHUB_RUN_ID", RUN_ID)
    monkeypatch.setenv("SHIPMATE_PR_NUMBER", PR)
    # A non-github.com server, so a URL built with a hardcoded host does not match.
    monkeypatch.setenv("GITHUB_SERVER_URL", "https://ghe.example.com")
    monkeypatch.setenv("GITHUB_REPOSITORY", "acme/demo")
    monkeypatch.setenv("SHIPMATE_BEHIND", NO_BEHIND)
    monkeypatch.setenv("SHIPMATE_DETECT_RESULT", "success")
    monkeypatch.setenv("SHIPMATE_BASE_REF", "main")


#: The record's `base` for `SHIPMATE_BASE_REF` `main`: the first 8 hex of sha256(b"main"), computed
#: once off the tree.
BASE = "0d6e4079"

#: build-matrix's `behind` output for a plan with no behind cell.
NO_BEHIND = '{"base":"main","tip":"","since":"","commits":{},"cells":[]}'


def _write_cell(tmp_path, env, slug, plan_text=PLAN_A, **cell):
    d = tmp_path / f"cell-summary.{env}.{slug}"
    d.mkdir(parents=True)
    (d / "cell.json").write_text(json.dumps(cell), encoding="utf-8")
    if plan_text is not None:
        # write_bytes, not write_text: Windows would translate the newline and invalidate
        # the hand-written digest.
        (d / "plan.txt").write_bytes(plan_text)


def _emit(cells_dir):
    """The bodies `main()` prints for the cell summaries under `cells_dir`, as a successful plan
    run of exactly those cells with no apply check published yet."""
    cells_dir = pathlib.Path(cells_dir)
    count = len(list(cells_dir.rglob("cell.json")))
    listing = cells_dir / "check-runs.jsonl"
    listing.write_text("", encoding="utf-8")
    out = io.StringIO()
    with pytest.MonkeyPatch.context() as mp, contextlib.redirect_stdout(out):
        mp.setenv("SHIPMATE_HEAD_SHA", HEAD)
        mp.setenv("SHIPMATE_CELLS_DIR", str(cells_dir))
        mp.setenv("SHIPMATE_CHECK_RUNS", str(listing))
        mp.setenv("SHIPMATE_APP_ID", "4242")
        mp.setenv("SHIPMATE_PLAN_RESULT", "success")
        mp.setenv("SHIPMATE_PLANNED_CELLS", str(count))
        pc.main()
    return [json.loads(line) for line in out.getvalue().splitlines()]


def test_changed_cell_yields_queued_body(tmp_path):
    """The record is compared as the exact string GitHub stores. Mutations: omit `"pr"` from the
    record -- red; omit `"base"` -- red; omit `"cells"` -- red; omit `"title"` -- red; drop the
    compact separators -- red."""
    _write_cell(
        tmp_path,
        "dev-eu",
        "stacks-app",
        stack="stacks/app",
        environment="dev-eu",
        changed=True,
    )
    (body,) = _emit(tmp_path)
    external_id = body.pop("external_id")
    assert external_id == (
        f'{{"plan_run":"{RUN_ID}","plan_sha256":"{SHA_A}","pr":"{PR}","base":"{BASE}","cells":1,'
        '"action":"synchronize","title":"+? ~? -?"}'
    )
    assert body == {
        "name": "shipmate / apply / dev-eu / stacks/app",
        "head_sha": HEAD,
        "status": "queued",
        "output": {
            "title": "+? ~? -?",
            "summary": "```diff\nTerraform will perform the following actions:\n\n"
            "  # null_resource.a will be created\n```",
        },
    }


def test_unchanged_cell_yields_completed_neutral_body(tmp_path):
    """No plan text in a no-change check. Mutation: emit `check_output` for every cell -> red."""
    _write_cell(
        tmp_path,
        "dev-eu",
        "stacks-dns",
        plan_text=PLAN_B,
        stack="stacks/dns",
        environment="dev-eu",
        changed=False,
    )
    (body,) = _emit(tmp_path)
    assert body["status"] == "completed"
    assert body["conclusion"] == "neutral"
    assert body["output"] == {
        "title": "no changes",
        "summary": "Plan produced no changes for this stack x environment.",
    }
    assert json.loads(body["external_id"]) == {
        "plan_run": RUN_ID,
        "plan_sha256": SHA_B,
        "pr": PR,
        "base": BASE,
        "cells": 1,
        "action": "synchronize",
        "title": "no changes",
    }


def test_missing_plan_text_refuses_with_the_re_plan_remedy(tmp_path):
    """Mutation: revert the refusal's remedy to "re-run the plan"."""
    _write_cell(
        tmp_path,
        "dev-eu",
        "stacks-app",
        plan_text=None,
        stack="stacks/app",
        environment="dev-eu",
        changed=True,
    )
    with pytest.raises(SystemExit) as exc_info:
        _emit(tmp_path)
    cell_json = os.path.join(str(tmp_path), "cell-summary.dev-eu.stacks-app", "cell.json")
    assert str(exc_info.value) == (
        f"::error::{cell_json} has no plan.txt beside it: the plan text a reviewer reads cannot "
        "be bound to the plan that will be applied. plan-cell and summary are from mismatched "
        "engine revisions; re-pin every engine reference to one commit, then re-plan (comment "
        "shipmate plan or push)."
    )


def test_plan_run_comes_from_the_environment(tmp_path, monkeypatch):
    # A distinct value, so the assertion cannot be satisfied by a `plan_run` hardcoded to the
    # fixture's RUN_ID.
    _write_cell(
        tmp_path,
        "dev-eu",
        "stacks-app",
        stack="stacks/app",
        environment="dev-eu",
        changed=True,
    )
    monkeypatch.setenv("GITHUB_RUN_ID", "409181227")
    monkeypatch.setenv("SHIPMATE_PR_NUMBER", "31")
    (body,) = _emit(tmp_path)
    assert json.loads(body["external_id"]) == {
        "plan_run": "409181227",
        "plan_sha256": SHA_A,
        "pr": "31",
        "base": BASE,
        "cells": 1,
        "action": "synchronize",
        "title": "+? ~? -?",
    }


@pytest.mark.parametrize(
    ("payload", "action"),
    [
        pytest.param({"inputs": {"verb": "plan"}}, "", id="dispatch"),
        pytest.param({"action": "ready_for_review"}, "ready_for_review", id="ready"),
    ],
)
def test_the_record_names_the_plan_runs_event_action(tmp_path, _push_event, payload, action):
    """Mutation: record `"synchronize"` in place of `event_action()` (both rows red). Mutation:
    drop `"action"` from the record (both rows red)."""
    _push_event.write_text(json.dumps(payload), encoding="utf-8")
    cells = tmp_path / "cells"
    _write_cell(
        cells,
        "dev-eu",
        "stacks-app",
        stack="stacks/app",
        environment="dev-eu",
        changed=True,
    )
    (body,) = _emit(cells)
    assert json.loads(body["external_id"])["action"] == action


def test_a_draft_payload_records_draft_after_the_action(tmp_path, _push_event):
    """The record is compared as the exact string GitHub stores. Mutation: drop the `draft`
    entry of `main`'s `run` -- red. Mutation: write `"draft": True` in `main`'s
    `run` whatever `event_draft()` answers -- the non-draft whole-body tests and the
    non-draft behind test redden."""
    _push_event.write_text(
        json.dumps({"action": "synchronize", "pull_request": {"draft": True}}), encoding="utf-8"
    )
    _write_cell(tmp_path, "sbx", "stacks-app", stack="stacks/app", environment="sbx", changed=True)
    (body,) = _emit(tmp_path)
    assert body["external_id"] == (
        f'{{"plan_run":"{RUN_ID}","plan_sha256":"{SHA_A}","pr":"{PR}","base":"{BASE}","cells":1,'
        '"action":"synchronize","draft":true,"title":"+? ~? -?"}'
    )


def test_unusable_plan_run_id_fails_loud(tmp_path, monkeypatch):
    _write_cell(
        tmp_path,
        "dev-eu",
        "stacks-app",
        stack="stacks/app",
        environment="dev-eu",
        changed=True,
    )
    monkeypatch.delenv("GITHUB_RUN_ID")
    with pytest.raises(SystemExit, match="GITHUB_RUN_ID"):
        _emit(tmp_path)
    monkeypatch.setenv("GITHUB_RUN_ID", "not-a-run-id")
    with pytest.raises(SystemExit, match="GITHUB_RUN_ID"):
        _emit(tmp_path)


@pytest.mark.parametrize("value", ["", "12a", "0", "012", " 8", "12345678901"])
def test_an_unusable_pull_request_number_refuses_naming_the_variable(tmp_path, monkeypatch, value):
    """apply-detect refuses a record whose `pr` is not the dispatch's, so a record written with
    a malformed number strands its cell. Mutation: drop the validation (`pr =
    os.environ.get("SHIPMATE_PR_NUMBER", "")`) -- red. Mutation: `re.fullmatch(r"[1-9][0-9]*",
    value)` for `is_pr_number(value)` in `_shipmate.env_pr_number` -- `"12345678901"` red."""
    _write_cell(
        tmp_path,
        "dev-eu",
        "stacks-app",
        stack="stacks/app",
        environment="dev-eu",
        changed=True,
    )
    monkeypatch.setenv("SHIPMATE_PR_NUMBER", value)
    with pytest.raises(SystemExit) as exc_info:
        _emit(tmp_path)
    assert str(exc_info.value) == (
        f"::error::SHIPMATE_PR_NUMBER must be a pull request number (got: {value!r})"
    )


def test_an_unset_pull_request_number_refuses(tmp_path, monkeypatch):
    """Explicit literal beside the parametrization. Mutation: drop the validation -- red."""
    _write_cell(
        tmp_path,
        "dev-eu",
        "stacks-app",
        stack="stacks/app",
        environment="dev-eu",
        changed=True,
    )
    monkeypatch.delenv("SHIPMATE_PR_NUMBER")
    with pytest.raises(SystemExit) as exc_info:
        _emit(tmp_path)
    assert (
        str(exc_info.value) == "::error::SHIPMATE_PR_NUMBER must be a pull request number (got: '')"
    )


def test_the_publishing_step_hands_the_script_exactly_these_names():
    """The whole `env:` of the summary step running pending-checks. Mutations: drop
    `SHIPMATE_PR_NUMBER` from it -- red; drop `SHIPMATE_APP_ID` -- red; drop
    `SHIPMATE_PLANNED_CELLS` or `SHIPMATE_PLANNED_CELLS_NAMES` -- red; rebind or drop `GH_TOKEN`
    -- red; drop `SHIPMATE_APP_SLUG` or read it from `steps.plantoken` -- red; drop
    `SHIPMATE_BEHIND` -- red; drop `SHIPMATE_DETECT_RESULT` or bind it to `inputs.plan-result` --
    red; drop `SHIPMATE_BASE_REF` or bind it to `inputs.head-ref` -- red; drop `SHIPMATE_EARLY` --
    red."""
    (step,) = [
        s
        for s in action_yaml("summary")["runs"]["steps"]
        if "scripts/pending-checks" in str(s.get("run", ""))
    ]
    assert step["env"] == {
        "GH_TOKEN": "${{ steps.token.outputs.token }}",
        "SHIPMATE_HEAD_SHA": "${{ inputs.head-sha }}",
        "SHIPMATE_PR_NUMBER": "${{ inputs.pr-number }}",
        "SHIPMATE_APP_ID": "${{ inputs.app-id }}",
        "SHIPMATE_DETECT_RESULT": "${{ inputs.detect-result }}",
        "SHIPMATE_PLAN_RESULT": "${{ inputs.plan-result }}",
        "SHIPMATE_PLANNED_CELLS": "${{ inputs.planned-cells }}",
        "SHIPMATE_PLANNED_CELLS_NAMES": "${{ inputs.planned-cell-names }}",
        "SHIPMATE_BEHIND": "${{ inputs.behind }}",
        "SHIPMATE_BASE_REF": "${{ inputs.base-ref }}",
        "SHIPMATE_APP_SLUG": "${{ steps.token.outputs.app-slug }}",
        "SHIPMATE_EARLY": "${{ inputs.early }}",
    }


#: build-matrix's `behind` output for one cell whose merge of the base conflicts.
ONE_CONFLICT = json.dumps(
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


def _after_detect(tmp_path, monkeypatch, capsys, detect, behind, listing=""):
    """`main()` with no cell summary and a plan job skipped over zero planned cells, the detect
    result `detect` (None: unset) and the behind report `behind`. Returns the exit code (None
    for a normal return), stdout and stderr."""
    checks = tmp_path / "check-runs.jsonl"
    checks.write_text(listing, encoding="utf-8")
    monkeypatch.setenv("SHIPMATE_HEAD_SHA", HEAD)
    monkeypatch.setenv("SHIPMATE_CELLS_DIR", str(tmp_path))
    monkeypatch.setenv("SHIPMATE_CHECK_RUNS", str(checks))
    monkeypatch.setenv("SHIPMATE_APP_ID", APP_ID)
    monkeypatch.setenv("SHIPMATE_PLAN_RESULT", "skipped")
    monkeypatch.setenv("SHIPMATE_PLANNED_CELLS", "0")
    monkeypatch.setenv("SHIPMATE_BEHIND", behind)
    if detect is None:
        monkeypatch.delenv("SHIPMATE_DETECT_RESULT")
    else:
        monkeypatch.setenv("SHIPMATE_DETECT_RESULT", detect)
    code = None
    try:
        pc.main()
    except SystemExit as exc:
        code = exc.code
    out = capsys.readouterr()
    return code, out.out, out.err


def test_a_behind_cell_after_a_failed_detect_is_withheld(tmp_path, monkeypatch, capsys):
    """The summary step reads exit 5 as a withheld body and writes the publish hold.
    Mutations: drop the detect check in `evidence_gap` -- the behind body on stdout, red; drop
    the `WITHHELD` exit -- exit 0, red."""
    got = _after_detect(tmp_path, monkeypatch, capsys, "failure", ONE_CONFLICT)
    warning = (
        "::warning::this run publishes no apply check: change detection did not succeed "
        "(failure); fix the shipmate / plan / detect job before merging\n"
    )
    assert got == (5, "", warning)


def test_an_empty_base_ref_refuses_before_any_body(tmp_path, monkeypatch, capsys):
    """Every apply check records the base branch its plan was made against, so a run that cannot
    name it publishes nothing and the summary step holds. Mutation: drop the refusal -- two
    bodies on stdout, red; read the base ref with no default (`os.environ[...]`) -- a
    `KeyError` for the unset case, red."""
    monkeypatch.delenv("SHIPMATE_BASE_REF")
    with pytest.raises(SystemExit) as exc:
        _main(tmp_path, monkeypatch)
    assert exc.value.code == (
        "::error::SHIPMATE_BASE_REF is empty: an apply check must record the base branch its "
        "plan was made against; this run publishes no apply check"
    )
    assert capsys.readouterr().out == ""


def test_an_empty_base_ref_keeps_the_withheld_exit(tmp_path, monkeypatch, capsys):
    """An evidence gap is read before the base ref, so exit 5 keeps its meaning. Mutation: move the
    empty-base-ref refusal above the evidence-gap return -- exit 1's text, red."""
    monkeypatch.setenv("SHIPMATE_BASE_REF", "")
    code, out, _ = _after_detect(tmp_path, monkeypatch, capsys, "failure", ONE_CONFLICT)
    assert (code, out) == (5, "")


@pytest.mark.parametrize(
    ("detect", "behind"), [("skipped", ""), ("failure", NO_BEHIND)], ids=["draft", "no-row"]
)
def test_a_failed_detect_with_no_behind_row_returns(tmp_path, monkeypatch, capsys, detect, behind):
    """A draft autoplan (detect skipped, no behind value) and a failed detect with no behind cell
    withhold nothing. Mutation: exit `WITHHELD` on every non-success detect -- both red."""
    assert _after_detect(tmp_path, monkeypatch, capsys, detect, behind) == (None, "", "")


@pytest.mark.parametrize(("detect", "shown"), [(None, ""), ("", ""), ("succeeded", "succeeded")])
def test_a_missing_or_unknown_detect_result_refuses(tmp_path, monkeypatch, capsys, detect, shown):
    """Mutations: default the read to `success` (`.get(name, "success")`) -- unset, red; accept
    any non-empty value -- `succeeded`, red."""
    code, out, _ = _after_detect(tmp_path, monkeypatch, capsys, detect, NO_BEHIND)
    refusal = (
        f"::error::the detect result is missing or unknown (got: '{shown}'); "
        "this run publishes no apply check"
    )
    assert (code, out) == (refusal, "")


def test_a_newer_runs_record_refuses_before_the_detect_result_is_read(
    tmp_path, monkeypatch, capsys
):
    """Mutation: read the detect result before `published()` -- it refuses, red."""
    newer = _record_line(1, "shipmate / apply / dev / a", _ext(str(int(RUN_ID) + 1))) + "\n"
    code, out, _ = _after_detect(tmp_path, monkeypatch, capsys, None, NO_BEHIND, listing=newer)
    assert (code, out) == (pc.NEWER_RUN, "")


def test_cells_sorted_and_multiple(tmp_path):
    """Mutation: publish only the first cell in `main`'s loop (`todo[:1]`) -> red."""
    _write_cell(
        tmp_path,
        "dev-us",
        "stacks-app",
        stack="stacks/app",
        environment="dev-us",
        changed=True,
    )
    _write_cell(
        tmp_path,
        "dev-eu",
        "stacks-app",
        stack="stacks/app",
        environment="dev-eu",
        changed=True,
    )
    names = [b["name"] for b in _emit(tmp_path)]
    assert names == [
        "shipmate / apply / dev-eu / stacks/app",
        "shipmate / apply / dev-us / stacks/app",
    ]


def test_single_cell_downloaded_flat_still_yields_a_body(tmp_path):
    """`actions/download-artifact` extracts into `path` itself, with no per-artifact
    subdirectory, whenever exactly one artifact matches the pattern
    (`artifacts.length === 1 ? resolvedPath : join(resolvedPath, name)`). A one-cell plan
    therefore lands at `cells/cell.json`, and a glob insisting on the nested layout emits
    nothing: no pending apply check, so the pre-apply snapshot refuses with "nothing to complete
    afterwards"."""
    (tmp_path / "cell.json").write_text(
        json.dumps(
            {
                "stack": "stacks/auth",
                "environment": "dev-eu",
                "changed": True,
            }
        ),
        encoding="utf-8",
    )
    (tmp_path / "plan.txt").write_bytes(PLAN_A)
    (body,) = _emit(tmp_path)
    assert body["name"] == "shipmate / apply / dev-eu / stacks/auth"
    assert body["status"] == "queued"


def test_each_cell_gets_the_digest_of_its_own_plan_text(tmp_path):
    """Mutation: hash the first plan.txt found and reuse it for every cell."""
    _write_cell(
        tmp_path,
        "dev-eu",
        "stacks-app",
        plan_text=PLAN_A,
        stack="stacks/app",
        environment="dev-eu",
        changed=True,
    )
    _write_cell(
        tmp_path,
        "dev-us",
        "stacks-app",
        plan_text=PLAN_B,
        stack="stacks/app",
        environment="dev-us",
        changed=True,
    )
    eu, us = _emit(tmp_path)
    assert json.loads(eu["external_id"])["plan_sha256"] == SHA_A
    assert json.loads(us["external_id"])["plan_sha256"] == SHA_B


def test_digest_is_computed_never_copied_from_the_cell(tmp_path):
    """external_id's plan_sha256 is the digest of plan.txt, not the cell's claim about it.

    Mutation: read the value from the cell with the computed one as a fallback."""
    _write_cell(
        tmp_path,
        "dev-eu",
        "stacks-app",
        stack="stacks/app",
        environment="dev-eu",
        changed=True,
        plan_sha256="b" * 64,
    )
    (body,) = _emit(tmp_path)
    assert json.loads(body["external_id"])["plan_sha256"] == SHA_A


def test_missing_plan_text_fails_loud_and_emits_nothing(tmp_path):
    """A run where every cell has a plan.txt returns every body; removing one cell's
    plan.txt aborts the whole run, so no body is emitted for the sound cell either.

    Mutations: raise unconditionally -- the first assertion reddens; `continue` (or a
    None/"" fallback) instead of raising -- the second does."""
    _write_cell(
        tmp_path,
        "dev-eu",
        "stacks-app",
        stack="stacks/app",
        environment="dev-eu",
        changed=True,
    )
    _write_cell(
        tmp_path,
        "dev-us",
        "stacks-app",
        plan_text=PLAN_B,
        stack="stacks/app",
        environment="dev-us",
        changed=True,
    )
    assert [json.loads(b["external_id"])["plan_sha256"] for b in _emit(tmp_path)] == [
        SHA_A,
        SHA_B,
    ]

    (tmp_path / "cell-summary.dev-us.stacks-app" / "plan.txt").unlink()
    with pytest.raises(SystemExit, match=r"cell-summary\.dev-us\.stacks-app.*has no plan\.txt"):
        _emit(tmp_path)


APP_ID = "4242"


def _record_line(cid, name, external_id, *, status="completed", app=4242):
    return json.dumps(
        {"name": name, "id": cid, "status": status, "app": {"id": app}, "external_id": external_id}
    )


def _ext(plan_run):
    return json.dumps({"plan_run": plan_run, "pr": PR})


def test_only_names_this_run_recorded_count_as_published(monkeypatch):
    """Run 10 against records of runs 10 and 9: as strings `"9" > "10"`, so a string compare reads
    run 9 as newer and refuses. Mutations: compare `plan_run` as a string -> red; drop the App
    filter (`app_runs` returns `parse_jsonl` unfiltered) -> `other-app` counts as published;
    count every recorded name (`run == this_run` -> `True`) -> `older` counts."""
    monkeypatch.setenv("GITHUB_RUN_ID", "10")
    lines = [
        _record_line(1, "shipmate / apply / dev / done", _ext("10")),
        _record_line(2, "shipmate / apply / dev / queued", _ext("10"), status="queued"),
        _record_line(3, "shipmate / apply / dev / older", _ext("9")),
        _record_line(4, "shipmate / apply / dev / other-app", _ext("10"), app=15368),
        _record_line(5, "shipmate / apply / dev / no-id", None),
        _record_line(6, "shipmate / apply / dev / not-json", "not json"),
    ]
    assert pc.published(lines, APP_ID, "10") == {
        "shipmate / apply / dev / done",
        "shipmate / apply / dev / queued",
    }


def test_a_newer_runs_record_on_any_cell_refuses_before_anything_is_emitted(monkeypatch, capsys):
    """A newer run's record on a name this run did not plan still refuses, with exit code 3.
    Mutations: drop the newer-run refusal -> `published` returns `a`; `NEWER_RUN = 1` -> red."""
    monkeypatch.setenv("GITHUB_RUN_ID", "10")
    lines = [
        _record_line(1, "shipmate / apply / dev / a", _ext("10")),
        _record_line(2, "shipmate / apply / dev / gone", _ext("11"), status="queued"),
        _record_line(3, "shipmate / apply / dev / b", _ext("9")),
    ]
    with pytest.raises(SystemExit) as exc_info:
        pc.published(lines, APP_ID, "10")
    refusal = (
        "::error::plan run 11, newer than this run (10), published apply checks on this head "
        "(shipmate / apply / dev / gone); this run publishes nothing over them. That run's summary "
        "writes the gate; if it did not finish, re-plan this pull request (comment shipmate plan "
        "or push).\n"
    )
    assert (exc_info.value.code, capsys.readouterr().err) == (3, refusal)


def test_main_reads_the_listing_and_the_app_from_the_environment(tmp_path, monkeypatch, capsys):
    """The evidence count is every parsed cell, published or not, and so is the record's
    `cells`. Mutations: emit every cell (`done = set()`) -> the published cell is printed;
    `cell_count=len(todo)` -> nothing is printed; `body(..., len(todo))` -> `cells` is 1."""
    for slug in ("stacks-app", "stacks-dns"):
        _write_cell(
            tmp_path,
            "dev-eu",
            slug,
            stack=f"stacks/{slug[7:]}",
            environment="dev-eu",
            changed=True,
        )
    listing = tmp_path / "apply-check-runs.jsonl"
    listing.write_text(
        _record_line(1, "shipmate / apply / dev-eu / stacks/app", _ext(RUN_ID)) + "\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("SHIPMATE_HEAD_SHA", HEAD)
    monkeypatch.setenv("SHIPMATE_CELLS_DIR", str(tmp_path))
    monkeypatch.setenv("SHIPMATE_CHECK_RUNS", str(listing))
    monkeypatch.setenv("SHIPMATE_APP_ID", APP_ID)
    monkeypatch.setenv("SHIPMATE_PLAN_RESULT", "success")
    monkeypatch.setenv("SHIPMATE_PLANNED_CELLS", "2")
    pc.main()
    printed = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert [(b["name"], json.loads(b["external_id"])) for b in printed] == [
        (
            "shipmate / apply / dev-eu / stacks/dns",
            {
                "plan_run": RUN_ID,
                "plan_sha256": SHA_A,
                "pr": PR,
                "base": BASE,
                "cells": 2,
                "action": "synchronize",
                "title": "+? ~? -?",
            },
        )
    ]


PLAN_FAILED = "plan incomplete (plan job: failure); fix the failing plan checks before merging"


def _main(
    tmp_path,
    monkeypatch,
    *,
    cells=2,
    plan_result="success",
    planned="2",
    records=(),
    plan_text=PLAN_A,
):
    """Run `main()` over `cells` changed cells and a check-run listing of `records`, with
    `plan_result` and `planned` as the evidence; `planned=None` leaves the count unset and
    `plan_text=None` writes no plan.txt."""
    for i in range(cells):
        _write_cell(
            tmp_path / "cells",
            "dev",
            f"stacks-c{i}",
            plan_text=plan_text,
            stack=f"stacks/c{i}",
            environment="dev",
            changed=True,
        )
    listing = tmp_path / "apply-check-runs.jsonl"
    listing.write_text("".join(f"{r}\n" for r in records), encoding="utf-8")
    monkeypatch.setenv("SHIPMATE_HEAD_SHA", HEAD)
    monkeypatch.setenv("SHIPMATE_CELLS_DIR", str(tmp_path / "cells"))
    monkeypatch.setenv("SHIPMATE_CHECK_RUNS", str(listing))
    monkeypatch.setenv("SHIPMATE_APP_ID", APP_ID)
    monkeypatch.setenv("SHIPMATE_PLAN_RESULT", plan_result)
    if planned is None:
        monkeypatch.delenv("SHIPMATE_PLANNED_CELLS", raising=False)
    else:
        monkeypatch.setenv("SHIPMATE_PLANNED_CELLS", planned)
    pc.main()


def test_a_failed_plan_job_publishes_nothing_and_warns(tmp_path, monkeypatch, capsys):
    """Two cells summarized, but the plan job failed: a third cell may have no summary at all.
    Mutation: delete the `evidence_gap` call in `pending-checks` (`gap = None`) -> both bodies are
    printed and nothing is warned."""
    _main(tmp_path, monkeypatch, plan_result="failure")
    out, err = capsys.readouterr()
    assert (out, err) == ("", f"::warning::this run publishes no apply check: {PLAN_FAILED}\n")


def _names(*slugs):
    return json.dumps([{"environment": "dev", "stack": f"stacks/{s}"} for s in slugs])


def test_a_planned_cell_with_no_summary_publishes_nothing_whatever_the_count(
    tmp_path, monkeypatch, capsys
):
    """Two summaries for two planned cells, but not of the same cells. Mutation: drop `missing`
    from the `evidence_gap` call -> both bodies are printed."""
    monkeypatch.setenv("SHIPMATE_PLANNED_CELLS_NAMES", _names("c0", "c9"))
    _main(tmp_path, monkeypatch)
    assert capsys.readouterr() == (
        "",
        (
            "::warning::this run publishes no apply check: re-plan this pull request (comment "
            "shipmate plan or push): a planned cell has no plan summary\n"
        ),
    )


def test_a_stack_path_is_escaped_in_the_warning(tmp_path, monkeypatch, capsys):
    """The runner decodes `%0A` in a command, so an author's stack path must not carry it raw.
    Mutation: print `gap` without `command_data` -> `%0A` in place of `%250A`."""
    monkeypatch.setenv("SHIPMATE_PLANNED_CELLS_NAMES", _names("c0", "c1", "50%0A"))
    _main(tmp_path, monkeypatch, plan_result="failure", planned="3")
    assert capsys.readouterr() == (
        "",
        (
            "::warning::this run publishes no apply check: shipmate / plan / dev / stacks/50%250A "
            "has no plan summary; fix its plan or re-plan\n"
        ),
    )


@pytest.mark.parametrize("raw", ["", "not json", '[{"stack": "stacks/c9"}]', "null"])
def test_unreadable_planned_names_are_judged_by_the_count(tmp_path, monkeypatch, capsys, raw):
    """Stdout is the JSONL of bodies, so nothing else may be printed on it; the comment build
    warns about the value. Mutations: drop `or []` after `cell_names` -> a `TypeError`; take the
    names from `summary-comment._missing`, which prints its warning on stdout -> an extra line."""
    monkeypatch.setenv("SHIPMATE_PLANNED_CELLS_NAMES", raw)
    _main(tmp_path, monkeypatch)
    out, err = capsys.readouterr()
    assert [json.loads(line)["name"] for line in out.splitlines()] == [
        "shipmate / apply / dev / stacks/c0",
        "shipmate / apply / dev / stacks/c1",
    ]
    assert err == ""


def test_an_empty_run_with_no_count_publishes_nothing_silently(tmp_path, monkeypatch, capsys):
    """Nothing is withheld, so nothing is warned. Mutation: print the warning whether or not a
    body was withheld (drop `if todo:`) -> red."""
    _main(tmp_path, monkeypatch, cells=0, planned="")
    assert capsys.readouterr() == ("", "")


def test_an_unset_planned_count_publishes_nothing(tmp_path, monkeypatch, capsys):
    """No numeric default: a count nobody reported is not the number of cells this job parsed.
    Mutation: default `SHIPMATE_PLANNED_CELLS` to the cell count (`os.environ.get(...,
    str(len(cells)))`) -> both bodies are printed."""
    _main(tmp_path, monkeypatch, planned=None)
    not_reported = (
        "the planned cell count was not reported, so this run's evidence is unknown; re-plan "
        "before merging"
    )
    assert capsys.readouterr() == (
        "",
        f"::warning::this run publishes no apply check: {not_reported}\n",
    )


def test_a_newer_run_refuses_before_the_evidence_check(tmp_path, monkeypatch, capsys):
    """A run with an evidence gap still refuses over a newer run's checks with `NEWER_RUN`, so the
    summary step exits without holding over them. Mutation: run the gap check before `published`
    (return on a gap first) -> `main()` returns, exit code 3 never raised."""
    monkeypatch.setenv("GITHUB_RUN_ID", "10")
    with pytest.raises(SystemExit) as exc_info:
        _main(
            tmp_path,
            monkeypatch,
            plan_result="failure",
            records=[_record_line(1, "shipmate / apply / dev / stacks/c0", _ext("11"))],
        )
    refusal = (
        "::error::plan run 11, newer than this run (10), published apply checks on this head "
        "(shipmate / apply / dev / stacks/c0); this run publishes nothing over them. That run's "
        "summary writes the gate; if it did not finish, re-plan this pull request (comment "
        "shipmate plan or push).\n"
    )
    assert (exc_info.value.code, capsys.readouterr()) == (3, ("", refusal))


@pytest.mark.parametrize(
    ("plan_result", "planned", "held"),
    [
        ("success", "2", False),
        ("success", "", True),
        ("success", "two", True),
        ("success", "3", True),
        ("success", "1", True),
        ("failure", "2", True),
        ("cancelled", "2", True),
        ("skipped", "2", True),
        ("skipped", "0", True),
    ],
)
def test_two_cells_publish_only_over_complete_evidence(
    tmp_path, monkeypatch, capsys, plan_result, planned, held
):
    """A hand-written table, independent of `gate-state`'s own tests. Mutation: replace the
    `evidence_gap` call with an inline `plan_result != "success"` -> the `("success", "")` row
    publishes."""
    _main(tmp_path, monkeypatch, plan_result=plan_result, planned=planned)
    printed = [json.loads(line)["name"] for line in capsys.readouterr().out.splitlines()]
    assert printed == (
        [] if held else ["shipmate / apply / dev / stacks/c0", "shipmate / apply / dev / stacks/c1"]
    )


def test_an_older_run_refuses_before_reading_any_plan_text(tmp_path, monkeypatch):
    """Its cells could not be published anyway (no plan.txt), but the newer run's checks decide:
    exit `NEWER_RUN`, so the summary step writes no hold over them. Mutation: hash every cell
    summary's plan.txt (`body(...)` over `cell_summaries`) before `published` in `main` -> the
    missing-plan.txt refusal instead of exit 3."""
    monkeypatch.setenv("GITHUB_RUN_ID", "10")
    with pytest.raises(SystemExit) as exc_info:
        _main(
            tmp_path,
            monkeypatch,
            plan_text=None,
            records=[_record_line(1, "shipmate / apply / dev / stacks/c0", _ext("11"))],
        )
    assert exc_info.value.code == 3


def test_a_run_with_an_evidence_gap_reads_no_plan_text(tmp_path, monkeypatch, capsys):
    """Mutation: hash every cell summary's plan.txt (`body(...)` over `cell_summaries`) before the
    gap check in `main` -> the missing-plan.txt refusal."""
    _main(tmp_path, monkeypatch, plan_result="failure", plan_text=None)
    assert capsys.readouterr() == (
        "",
        f"::warning::this run publishes no apply check: {PLAN_FAILED}\n",
    )


def test_a_run_with_an_evidence_gap_still_refuses_a_broken_pull_request_number(
    tmp_path, monkeypatch
):
    """A wiring fault surfaces on every run, not only on one that publishes. Mutation: read
    `env_pr_number()` after the gap check in `main` -> the run returns with a warning."""
    monkeypatch.setenv("SHIPMATE_PR_NUMBER", "")
    with pytest.raises(SystemExit) as exc_info:
        _main(tmp_path, monkeypatch, plan_result="failure")
    assert (
        str(exc_info.value) == "::error::SHIPMATE_PR_NUMBER must be a pull request number (got: '')"
    )


CAP = 65_535
URL = "https://ghe.example.com/acme/demo/actions/runs/32668143791"
TRAILER = (
    "\n\n_Truncated; the plan job's raw log in [the plan run]"
    "(https://ghe.example.com/acme/demo/actions/runs/32668143791) has the full plan._"
)
NO_ROOM = (
    "_Plan too large to show here; the plan job's raw log in [the plan run]"
    "(https://ghe.example.com/acme/demo/actions/runs/32668143791) has the full plan._"
)
CHANGED = {"stack": "stacks/app", "environment": "dev-eu", "changed": True}
LINE = "a" * 99


def _output(tmp_path, plan):
    """`check_output` of a changed cell whose plan.txt holds the bytes `plan`."""
    return pc.check_output(CHANGED, plan, URL)


def _emit_changed(tmp_path, plan):
    """The one body `main()` prints for a changed cell whose plan.txt holds the bytes `plan`."""
    _write_cell(tmp_path, "dev-eu", "stacks-app", plan_text=plan, **CHANGED)
    (body,) = _emit(tmp_path)
    return body


def test_the_title_is_the_plans_counts(tmp_path):
    """Mutation: title the check with `state(cell)` over the cell without its counts -> red."""
    tallied = b"  # null_resource.a will be created\n\nPlan: 2 to add, 1 to change, 0 to destroy.\n"
    assert _output(tmp_path, tallied)["title"] == "+2 ~1 -0"
    assert _output(tmp_path, PLAN_A)["title"] == "+? ~? -?"


# 655 lines of 99 characters plus a last line: 65,500 + 23 = 65,523 characters, which a
# 12-character "```diff\n...\n```" fence brings to exactly CAP.
AT_CAP = (LINE + "\n") * 655 + "b" * 23


def test_a_plan_whose_fenced_form_is_exactly_the_cap_is_emitted_whole(tmp_path):
    """Mutation: cap at 65,534 -> red (the cut form)."""
    summary = _output(tmp_path, (AT_CAP + "\n").encode())["summary"]
    assert summary == "```diff\n" + AT_CAP + "\n```"
    assert len(summary.encode()) == CAP


def test_one_byte_over_the_cap_is_cut_at_a_line_and_links_this_run(tmp_path):
    """The trailer is compared whole, `current_run_url()` from a non-github.com server. Mutations:
    cap at 65,536 -> red (emitted whole); build the link from a hardcoded `https://github.com`
    -> red; drop the trailer -> red."""
    body = _emit_changed(tmp_path, (AT_CAP + "b\n").encode())
    # 65,535 - 12 (fence) - 134 (trailer) = 65,389 bytes of room: 653 whole lines.
    expected = "```diff\n" + "\n".join([LINE] * 653) + "\n```" + TRAILER
    assert body["output"] == {"title": "+? ~? -?", "summary": expected}
    assert len(expected.encode()) <= CAP


def test_a_cut_plans_digest_covers_the_whole_file(tmp_path):
    """The digest was computed once, off the tree, over the bytes written here. Mutation: hash
    the cut summary in place of plan.txt -> red."""
    body = _emit_changed(tmp_path, (AT_CAP + "b\n").encode())
    assert body["output"]["summary"].endswith(TRAILER)
    assert json.loads(body["external_id"])["plan_sha256"] == (
        "42abbb4045b00081811c4505a4e142e681a1f18322ea0cb9651f65eebdf7f827"
    )


def test_a_plan_over_the_cap_in_bytes_but_not_characters_is_cut(tmp_path):
    """3,200 lines of ten `é`: 35,200 characters, 67,200 UTF-8 bytes. The room is 65,535 less
    the 12-byte empty fence and the 134-byte trailer, 65,389 bytes: 3,113 whole 21-byte lines.
    Mutation: measure with `len(str)` (summary-comment's `_bytes = len`) -> emitted whole, red."""
    summary = _output(tmp_path, (("é" * 10 + "\n") * 3200).encode())["summary"]
    assert summary == "```diff\n" + "\n".join(["é" * 10] * 3113) + "\n```" + TRAILER


def test_the_fence_is_longer_than_a_backtick_run_in_the_plan_whole_and_cut(tmp_path):
    """Mutation: a fixed three-backtick fence (`f = "```"`) -> both red."""
    run = b'  + body = "`````"\n'
    assert _output(tmp_path, run)["summary"] == '``````diff\n+   body = "`````"\n``````'
    cut = _output(tmp_path, run + (AT_CAP + "b\n").encode())["summary"]
    assert cut.startswith('``````diff\n+   body = "`````"\n')
    assert cut.endswith("\n``````" + TRAILER)


def test_a_fence_as_long_as_the_cap_leaves_only_the_link(tmp_path):
    """A line of 40,000 backticks needs a 40,001-backtick fence, twice over the cap. Mutation:
    delete the final guard (both conditions) -> red."""
    summary = _output(tmp_path, b"`" * 40_000 + b"\n")["summary"]
    assert summary == NO_ROOM
    assert len(summary.encode()) <= CAP


def test_a_first_line_longer_than_the_room_leaves_only_the_link(tmp_path):
    """No whole line fits, so no empty fence shows. Mutation: drop `not kept or` from the final
    guard -> an empty fence and the trailer, red."""
    summary = _output(tmp_path, b"a" * 70_000 + b"\n")["summary"]
    assert summary == NO_ROOM


def test_a_long_fence_before_lines_that_fit_leaves_only_the_link(tmp_path):
    """A 40,000-backtick first line makes the room negative, so the cut is an over-cap
    candidate. Mutation: delete the final size guard -> the candidate is emitted, red."""
    plan = b"`" * 40_000 + b"\n" + (LINE.encode() + b"\n") * 300
    assert _output(tmp_path, plan)["summary"] == NO_ROOM


def test_a_first_line_of_exactly_the_room_is_kept(tmp_path):
    """The room is 65,535 - 12 (fence) - 134 (trailer) = 65,389 bytes, and the first line's
    newline is byte 65,390. Mutation: slice to `[:room]` -> no newline, only the link, red."""
    first = "a" * 65_389
    summary = _output(tmp_path, (first + "\n" + (LINE + "\n") * 10).encode())["summary"]
    assert summary == "```diff\n" + first + "\n```" + TRAILER
    assert len(summary.encode()) == CAP


def test_each_changed_cells_plan_text_is_read_once(tmp_path, monkeypatch):
    """The digest, the counts and the fenced prefix all come from one read of plan.txt, so the
    three cannot describe two different files. A no-change cell's text is read once too, for its
    digest. Mutation: re-read the file for the fenced prefix (`open(txt).read(...)` in
    `check_output`) -- two opens, red."""
    _write_cell(tmp_path, "dev-eu", "stacks-app", **CHANGED)
    _write_cell(
        tmp_path,
        "dev-eu",
        "stacks-dns",
        PLAN_B,
        stack="stacks/dns",
        environment="dev-eu",
        changed=False,
    )
    reads = []
    real_read_bytes, real_open = pathlib.Path.read_bytes, open

    def read_bytes(self):
        if self.name == "plan.txt":
            reads.append(self.parent.name)
        return real_read_bytes(self)

    def opened(file, *args, **kwargs):
        if pathlib.Path(file).name == "plan.txt":
            reads.append(pathlib.Path(file).parent.name)
        return real_open(file, *args, **kwargs)

    monkeypatch.setattr(pathlib.Path, "read_bytes", read_bytes)
    monkeypatch.setattr("builtins.open", opened)
    assert len(_emit(tmp_path)) == 2
    assert sorted(reads) == ["cell-summary.dev-eu.stacks-app", "cell-summary.dev-eu.stacks-dns"]


#: sha256 of each body, serialized with sorted keys, that the engine published before
#: `pending-checks` read each plan text once: the previous revision's bodies, recomputed with the
#: check name env first after they reproduced the captured digests under the stack-first name,
#: then recomputed under the `shipmate / apply / ` name after the old-name bodies reproduced them,
#: then recomputed with the record's `base` added after dropping `base` from each body reproduced
#: the previous digests.
_BODY_DIGESTS = {
    "crlf": "976bac76758901658ed16f1973f78d603187e72251efbc8462490481492db65c",
    "cr": "ee10f12eaa2f796f5443ddb2f89639cc8f1e7334428373dead9456ce58f44eaf",
    "big": "31c76a851d44b46c025179a6093b4fa7dc89b1cfe9e6d679ecace172623dcf9f",
    "cr_tally": "7e3b644fa6a8d85460933dd44161cb9486c0839135a99418a792dd508facf23b",
    "edge": "3f2d13c81a7f583ec79e69d94a4c84c5798a684744f8ea109121dc228eb3cbf4",
}
_RIDER_TEXTS = {
    "crlf": b"  # a will be created\r\n  + x = 1\r\n\r\n"
    b"Plan: 1 to add, 0 to change, 0 to destroy.\r\n",
    "cr": b'  # a will be created\r\n  + x = "a\rb"\n'
    b"Plan: 1 to add, 0 to change, 0 to destroy.\r\n",
    "big": (b"  + line with a cr\r\n" * (CAP // 18))
    + b"Plan: 2 to add, 0 to change, 1 to destroy.\r\n",
    "cr_tally": b'  + x = "a\rPlan: 1 to add, 0 to change, 0 to destroy.\nPlan: 3 to add, 0 to '
    b"change, 0 to destroy.\n",
    "edge": b"x" * (CAP - 1) + b"\r\n" + b"Plan: 1 to add, 0 to change, 0 to destroy.\n",
}


@pytest.mark.parametrize("name", sorted(_RIDER_TEXTS))
def test_a_plan_text_with_cr_line_ends_publishes_the_same_body_as_before(tmp_path, name):
    """CRLF line ends, a lone CR inside a value, a plan cut at the cap, a CRLF straddling the
    cap, and a tally line after a lone CR: the title counts and the fence read the text as the
    earlier two-read form did, so the published body is byte-identical. Mutations: drop the CR
    translation of the fenced prefix -- `crlf` red; split the counts on universal newlines
    (`splitlines()`) -- `cr_tally` red."""
    d = tmp_path / "cell"
    d.mkdir()
    (d / "plan.txt").write_bytes(_RIDER_TEXTS[name])
    body = pc.body(
        "shipmate / apply / dev-eu / stacks/app",
        d / "cell.json",
        CHANGED,
        "a" * 40,
        "1",
        {"pr": "7", "base": BASE, "cells": 1, "action": "synchronize"},
        "https://x/run",
    )
    digest = hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()
    assert digest == _BODY_DIGESTS[name]


#: The widest record, at each field's bound: a 20-digit run id (`_shipmate.is_run_id`, which
#: `_plan_run` applies, accepts 20 digits), the 8-hex base digest (`apply-gate.base_digest`),
#: 256 cells (`build-matrix.cap_cells` refuses more changed cells before the behind split), the
#: longest event action an autoplan runs on, and a draft payload. No producer bounds the pull
#: request or the counts at this width: they are taken at 6 and 4 digits. It is 255 characters,
#: exactly the cap; a 7-digit pull request or a 5-digit count overflows, and the run publishes no
#: apply check.
_WIDEST = {
    "plan_run": "9" * 20,
    "plan_sha256": "a" * 64,
    "pr": "999999",
    "base": "0d6e4079",
    "cells": 256,
    "action": "ready_for_review",
    "draft": True,
    "title": "+9999 ~9999 -9999, 9999 import, 9999 forget",
}


def test_the_widest_record_fits_under_githubs_cap_whole():
    """GitHub truncates an `external_id` over 255 characters into JSON no reader decodes.
    Mutation: restore the default `json.dumps` separators -- red (the string differs); raise
    `EXTERNAL_ID_CAP` past 255 -- red; lower it below 255 -- the widest record refuses, red."""
    text = pc.external_id(_WIDEST)
    assert text == (
        '{"plan_run":"99999999999999999999","plan_sha256":"' + "a" * 64 + '","pr":"999999",'
        '"base":"0d6e4079","cells":256,"action":"ready_for_review","draft":true,'
        '"title":"+9999 ~9999 -9999, 9999 import, 9999 forget"}'
    )
    assert len(text) == 255
    assert pc.EXTERNAL_ID_CAP == 255


def test_a_record_over_the_cap_refuses():
    """Mutation: return the record however long -- red."""
    with pytest.raises(SystemExit) as exc:
        pc.external_id({**_WIDEST, "action": "x" * 200})
    assert str(exc.value.code) == (
        "::error::the apply check record is 439 characters, over GitHub's 255-character "
        "external_id cap"
    )


def test_a_cell_missing_a_key_fails_loud(tmp_path):
    """Mutation: drop `"changed"` from `PLAN_CELL_KEYS` -- a `KeyError` instead of the
    `SystemExit`."""
    d = tmp_path / "cell-summary.dev-eu.stacks-app"
    d.mkdir()
    (d / "cell.json").write_text(
        json.dumps({"stack": "stacks/app", "environment": "dev-eu"}), encoding="utf-8"
    )
    (d / "plan.txt").write_text("plan", encoding="utf-8")
    with pytest.raises(SystemExit) as exc_info:
        _emit(tmp_path)
    cell_json = os.path.join(str(tmp_path), "cell-summary.dev-eu.stacks-app", "cell.json")
    assert str(exc_info.value) == (
        f"::error::cell summary {cell_json} missing keys ['changed'] -- plan-cell and the "
        "summary job must run the same engine revision; re-pin every engine reference to one "
        "commit, then re-plan (comment shipmate plan or push)"
    )


TIP, SINCE = "c" * 40, "d" * 40
_BEHIND = {
    "base": "main",
    "tip": TIP,
    "since": SINCE,
    "commits": {"abc1234": "edit workers (#41)"},
    "cells": [
        {
            "stack": "stacks/workers",
            "environment": "dev-eu",
            "cause": "changed",
            "shas": ["abc1234"],
            "more": 0,
        },
        {"stack": "modules/net", "environment": "prod", "cause": "changed", "shas": [], "more": 0},
    ],
}
_WORKERS_SUMMARY = (
    "⏪ stacks/workers / dev-eu is behind main: `abc1234` edit workers (#41) changed it since "
    "this branch left main. A plan of this branch would leave out changes from main that affect "
    "it. Update the branch from main.\n\nThis cell is not planned until the branch is updated "
    "from main."
)
_NET_SUMMARY = (
    "⏪ modules/net / prod is behind main: merging main into this branch marks this stack as "
    "changed (base commits `ddddddd..ccccccc`). A plan of this branch would leave out changes from "
    "main that affect it. Update the branch from main.\n\nThis cell is not planned until the "
    "branch is updated from main."
)


def _emit_behind(tmp_path, monkeypatch, behind=_BEHIND, records=()):
    """`main()`'s bodies for one changed cell summary and the behind report `behind`, over a
    check-run listing of `records`."""
    monkeypatch.setenv("SHIPMATE_BEHIND", json.dumps(behind))
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        _main(tmp_path, monkeypatch, cells=1, planned="1", records=records)
    return [json.loads(line) for line in out.getvalue().splitlines()]


def test_a_behind_cell_gets_a_queued_check_with_a_record_and_no_digest(tmp_path, monkeypatch):
    """Each behind cell gets one queued body naming its base commits. Its record names this run
    and `behind: true`, and carries neither a digest (no plan exists) nor a title (no apply
    restores one). `cells` counts summaries and behind cells, in every record of the run.

    Mutations: count only the cell summaries in `cells` -- 1, red; add `"title"` to the behind
    record -- red; render the summary without `behind_line` -- red; drop the trailing sentence
    -- red; restore `behind_line`'s `the main changes` wording -- red."""
    bodies = _emit_behind(tmp_path, monkeypatch)
    assert [json.loads(b["external_id"])["cells"] for b in bodies] == [3, 3, 3]
    workers = bodies[1]
    assert workers == {
        "name": "shipmate / apply / dev-eu / stacks/workers",
        "head_sha": HEAD,
        "status": "queued",
        "external_id": (
            f'{{"plan_run":"{RUN_ID}","pr":"{PR}","base":"{BASE}","cells":3,"action":"synchronize",'
            '"behind":true}'
        ),
        "output": {"title": "Behind main: update the branch", "summary": _WORKERS_SUMMARY},
    }
    assert bodies[2]["name"] == "shipmate / apply / prod / modules/net"
    assert bodies[2]["output"] == {
        "title": "Behind main: update the branch",
        "summary": _NET_SUMMARY,
    }


def test_a_draft_payload_records_draft_on_a_behind_cell(tmp_path, monkeypatch, _push_event):
    """Mutation: drop the `draft` entry of `main`'s `run` -- red. Mutation: write
    `"draft": True` in `main`'s `run` whatever `event_draft()` answers -- the non-draft
    behind test and the non-draft whole-body tests redden."""
    _push_event.write_text(
        json.dumps({"action": "synchronize", "pull_request": {"draft": True}}), encoding="utf-8"
    )
    workers = _emit_behind(tmp_path, monkeypatch)[1]
    assert workers["external_id"] == (
        f'{{"plan_run":"{RUN_ID}","pr":"{PR}","base":"{BASE}","cells":3,"action":"synchronize",'
        '"draft":true,"behind":true}'
    )


def _as_check_runs(bodies):
    """`bodies` as the App's check runs on the head, ids in order."""
    return [json.dumps({**b, "id": i, "app": {"id": int(APP_ID)}}) for i, b in enumerate(bodies, 1)]


def test_the_behind_record_reads_back_through_the_apply_readers(tmp_path, monkeypatch):
    """The record this script writes is the one `apply-gate.behind_names` reads, and the run it
    names is complete: its published names equal every record's `cells`.

    Mutations: write `"behind": "true"` -- no behind name, red; leave the behind cells out of
    `cells` -- the run is incomplete, red."""
    runs = _as_check_runs(_emit_behind(tmp_path, monkeypatch))
    assert pc.ag.behind_names(runs, APP_ID) == {
        "shipmate / apply / dev-eu / stacks/workers",
        "shipmate / apply / prod / modules/net",
    }
    assert pc.ag.incomplete_runs(runs, APP_ID) == {}


def test_a_published_behind_check_is_not_published_again(tmp_path, monkeypatch):
    """A re-run of the summary skips a behind check this run already published, and a newer
    run's record refuses with `NEWER_RUN`, as for any cell.

    Mutation: publish every behind cell whatever `published` says -- two bodies, red."""
    mine = _record_line(
        9,
        "shipmate / apply / dev-eu / stacks/workers",
        json.dumps({"plan_run": RUN_ID, "behind": True}),
        status="queued",
    )
    bodies = _emit_behind(tmp_path, monkeypatch, records=[mine])
    assert [b["name"] for b in bodies] == [
        "shipmate / apply / dev / stacks/c0",
        "shipmate / apply / prod / modules/net",
    ]
    newer = _record_line(
        10,
        "shipmate / apply / dev-eu / stacks/workers",
        _ext(str(int(RUN_ID) + 1)),
        status="queued",
    )
    with pytest.raises(SystemExit) as e:
        _emit_behind(tmp_path / "again", monkeypatch, records=[newer])
    assert e.value.code == pc.NEWER_RUN


def test_a_long_base_branch_keeps_the_record_under_the_cap(tmp_path, monkeypatch):
    """The base branch goes in the check title whole, and in each record only as its 8-hex
    digest, so a 255-character branch keeps the record bounded. The digest of 255 `b`s is
    hand-written, computed once off the tree. Mutation: record the ref in place of its digest --
    over the cap, red."""
    base = "b" * 255
    monkeypatch.setenv("SHIPMATE_BASE_REF", base)
    bodies = _emit_behind(tmp_path, monkeypatch, behind={**_BEHIND, "base": base})
    assert bodies[1]["output"]["title"] == f"Behind {base}: update the branch"
    assert [json.loads(b["external_id"])["base"] for b in bodies] == ["7bfe48f6"] * 3
    assert all(len(b["external_id"]) <= pc.EXTERNAL_ID_CAP for b in bodies)


@pytest.mark.parametrize("raw", ["", "not json", json.dumps({**_BEHIND, "tip": ""})])
def test_an_unreadable_behind_value_publishes_nothing(tmp_path, monkeypatch, capsys, raw):
    """A behind report that does not read is an evidence gap: a behind cell nobody can see would
    get no check. Mutation: read an unreadable value as no behind cell -- the cell summary's body
    is printed, red."""
    monkeypatch.setenv("SHIPMATE_BEHIND", raw)
    _main(tmp_path, monkeypatch, cells=1, planned="1")
    out, err = capsys.readouterr()
    assert (out, err) == (
        "",
        f"::warning::this run publishes no apply check: {pc.gs.BEHIND_UNREAD}\n",
    )


def test_an_earlier_attempts_plan_check_does_not_stand_for_a_behind_cell(tmp_path, monkeypatch):
    """Every attempt of a run shares its run id. Attempt 1 published a plan check for
    `stacks/workers` that completed; this attempt finds the cell behind, so its behind check is
    published over it.

    Mutation: skip every name this run published (`not in done`) -- no behind body, red."""
    earlier = _record_line(
        9,
        "shipmate / apply / dev-eu / stacks/workers",
        json.dumps({"plan_run": RUN_ID, "plan_sha256": SHA_A, "pr": PR}),
    )
    bodies = _emit_behind(tmp_path, monkeypatch, records=[earlier])
    assert [b["name"] for b in bodies] == [
        "shipmate / apply / dev / stacks/c0",
        "shipmate / apply / dev-eu / stacks/workers",
        "shipmate / apply / prod / modules/net",
    ]


def test_a_cell_an_earlier_attempt_found_behind_gets_a_plan_check(tmp_path, monkeypatch):
    """Attempt 1 of this run found `stacks/c0` behind and published its behind check; this
    attempt plans the cell, so its queued plan check is published over the behind record.

    Mutation: skip every name this run published (`not in done`) -- no `stacks/c0` body,
    red."""
    earlier = _record_line(
        9,
        "shipmate / apply / dev / stacks/c0",
        json.dumps({"plan_run": RUN_ID, "behind": True}),
        status="queued",
    )
    bodies = _emit_behind(tmp_path, monkeypatch, records=[earlier])
    assert [b["name"] for b in bodies] == [
        "shipmate / apply / dev / stacks/c0",
        "shipmate / apply / dev-eu / stacks/workers",
        "shipmate / apply / prod / modules/net",
    ]
    assert bodies[0]["status"] == "queued"
    assert "behind" not in json.loads(bodies[0]["external_id"])


def test_the_summary_reads_a_bounded_prefix_and_the_digest_the_whole_file(tmp_path, monkeypatch):
    """The summary decodes only a prefix of the plan text, never a second whole copy, and the
    digest covers the whole file. 1,000,000 bytes of ASCII lines then the byte 0xFF, which a
    whole decode refuses, show where the prefix read stops. `counts_of` reads the whole text
    and refuses that byte, as it did before the plan text was read once, so a double stands in
    for it. The digest was computed once, off the tree. Mutation: decode the whole text for the
    prefix (`raw.decode("utf-8")[: CHECK_OUTPUT_CAP + 1]`) -- red."""

    def counts_of(lines):
        return (1, 0, 0, 0, 0)

    monkeypatch.setattr(pc.sc, "counts_of", counts_of)
    body = _emit_changed(tmp_path, ((LINE + "\n") * 10_000).encode() + b"\xff")
    assert body["output"]["title"] == "+1 ~0 -0"
    assert body["output"]["summary"].endswith(TRAILER)
    assert json.loads(body["external_id"])["plan_sha256"] == (
        "6bec3c7c34b6f1ed2f7833c8f8bcc17aa3bb6fd865587d11e0faec55362fc0ef"
    )
