import json
import os
import pathlib

import pytest
from _detect_fixtures import (
    APP_ID,
    BASE_TIP,
    HELD_CASES,
    MINIMAL_TABLE,
    PLAN_SHA,
    PR_NUMBER,
    RUN_ENV,
    _apply_check,
    _record,
    answering_run_graph,
    base_answers,
    behind_check,
    behind_message,
    check_run,
    dispatched_plan,
    fake_clock,
    first_stage,
    forbid_shared_runner,
    foreign_message,
    held,
    held_check,
    holder_answers,
    partial_message,
    plan_listing_urls,
    plan_polls,
    retitled_check,
    routed,
    run_graph_capture,
    spy_env_config,
    stage_map,
    stub_base_changed,
    stub_read_locks,
    stub_read_table,
    wave_cells,
)
from _loader import detect_report, github_outputs, load_script
from _shipmate import run_annotated

aad = load_script("apply-detect")

HEAD = "a" * 40
CHECK_RUNS_URL = f"repos/o/r/commits/{HEAD}/check-runs?filter=all&per_page=100"
_LISTING = "repos/o/r/actions/workflows/shipmate.yml/runs?event=workflow_dispatch&status="
PLAN_LISTINGS = [
    f"{_LISTING}requested&per_page=100&page=1",
    f"{_LISTING}pending&per_page=100&page=1",
    f"{_LISTING}queued&per_page=100&page=1",
    f"{_LISTING}waiting&per_page=100&page=1",
    f"{_LISTING}in_progress&per_page=100&page=1",
]


def test_cells_are_the_tree_candidates_whose_check_is_on_the_head_in_every_env():
    # Membership is the head's apply checks across all envs, not one plan run's artifact names:
    # `stacks/platform` is in the dev-eu tree but carries only a plan check, and `stacks/app` is
    # work in two envs.
    names = {
        "shipmate / apply / dev-eu / stacks/app",
        "shipmate / apply / dev-eu / stacks/dns",
        "shipmate / apply / dev-us / stacks/app",
        "plan / stacks/platform / dev-eu",
    }
    stacks_by_env = {
        "dev-eu": ["stacks/app", "stacks/dns", "stacks/platform"],
        "dev-us": ["stacks/app"],
    }
    cells = aad.cells_from_checks(names, stacks_by_env, dict.fromkeys(stacks_by_env["dev-eu"], []))
    assert sorted((c["environment"], c["stack"]) for c in cells) == [
        ("dev-eu", "stacks/app"),
        ("dev-eu", "stacks/dns"),
        ("dev-us", "stacks/app"),
    ]


def test_cells_forward_construct_the_check_name_and_never_parse_it():
    # `components/app` contains the '/' that makes a split-on-'/' parse wrong, and `a / b` holds
    # the ' / ' separator itself. Construction from the path binds each cell to its own check.
    stacks_by_env = {"dev-eu": ["components/app", "a / b", "stacks/unplanned"]}
    names = {"shipmate / apply / dev-eu / components/app", "shipmate / apply / dev-eu / a / b"}
    cells = aad.cells_from_checks(names, stacks_by_env, dict.fromkeys(stacks_by_env["dev-eu"], []))
    assert [c["stack"] for c in cells] == ["components/app", "a / b"]


def test_cells_take_the_workload_from_the_tags():
    # Never from the check name, which carries no workload.
    cells = aad.cells_from_checks(
        {
            "shipmate / apply / dev-eu / stacks/app",
            "shipmate / apply / dev-eu / stacks/dns",
            "shipmate / apply / dev-us / stacks/app",
        },
        {"dev-eu": ["stacks/app", "stacks/dns"], "dev-us": ["stacks/app"]},
        {"stacks/app": ["workload/net-edge"], "stacks/dns": ["env/dev-eu"]},
    )
    assert cells == [
        {
            "stack": "stacks/app",
            "environment": "dev-eu",
            "workload": "net-edge",
        },
        {"stack": "stacks/dns", "environment": "dev-eu", "workload": ""},
        {
            "stack": "stacks/app",
            "environment": "dev-us",
            "workload": "net-edge",
        },
    ]


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("shipmate / apply / stacks/app / dev", []),
        ("shipmate / apply / dev / stacks/app", [("dev", "stacks/app")]),
    ],
)
def test_only_the_env_first_check_enrols_a_cell(name, expected):
    """A pending check named stack first is not read. Mutation: `paths_with_checks` also
    matches `shipmate / apply / <path> / <env>` -- the stack-first case yields the cell."""
    cells = aad.cells_from_checks({name}, {"dev": ["stacks/app"]}, {"stacks/app": []})
    assert [(c["environment"], c["stack"]) for c in cells] == expected


def test_env_without_a_check_contributes_nothing():
    cells = aad.cells_from_checks(
        {"shipmate / apply / dev-eu / stacks/app"},
        {"dev-eu": ["stacks/app"], "prod": ["stacks/app"]},
        {"stacks/app": []},
    )
    assert all(c["environment"] == "dev-eu" for c in cells)


def test_slug_alike_paths_never_enrol_each_other():
    """`a/b` and `a-b` slug identically, and both are in the tree. Only `a-b` carries an apply
    check, so only `a-b` is work. A pull request adding `a-b` beside an unchanged `a/b` never
    shows the pair to build-matrix's plan-time collision guard, so nothing resolving a name back
    to a path is the whole protection: there is no slug to collide over any more."""
    cells = aad.cells_from_checks(
        {"shipmate / apply / dev-eu / a-b"}, {"dev-eu": ["a/b", "a-b"]}, {"a/b": [], "a-b": []}
    )
    assert [c["stack"] for c in cells] == ["a-b"]


def test_a_forged_completed_check_does_not_mark_a_cell_applied(tmp_path, monkeypatch):
    """A completed+success check of the same name from another identity (github-actions, app id
    15368) must not count the cell as applied. It is also the newer run of that name, so only
    the App filter keeps the cell in, and bare_main() is what feeds that filter its app id -- so
    this is the behavioural pin on the threading test_detect_app_scoping only sees
    structurally."""
    parsed = _run_main(
        tmp_path,
        monkeypatch,
        envs=["dev-eu"],
        decision="APPROVED",
        checks=[
            _apply_check("stacks/app", "dev-eu", cells=1),
            check_run(name="shipmate / apply / dev-eu / stacks/app", id=2, app={"id": 15368}),
        ],
    )
    assert [c["stack"] for c in wave_cells(parsed)] == ["stacks/app"]


def test_membership_is_read_over_the_whole_tree_with_no_other_keyword(tmp_path, monkeypatch):
    """Mutations: leave `require_env_tag=False` at the `env_membership` call -- TypeError;
    pass `all_stacks=False`."""
    membership = []
    _run_main(tmp_path, monkeypatch, envs=["dev-eu"], decision="APPROVED", membership=membership)
    assert membership == [((), {"all_stacks": True})]


def test_reuses_single_sourced_helpers():
    """The `is not None` lines pin only that the bare form's helpers still exist under these
    names; the behavioural bare_main() tests above pin that it calls them. Stage bucketing
    lives in waves, shared with deploy-detect, so this module never
    loads deploy-detect.

    Mutation: add a module-level `dd = None` to apply-detect -- the `dd` line reddens."""
    assert aad.paths_with_checks is not None
    assert aad.cells_for_env is not None
    assert aad.with_plan_runs is not None
    assert aad.wv.stage_outputs is not None
    assert not hasattr(aad, "dd")
    assert not hasattr(aad, "cells_from_artifacts")


ALL_PENDING = ["dev-eu", "dev-us", "prod-eu"]


@pytest.mark.parametrize(
    ("decision", "expected"),
    [
        ("NONE", []),
        ("APPROVED", []),
        ("REVIEW_REQUIRED", ["prod-eu"]),
        ("CHANGES_REQUESTED", ALL_PENDING),
    ],
)
def test_main_holds_per_the_review_decision(tmp_path, monkeypatch, decision, expected):
    """Mutations: drop `exempt` from the `_review_reason` call -- REVIEW_REQUIRED holds dev-eu
    and dev-us too; `if not az._review_reason(...)` -- every row inverts;
    `sorted(..., reverse=True)` -- the multi-env rows reorder; drop `CHANGES_REQUESTED` from
    `authorize.RULE_DECISIONS` -- that row fails the run."""
    _run_main(
        tmp_path, monkeypatch, envs=ALL_PENDING, cells=3, exempt="dev-eu,dev-us", decision=decision
    )
    assert detect_report()["review_held_envs"] == expected


@pytest.mark.parametrize(
    ("decision", "expected"),
    [
        ("NONE", []),
        ("APPROVED", []),
        # With nothing exempted, an unreviewed pull request holds every env. An empty list
        # short-circuiting to "hold nothing" is what lets an exempt-list action input wider
        # than the repository variable apply every pending environment unreviewed.
        ("REVIEW_REQUIRED", ALL_PENDING),
        ("CHANGES_REQUESTED", ALL_PENDING),
    ],
)
def test_main_holds_everything_unreviewed_when_no_env_is_exempt(
    tmp_path, monkeypatch, decision, expected
):
    """Mutations: `if not az._review_reason(...)` -- every row inverts;
    `sorted(..., reverse=True)` -- the multi-env rows reorder."""
    _run_main(tmp_path, monkeypatch, envs=ALL_PENDING, cells=3, decision=decision)
    assert detect_report()["review_held_envs"] == expected


def _membership_double(tree, tags, calls):
    """`env_membership` returning `(tree, tags)`, appending each call's `(args, kwargs)` to
    `calls` when one is given. The real signature, so a keyword `env_membership` no longer
    takes raises here as it would on a runner."""

    def _membership(all_stacks=False, base="", check_names=True):
        return tree, tags

    def _record(*args, **kwargs):
        if calls is not None:
            calls.append((args, kwargs))
        return _membership(*args, **kwargs)

    return _record


def _run_main(
    tmp_path,
    monkeypatch,
    *,
    envs,
    order=None,
    targeted=(),
    exempt=None,
    decision=None,
    checks=None,
    tree=None,
    tags=None,
    urls=None,
    table=None,
    reads=None,
    membership=None,
    deps=None,
    dot=None,
    cells=1,
    locks=None,
    lock_reads=None,
    changed=(),
    base_calls=None,
    answers=None,
):
    """main() with an empty SHIPMATE_ENV, which is bare_main(), over the head's apply checks,
    with everything the script reaches from GitHub or Terramate stubbed. Defaults to one
    pending `stacks/app` check per env in `envs`, all of one plan run that declares `cells`.
    Returns parsed GITHUB_OUTPUT, and appends each `gh api` path requested to `urls` when one is
    given.

    `order`, `targeted` and `exempt` are folded into the stubbed table rather than stubbed
    on `wv`: all three are fields of the mapping this path loads, so a double on any reader
    would mask a caller that stopped passing the table. One entry is appended to `reads` per
    `read_table` call. Each `env_membership` call appends its `(args, kwargs)` to `membership`
    when one is given. `deps` replaces the run-graph, which defaults to the tree's stacks with
    no edges, and `tags` the tag map, which defaults to no tags for each of them. `dot`,
    run-graph text, keeps `run_graph_deps` real and answers its Terramate call instead. `locks`
    and `lock_reads` go to `stub_read_locks`. The pull request and base tip reads answer
    `answers` (default `base_answers`), and the overlap `changed` (`stub_base_changed`, each
    call appended to `base_calls`)."""
    out = tmp_path / "out"
    for k, v in {
        "GITHUB_REPOSITORY": "o/r",
        "SHIPMATE_ENV": "",
        "SHIPMATE_HEAD_SHA": HEAD,
        "SHIPMATE_PR_NUMBER": PR_NUMBER,
        "GITHUB_OUTPUT": str(out),
        "SHIPMATE_APP_ID": APP_ID,
        **RUN_ENV,
    }.items():
        monkeypatch.setenv(k, v)
    if decision is None:
        monkeypatch.delenv("SHIPMATE_REVIEW_DECISION", raising=False)
    else:
        monkeypatch.setenv("SHIPMATE_REVIEW_DECISION", decision)
    if exempt is not None:
        reviewed = dict(table or MINIMAL_TABLE)
        entries = {e: dict(v) for e, v in dict(reviewed.get("environments", {})).items()}
        for env in exempt.split(","):
            entries.setdefault(env, {})["review"] = False
        reviewed["environments"] = entries
        table = reviewed
    if checks is None:
        checks = [_apply_check("stacks/app", e, cells=cells) for e in envs]
    jsonl = "\n".join(json.dumps(c) for c in checks)
    requested = [] if urls is None else urls
    body = routed(dict(base_answers("o/r") if answers is None else answers), lambda: jsonl)

    def _run(args):
        # Every terramate call must be stubbed, because CI installs uv alone: a real
        # invocation passes on a developer machine and fails there.
        assert args[0] == "gh", args
        url = next(a for a in args if a.startswith("repos/"))
        requested.append(url)
        return body(url)

    stub_base_changed(monkeypatch, aad.bm, changed, base_calls)

    tree = tree or {e: ["stacks/app"] for e in envs}
    deps = deps or {p: set() for ps in tree.values() for p in ps}
    runner = _run
    if dot is None:
        monkeypatch.setattr(aad.bm, "run_graph_deps", lambda: deps)
    else:
        runner = answering_run_graph(_run, dot)
    monkeypatch.setattr(aad, "_run", runner)
    monkeypatch.setattr(aad.bm, "_run", runner)
    forbid_shared_runner(monkeypatch)
    monkeypatch.setattr(
        aad.bm,
        "env_membership",
        _membership_double(tree, tags or {p: [] for ps in tree.values() for p in ps}, membership),
    )
    stub_read_table(monkeypatch, (aad.bm.ec,), table, order, targeted, reads)
    stub_read_locks(monkeypatch, aad.cl, locks, lock_reads)
    aad.main()
    return github_outputs(out)


def _wave_envs(parsed):
    return sorted(c["environment"] for c in wave_cells(parsed))


def test_main_wires_the_tag_map_into_the_cells(tmp_path, monkeypatch):
    # Without the map every cell is role-less and the suite stays green.
    parsed = _run_main(
        tmp_path,
        monkeypatch,
        envs=["dev-eu"],
        decision="APPROVED",
        checks=[_apply_check("stacks/app", "dev-eu", plan_run="42", cells=1)],
        tags={"stacks/app": ["env/dev-eu", "workload/net-edge"]},
    )
    assert first_stage(parsed) == [
        {
            "stack": "stacks/app",
            "environment": "dev-eu",
            "workload": "net-edge",
            "role_arn": "",
            "cred_region": "",
            "tf_vars": {},
            "config_path": "apply",
            "env_binding": "dev-eu-apply",
            "slug": "stacks-app",
            "plan_run_id": "42",
            "plan_sha256": PLAN_SHA,
        }
    ]


def test_main_passes_the_whole_tree_workload_map(tmp_path, monkeypatch):
    """Mutation: pass `set(stacks_by_env)` at `bare_main`'s `env_config` call -- the spy records
    the environment set."""
    seen = spy_env_config(monkeypatch, aad.bm)
    _run_main(
        tmp_path,
        monkeypatch,
        envs=["dev-eu"],
        decision="APPROVED",
        tree={"dev-eu": ["stacks/app"], "dev-us": ["stacks/web"]},
        tags={"stacks/app": ["env/dev-eu", "workload/net-edge"], "stacks/web": ["env/dev-us"]},
    )
    assert seen == [{"dev-eu": frozenset({"net-edge"}), "dev-us": frozenset()}]


def test_main_reads_the_head_listing_and_makes_no_artifact_lookup(tmp_path, monkeypatch):
    """No site keys a bare apply on a plan run's artifacts any more. Whole-list comparison
    against a hand-written constant, so any added gh api call -- an artifact listing, a run-by-id
    read, a second read of the check runs -- reddens here. First the live plan-run listings of
    the wait, then one check-runs listing: the workset, the done predicate and the plan runs are
    all read off a single fetch, so nothing can disagree about a check that changed mid-run; then
    the pull request and its base tip, for the behind check."""
    urls = []
    parsed = _run_main(tmp_path, monkeypatch, envs=["dev-eu"], decision="APPROVED", urls=urls)
    assert len(wave_cells(parsed)) == 1  # Not vacuous: a cell exists.
    assert urls == [
        *PLAN_LISTINGS,
        CHECK_RUNS_URL,
        "repos/o/r/pulls/8",
        "repos/o/r/git/ref/heads/main",
    ]


def test_main_never_enrols_a_slug_alike_stack(tmp_path, monkeypatch):
    # The slug property through the real entry point: `a/b` and `a-b` slug identically, both
    # are in the dev-eu tree, and only `a-b` has a check.
    parsed = _run_main(
        tmp_path,
        monkeypatch,
        envs=["dev-eu"],
        decision="APPROVED",
        tree={"dev-eu": ["a/b", "a-b"]},
        tags={"a/b": [], "a-b": []},
        checks=[_apply_check("a-b", "dev-eu", cells=1)],
    )
    assert [c["stack"] for c in wave_cells(parsed)] == ["a-b"]


def test_main_gives_each_cell_the_plan_run_its_own_check_names(tmp_path, monkeypatch):
    # The recovery shape, across envs: dev-us was re-planned by a later run while dev-eu is
    # still named by the first. Each must apply from the run that planned it, so one shared id
    # is not enough.
    parsed = _run_main(
        tmp_path,
        monkeypatch,
        envs=["dev-eu", "dev-us"],
        decision="APPROVED",
        checks=[
            _apply_check("stacks/app", "dev-eu", plan_run="111", cells=1),
            _apply_check("stacks/app", "dev-us", plan_run="222", cells=1),
        ],
    )
    assert sorted((c["environment"], c["plan_run_id"]) for c in wave_cells(parsed)) == [
        ("dev-eu", "111"),
        ("dev-us", "222"),
    ]


def test_main_refuses_a_cell_whose_check_records_no_plan_text_digest(tmp_path, monkeypatch):
    """Through this detect's own entry point: the digest reaches `with_plan_runs` from this
    call site, so a call site that stopped passing it -- or passed the wrong mapping -- would
    apply dev-us against a plan text nobody bound. The cell HAS a usable plan run, so the
    missing-run refusal cannot absorb this one."""
    with pytest.raises(SystemExit) as exc_info:
        _run_main(
            tmp_path,
            monkeypatch,
            envs=["dev-eu", "dev-us"],
            decision="APPROVED",
            checks=[
                _apply_check("stacks/app", "dev-eu", plan_run="42", cells=1),
                _apply_check("stacks/app", "dev-us", plan_run="43", plan_sha256=None, cells=1),
            ],
        )
    assert str(exc_info.value) == (
        "::error::apply aborted: no plan-text digest recorded for shipmate / apply / dev-us / "
        "stacks/app: the reviewed plan text cannot be checked against the plan that would be "
        "applied, so this apply is refused rather than run unverified. Re-plan these stacks on "
        "their pull request, then apply again; if that pull request has already merged, a new pull "
        "request touching them plans and applies them afresh."
    )


def test_a_refused_bare_apply_writes_the_refusal_output_whole(tmp_path, monkeypatch, capsys):
    """The apply comment names a refused bare `shipmate apply` from this output. Mutations:
    drop the `write_outputs` call from `run_annotated` -- no output; write the code unsplit --
    the `::error::` prefix stays."""
    main = aad.main
    monkeypatch.setattr(aad, "main", lambda: run_annotated(main, refusal_output=True))
    with pytest.raises(SystemExit) as exc_info:
        _run_main(
            tmp_path,
            monkeypatch,
            envs=["dev-eu", "dev-us"],
            decision="APPROVED",
            checks=[
                _apply_check("stacks/app", "dev-eu", plan_run="42", cells=1),
                _apply_check("stacks/app", "dev-us", plan_run="43", plan_sha256=None, cells=1),
            ],
        )
    assert exc_info.value.code == 1
    assert capsys.readouterr().err == (
        "::error::apply aborted: no plan-text digest recorded for shipmate / apply / dev-us / "
        "stacks/app: the reviewed plan text cannot be checked against the plan that would be "
        "applied, so this apply is refused rather than run unverified. Re-plan these stacks on "
        "their pull request, then apply again; if that pull request has already merged, a new pull "
        "request touching them plans and applies them afresh.\n"
    )
    assert (tmp_path / "out").read_text(encoding="utf-8") == (
        "refusal=apply aborted: no plan-text digest recorded for shipmate / apply / dev-us / "
        "stacks/app: the reviewed plan text cannot be checked against the plan that would be "
        "applied, so this apply is refused rather than run unverified. Re-plan these stacks on "
        "their pull request, then apply again; if that pull request has already merged, a new pull "
        "request touching them plans and applies them afresh.\n"
    )


def test_main_refuses_a_cell_whose_check_records_no_plan_run(tmp_path, monkeypatch):
    # Not skipped and not defaulted: a legacy bare-hex record names no run, and a silent
    # default would apply that cell from nowhere. The refusal names the cell so an operator
    # knows what to re-plan.
    with pytest.raises(SystemExit) as exc_info:
        _run_main(
            tmp_path,
            monkeypatch,
            envs=["dev-eu", "dev-us"],
            decision="APPROVED",
            checks=[
                _apply_check("stacks/app", "dev-eu", plan_run="42", cells=1),
                check_run(
                    name="shipmate / apply / dev-us / stacks/app",
                    status="queued",
                    conclusion=None,
                    external_id="b" * 64,
                ),
            ],
        )
    assert str(exc_info.value) == (
        "::error::apply aborted: no plan run recorded for shipmate / apply / dev-us / stacks/app: "
        "the apply check names no plan run to apply from (post-merge, the cell may have no apply "
        "check at all), so the apply is refused. Re-plan these stacks on their pull request, "
        "then apply again; if that pull request has already merged, a new pull request "
        "touching them plans and applies them afresh."
    )


def test_main_refuses_a_run_that_published_part_of_its_checks(tmp_path, monkeypatch):
    """Through this detect's own entry point. Mutation: delete the `refuse_incomplete` call in
    `with_plan_runs` -- dev-eu applies, red."""
    with pytest.raises(SystemExit) as exc_info:
        _run_main(
            tmp_path,
            monkeypatch,
            envs=["dev-eu"],
            decision="APPROVED",
            checks=[_apply_check("stacks/app", "dev-eu", plan_run="42", cells=2)],
        )
    assert str(exc_info.value) == partial_message(
        "plan run 42 published 1 apply check for 2 planned cells, holding back "
        "shipmate / apply / dev-eu / stacks/app",
        rerun=True,
    )


def test_main_lets_a_record_less_completed_check_through(tmp_path, monkeypatch):
    """dev-us is applied and its completed check carries a bare-hex record. Only cells still to
    be applied need a plan run, so the attachment runs after the pending filter."""
    parsed = _run_main(
        tmp_path,
        monkeypatch,
        envs=["dev-eu", "dev-us"],
        decision="APPROVED",
        checks=[
            _apply_check("stacks/app", "dev-eu", plan_run="42", cells=1),
            check_run(name="shipmate / apply / dev-us / stacks/app", external_id="b" * 64),
        ],
    )
    assert _wave_envs(parsed) == ["dev-eu"]


def test_main_lets_a_record_less_check_in_an_excluded_env_through(tmp_path, monkeypatch):
    # prod-eu is targeted, so its check deliberately stays pending for a later targeted
    # `shipmate apply prod-eu`, which refuses there if the record is still missing. Refusing
    # here would strand every env that can apply.
    parsed = _run_main(
        tmp_path,
        monkeypatch,
        envs=["dev-eu", "prod-eu"],
        targeted=["prod-eu"],
        decision="APPROVED",
        checks=[
            _apply_check("stacks/app", "dev-eu", plan_run="42", cells=1),
            check_run(
                name="shipmate / apply / prod-eu / stacks/app",
                status="queued",
                conclusion=None,
                external_id="b" * 64,
            ),
        ],
    )
    assert _wave_envs(parsed) == ["dev-eu"]
    assert detect_report()["excluded_envs"] == ["prod-eu"]


def test_main_keeps_a_failed_apply_check_re_appliable(tmp_path, monkeypatch):
    # completed with a failing conclusion: done being run, but not applied. Such a cell is not
    # pending, so membership by pending-ness alone would silently drop the one cell an operator
    # is retrying.
    parsed = _run_main(
        tmp_path,
        monkeypatch,
        envs=["dev-eu"],
        decision="APPROVED",
        checks=[
            check_run(
                name="shipmate / apply / dev-eu / stacks/app",
                conclusion="failure",
                external_id=_record("42", cells=1),
            )
        ],
    )
    assert [c["stack"] for c in wave_cells(parsed)] == ["stacks/app"]


def test_main_holds_unlisted_envs_and_skips_their_successors(tmp_path, monkeypatch):
    """dev-us is ordered after prod-eu, which is held for review rather than targeted, so
    dev-us is skipped: a held env stops its successors exactly like a targeted one.

    Mutation: `stopped = pending_envs & set(targeted)` -- dev-us leaves `skipped_envs` and
    applies, red.

    `env_order` names every environment with a pending cell, the held and the skipped ones too,
    level 1 last. Mutation: compute it over `runnable` -- `["dev-eu"]`, red. Mutation: sort it by
    name in `waves.env_sequence` -- dev-us second, red."""
    parsed = _run_main(
        tmp_path,
        monkeypatch,
        envs=["dev-eu", "dev-us", "prod-eu"],
        cells=3,
        order={"dev-us": ["prod-eu"]},
        exempt="dev-eu,dev-us",
        decision="REVIEW_REQUIRED",
    )
    assert _wave_envs(parsed) == ["dev-eu"]
    assert detect_report()["review_held_envs"] == ["prod-eu"]
    assert detect_report()["applied_exempt_envs"] == ["dev-eu"]
    assert detect_report()["excluded_envs"] == []
    assert detect_report()["skipped_envs"] == ["dev-us"]
    assert detect_report()["env_order"] == ["dev-eu", "prod-eu", "dev-us"]


def test_main_skips_only_the_successors_of_a_pending_targeted_env(tmp_path, monkeypatch):
    """stage-eu is targeted with pending work, so prod-eu, ordered after it, is skipped.
    sbx-eu is targeted with no pending cells, so it is already applied and after-sbx, ordered
    after it, applies.

    Mutation: `stopped = pending_envs & set(held)` -- prod-eu applies, red.
    Mutation: `stopped = set(targeted + held)` -- after-sbx is skipped, red.
    Mutation: leave `stopped` out of `skipped_after`'s blockers -- prod-eu names none, red."""
    parsed = _run_main(
        tmp_path,
        monkeypatch,
        envs=["after-sbx", "dev-eu", "prod-eu", "stage-eu"],
        cells=4,
        order={"prod-eu": ["stage-eu"], "after-sbx": ["sbx-eu"]},
        targeted=["sbx-eu", "stage-eu"],
        decision="APPROVED",
    )
    assert detect_report()["excluded_envs"] == ["stage-eu"]
    assert detect_report()["skipped_envs"] == ["prod-eu"]
    assert detect_report()["skipped_after"] == {"prod-eu": ["stage-eu"]}
    assert _wave_envs(parsed) == ["after-sbx", "dev-eu"]


def test_main_reports_a_held_targeted_env_as_excluded_too(tmp_path, monkeypatch):
    """prod-eu is targeted and held, so it is in both outputs and the comment can name its
    targeted command under the hold; dev-eu is held and not targeted, so it is held only.

    Mutation: subtract `held` from `excluded` -- prod-eu leaves `excluded_envs`, red.
    Mutation: take `excluded` from `sorted(stopped)`, the targeted and held envs -- dev-eu
    enters `excluded_envs`, red."""
    _run_main(
        tmp_path,
        monkeypatch,
        envs=["dev-eu", "prod-eu"],
        cells=2,
        targeted=["prod-eu"],
        decision="REVIEW_REQUIRED",
    )
    assert detect_report()["excluded_envs"] == ["prod-eu"]
    assert detect_report()["review_held_envs"] == ["dev-eu", "prod-eu"]


def test_main_takes_the_exemption_from_the_entry_flag(tmp_path, monkeypatch):
    """The hold and the applied-exempt report both resolve from `review: false` on the
    default branch's entry, which is the only source: an environment without it is held.

    Mutation: resolve `exempt` from the process environment -- nothing sets it, so every
    environment is held and the applied report goes empty."""
    parsed = _run_main(
        tmp_path,
        monkeypatch,
        envs=["dev-eu", "prod-eu"],
        cells=2,
        table={"layout": "folder", "environments": {"dev-eu": {"review": False}}},
        decision="REVIEW_REQUIRED",
    )
    assert _wave_envs(parsed) == ["dev-eu"]
    assert detect_report()["review_held_envs"] == ["prod-eu"]
    assert detect_report()["applied_exempt_envs"] == ["dev-eu"]


def test_a_targeted_env_is_held_back_from_a_bare_apply(tmp_path, monkeypatch):
    """`apply_mode: targeted` keeps the environment off a bare apply. The table goes through
    the real parser.

    Mutation: `mode_envs` tests `apply_mode` for `True` -- prod applies with dev-eu."""
    text = "layout: folder\nenvironments:\n  prod:\n    apply_mode: targeted\n"
    parsed = _run_main(
        tmp_path,
        monkeypatch,
        envs=["dev-eu", "prod"],
        cells=2,
        table=aad.bm.ec.parse_table(text, {}),
        decision="APPROVED",
    )
    assert _wave_envs(parsed) == ["dev-eu"]
    assert detect_report()["excluded_envs"] == ["prod"]


def test_main_reports_every_env_applied_when_all_of_them_are_listed(tmp_path, monkeypatch):
    parsed = _run_main(
        tmp_path,
        monkeypatch,
        envs=["dev-eu", "prod-eu"],
        cells=2,
        exempt="dev-eu,prod-eu",
        decision="REVIEW_REQUIRED",
    )
    assert _wave_envs(parsed) == ["dev-eu", "prod-eu"]
    assert detect_report()["review_held_envs"] == []
    assert detect_report()["applied_exempt_envs"] == ["dev-eu", "prod-eu"]


def test_main_omits_a_listed_targeted_env_from_the_applied_report(tmp_path, monkeypatch):
    # dev-us is review-exempt but targeted, so it never ran and the comment must not claim it
    # applied.
    parsed = _run_main(
        tmp_path,
        monkeypatch,
        envs=["dev-eu", "dev-us"],
        cells=2,
        targeted=["dev-us"],
        exempt="dev-eu,dev-us",
        decision="REVIEW_REQUIRED",
    )
    assert detect_report()["excluded_envs"] == ["dev-us"]
    assert detect_report()["applied_exempt_envs"] == ["dev-eu"]
    assert _wave_envs(parsed) == ["dev-eu"]


@pytest.mark.parametrize(("decision", "expected"), [("NONE", ["dev-eu"]), ("APPROVED", [])])
def test_main_names_the_reviewed_envs_applied_with_no_review_required(
    tmp_path, monkeypatch, decision, expected
):
    """dev-eu is under review and runnable; dev-us is review-exempt, and its `review: false`
    entry already declares it applies unreviewed; prod-eu is under review but targeted, so it
    never runs and must not be named.

    Mutation: derive the set from `pending` instead of `runnable` -- prod-eu is named, red.
    Mutation: compare `review_decision != "NONE"` in `authorize._review_not_required` -- both
    cases go red.
    Mutation: drop its `not in exempt_envs` check -- dev-us is named, the NONE case goes red."""
    parsed = _run_main(
        tmp_path,
        monkeypatch,
        envs=["dev-eu", "dev-us", "prod-eu"],
        cells=3,
        targeted=["prod-eu"],
        exempt="dev-us",
        decision=decision,
    )
    assert _wave_envs(parsed) == ["dev-eu", "dev-us"]
    assert detect_report()["review_not_required_envs"] == expected


def test_main_labels_only_the_exempt_envs_applied_unreviewed(tmp_path, monkeypatch):
    """The review hold is bypassed, so the reviewed dev-eu stays runnable and only the label
    rule keeps it out of the report.

    Mutation: label every runnable env whenever any env is review-exempt under REVIEW_REQUIRED --
    dev-eu is named."""
    monkeypatch.setattr(aad.az, "_review_reason", lambda *a, **k: None)
    parsed = _run_main(
        tmp_path,
        monkeypatch,
        envs=["dev-eu", "dev-us"],
        cells=2,
        exempt="dev-us",
        decision="REVIEW_REQUIRED",
    )
    assert _wave_envs(parsed) == ["dev-eu", "dev-us"]
    assert detect_report()["applied_exempt_envs"] == ["dev-us"]


def test_main_holds_every_env_unreviewed_when_the_list_is_unset(tmp_path, monkeypatch):
    # REVIEW_REQUIRED with no list exempts nothing, so nothing applies. The audit line stays
    # empty, because no env was permitted to apply without a review.
    parsed = _run_main(
        tmp_path,
        monkeypatch,
        envs=["dev-eu", "prod-eu"],
        cells=2,
        decision="REVIEW_REQUIRED",
    )
    assert _wave_envs(parsed) == []
    assert detect_report()["review_held_envs"] == ["dev-eu", "prod-eu"]
    assert detect_report()["applied_exempt_envs"] == []


@pytest.mark.parametrize(("decision", "got"), [(None, ""), ("", ""), ("BANANA", "BANANA")])
def test_main_fails_an_undetermined_decision_before_any_read(tmp_path, monkeypatch, decision, got):
    """`None` is the unset variable, so this also pins the `os.environ.get(..., "")` default.
    A decision that never arrived or has an unknown value is an engine fault: plain
    `SystemExit`, before Terramate or `gh api` is called, review-exempt environments included.

    Mutation: delete the `refuse_undetermined` call from `bare_main` -- every row holds and
    succeeds, red. Mutation: raise `Refused` in `refuse_undetermined` -- the type, red.
    Mutation: default the decision to `"NONE"` -- the unset row applies, red. Mutation: call
    `refuse_undetermined` after `_check_run_lines` -- `urls`, red. Mutation: call it after
    `env_membership` -- `membership`, red. Mutation: raise `authorize._review_reason`'s text,
    which blames comment-ops -- every row, red."""
    urls, membership = [], []
    with pytest.raises(SystemExit) as exc:
        _run_main(
            tmp_path,
            monkeypatch,
            envs=["dev-eu", "prod-eu"],
            cells=2,
            exempt="dev-eu",
            decision=decision,
            urls=urls,
            membership=membership,
        )
    assert exc.value.code == (
        f"::error::not authorized: could not determine the PR's review decision (got '{got}'); "
        "GitHub returned a review decision this engine does not know; check the pinned engine "
        "version, then retry."
    )
    assert type(exc.value) is SystemExit
    assert urls == []
    assert membership == []


def test_main_applies_every_env_on_an_approved_pr_with_no_variable(tmp_path, monkeypatch):
    # The un-opted-in consumer's ordinary run: APPROVED applies every pending env regardless
    # of the list, so the unconditional review job costs them a deployment record and nothing
    # else.
    parsed = _run_main(
        tmp_path,
        monkeypatch,
        envs=["dev-eu", "prod-eu"],
        cells=2,
        decision="APPROVED",
    )
    assert _wave_envs(parsed) == ["dev-eu", "prod-eu"]
    assert detect_report()["review_held_envs"] == []


def test_main_claims_nothing_applied_exempt_on_a_reviewed_pull_request(tmp_path, monkeypatch):
    # The envs are listed, but the pull request was APPROVED, so the exemption never fired:
    # "permitted to apply without an approving review" over a reviewed run would be a false
    # audit line.
    parsed = _run_main(
        tmp_path,
        monkeypatch,
        envs=["dev-eu", "prod-eu"],
        cells=2,
        exempt="dev-eu,prod-eu",
        decision="APPROVED",
    )
    assert _wave_envs(parsed) == ["dev-eu", "prod-eu"]
    assert detect_report()["review_held_envs"] == []
    assert detect_report()["applied_exempt_envs"] == []


def test_main_without_the_variable_holds_every_env_on_changes_requested(tmp_path, monkeypatch):
    parsed = _run_main(
        tmp_path,
        monkeypatch,
        envs=["dev-eu", "dev-us", "prod-eu"],
        cells=3,
        order={"dev-us": ["prod-eu"]},
        decision="CHANGES_REQUESTED",
    )
    assert _wave_envs(parsed) == []
    assert detect_report()["review_held_envs"] == ["dev-eu", "dev-us", "prod-eu"]
    assert detect_report()["applied_exempt_envs"] == []
    # Held, not excluded and not skipped: the remedy is "get a review", and the comment must
    # not tell the developer to run `shipmate apply <env>` instead.
    assert detect_report()["excluded_envs"] == []
    assert detect_report()["skipped_envs"] == []


def test_main_takes_ordering_and_exclusions_from_the_loaded_table(tmp_path, monkeypatch):
    """Both optional fields reach this path as fields of the mapping the operation loaded --
    the same mapping, from the default branch, that supplies every cell's identity.

    Every assertion is on a populated value, because the broken shape returns the empty
    default rather than raising. Mutation: replace `bare_main`'s `bm.ec.env_order(table)` and
    `bm.ec.mode_envs(table, "targeted")` with the bare `{}` and `[]` -- dev-us drops to
    env-level 0 and prod-eu applies instead of being excluded.
    """
    parsed = _run_main(
        tmp_path,
        monkeypatch,
        envs=["dev-eu", "dev-us", "prod-eu"],
        cells=3,
        order={"dev-us": ["dev-eu"]},
        targeted=["prod-eu"],
        decision="APPROVED",
    )
    assert detect_report()["excluded_envs"] == ["prod-eu"]
    assert {k: [c["environment"] for c in v] for k, v in stage_map(parsed).items()} == {
        "L0-W0": ["dev-eu"],
        "L1-W0": ["dev-us"],
    }


def test_main_loads_the_environment_table_exactly_once(tmp_path, monkeypatch):
    """One parse per operation. This path reads three fields off the mapping -- the
    environment entries, the ordering map and the exclusion list -- and a reader that fetched
    its own would make that three reads of the default branch, each able to disagree with the
    others if the branch moves mid-run.

    Mutation: add `bm.ec.read_table()` beside `bare_main`'s `bm.ec.env_order` call -- the count
    becomes 2.
    """
    reads = []
    _run_main(
        tmp_path,
        monkeypatch,
        envs=["dev-eu", "dev-us"],
        cells=2,
        order={"dev-us": ["dev-eu"]},
        targeted=["dev-us"],
        decision="APPROVED",
        reads=reads,
    )
    assert len(reads) == 1


def test_main_emits_the_dag_shape_notice(tmp_path, monkeypatch, capsys):
    """A bare apply runs every env not `targeted` at once, so it needs the line as much as a deploy.

    Mutation: delete `bare_main`'s DAG-shape notice print -- the line is missing.
    """
    _run_main(
        tmp_path,
        monkeypatch,
        envs=["dev-eu"],
        decision="APPROVED",
        tree={"dev-eu": ["stacks/a", "stacks/b"]},
        tags={"stacks/a": [], "stacks/b": []},
        checks=[
            _apply_check("stacks/a", "dev-eu", cells=2),
            _apply_check("stacks/b", "dev-eu", cells=2),
        ],
        deps={"stacks/a": set(), "stacks/b": {"stacks/a"}},
    )
    assert (
        "::notice::2 stacks, 1 after edges, 2 dependency levels; 1 stacks would apply concurrently"
        in capsys.readouterr().out.splitlines()
    )


def test_main_prints_the_dag_shape_notice_before_a_stage_count_refusal(
    tmp_path, monkeypatch, capsys
):
    """The notice is the line that explains a run of more stages than a matrix holds, so it
    prints before `stage_outputs` refuses.

    Mutation: print the DAG-shape notice after `stage_outputs` -- the notice is missing.
    """
    stacks = [f"stacks/s{i}" for i in range(257)]
    with pytest.raises(SystemExit, match="spans 257 stages"):
        _run_main(
            tmp_path,
            monkeypatch,
            envs=["dev-eu"],
            decision="APPROVED",
            tree={"dev-eu": stacks},
            tags={s: [] for s in stacks},
            checks=[_apply_check(s, "dev-eu", cells=257) for s in stacks],
            deps={s: ({stacks[i - 1]} if i else set()) for i, s in enumerate(stacks)},
        )
    assert capsys.readouterr().out.splitlines() == [
        (
            "::notice::257 stacks, 256 after edges, 257 dependency levels; "
            "1 stacks would apply concurrently"
        )
    ]


def _long_bare(tmp_path, monkeypatch, length):
    """A bare apply of two dev-eu cells, each carrying `length` characters of `tf_vars`, a
    full-row field that reaches neither `projections` nor `cells`."""
    stacks = ["stacks/a", "stacks/b"]
    pad = {"vars": {"TF_VAR_pad": "v" * length}}
    return _run_main(
        tmp_path,
        monkeypatch,
        envs=["dev-eu"],
        table={"layout": "folder", "environments": {"dev-eu": pad}},
        decision="APPROVED",
        tree={"dev-eu": stacks},
        tags={s: [] for s in stacks},
        checks=[_apply_check(s, "dev-eu", cells=2) for s in stacks],
        deps={s: set() for s in stacks},
    )


def test_main_writes_stage_outputs_under_the_output_cap(tmp_path, monkeypatch):
    """Mutation: `OUTPUT_CAP = 400_000` -- refuses, red."""
    parsed = _long_bare(tmp_path, monkeypatch, 234_000)
    assert [lane["counts"] for lane in json.loads(parsed["lanes"])] == [[2]]


def test_main_refuses_outputs_over_the_cap_before_the_report(tmp_path, monkeypatch):
    """Mutations: drop `cap_cells` from `bare_main`'s `write_outputs` call -- no refusal, red;
    write the report before the outputs in `bare_main` -- the report exists, red."""
    with pytest.raises(SystemExit) as exc:
        _long_bare(tmp_path, monkeypatch, 260_000)
    assert str(exc.value) == (
        "::error::the outputs for 2 cells total 521590 characters (> 500000), past what a "
        "job's outputs carry; split the change."
    )
    assert not (tmp_path / "out").exists()
    assert not pathlib.Path(os.environ["SHIPMATE_REPORT_PATH"]).exists()


def _long_named_bare(tmp_path, monkeypatch, handoff):
    """A bare apply of two dev-eu cells, one stack name padded so the lock handoff, `cells` plus
    the 50 bytes of its `APPROVED` wrapper, is `handoff` bytes."""
    short = [
        {"stack": "stacks/a", "environment": "dev-eu"},
        {"stack": "s/", "environment": "dev-eu"},
    ]
    stacks = ["stacks/a", "s/" + "x" * (handoff - 50 - len(json.dumps(short)))]
    return _run_main(
        tmp_path,
        monkeypatch,
        envs=["dev-eu"],
        decision="APPROVED",
        tree={"dev-eu": stacks},
        tags={s: [] for s in stacks},
        checks=[_apply_check(s, "dev-eu", cells=2) for s in stacks],
        deps={s: set() for s in stacks},
    )


def test_main_writes_a_lock_handoff_at_the_env_limit(tmp_path, monkeypatch):
    """Mutation: `>=` in the handoff check -- refuses, red."""
    assert len(_long_named_bare(tmp_path, monkeypatch, 120_000)["cells"]) == 119_950


def test_main_refuses_a_lock_handoff_over_the_env_limit_before_any_output(tmp_path, monkeypatch):
    """`cells` is 119,951 bytes, under the limit. Mutations: measure `stages["cells"]` instead of
    the handoff -- passes, red; drop the check from `bare_main` -- red; check after
    `write_outputs` -- the outputs exist, red."""
    with pytest.raises(SystemExit) as exc:
        _long_named_bare(tmp_path, monkeypatch, 120_001)
    assert str(exc.value) == (
        "::error::the run's 2 cells make a lock handoff of 120001 bytes (> 120000), past what one "
        "environment variable carries; split the change across pull requests."
    )
    assert not (tmp_path / "out").exists()
    assert not pathlib.Path(os.environ["SHIPMATE_REPORT_PATH"]).exists()


def test_main_emits_the_apply_all_detect_notice_named_by_the_held_remedy(
    tmp_path, monkeypatch, capsys
):
    """apply-comment's held remedy tells reviewers to read the run log's apply-all-detect notice,
    so the title is pinned whole on both sides. Mutations: `title=apply-all-detect` ->
    `title=apply-detect` in apply-detect -- the line differs; `apply-all-detect notice` ->
    `apply-detect notice` in apply-comment's `_HELD_REMEDY` -- the title is absent from it."""
    _run_main(tmp_path, monkeypatch, envs=["dev-eu"], decision="APPROVED")
    notices = [
        line for line in capsys.readouterr().out.splitlines() if line.startswith("::notice title=")
    ]
    assert notices == [
        (
            f"::notice title=apply-all-detect::head={HEAD} cells=1 pending=1 lanes=1 counts=[[1]] "
            "excluded_targeted=[] skipped_after_targeted=[] review_held=[] waiting=0 locked=0 "
            "overlap=0 attempted=0 applied_exempt=[] "
            "review_decision='APPROVED'"
        )
    ]
    assert "apply-all-detect notice" in load_script("apply-comment")._HELD_REMEDY


def _leftover(tmp_path, monkeypatch, **record):
    """A bare apply over a head whose tree holds `stacks/app` and `stacks/dns`, with one pending
    check: `stacks/dns`'s, left by an earlier plan of the head. Nothing computes a diff: a
    `compute_cells` call raises."""

    def no_diff(*a, **kw):
        raise AssertionError("the bare form computed a diff")

    monkeypatch.setattr(aad.bm, "compute_cells", no_diff)
    return _run_main(
        tmp_path,
        monkeypatch,
        envs=["dev-eu"],
        decision="APPROVED",
        tree={"dev-eu": ["stacks/app", "stacks/dns"]},
        checks=[_apply_check("stacks/dns", "dev-eu", cells=1, **record)],
    )


def test_a_bare_apply_selects_a_pending_check_outside_the_current_diff(tmp_path, monkeypatch):
    """The leftover case the base check exists for: the bare form selects a cell from the head's
    pending checks alone, so a check planned before a retarget is still selected. Mutation: call
    `bm.compute_cells()` in `bare_main` -- the stub raises, red."""
    parsed = _leftover(tmp_path, monkeypatch)
    assert [(c["stack"], c["environment"]) for c in wave_cells(parsed)] == [
        ("stacks/dns", "dev-eu")
    ]


def test_a_leftover_check_planned_against_the_old_base_refuses(tmp_path, monkeypatch):
    """After a retarget the leftover's record names the base it was planned against, so the bare
    form refuses it rather than apply it over the new base. Mutation: drop the base compare in
    `with_plan_runs` -- `stacks/dns` applies, red."""
    with pytest.raises(SystemExit) as exc_info:
        _leftover(tmp_path, monkeypatch, base="c05fcf1b")
    assert str(exc_info.value) == (
        "::error::apply refused: stacks/dns / dev-eu: planned against a base branch other than "
        "main; push a commit to re-plan"
    )


@pytest.mark.parametrize(
    ("base", "refusal"),
    [
        pytest.param(
            "ffffffff",
            "planned against a base branch other than main; push a commit to re-plan",
            id="other",
        ),
        pytest.param(None, "its plan records no base branch; push a commit to re-plan", id="none"),
    ],
)
def test_main_refuses_a_runnable_cell_planned_against_another_base_branch(
    tmp_path, monkeypatch, base, refusal
):
    """The pull request's base is `main` (`base_answers`). Mutation: drop `base_ref` from
    `bare_main`'s `with_plan_runs` call -- the digest of None raises in the other row, red."""
    with pytest.raises(SystemExit) as exc_info:
        _run_main(
            tmp_path,
            monkeypatch,
            envs=["dev-eu"],
            decision="APPROVED",
            checks=[_apply_check("stacks/app", "dev-eu", cells=1, base=base)],
        )
    assert str(exc_info.value) == f"::error::apply refused: stacks/app / dev-eu: {refusal}"


def test_main_refuses_a_runnable_cell_recorded_for_another_pull_request(tmp_path, monkeypatch):
    """Mutation: pass `pr_number=None` to `with_plan_runs` in `bare_main` -- red."""
    with pytest.raises(SystemExit) as exc_info:
        _run_main(
            tmp_path,
            monkeypatch,
            envs=["dev-eu"],
            decision="APPROVED",
            checks=[_apply_check("stacks/app", "dev-eu", pr="7", cells=1)],
        )
    assert str(exc_info.value) == foreign_message(
        "shipmate / apply / dev-eu / stacks/app (plan run 123456, pull request #7)"
    )


def test_main_binds_only_the_cells_this_run_applies(tmp_path, monkeypatch):
    """Every record but dev-eu `stacks/app`'s names PR 7: `stacks/dns` is applied, prod-eu is
    targeted and dev-us is held for review, so none of them applies this run. Mutation: pass
    `pending` to `with_plan_runs` in `bare_main` instead of the `dropped`-filtered list -- red."""
    parsed = _run_main(
        tmp_path,
        monkeypatch,
        envs=["dev-eu", "dev-us", "prod-eu"],
        targeted=["prod-eu"],
        exempt="dev-eu",
        decision="REVIEW_REQUIRED",
        tree={
            "dev-eu": ["stacks/app", "stacks/dns"],
            "dev-us": ["stacks/app"],
            "prod-eu": ["stacks/app"],
        },
        checks=[
            _apply_check("stacks/app", "dev-eu", cells=3),
            check_run(
                name="shipmate / apply / dev-eu / stacks/dns",
                external_id=_record("42", pr="7", cells=1),
            ),
            _apply_check("stacks/app", "dev-us", pr="7", cells=3),
            _apply_check("stacks/app", "prod-eu", pr="7", cells=3),
        ],
    )
    assert [(c["stack"], c["environment"]) for c in wave_cells(parsed)] == [
        ("stacks/app", "dev-eu")
    ]
    assert detect_report()["review_held_envs"] == ["dev-us", "prod-eu"]
    assert detect_report()["excluded_envs"] == ["prod-eu"]


#: `platform` (dev-eu) runs after `dns`, tagged in dev-us only; `workers` and `box` stand alone.
_X_TREE = {
    "dev-eu": ["stacks/platform", "stacks/workers"],
    "dev-us": ["stacks/dns"],
    "prod-eu": ["stacks/box"],
}
_X_TAGS = {
    "stacks/platform": ["env/dev-eu"],
    "stacks/workers": ["env/dev-eu"],
    "stacks/dns": ["env/dev-us"],
    "stacks/box": ["env/prod-eu"],
}
_X_DEPS = {
    "stacks/dns": set(),
    "stacks/platform": {"stacks/dns"},
    "stacks/workers": set(),
    "stacks/box": set(),
}
_PLATFORM_WAITS = [
    {
        "stack": "stacks/platform",
        "environment": "dev-eu",
        "after_stack": "stacks/dns",
        "after_environment": "dev-us",
    }
]


def _cross_env(tmp_path, monkeypatch, checks, **kw):
    return _run_main(
        tmp_path,
        monkeypatch,
        envs=[],
        tree=_X_TREE,
        tags=_X_TAGS,
        deps=_X_DEPS,
        checks=checks,
        **kw,
    )


def _applied(parsed):
    return [(c["stack"], c["environment"]) for c in wave_cells(parsed)]


def test_main_holds_only_the_cell_whose_upstream_is_held(tmp_path, monkeypatch):
    """`dns/dev-us` is held for review, so `platform/dev-eu` waits on it; `workers/dev-eu` has
    no upstream and applies. The waiting env is not skipped.

    Mutation: in `settle`, add the waiting envs to `skipped`
    (`... | (unavailable - stopped)`) -- `workers` stops applying and dev-eu is skipped."""
    parsed = _cross_env(
        tmp_path,
        monkeypatch,
        [
            _apply_check("stacks/platform", "dev-eu", cells=3),
            _apply_check("stacks/workers", "dev-eu", cells=3),
            _apply_check("stacks/dns", "dev-us", cells=3),
        ],
        exempt="dev-eu",
        decision="REVIEW_REQUIRED",
    )
    assert _applied(parsed) == [("stacks/workers", "dev-eu")]
    assert detect_report()["waiting_cells"] == _PLATFORM_WAITS
    assert detect_report()["skipped_envs"] == []
    assert detect_report()["review_held_envs"] == ["dev-us"]


def test_main_skips_the_needs_successor_of_an_env_with_a_waiting_cell(tmp_path, monkeypatch):
    """dev-us is targeted, so `platform/dev-eu` waits on `dns/dev-us`; dev-eu is then not fully
    applying, so prod-eu, which needs it, is skipped and `box/prod-eu` does not apply.

    Mutation: compute `blocked_envs` once in `settle` (pass `stopped` for `unavailable`) --
    prod-eu applies.
    Mutation: leave the waiting cells' envs out of `skipped_after`'s blockers -- prod-eu names
    none, red."""
    parsed = _cross_env(
        tmp_path,
        monkeypatch,
        [
            _apply_check("stacks/platform", "dev-eu", cells=3),
            _apply_check("stacks/dns", "dev-us", cells=3),
            _apply_check("stacks/box", "prod-eu", cells=3),
        ],
        order={"prod-eu": ["dev-eu"]},
        targeted=["dev-us"],
        decision="APPROVED",
    )
    assert _applied(parsed) == []
    assert detect_report()["skipped_envs"] == ["prod-eu"]
    assert detect_report()["skipped_after"] == {"prod-eu": ["dev-eu"]}
    assert detect_report()["waiting_cells"] == _PLATFORM_WAITS
    assert detect_report()["excluded_envs"] == ["dev-us"]


def test_main_refuses_a_cell_after_a_held_upstream_on_a_later_env_level(tmp_path, monkeypatch):
    """dev-us needs dev-eu, and `platform/dev-eu` runs after `dns/dev-us`, held for review. The
    held upstream is in no run, so only the pending half of the refusal sees it.

    Mutation: build `bare_main`'s `present` for `wv.refuse_inversions` from `run` instead of
    `pending` -- no refusal, `platform` waits instead. Mutation: put the pair before the
    remedy on the first line -- red."""
    with pytest.raises(SystemExit) as exc_info:
        _cross_env(
            tmp_path,
            monkeypatch,
            [
                _apply_check("stacks/platform", "dev-eu", cells=2),
                _apply_check("stacks/dns", "dev-us", cells=2),
            ],
            order={"dev-us": ["dev-eu"]},
            exempt="dev-eu",
            decision="REVIEW_REQUIRED",
        )
    assert str(exc_info.value) == (
        "::error::needs order inverted, fix default-branch needs or tags: stacks/platform / "
        "dev-eu before stacks/dns / dev-us, which it runs after\n"
        "- stacks/platform / dev-eu (env-level 0) after stacks/dns / dev-us (env-level 1); "
        "dev-us's level comes from dev-eu -> dev-us\n"
        "Env-levels apply in order, so `after` cannot be met. Drop or reverse a `needs` entry "
        "in that chain on the default branch, or retag the stacks so the edge stays inside "
        "environments that order it."
    )


def test_main_refuses_a_cycle_before_an_inversion(tmp_path, monkeypatch):
    """`a` and `b` are each `after` the other, and dev-us needs dev-eu, so `a / dev-eu` after
    `b / dev-us` also inverts. The bare form reads the run-graph through `bm.run_graph_deps`,
    whose sort refuses before `refuse_inversions`. `run_graph_capture("cycle-two")` is the raw
    capture; `_run` answers the run-graph argv, so `run_graph_deps` is real.

    Mutation: `deps = wv.parse_dot(bm._run([...run-graph argv...]))` for `bare_main`'s
    `bm.run_graph_deps()` -- the inversion message appears instead. Mutation: put the
    `wait_for_plans` call above `run_graph_deps` in `bare_main` -- the plan-run listings are
    requested before the refusal."""
    urls = []
    with pytest.raises(SystemExit) as exc_info:
        _run_main(
            tmp_path,
            monkeypatch,
            envs=[],
            tree={"dev-eu": ["a"], "dev-us": ["b"]},
            tags={"a": ["env/dev-eu"], "b": ["env/dev-us"]},
            checks=[_apply_check("a", "dev-eu", cells=2), _apply_check("b", "dev-us", cells=2)],
            order={"dev-us": ["dev-eu"]},
            decision="APPROVED",
            dot=run_graph_capture("cycle-two"),
            urls=urls,
        )
    assert str(exc_info.value) == (
        "::error::stack ordering cycle through a, b: a stack ordered after itself, directly or "
        "through other stacks, has no first wave. Remove one `after` or `before` entry on that "
        "loop in the stack configuration."
    )
    assert urls == []


def test_main_never_refuses_over_a_completed_dependent(tmp_path, monkeypatch):
    """`platform/dev-eu` already applied, so the inversion with the pending `dns/dev-us` has no
    cell left to misorder.

    Mutation: pass `cells` instead of `run` as `bare_main`'s roots for `wv.refuse_inversions`
    -- the completed `platform` is a root and the run refuses."""
    parsed = _cross_env(
        tmp_path,
        monkeypatch,
        [
            check_run(name="shipmate / apply / dev-eu / stacks/platform"),
            _apply_check("stacks/workers", "dev-eu", cells=2),
            _apply_check("stacks/dns", "dev-us", cells=2),
        ],
        order={"dev-us": ["dev-eu"]},
        decision="APPROVED",
    )
    assert _applied(parsed) == [("stacks/workers", "dev-eu"), ("stacks/dns", "dev-us")]
    assert detect_report()["waiting_cells"] == []


def test_main_never_refuses_over_a_completed_upstream(tmp_path, monkeypatch):
    """`dns/dev-us` already applied, so `platform/dev-eu`, after it on an earlier env-level,
    has nothing left to wait on or misorder, and applies.

    Mutation: build `bare_main`'s `present` for `wv.refuse_inversions` from `cells` instead of
    `pending` -- the completed `dns` is present and the run refuses."""
    parsed = _cross_env(
        tmp_path,
        monkeypatch,
        [
            _apply_check("stacks/platform", "dev-eu", cells=1),
            check_run(name="shipmate / apply / dev-us / stacks/dns"),
        ],
        order={"dev-us": ["dev-eu"]},
        decision="APPROVED",
    )
    assert _applied(parsed) == [("stacks/platform", "dev-eu")]
    assert detect_report()["waiting_cells"] == []


def test_main_never_refuses_over_a_cell_of_an_env_settle_skips(tmp_path, monkeypatch):
    """dev-us is targeted, so `platform/dev-eu` waits on `dns/dev-us`; settle then skips
    stg-eu, which needs dev-eu, and prd-eu after it. `app/stg-eu` runs after `db/prd-eu`, a
    later env-level, but applies nothing this run, so nothing refuses and `workers` applies.

    Mutation: take `bare_main`'s roots for `wv.refuse_inversions` from the pre-settle skip
    (`blocked_envs(order, stopped, ...)` over `pending`) -- the run refuses."""
    tree = {
        "dev-eu": ["stacks/platform", "stacks/workers"],
        "dev-us": ["stacks/dns"],
        "stg-eu": ["stacks/app"],
        "prd-eu": ["stacks/db"],
    }
    parsed = _run_main(
        tmp_path,
        monkeypatch,
        envs=[],
        tree=tree,
        tags={s: [f"env/{e}"] for e, stacks in tree.items() for s in stacks},
        deps={
            "stacks/platform": {"stacks/dns"},
            "stacks/workers": set(),
            "stacks/dns": set(),
            "stacks/app": {"stacks/db"},
            "stacks/db": set(),
        },
        checks=[_apply_check(s, e, cells=5) for e, stacks in tree.items() for s in stacks],
        order={"stg-eu": ["dev-eu"], "prd-eu": ["stg-eu"]},
        targeted=["dev-us"],
        decision="APPROVED",
    )
    assert _applied(parsed) == [("stacks/workers", "dev-eu")]
    assert detect_report()["waiting_cells"] == _PLATFORM_WAITS
    assert detect_report()["skipped_envs"] == ["prd-eu", "stg-eu"]
    assert detect_report()["excluded_envs"] == ["dev-us"]


def test_main_holds_a_cell_after_a_cell_that_waits_through_a_dead_end(
    tmp_path, monkeypatch, capsys
):
    """`r/e1` after `b/e0` after `a` (e1, e2) after `c` (ex, e1); ex is targeted, e1 needs ez
    and e2 needs e1. Only `b`'s walk, through the dead end at `a`, reaches `c/ex`; `r` runs
    after `b`, so it waits too, and nothing applies.

    Mutations: `break` after the first pass of the loop in `waves.waiting_cells` -- `r/e1`
    applies before `b/e0`; print `len(runnable)` for the notice's `pending=` -- `pending=0`,
    though `pending=` counts before the waiting drop."""
    parsed = _run_main(
        tmp_path,
        monkeypatch,
        envs=[],
        tree={"e1": ["r"], "e0": ["b"], "ex": ["c"]},
        tags={
            "r": ["env/e1"],
            "b": ["env/e0"],
            "a": ["env/e1", "env/e2"],
            "c": ["env/ex", "env/e1"],
        },
        deps={"r": {"b"}, "b": {"a"}, "a": {"c"}, "c": set()},
        checks=[
            _apply_check("r", "e1", cells=3),
            _apply_check("b", "e0", cells=3),
            _apply_check("c", "ex", cells=3),
        ],
        order={"e1": ["ez"], "e2": ["e1"]},
        targeted=["ex"],
        decision="APPROVED",
    )
    assert _applied(parsed) == []
    assert parsed["empty"] == "true"
    assert detect_report()["waiting_cells"] == [
        {"stack": "b", "environment": "e0", "after_stack": "c", "after_environment": "ex"},
        {"stack": "r", "environment": "e1", "after_stack": "c", "after_environment": "ex"},
    ]
    assert detect_report()["skipped_envs"] == []
    assert detect_report()["excluded_envs"] == ["ex"]
    assert (
        f"::notice title=apply-all-detect::head={HEAD} cells=3 pending=3 lanes=0 counts=[] "
        "excluded_targeted=['ex'] skipped_after_targeted=[] review_held=[] waiting=2 locked=0 "
        "overlap=0 attempted=0 applied_exempt=[] review_decision='APPROVED'"
    ) in capsys.readouterr().out.splitlines()


#: `platform` runs after `dns` and `workers` stands alone, in dev-eu; prod-eu needs dev-eu.
_LOCK_TREE = {"dev-eu": ["stacks/dns", "stacks/platform", "stacks/workers"], "prod-eu": ["box"]}


def _locked(tmp_path, monkeypatch, locks, **kw):
    kw.setdefault(
        "checks", [_apply_check(s, e, cells=4) for e, ss in _LOCK_TREE.items() for s in ss]
    )
    return _run_main(
        tmp_path,
        monkeypatch,
        envs=[],
        tree=_LOCK_TREE,
        tags={s: [f"env/{e}"] for e, ss in _LOCK_TREE.items() for s in ss},
        deps={
            "stacks/dns": set(),
            "stacks/platform": {"stacks/dns"},
            "stacks/workers": set(),
            "box": set(),
        },
        order={"prod-eu": ["dev-eu"]},
        decision="APPROVED",
        locks=locks,
        **kw,
    )


def test_main_leaves_a_locked_cell_pending_and_skips_its_envs_needs_successor(
    tmp_path, monkeypatch, capsys
):
    """PR 7 holds `dns/dev-eu`: it applies nowhere, `platform` waits on it, `workers` applies,
    and prod-eu, which needs dev-eu, is skipped.

    Mutation: drop the `locked` filter from `settle`'s `run` -- `dns` applies. Mutation:
    write `held_cells=[]` -- red. Mutation: print `0` for `locked=` -- red."""
    parsed = _locked(tmp_path, monkeypatch, held(aad.cl, "stacks/dns", "dev-eu", 7))
    assert _applied(parsed) == [("stacks/workers", "dev-eu")]
    assert detect_report()["held_cells"] == [
        {"stack": "stacks/dns", "environment": "dev-eu", "cause": "locked", "holder": 7}
    ]
    assert detect_report()["waiting_cells"] == [
        {
            "stack": "stacks/platform",
            "environment": "dev-eu",
            "after_stack": "stacks/dns",
            "after_environment": "dev-eu",
        }
    ]
    assert detect_report()["skipped_envs"] == ["prod-eu"]
    assert (
        f"::notice title=apply-all-detect::head={HEAD} cells=4 pending=4 lanes=1 counts=[[1]] "
        "excluded_targeted=[] skipped_after_targeted=['prod-eu'] review_held=[] waiting=1 "
        "locked=1 overlap=0 attempted=0 applied_exempt=[] review_decision='APPROVED'"
    ) in capsys.readouterr().out.splitlines()


def test_main_skips_the_needs_successor_of_an_env_holding_a_locked_cell(tmp_path, monkeypatch):
    """PR 7 holds `workers/dev-eu`, which nothing runs after, so no cell waits; dev-eu is still
    not fully applying, so prod-eu, which needs it, is skipped.

    Mutation: leave the locked cells' envs out of `settle`'s `unavailable` -- `box/prod-eu`
    applies.
    Mutation: leave the held cells' envs out of `skipped_after`'s blockers -- prod-eu names
    none, red."""
    parsed = _locked(tmp_path, monkeypatch, held(aad.cl, "stacks/workers", "dev-eu", 7))
    assert _applied(parsed) == [("stacks/dns", "dev-eu"), ("stacks/platform", "dev-eu")]
    assert detect_report()["waiting_cells"] == []
    assert detect_report()["skipped_envs"] == ["prod-eu"]
    assert detect_report()["skipped_after"] == {"prod-eu": ["dev-eu"]}


def test_a_skipped_env_names_every_transitive_predecessor_with_a_cause_of_its_own(
    tmp_path, monkeypatch
):
    """dev is targeted and pending; stg needs dev and holds a cell PR 7 locks; prod needs stg.
    Both are skipped. prod names dev, two levels up, and stg, which is skipped and also locked,
    so applying dev alone would not free prod.

    Mutation: name only the direct `needs` predecessors -- prod names stg alone, red.
    Mutation: subtract the skipped envs from the blockers -- prod names dev alone, red."""
    parsed = _run_main(
        tmp_path,
        monkeypatch,
        envs=["dev", "prod", "stg"],
        cells=3,
        order={"stg": ["dev"], "prod": ["stg"]},
        targeted=["dev"],
        decision="APPROVED",
        locks=held(aad.cl, "stacks/app", "stg", 7),
    )
    assert _wave_envs(parsed) == []
    assert detect_report()["skipped_envs"] == ["prod", "stg"]
    assert detect_report()["skipped_after"] == {"prod": ["dev", "stg"], "stg": ["dev"]}


def test_main_applies_a_cell_the_applying_pull_request_holds(tmp_path, monkeypatch):
    """Mutation: pass `pr_number` to `cell_lock.foreign` unconverted -- `dns`
    stays pending."""
    lock = held(aad.cl, "stacks/dns", "dev-eu", int(PR_NUMBER))
    parsed = _locked(tmp_path, monkeypatch, lock)
    assert sorted(_applied(parsed)) == [
        ("box", "prod-eu"),
        ("stacks/dns", "dev-eu"),
        ("stacks/platform", "dev-eu"),
        ("stacks/workers", "dev-eu"),
    ]
    assert detect_report()["held_cells"] == []


def test_main_reads_the_locks_of_the_pending_cells_environments_only(tmp_path, monkeypatch):
    """prod-eu's one check is done, so only dev-eu has a pending cell.

    Mutation: read the locks of every environment in `stacks_by_env` -- prod-eu is read.
    Mutation: pass `settle` no `locked` -- `dns` applies."""
    reads = []
    checks = [_apply_check(s, "dev-eu", cells=3) for s in _LOCK_TREE["dev-eu"]]
    parsed = _locked(
        tmp_path,
        monkeypatch,
        held(aad.cl, "stacks/dns", "dev-eu", 7),
        checks=[*checks, check_run(name="shipmate / apply / prod-eu / box")],
        lock_reads=reads,
    )
    assert reads == [("o/r", {"dev-eu"})]
    assert _applied(parsed) == [("stacks/workers", "dev-eu")]


@pytest.mark.parametrize(
    "stop",
    [
        pytest.param({"targeted": ["prod-eu"]}, id="targeted"),
        pytest.param({"decision": "REVIEW_REQUIRED", "exempt": "dev-eu"}, id="review-held"),
    ],
)
def test_main_reads_no_locks_in_an_env_that_does_not_apply(tmp_path, monkeypatch, stop):
    """prod-eu is excluded as targeted, or held for review, so its locks are not this run's.

    Mutation: read the locks of every pending cell's env in `bare_main` (prod-eu is read)."""
    reads = []
    _run_main(
        tmp_path,
        monkeypatch,
        envs=[],
        tree=_LOCK_TREE,
        tags={s: [f"env/{e}"] for e, ss in _LOCK_TREE.items() for s in ss},
        checks=[_apply_check(s, e, cells=4) for e, ss in _LOCK_TREE.items() for s in ss],
        deps={s: set() for ss in _LOCK_TREE.values() for s in ss},
        order={"prod-eu": ["dev-eu"]},
        locks=held(aad.cl, "stacks/dns", "dev-eu", 7),
        lock_reads=reads,
        **{"decision": "APPROVED", **stop},
    )
    assert reads == [("o/r", {"dev-eu"})]
    assert detect_report()["held_cells"] == [
        {"stack": "stacks/dns", "environment": "dev-eu", "cause": "locked", "holder": 7}
    ]


def test_main_refuses_a_bare_apply_whose_lock_read_fails(tmp_path, monkeypatch):
    """Mutation: catch `SystemExit` around `read_locks` in `locked_cells` and read no locks -- the
    run applies."""
    with pytest.raises(SystemExit) as exc_info:
        _locked(tmp_path, monkeypatch, SystemExit("::error::lock read failed"))
    assert str(exc_info.value) == "::error::lock read failed"


#: The 11 report fields' names, none of which apply-detect writes as an output of its own.
REPORT_FIELDS = {
    "excluded_envs",
    "skipped_envs",
    "skipped_after",
    "review_held_envs",
    "applied_exempt_envs",
    "review_not_required_envs",
    "waiting_cells",
    "held_cells",
    "env_order",
    "pusher",
    "bare_envs",
}


def test_the_bare_form_writes_its_nine_fields_in_one_report(tmp_path, monkeypatch):
    """The bare form's report file holds exactly the nine fields it writes (no `pusher`, no
    `bare_envs`) and the `complete` mark, and neither a field nor the report is a job output: the
    report reaches the comment as an artifact. Mutation: drop the `complete` mark from
    `write_report` -- red.

    Mutation: drop `skipped_after` from `bare_main`'s report -- red. Mutation: also write
    a `held_cells` output -- red. Mutation: also write `report=json.dumps(...)` as an output --
    red."""
    parsed = _run_main(tmp_path, monkeypatch, envs=["dev-eu"], cells=1, decision="APPROVED")
    assert set(detect_report()) == {
        "excluded_envs",
        "skipped_envs",
        "skipped_after",
        "review_held_envs",
        "applied_exempt_envs",
        "review_not_required_envs",
        "waiting_cells",
        "held_cells",
        "env_order",
        "complete",
    }
    assert not (REPORT_FIELDS | {"report"}) & set(parsed)


# --- behind the base ---------------------------------------------------------------------------


def test_a_bare_apply_refuses_a_behind_record_over_an_older_digest_before_locks_and_records(
    tmp_path, monkeypatch
):
    """An older run's queued check with a digest sits under a newer behind check of the same
    name: the whole run refuses with the behind text, before any lock read or `with_plan_runs`,
    and the report names the cell and the base for the result comment.

    Mutation: move the behind refusal after `with_plan_runs` -- the digest refusal fires, red.
    Mutation: hold the cells per cell in the bare form, as the auto form does -- the run
    applies `stacks/web`, red.
    Mutation: raise before `write_report` -- no report, red."""
    calls, lock_reads = [], []
    real = aad.with_plan_runs

    def with_plan_runs(*a, **kw):
        calls.append("with_plan_runs")
        return real(*a, **kw)

    monkeypatch.setattr(aad, "with_plan_runs", with_plan_runs)
    checks = [
        _apply_check("stacks/app", "dev-eu", plan_run="41", cells=2, id=1),
        _apply_check("stacks/web", "dev-eu", plan_run="41", cells=2, id=2),
        behind_check("stacks/app", "dev-eu", plan_run="42", cells=1, id=3),
    ]
    with pytest.raises(SystemExit) as e:
        _run_main(
            tmp_path,
            monkeypatch,
            envs=["dev-eu"],
            decision="APPROVED",
            checks=checks,
            tree={"dev-eu": ["stacks/app", "stacks/web"]},
            lock_reads=lock_reads,
        )
    assert e.value.code == behind_message(["stacks/app / dev-eu"])
    assert calls == []
    assert lock_reads == []
    assert detect_report() == {
        "behind": [{"stack": "stacks/app", "environment": "dev-eu"}],
        "base": "main",
        "complete": True,
    }


@pytest.mark.parametrize(
    ("changed", "checks", "refused"),
    [
        pytest.param(
            {"stacks/app"},
            [
                _apply_check("stacks/app", "dev-eu", cells=2),
                _apply_check("stacks/db", "prod", cells=2),
            ],
            ["stacks/app / dev-eu"],
            id="overlap-refuses",
        ),
        pytest.param(
            {"stacks/db"},
            [
                _apply_check("stacks/app", "dev-eu", cells=2),
                _apply_check("stacks/db", "prod", cells=2),
            ],
            None,
            id="unselected-overlap",
        ),
        pytest.param(
            (),
            [
                _apply_check("stacks/app", "dev-eu", cells=2),
                behind_check("stacks/db", "prod", plan_run="123456", cells=2),
            ],
            None,
            id="unselected-record",
        ),
    ],
)
def test_a_bare_apply_checks_only_the_cells_it_would_apply(
    tmp_path, monkeypatch, changed, checks, refused
):
    """`prod` is `targeted`, so the bare form selects only `dev-eu`'s cell: the overlap is asked
    about it alone, a fresh overlap of it refuses, and a fresh overlap or behind record of
    `prod`'s cell does not.

    Mutation: answer the overlap as empty (`changed = set()` in `behind_cells`) -- the first
    case applies, red.
    Mutation: check every pending cell (`pending` for `candidates`) -- the other two refuse,
    red.
    Mutation: pass the candidate stacks as `refuse_behind`'s `stacks` -- `stacks/db` is
    missing, red."""
    base_calls = []
    kw = {
        "envs": ["dev-eu", "prod"],
        "targeted": ("prod",),
        "decision": "APPROVED",
        "checks": checks,
        "tree": {"dev-eu": ["stacks/app"], "prod": ["stacks/db"]},
        "changed": changed,
        "base_calls": base_calls,
    }
    if refused:
        with pytest.raises(SystemExit) as e:
            _run_main(tmp_path, monkeypatch, **kw)
        assert e.value.code == behind_message(refused)
    else:
        parsed = _run_main(tmp_path, monkeypatch, **kw)
        assert [c["stack"] for c in wave_cells(parsed)] == ["stacks/app"]
        assert parsed["base_sha"] == BASE_TIP
    assert base_calls == [(BASE_TIP, ["stacks/app"], ["stacks/app", "stacks/db"])]


def test_a_bare_apply_with_no_cell_to_apply_reads_no_pull_request(tmp_path, monkeypatch):
    """Every cell is applied, so nothing is selected: no pull request or tip read, no overlap,
    and `base_sha` is empty.

    Mutation: read the pull request with an empty selection -- two more reads, red."""
    urls, base_calls = [], []
    parsed = _run_main(
        tmp_path,
        monkeypatch,
        envs=["dev-eu"],
        decision="APPROVED",
        checks=[
            check_run(
                name="shipmate / apply / dev-eu / stacks/app", external_id=_record("1", cells=1)
            )
        ],
        urls=urls,
        base_calls=base_calls,
    )
    assert urls == [*PLAN_LISTINGS, CHECK_RUNS_URL]
    assert base_calls == []
    assert parsed["base_sha"] == ""


@pytest.mark.parametrize(
    ("link", "run", "jobs", "refusal"), HELD_CASES.values(), ids=HELD_CASES.keys()
)
def test_a_bare_apply_refuses_a_cell_another_run_holds_unless_it_never_applied(
    tmp_path, monkeypatch, link, run, jobs, refusal
):
    """Run 77 holds `stacks/app / dev-eu`'s apply check `in_progress`: a live run, an ended
    run that applied it unsaved or saved, an unreadable run and a link naming no run refuse the
    whole apply; an ended run that never applied it leaves it to apply.

    Mutation: drop the `refuse_held` call in `bare_main` (the held check reads as pending, as
    before) -- every refusing case applies, red."""
    kw = {
        "envs": ["dev-eu"],
        "decision": "APPROVED",
        "checks": [held_check("o/r", link, cells=1)],
        "answers": [*base_answers("o/r"), *holder_answers("o/r", run, jobs)],
    }
    if refusal is None:
        assert _wave_envs(_run_main(tmp_path, monkeypatch, **kw)) == ["dev-eu"]
        return
    with pytest.raises(SystemExit) as exc:
        _run_main(tmp_path, monkeypatch, **kw)
    assert str(exc.value) == refusal


_LIVE_9 = dispatched_plan(9, PR_NUMBER)


def test_the_listing_is_hand_written():
    """The fixture's listing paths match the hand-written ones, so a status dropped from the
    fixture cannot drop it from every guard here."""
    assert plan_listing_urls("o/r") == PLAN_LISTINGS


def _waiting_bare(tmp_path, monkeypatch, polls, reads=None, plan_run="123456", **kw):
    """`_run_main` over one `stacks/app / dev-eu` cell recording `plan_run` and `plan_polls` on
    a fake clock. Returns `(clock, requested paths, parsed outputs)`."""
    clock = fake_clock(monkeypatch, aad)
    urls = []
    answers = dict(base_answers("o/r")) | plan_polls(clock, "o/r", polls, reads)
    parsed = _run_main(
        tmp_path,
        monkeypatch,
        envs=["dev-eu"],
        checks=[_apply_check("stacks/app", "dev-eu", plan_run=plan_run, cells=1)],
        answers=answers,
        urls=urls,
        **kw,
    )
    return clock, urls, parsed


def test_a_bare_apply_waits_for_a_live_plan_run_before_reading_the_checks(tmp_path, monkeypatch):
    """Mutation: move the `wait_for_plans` call below `_check_run_lines` in `bare_main` (the
    check-runs read comes first)."""
    clock, urls, parsed = _waiting_bare(
        tmp_path,
        monkeypatch,
        [([_LIVE_9], True), ([], True)],
        {9: ["completed"]},
        decision="APPROVED",
    )
    assert [c["stack"] for c in wave_cells(parsed)] == ["stacks/app"]
    assert clock.sleeps == [30, 5]
    assert urls == [
        *PLAN_LISTINGS,
        *PLAN_LISTINGS,
        "repos/o/r/actions/runs/9",
        CHECK_RUNS_URL,
        "repos/o/r/pulls/8",
        "repos/o/r/git/ref/heads/main",
    ]


def test_an_undetermined_bare_apply_fails_without_listing_plan_runs(tmp_path, monkeypatch):
    """Mutation: move the `wait_for_plans` call above `refuse_undetermined` in `bare_main` (the
    listing is requested, and the live run times the wait out instead)."""
    clock = fake_clock(monkeypatch, aad)
    urls = []
    with pytest.raises(SystemExit) as exc_info:
        _run_main(
            tmp_path,
            monkeypatch,
            envs=["dev-eu"],
            answers=dict(base_answers("o/r")) | plan_polls(clock, "o/r", [([_LIVE_9], True)]),
            urls=urls,
        )
    assert str(exc_info.value) == (
        "::error::not authorized: could not determine the PR's review decision (got ''); GitHub "
        "returned a review decision this engine does not know; check the pinned engine version, "
        "then retry."
    )
    assert urls == []
    assert clock.sleeps == []


def test_a_bare_cell_a_waited_run_replanned_refuses(tmp_path, monkeypatch):
    """Mutation: delete the `refuse_replanned` call in `bare_main` (the cell applies)."""
    with pytest.raises(aad.Refused) as exc_info:
        _waiting_bare(
            tmp_path,
            monkeypatch,
            [([_LIVE_9], True), ([], True)],
            {9: ["completed"]},
            plan_run="9",
            decision="APPROVED",
        )
    assert str(exc_info.value) == (
        "::error::apply aborted: shipmate plan run 9 of this pull request planned stacks/app / "
        "dev-eu while this apply waited for it; review its plan, then comment the same "
        "`shipmate apply` command"
    )


@pytest.mark.parametrize(
    "check",
    [
        retitled_check("stacks/app", cells=1),
        {
            **retitled_check("stacks/app", shown="+1 ~0 -0", cells=1),
            "status": "completed",
            "conclusion": "stale",
        },
    ],
    ids=["retitled", "stale"],
)
def test_a_bare_apply_retries_a_cell_an_earlier_apply_run_attempted(tmp_path, monkeypatch, check):
    """Only the auto form holds an attempted cell; a writer's `shipmate apply` retries it.

    Mutation: compute `attempted_cells` in every form of `bare_main` -- both cases hold, red."""
    parsed = _run_main(tmp_path, monkeypatch, envs=["dev-eu"], decision="APPROVED", checks=[check])
    assert _wave_envs(parsed) == ["dev-eu"]
    assert detect_report()["held_cells"] == []


def test_main_partitions_lanes_by_the_env_order_reach(tmp_path, monkeypatch):
    """`r` runs after `b`, `b` after `a`; `b` is in qa and prod, prod needs qa. `r`'s walk
    crosses `b` in qa alone, so it never reaches `a/dev-eu`: two lanes. Mutation: pass `{}` for
    `levels` to `stage_outputs` in `bare_main` -- `b/prod` reaches `a/dev-eu`, one lane: red."""
    parsed = _run_main(
        tmp_path,
        monkeypatch,
        envs=[],
        tree={"dev-eu": ["r", "a"]},
        tags={"r": ["env/dev-eu"], "b": ["env/qa", "env/prod"], "a": ["env/qa", "env/dev-eu"]},
        deps={"a": set(), "b": {"a"}, "r": {"b"}},
        checks=[_apply_check("r", "dev-eu", cells=2), _apply_check("a", "dev-eu", cells=2)],
        order={"prod": ["qa"]},
        decision="APPROVED",
    )
    assert [lane["keys"] for lane in json.loads(parsed["lanes"])] == [["L0-W0"], ["L0-W2"]]


def test_main_keeps_a_chain_in_one_lane(tmp_path, monkeypatch):
    """`b` runs after `a`, both in dev-eu: one lane of two stages. Mutation: pass `{}` for the tags
    to `stage_outputs` in `bare_main` -- no walk reaches `a`, two lanes: red."""
    parsed = _run_main(
        tmp_path,
        monkeypatch,
        envs=[],
        tree={"dev-eu": ["a", "b"]},
        tags={"a": ["env/dev-eu"], "b": ["env/dev-eu"]},
        deps={"a": set(), "b": {"a"}},
        checks=[_apply_check("a", "dev-eu", cells=2), _apply_check("b", "dev-eu", cells=2)],
        decision="APPROVED",
    )
    assert [lane["keys"] for lane in json.loads(parsed["lanes"])] == [["L0-W0", "L0-W1"]]
