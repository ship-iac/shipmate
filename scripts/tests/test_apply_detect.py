import contextlib
import json
import os
import pathlib
import subprocess
import types

import pytest
from _detect_fixtures import (
    APP_ID,
    BASE_REFUSALS,
    BASE_TIP,
    GH_FAILED,
    HEAD,
    HELD_CASES,
    HOLDER,
    PLAN_SHA,
    PR_NUMBER,
    RUN_ENV,
    _apply_check,
    _record,
    answering_run_graph,
    base_answers,
    behind_check,
    behind_message,
    cell_job,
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
    stub_base_changed,
    stub_read_locks,
    wave_cells,
)
from _detect_fixtures import check_run as _check
from _loader import detect_report, github_outputs, load_script
from _shipmate import run_annotated

ad = load_script("apply-detect")

#: What a detect reads when a test names no table. `layout` is required, and `folder`
#: derives no identity variables, so a row carries only the stamp and the tier.
_MINIMAL_TABLE = {"layout": "folder"}


def test_workset_is_the_graph_paths_whose_apply_check_is_present():
    # Membership is the head's apply checks, not one run's artifact names: a stack planned into
    # an artifact but carrying no check is not applied, and a check for another env is not this
    # env's work.
    names = {
        "shipmate / apply / dev-eu / stacks/app",
        "shipmate / apply / dev-eu / stacks/dns",
        "shipmate / apply / dev-us / stacks/platform",
        "plan / stacks/platform / dev-eu",
    }
    graph_paths = ["stacks/app", "stacks/dns", "stacks/platform"]
    assert ad.paths_with_checks("dev-eu", graph_paths, names) == ["stacks/app", "stacks/dns"]


def test_workset_forward_constructs_the_name_and_never_parses_it():
    """Both paths must resolve. `components/app` contains the '/' that makes a split-on-'/'
    parse wrong, and `a / b` holds the ' / ' separator itself. Construction from the path binds
    each cell to its own check, so neither path can be misresolved."""
    graph_paths = ["components/app", "a / b", "stacks/unplanned"]
    names = {"shipmate / apply / dev-eu / components/app", "shipmate / apply / dev-eu / a / b"}
    assert ad.paths_with_checks("dev-eu", graph_paths, names) == ["components/app", "a / b"]


def test_cells_take_the_workload_from_the_tags():
    """Never from the check name: the name carries no workload, and a cell that invented one
    from its path would assume the wrong environment role."""
    cells = ad.cells_for_env(
        "dev-eu",
        ["stacks/app", "stacks/dns"],
        {"stacks/app": ["env/dev-eu", "workload/net-edge"], "stacks/dns": ["env/dev-eu"]},
    )
    assert cells == [
        {
            "stack": "stacks/app",
            "environment": "dev-eu",
            "workload": "net-edge",
        },
        {"stack": "stacks/dns", "environment": "dev-eu", "workload": ""},
    ]


def test_cells_raise_on_a_stack_missing_from_the_map():
    """`tags_of` refuses such a stack before this runs, so no default applies it with the
    generic role. Mutation: `tags_by_stack.get(p, [])` in `cells_for_env` -- `stacks/dns`
    becomes a cell with no workload."""
    with pytest.raises(KeyError):
        ad.cells_for_env("dev-eu", ["stacks/app", "stacks/dns"], {"stacks/app": ["env/dev-eu"]})


_TWO_CELLS = [
    {"stack": "stacks/app", "environment": "dev-eu"},
    {"stack": "stacks/dns", "environment": "dev-eu"},
]


def _lines(*checks):
    return [json.dumps(c) for c in checks]


_APP_CHECK = _apply_check("stacks/app", plan_run="111", plan_sha256="a" * 64, cells=1)


def test_each_cell_carries_the_plan_run_and_digest_its_own_check_names():
    # The recovery shape: one cell re-planned by a later run while its sibling is still named
    # by the first. Each must apply from the run that planned it, and each must be bound to
    # the plan text reviewed for IT -- one shared digest would let a sibling's text vouch for
    # this cell's plan. Mutation: write `"plan_sha256": run` in `with_plan_runs` -- the
    # digests become run ids, red.
    lines = _lines(
        _APP_CHECK, _apply_check("stacks/dns", plan_run="222", plan_sha256="b" * 64, cells=1)
    )
    out = ad.with_plan_runs(_TWO_CELLS, lines, APP_ID, pr_number=PR_NUMBER, base_ref="main")
    assert out == [
        {
            "stack": "stacks/app",
            "environment": "dev-eu",
            "plan_run_id": "111",
            "plan_sha256": "a" * 64,
        },
        {
            "stack": "stacks/dns",
            "environment": "dev-eu",
            "plan_run_id": "222",
            "plan_sha256": "b" * 64,
        },
    ]


def test_a_cell_with_a_plan_run_but_no_digest_refuses_with_its_own_message():
    """The cell's record carries a run, so the missing-plan-run arm cannot absorb this: the two
    refusals name different causes and different remedies, and a reader told "no plan run"
    would go looking for a check that exists."""
    with pytest.raises(SystemExit) as exc_info:
        ad.with_plan_runs(
            _TWO_CELLS,
            _lines(
                _APP_CHECK, _apply_check("stacks/dns", plan_run="222", plan_sha256=None, cells=1)
            ),
            APP_ID,
            pr_number=PR_NUMBER,
            base_ref="main",
        )
    assert str(exc_info.value) == (
        "::error::apply aborted: no plan-text digest recorded for shipmate / apply / dev-eu / "
        "stacks/dns: the reviewed plan text cannot be checked against the plan that would be "
        "applied, so this apply is refused rather than run unverified. Re-plan these stacks on "
        "their pull request, then apply again; if that pull request has already merged, a new pull "
        "request touching them plans and applies them afresh."
    )


def test_a_cell_whose_check_names_no_plan_run_refuses():
    # Not skipped and not defaulted: falling back to a run lookup keyed on a plan run's
    # head_sha is the platform dependency this path exists to drop, and a silent default
    # applies a cell from nowhere. `stacks/dns` carries no check, and the message is the
    # missing-run one: a cell with no check at all is not a cell whose digest went missing.
    # Mutation: raise the missing-digest refusal before the missing-run one -- red.
    with pytest.raises(SystemExit) as exc_info:
        ad.with_plan_runs(
            _TWO_CELLS, _lines(_APP_CHECK), APP_ID, pr_number=PR_NUMBER, base_ref="main"
        )
    assert str(exc_info.value) == (
        "::error::apply aborted: no plan run recorded for shipmate / apply / dev-eu / stacks/dns: "
        "the apply check names no plan run to apply from (post-merge, the cell may have no apply "
        "check at all), so the apply is refused. Re-plan these stacks on their pull request, "
        "then apply again; if that pull request has already merged, a new pull request "
        "touching them plans and applies them afresh."
    )


def test_filter_pending_drops_completed():
    cells = [
        {"stack": "stacks/app", "environment": "dev-eu"},
        {"stack": "stacks/dns", "environment": "dev-eu"},
    ]
    completed = {"shipmate / apply / dev-eu / stacks/dns"}
    kept = ad.filter_pending(cells, completed)
    assert [c["stack"] for c in kept] == ["stacks/app"]


def _completed(monkeypatch, checks):
    """The "already applied" set apply-detect reports for `checks`, with only `gh` stubbed:
    the listing is fetched and queried exactly as `main()` does. A raw string in `checks`
    passes through unparsed, for the malformed-line case."""
    jsonl = "\n".join(json.dumps(c) if isinstance(c, dict) else c for c in checks)
    monkeypatch.setattr(ad, "_run", lambda args: jsonl)
    forbid_shared_runner(monkeypatch)
    return ad.ag.app_done_names(ad._check_run_lines("acme/repo", HEAD), APP_ID)


def test_completed_failure_apply_stays_pending(monkeypatch):
    # "completed" status with a failing conclusion must not count as done: apply-detect shares
    # apply-gate's success/neutral predicate.
    cells = [{"stack": "stacks/app", "environment": "dev-eu"}]
    done = _completed(monkeypatch, [_check(conclusion="failure")])
    assert ad.filter_pending(cells, done) == cells


def test_foreign_app_completed_check_stays_pending(monkeypatch):
    # A completed+success check authored by another identity (github-actions, app id 15368)
    # must not count as done. The App id (999 here) reaches the predicate as an argument, not
    # by the query reading SHIPMATE_APP_ID itself.
    cells = [{"stack": "stacks/app", "environment": "dev-eu"}]
    done = _completed(monkeypatch, [_check(app={"id": 15368})])
    assert ad.filter_pending(cells, done) == cells


def test_check_runs_jsonl_parsing_reuses_apply_gates_parse_jsonl(monkeypatch):
    # No private json.loads-per-line loop: a malformed line raises SystemExit naming the
    # offending line, through the single shared implementation.
    with pytest.raises(SystemExit) as exc_info:
        _completed(monkeypatch, ['{"a": 1}', "not-json-garbage-{{{"])
    assert "not-json-garbage" in str(exc_info.value)


def test_dag_shape_notice_reports_a_flat_graph():
    # The migration shape: every stack independent, so the whole repository would apply at
    # once. Nothing can detect the missing edges, so this line is how a reader who knows the
    # repository notices.
    deps = {"stacks/a": set(), "stacks/b": set(), "stacks/c": set()}
    assert ad.dag_shape_notice(deps) == (
        "::notice::3 stacks, 0 after edges, 1 dependency levels; 3 stacks would apply concurrently"
    )


def test_dag_shape_notice_reports_a_layered_graph():
    # `stacks/d` carries two edges on purpose: with one edge per dependent stack, an edge count
    # and a count of stacks-that-have-dependencies agree, and the figure a reader is asked to
    # judge is the edge count.
    deps = {
        "stacks/a": set(),
        "stacks/b": {"stacks/a"},
        "stacks/c": {"stacks/a"},
        "stacks/d": {"stacks/b", "stacks/c"},
    }
    assert ad.dag_shape_notice(deps) == (
        "::notice::4 stacks, 4 after edges, 3 dependency levels; 2 stacks would apply concurrently"
    )


def _apply_env(monkeypatch, tmp_path, table=None, reads=None, **overrides):
    """Env for a main() run; returns the GITHUB_OUTPUT path."""
    out = tmp_path / "out.txt"
    env = {
        "GITHUB_REPOSITORY": "acme/iac",
        "SHIPMATE_ENV": "dev-eu",
        "SHIPMATE_HEAD_SHA": "a" * 40,
        "SHIPMATE_PR_NUMBER": PR_NUMBER,
        "GITHUB_OUTPUT": str(out),
        "SHIPMATE_APP_ID": APP_ID,
        "SHIPMATE_REVIEW_DECISION": "APPROVED",
        **RUN_ENV,
    }
    env.update(overrides)
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    _stub_read_table(monkeypatch, table, reads)
    return out


def _stub_read_table(monkeypatch, table, reads):
    """Every detect reads the environment table from the default branch before it stamps; the
    real read shells out to gh, git and terramate, none of which CI has. One entry is appended
    to `reads` per call, which is how the one-parse-per-operation count is taken."""

    def read_table():
        if reads is not None:
            reads.append(1)
        return dict(table or _MINIMAL_TABLE)

    monkeypatch.setattr(ad.bm.ec, "read_table", read_table)


def _stub_apply(
    monkeypatch,
    deps,
    checks,
    dot=None,
    locks=None,
    lock_reads=None,
    *,
    changed=(),
    base_calls=None,
    answers=None,
):
    """Stub the apply path's IO: the run-graph, the check-run listing, the pull request and base
    tip reads (`answers`, default `base_answers`), the overlap (`stub_base_changed` with
    `changed` and `base_calls`), the per-stack tag query and the lock read
    (`stub_read_locks`). Every terramate call must be stubbed, because
    CI installs uv alone -- a real invocation passes on a developer machine and fails there.
    `dot`, run-graph text, keeps `run_graph_deps` real and answers its Terramate call; `deps`
    then only keys the tag map.

    Returns the list of `gh api` paths main() requested, so a re-added run lookup shows up as
    an extra entry rather than as a silent success."""
    urls = []
    listing = "\n".join(json.dumps(c) for c in checks)
    body = routed(dict(base_answers("acme/iac") if answers is None else answers), lambda: listing)

    def _run(args):
        assert args[0] == "gh", args
        url = next(a for a in args if a.startswith("repos/"))
        urls.append(url)
        return body(url)

    stub_base_changed(monkeypatch, ad.bm, changed, base_calls)
    runner = _run
    if dot is None:
        monkeypatch.setattr(ad.bm, "run_graph_deps", lambda: deps)
    else:
        runner = answering_run_graph(_run, dot)
    monkeypatch.setattr(ad, "_run", runner)
    monkeypatch.setattr(ad.bm, "_run", runner)
    forbid_shared_runner(monkeypatch)
    monkeypatch.setattr(
        ad.bm, "all_tags", lambda: {s: ["env/dev-eu", "workload/app"] for s in deps}
    )
    stub_read_locks(monkeypatch, ad.cl, locks, lock_reads)
    return urls


class _Stop(Exception):
    pass


@pytest.mark.parametrize(
    ("environment", "expected"), [("", ["bare_main"]), ("dev-eu", ["refuse_unreviewed"])]
)
def test_main_routes_an_empty_env_to_the_bare_form_and_never_to_the_review_refusal(
    monkeypatch, tmp_path, environment, expected
):
    """`_review_reason` reads an empty env as a bare apply, exempt when any entry is review-exempt,
    so an empty env reaching `refuse_unreviewed` is a bypassed refusal.

    Mutation: route on `env is None` instead of `not env` -- the empty case reaches
    `validate_env`'s SystemExit. Mutation: `if env:` -- dev-eu records `bare_main`, and the
    empty case reaches that SystemExit."""
    _apply_env(monkeypatch, tmp_path, SHIPMATE_ENV=environment)
    calls = []
    monkeypatch.setattr(ad, "bare_main", lambda: calls.append("bare_main"))

    def _refuse(*a):
        calls.append("refuse_unreviewed")
        raise _Stop

    monkeypatch.setattr(ad, "refuse_unreviewed", _refuse)
    with contextlib.suppress(_Stop):
        ad.main()
    assert calls == expected


def test_workset_never_resolves_a_slug_back_to_a_stack():
    """`a/b` and `a-b` slug identically, and only `a-b` carries an apply check, so only `a-b`
    is in the workset. A pull request adding `a-b` beside an unchanged `a/b` never shows the
    pair to build-matrix's plan-time collision guard, since `a/b` is not in `terramate list
    --changed`, so this is the whole protection: nothing here resolves a name back to a path."""
    assert ad.paths_with_checks("dev-eu", ["a/b", "a-b"], {"shipmate / apply / dev-eu / a-b"}) == [
        "a-b"
    ]


def test_apply_path_never_enrols_a_slug_alike_stack(monkeypatch, tmp_path):
    # The same property through the real entry point: a second construction that slugged its
    # way from a check name back to a path would enrol `a/b` here.
    out = _apply_env(monkeypatch, tmp_path)
    _stub_apply(monkeypatch, {"a/b": set(), "a-b": set()}, [_apply_check("a-b", cells=1)])
    ad.main()
    assert [c["stack"] for c in first_stage(github_outputs(out))] == ["a-b"]


def test_apply_path_makes_no_run_lookup_at_all(monkeypatch, tmp_path):
    # No site keys an apply on a plan run's head_sha any more. Whole-list comparison against a
    # hand-written constant, so an added gh api call -- a run lookup, an artifact listing --
    # reddens here. The lock read is stubbed above the runner (`stub_read_locks`).
    out = _apply_env(monkeypatch, tmp_path)
    urls = _stub_apply(monkeypatch, {"stacks/app": set()}, [_apply_check("stacks/app", cells=1)])
    ad.main()
    assert len(first_stage(github_outputs(out))) == 1  # Not vacuous: a cell exists.
    assert urls == [
        *_LISTINGS,
        f"repos/acme/iac/commits/{'a' * 40}/check-runs?filter=all&per_page=100",
        "repos/acme/iac/pulls/8",
        "repos/acme/iac/git/ref/heads/main",
    ]


def test_a_targeted_apply_reads_the_tag_metadata_once(monkeypatch, tmp_path):
    """Mutation: call `bm.tags_of(paths)` without the map -- two reads."""
    out = _apply_env(monkeypatch, tmp_path)
    _stub_apply(monkeypatch, {"stacks/app": set()}, [_apply_check("stacks/app", cells=1)])
    reads = []

    def all_tags():
        reads.append(1)
        return {"stacks/app": ["env/dev-eu"]}

    monkeypatch.setattr(ad.bm, "all_tags", all_tags)
    ad.main()
    assert len(first_stage(github_outputs(out))) == 1
    assert reads == [1]


def test_a_forged_completed_check_does_not_mark_a_cell_applied(monkeypatch, tmp_path):
    # A completed+success check of the same name from another identity (github-actions, app id
    # 15368) must not count the cell as applied. It is also the newer run of that name, so only
    # the App filter keeps the cell in.
    out = _apply_env(monkeypatch, tmp_path)
    _stub_apply(
        monkeypatch,
        {"stacks/app": set()},
        [
            _apply_check("stacks/app", cells=1),
            _check(name="shipmate / apply / dev-eu / stacks/app", id=2, app={"id": 15368}),
        ],
    )
    ad.main()
    assert [c["stack"] for c in first_stage(github_outputs(out))] == ["stacks/app"]


def test_a_record_less_completed_check_does_not_block_the_rest(monkeypatch, tmp_path):
    """`stacks/dns` is applied and its completed check carries a bare-hex record naming no plan
    run. Only cells still to be applied need one, so it does not block the rest."""
    out = _apply_env(monkeypatch, tmp_path)
    _stub_apply(
        monkeypatch,
        {"stacks/app": set(), "stacks/dns": set()},
        [
            _apply_check("stacks/app", plan_run="42", cells=1),
            _check(name="shipmate / apply / dev-eu / stacks/dns", external_id="b" * 64),
        ],
    )
    ad.main()
    assert [c["stack"] for c in first_stage(github_outputs(out))] == ["stacks/app"]


def test_a_failed_apply_check_stays_re_appliable(monkeypatch, tmp_path):
    """completed with a failing conclusion: done being run, but not applied. Such a cell is not
    "pending" and must still be in the workset -- membership by pending-ness alone would
    silently drop the one cell an operator is retrying."""
    out = _apply_env(monkeypatch, tmp_path)
    _stub_apply(
        monkeypatch,
        {"stacks/app": set()},
        [
            _check(
                name="shipmate / apply / dev-eu / stacks/app",
                conclusion="failure",
                external_id=_record("42", cells=1),
            )
        ],
    )
    ad.main()
    assert [c["stack"] for c in first_stage(github_outputs(out))] == ["stacks/app"]


def test_main_emits_the_dag_shape_notice(monkeypatch, tmp_path, capsys):
    # The line is worth nothing unprinted, so this executes the real entry point. An absent
    # decision refuses the run, and this test is about the notice.
    _apply_env(monkeypatch, tmp_path)
    _stub_apply(
        monkeypatch,
        {"stacks/a": set(), "stacks/b": {"stacks/a"}},
        [_apply_check("stacks/a", cells=1)],
    )
    ad.main()
    assert (
        "::notice::2 stacks, 1 after edges, 2 dependency levels; 1 stacks would apply concurrently"
        in capsys.readouterr().out.splitlines()
    )


def test_main_refuses_a_cyclic_run_graph_naming_the_cycle(monkeypatch, tmp_path):
    """The double stubs `run_graph_deps`, so the cycle reaches the `dag_shape_notice` and
    `stage_outputs` sorts; in production the real `run_graph_deps` refuses it first.

    Mutation: `levels` for `stack_levels` in both `dag_shape_notice` and
    `waves.stage_outputs` -- a raw `CycleError` escapes instead of this `SystemExit`."""
    _apply_env(monkeypatch, tmp_path)
    _stub_apply(
        monkeypatch,
        {"stacks/a": {"stacks/b"}, "stacks/b": {"stacks/a"}},
        [_apply_check("stacks/a", cells=2), _apply_check("stacks/b", cells=2)],
    )
    with pytest.raises(SystemExit) as exc:
        ad.main()
    assert str(exc.value) == (
        "::error::stack ordering cycle through stacks/a, stacks/b: a stack ordered after itself, "
        "directly or through other stacks, has no first wave. Remove one `after` or `before` "
        "entry on that loop in the stack configuration."
    )


def test_main_reads_the_run_graph_through_build_matrix(monkeypatch, tmp_path):
    """The targeted form reads the run-graph through `bm.run_graph_deps`, whose sort refuses a
    cycle before the check-run listing. `run_graph_capture("cycle-two")` is the raw capture;
    `_run` answers the run-graph argv, so `run_graph_deps` is real. A later sort gives the
    same message, so the empty `gh api` list is what tells the two reads apart.

    Mutations: `deps = wv.parse_dot(bm._run([...run-graph argv...]))` for the targeted form's
    `bm.run_graph_deps()`; move that read after `_check_run_lines` (reddens this test alone).
    Either way the listing is requested before the refusal."""
    _apply_env(monkeypatch, tmp_path)
    urls = _stub_apply(
        monkeypatch,
        {"a": set(), "b": set()},
        [_apply_check("a", cells=1)],
        run_graph_capture("cycle-two"),
    )
    with pytest.raises(SystemExit) as exc:
        ad.main()
    assert str(exc.value) == (
        "::error::stack ordering cycle through a, b: a stack ordered after itself, directly or "
        "through other stacks, has no first wave. Remove one `after` or `before` entry on that "
        "loop in the stack configuration."
    )
    assert urls == []


def test_main_refuses_more_stages_than_a_matrix_holds(monkeypatch, tmp_path, capsys):
    """`main` reaches `stage_outputs`' stage-count refusal before any output. The DAG-shape notice
    still prints first: it is the line that explains the depth.

    Mutation: print the DAG-shape notice after `stage_outputs` -- the notice is missing.
    """
    stacks = [f"stacks/s{i}" for i in range(257)]
    deps = {s: ({stacks[i - 1]} if i else set()) for i, s in enumerate(stacks)}
    out = _apply_env(monkeypatch, tmp_path)
    out.touch()  # The runner creates GITHUB_OUTPUT before the step runs.
    _stub_apply(monkeypatch, deps, [_apply_check(s, cells=257) for s in stacks])

    with pytest.raises(SystemExit, match="spans 257 stages"):
        ad.main()

    assert out.read_text(encoding="utf-8") == ""
    assert capsys.readouterr().out.splitlines() == [
        (
            "::notice::257 stacks, 256 after edges, 257 dependency levels; "
            "1 stacks would apply concurrently"
        )
    ]


_ENV_CHARSET = (
    " is not an environment name: "
    "lowercase letters, digits, '-' and '_', with no quotes, spaces or path separators."
)


def _long_targeted(monkeypatch, tmp_path, length):
    """A targeted apply of two cells, each carrying `length` characters of `tf_vars`, a full-row
    field that reaches neither `projections` nor `cells`."""
    stacks = ["stacks/a", "stacks/b"]
    pad = {"vars": {"TF_VAR_pad": "v" * length}}
    out = _apply_env(
        monkeypatch, tmp_path, table={"layout": "folder", "environments": {"dev-eu": pad}}
    )
    _stub_apply(monkeypatch, {s: set() for s in stacks}, [_apply_check(s, cells=2) for s in stacks])
    return out


def _long_named(monkeypatch, tmp_path, handoff):
    """A targeted apply of two cells, one stack name padded so the lock handoff, `cells` plus the
    50 bytes of its `APPROVED` wrapper, is `handoff` bytes."""
    short = [
        {"stack": "stacks/a", "environment": "dev-eu"},
        {"stack": "s/", "environment": "dev-eu"},
    ]
    stacks = ["stacks/a", "s/" + "x" * (handoff - 50 - len(json.dumps(short)))]
    out = _apply_env(monkeypatch, tmp_path)
    _stub_apply(monkeypatch, {s: set() for s in stacks}, [_apply_check(s, cells=2) for s in stacks])
    return out


def test_main_writes_a_lock_handoff_at_the_env_limit(monkeypatch, tmp_path):
    """Mutation: `>=` in the handoff check -- refuses, red."""
    out = _long_named(monkeypatch, tmp_path, 120_000)
    ad.main()
    assert len(github_outputs(out)["cells"]) == 119_950


def test_main_refuses_a_lock_handoff_over_the_env_limit_before_any_output(monkeypatch, tmp_path):
    """`cells` is 119,951 bytes, under the limit. Mutations: measure `stages["cells"]` instead of
    the handoff -- passes, red; drop the check from `main` -- red; check after `write_outputs` --
    the outputs exist, red."""
    out = _long_named(monkeypatch, tmp_path, 120_001)
    with pytest.raises(SystemExit) as exc:
        ad.main()
    assert str(exc.value) == (
        "::error::the run's 2 cells make a lock handoff of 120001 bytes (> 120000), past what one "
        "environment variable carries; split the change across pull requests."
    )
    assert not out.exists()
    assert not pathlib.Path(os.environ["SHIPMATE_REPORT_PATH"]).exists()


def test_main_writes_stage_outputs_under_the_output_cap(monkeypatch, tmp_path):
    """Mutation: `OUTPUT_CAP = 400_000` -- refuses, red."""
    out = _long_targeted(monkeypatch, tmp_path, 234_000)
    ad.main()
    lanes = json.loads(github_outputs(out)["lanes"])
    assert [lane["counts"] for lane in lanes] == [[2]]


def test_main_refuses_outputs_over_the_cap_before_the_report(monkeypatch, tmp_path):
    """Mutation: drop the cap check -- no refusal, red. Mutation: write the report before the
    outputs -- the report exists, red."""
    out = _long_targeted(monkeypatch, tmp_path, 260_000)
    with pytest.raises(SystemExit) as exc:
        ad.main()
    assert str(exc.value) == (
        "::error::the outputs for 2 cells total 521596 characters (> 500000), past what a "
        "job's outputs carry; split the change."
    )
    assert not out.exists()
    assert not pathlib.Path(os.environ["SHIPMATE_REPORT_PATH"]).exists()


@pytest.mark.parametrize(
    ("value", "message"),
    [
        ("Dev-EU", "::error::SHIPMATE_ENV 'Dev-EU'" + _ENV_CHARSET),
        ("dev/eu", "::error::SHIPMATE_ENV 'dev/eu'" + _ENV_CHARSET),
        (
            "shipmate-engine",
            (
                "::error::SHIPMATE_ENV 'shipmate-engine' names 'shipmate-engine', the engine's own "
                "environment, which holds the shipmate App's private key; use another name."
            ),
        ),
    ],
    ids=["upper", "path", "engine"],
)
def test_validate_env_refuses_a_name_no_environment_can_take(value, message):
    """Mutations: refuse only a `.` in `value` -- `Dev-EU` passes; delete the `ENGINE_ENV`
    check from `check_env_name`, or change `ENGINE_ENV`'s value -- `shipmate-engine` passes."""
    with pytest.raises(SystemExit) as e:
        ad.validate_env(value)
    assert str(e.value) == message


def test_validate_env_rejects_empty():
    """Each caller acts on one environment: `main` routes an empty env to `bare_main` before
    this, and unlock-detect has no all-environments form.

    Mutation: run the name check before the empty check -- `""` gets the charset message."""
    with pytest.raises(SystemExit) as e:
        ad.validate_env("")
    assert str(e.value) == "::error::SHIPMATE_ENV is empty; this path is single-env."


def test_validate_env_accepts_normal():
    ad.validate_env("dev-eu")  # A hyphenated env is fine.
    ad.validate_env("eu")  # This must not raise.


def test_duplicate_run_newer_queued_stays_pending():
    # An old completed+success run must not mask a newer queued run of the same check name:
    # the latest run per name governs.
    cells = [{"stack": "stacks/app", "environment": "dev-eu"}]
    checks = [
        {
            "name": "shipmate / apply / dev-eu / stacks/app",
            "status": "completed",
            "conclusion": "success",
            "started_at": "2026-07-18T10:00:00Z",
            "id": 1,
        },
        {
            "name": "shipmate / apply / dev-eu / stacks/app",
            "status": "queued",
            "conclusion": None,
            "started_at": "2026-07-18T11:00:00Z",
            "id": 2,
        },
    ]
    done = ad.ag.done_names(checks)
    assert ad.filter_pending(cells, done) == cells


def test_main_wires_the_tag_map_into_the_cells(tmp_path, monkeypatch):
    """The whole-tree tag map reaches the cells, and only the workset becomes cells.

    Mutations: pass `{}` as the map to `cells_for_env` -- the cell loses its workload; pass
    the map's keys as the paths -- `stacks/unrelated` joins the workset and refuses for want
    of a plan run."""
    out = _apply_env(monkeypatch, tmp_path)
    _stub_apply(
        monkeypatch,
        {"stacks/app": set(), "stacks/unrelated": set()},
        [_apply_check("stacks/app", plan_run="42", cells=1)],
    )
    monkeypatch.setattr(
        ad.bm,
        "all_tags",
        lambda: {"stacks/app": ["env/dev-eu", "workload/net-edge"], "stacks/unrelated": []},
    )
    ad.main()
    parsed = github_outputs(out)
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


def test_main_refuses_a_workset_stack_the_metadata_lacks(tmp_path, monkeypatch):
    """Mutation: index `all_tags()` with `.get(p, [])` in `main` -- the cell plans untagged."""
    _apply_env(monkeypatch, tmp_path)
    _stub_apply(
        monkeypatch, {"stacks/app": set()}, [_apply_check("stacks/app", plan_run="42", cells=1)]
    )
    monkeypatch.setattr(ad.bm, "all_tags", lambda: {})
    with pytest.raises(SystemExit) as e:
        ad.main()
    assert str(e.value) == (
        "::error::terramate debug show metadata printed no tags for 1 stack(s): stacks/app. "
        "Two causes produce this: a working directory other than the repository root, where "
        "`terramate list` prints stack paths relative to it and the metadata does not; or "
        "metadata output this parser does not read, as after a Terramate version change."
    )


def _gate(exempt):
    """A structure-valid table whose entries named in `exempt`, a comma-separated string,
    hold `review: false`."""
    return {
        "layout": "folder",
        "environments": {e: {"review": False} for e in exempt.split(",") if e},
    }


# The engine resolves the exemption list itself and refuses on it, because an exempt-list action
# input wider than the repository's own configuration would otherwise apply unreviewed on the
# targeted path unconditionally.
@pytest.mark.parametrize(
    ("decision", "exempt"),
    [
        ("NONE", ""),
        ("APPROVED", ""),
        ("APPROVED", "prod-eu"),
        ("REVIEW_REQUIRED", "dev-eu"),
        ("REVIEW_REQUIRED", "other,dev-eu"),
    ],
)
def test_refuse_unreviewed_lets_an_authorized_apply_through(decision, exempt):
    ad.refuse_unreviewed("dev-eu", _gate(exempt), decision)  # must not raise


@pytest.mark.parametrize(
    ("decision", "exempt"),
    [
        # The hole: an unreviewed pull request with the variable unset. The input the
        # consumer wired into comment-ops cannot widen this.
        ("REVIEW_REQUIRED", ""),
        # Review-exempt, but not this env.
        ("REVIEW_REQUIRED", "prod-eu"),
        ("CHANGES_REQUESTED", "dev-eu"),
        ("BANANA", ""),
        # Wiring drift: the decision never arrived at all.
        ("", "dev-eu"),
        ("", ""),
    ],
)
def test_refuse_unreviewed_refuses_everything_else(decision, exempt):
    with pytest.raises(SystemExit) as exc_info:
        ad.refuse_unreviewed("dev-eu", _gate(exempt), decision)
    assert str(exc_info.value).startswith("::error::not authorized")


@pytest.mark.parametrize(
    ("decision", "kind"),
    [
        ("REVIEW_REQUIRED", ad.Refused),
        ("CHANGES_REQUESTED", ad.Refused),
        ("BANANA", SystemExit),
        ("", SystemExit),
    ],
)
def test_refuse_unreviewed_refuses_by_rule_only_on_a_known_decision(decision, kind):
    """A missing review or requested changes read `refused`; a decision that never arrived or
    has an unknown value is an engine fault and reads `failed`.

    Mutation: raise `Refused` in `refuse_undetermined` -- `BANANA` and `""` red. Mutation: drop
    `CHANGES_REQUESTED` from `authorize.RULE_DECISIONS` -- red."""
    with pytest.raises(SystemExit) as exc_info:
        ad.refuse_unreviewed("dev-eu", _gate(""), decision)
    assert type(exc_info.value) is kind


def test_refuse_unreviewed_reuses_authorizes_selector_verbatim():
    # One function decides review policy on all three call sites, and a second implementation
    # here would eventually disagree with comment-ops about the same pull request. The reason
    # text is compared whole, not paraphrased.
    reason = ad.az._review_reason("REVIEW_REQUIRED", "dev-eu", frozenset({"prod-eu"}))
    with pytest.raises(SystemExit) as exc_info:
        ad.refuse_unreviewed("dev-eu", _gate("prod-eu"), "REVIEW_REQUIRED")
    assert str(exc_info.value) == f"::error::{reason}"


def test_refuse_unreviewed_refuses_an_env_whose_entry_is_under_review():
    """`review: false` on the default branch's entry is the only source, so an environment
    without it is refused whatever else is set.

    Mutation: resolve the exemption from the process environment -- nothing sets it, so this
    stays green while the refusal it pins stops depending on the table at all."""
    with pytest.raises(SystemExit) as exc_info:
        ad.refuse_unreviewed("dev-eu", _gate("prod-eu"), "REVIEW_REQUIRED")
    assert str(exc_info.value).startswith("::error::not authorized")
    # A table flagging no environment exempts none.
    with pytest.raises(SystemExit):
        ad.refuse_unreviewed("dev-eu", _gate(""), "REVIEW_REQUIRED")


def _boom_on_the_workset(monkeypatch):
    """Every call the workset needs fails loudly: the run must die before any API call and
    before any terramate call."""

    def _boom(*a, **kw):
        raise AssertionError("main() built its workset on an unauthorized apply")

    monkeypatch.setattr(ad.bm, "run_graph_deps", _boom)
    monkeypatch.setattr(ad, "_check_run_lines", _boom)


def test_main_refuses_before_it_reads_any_check(monkeypatch, tmp_path):
    # The refusal is the first thing after input validation: the run dies before any API call
    # and before any wave, so the apply checks -- and with them the gate -- stay pending.
    _apply_env(monkeypatch, tmp_path, SHIPMATE_REVIEW_DECISION="REVIEW_REQUIRED")
    _boom_on_the_workset(monkeypatch)
    with pytest.raises(SystemExit) as exc_info:
        ad.main()
    assert str(exc_info.value).startswith("::error::not authorized")


def test_a_refused_targeted_apply_writes_the_refusal_output_whole(monkeypatch, tmp_path):
    """The apply comment names a refused `shipmate apply <env>` from this output. Mutations:
    drop the `write_outputs` call from `run_annotated` -- no output; write the code unsplit --
    the `::error::` prefix stays."""
    out = _apply_env(monkeypatch, tmp_path, SHIPMATE_REVIEW_DECISION="CHANGES_REQUESTED")
    _boom_on_the_workset(monkeypatch)
    with pytest.raises(SystemExit) as exc_info:
        run_annotated(ad.main, refusal_output=True)
    assert exc_info.value.code == 1
    assert out.read_text(encoding="utf-8") == (
        "refusal=not authorized: changes were requested on this PR; resolve them and get a "
        "fresh approval (or dismiss the review), then re-run `shipmate apply`.\n"
        "refused_by_rule=true\n"
    )


def test_an_invalid_environment_name_writes_no_refused_by_rule(monkeypatch, tmp_path):
    """A detect failure that is no rule refusal writes `refusal` alone. Mutation: re-raise
    `check_env_name`'s `SystemExit` in `validate_env` as `Refused` -- a second line."""
    out = _apply_env(monkeypatch, tmp_path, SHIPMATE_ENV="dev.eu")
    _boom_on_the_workset(monkeypatch)
    with pytest.raises(SystemExit) as exc_info:
        run_annotated(ad.main, refusal_output=True)
    assert exc_info.value.code == 1
    assert out.read_text(encoding="utf-8") == (
        "refusal=SHIPMATE_ENV 'dev.eu' is not an environment name: lowercase letters, digits, "
        "'-' and '_', with no quotes, spaces or path separators.\n"
    )


def test_main_refuses_when_the_decision_variable_is_absent(monkeypatch, tmp_path):
    """The default in `os.environ.get("SHIPMATE_REVIEW_DECISION", "")` is the whole fail-closed
    behaviour when `detect`'s `pr` step output never reaches the action. Every other main() test
    sets the variable, so without this case the default could be flipped to "APPROVED"
    unnoticed."""
    _apply_env(monkeypatch, tmp_path)
    monkeypatch.delenv("SHIPMATE_REVIEW_DECISION")
    _boom_on_the_workset(monkeypatch)
    with pytest.raises(SystemExit) as exc_info:
        ad.main()
    assert str(exc_info.value).startswith("::error::not authorized")


def test_main_refuses_an_env_the_gate_table_does_not_exempt(monkeypatch, tmp_path):
    """The table reaches the refusal. `main` resolves the env under test from the table the
    run loaded, so an env the table exempts elsewhere is still refused here.

    Mutation: exempt unconditionally once any entry is review-exempt -- dev-eu is then exempted
    by prod-eu's entry and main() runs to completion."""
    _apply_env(
        monkeypatch,
        tmp_path,
        table=_gate("prod-eu"),
        SHIPMATE_REVIEW_DECISION="REVIEW_REQUIRED",
    )
    _boom_on_the_workset(monkeypatch)
    with pytest.raises(SystemExit) as exc_info:
        ad.main()
    assert str(exc_info.value).startswith("::error::not authorized")


def test_main_exempts_an_env_whose_entry_is_review_exempt(monkeypatch, tmp_path):
    """The other half: an unreviewed apply of a listed env runs.

    Mutation: drop the gate read -- dev-eu is no longer exempt and main() refuses."""
    out = _apply_env(
        monkeypatch,
        tmp_path,
        table=_gate("dev-eu"),
        SHIPMATE_REVIEW_DECISION="REVIEW_REQUIRED",
    )
    _stub_apply(
        monkeypatch, {"stacks/app": set()}, [_apply_check("stacks/app", plan_run="42", cells=1)]
    )
    ad.main()
    assert first_stage(github_outputs(out))[0]["stack"] == "stacks/app"


def test_main_validates_the_table_before_it_reads_the_gate(monkeypatch, tmp_path):
    """A `review: no` reads as review-exempt to a person and resolves as under review. The run
    must die naming the malformed setting, not refuse the apply as unreviewed.

    Mutation: drop `bm.ec.validate_structure(table)` from main -- the refusal passes the
    unvalidated table on and raises "not authorized" rather than naming the setting."""
    _apply_env(
        monkeypatch,
        tmp_path,
        table={"layout": "folder", "environments": {"dev-eu": {"review": "no"}}},
        SHIPMATE_REVIEW_DECISION="REVIEW_REQUIRED",
    )
    _boom_on_the_workset(monkeypatch)
    with pytest.raises(SystemExit) as exc_info:
        ad.main()
    assert str(exc_info.value) == (
        "::error::environments.dev-eu.review must be true or false, got 'no'."
    )


def test_apply_path_loads_the_environment_table_exactly_once(monkeypatch, tmp_path):
    """One parse per operation. The refusal needs the table before the cells exist and
    `env_config` needs it after, and two reads of the default branch can disagree if the
    branch moves mid-run.

    Mutation: drop `table=table` from main's `bm.env_config` call, so `env_config` re-reads
    -- the count becomes 2."""
    reads = []
    _apply_env(monkeypatch, tmp_path, reads=reads)
    _stub_apply(
        monkeypatch, {"stacks/app": set()}, [_apply_check("stacks/app", plan_run="42", cells=1)]
    )
    ad.main()
    assert len(reads) == 1


@pytest.mark.parametrize(
    ("decision", "table", "expected"),
    [
        ("NONE", None, ["dev-eu"]),
        ("NONE", _gate("dev-eu"), []),
        ("APPROVED", None, []),
    ],
)
def test_main_names_a_reviewed_env_applied_with_no_review_required(
    monkeypatch, tmp_path, decision, table, expected
):
    """A null decision authorizes a `review: true` env without a review (no rule requires one,
    or the code-owner rule owns none of the changed files); a review-exempt env's
    `review: false` entry already declares it applies unreviewed, and an approval needs no
    disclosure.

    Mutation: compare `review_decision != "NONE"` in `authorize._review_not_required` -- the
    NONE/reviewed and APPROVED cases swap and go red.
    Mutation: drop its exempt check -- the NONE/exempt case names dev-eu and goes red."""
    _apply_env(monkeypatch, tmp_path, table=table, SHIPMATE_REVIEW_DECISION=decision)
    _stub_apply(
        monkeypatch, {"stacks/app": set()}, [_apply_check("stacks/app", plan_run="42", cells=1)]
    )
    ad.main()
    assert detect_report()["review_not_required_envs"] == expected


def test_main_writes_the_whole_output_file_verbatim(monkeypatch, tmp_path):
    """Whole-file comparison against a hand-written constant, so an added, dropped or reordered
    key on the apply path is caught. apply-run.yml reads the stage outputs, `head_sha` and
    `base_sha`, and the report file holds exactly the targeted form's four fields:
    `review_not_required_envs`, `waiting_cells`, `held_cells` and `env_order`; a targeted
    apply is env-level 0 alone.

    Mutation: drop `held_cells` from `main`'s report -- red.
    Mutation: pass `{env: ["_"]}` as the order to `stage_outputs` -- the stage reads `L1-W0`."""
    out = _apply_env(monkeypatch, tmp_path)
    _stub_apply(
        monkeypatch, {"stacks/app": set()}, [_apply_check("stacks/app", plan_run="42", cells=1)]
    )
    ad.main()
    assert out.read_text(encoding="utf-8") == (
        'lanes=[{"lane": 0, "of": 1, "stages": [{"key": "L0-W0", "n": 0, "level": 0, "first": '
        'true}], "keys": ["L0-W0"], "counts": [1]}]\n'
        'levels=["{\\"L0-W0\\": [{\\"stack\\": \\"stacks/app\\", \\"environment\\": '
        '\\"dev-eu\\", \\"workload\\": \\"app\\", \\"role_arn\\": \\"\\", '
        '\\"cred_region\\": \\"\\", \\"tf_vars\\": {}, \\"config_path\\": \\"apply\\", '
        '\\"env_binding\\": \\"dev-eu-apply\\", \\"slug\\": \\"stacks-app\\", '
        '\\"plan_run_id\\": \\"42\\", '
        '\\"plan_sha256\\": \\"dddddddddddddddd'
        'dddddddddddddddddddddddddddddddddddddddddddddddd\\"}]}"]\n'
        'projections=["{\\"L0-W0\\": [{\\"stack\\": \\"stacks/app\\", \\"environment\\": '
        '\\"dev-eu\\", \\"plan_run_id\\": \\"42\\", \\"plan_sha256\\": '
        '\\"dddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddd\\", '
        '\\"env_binding\\": \\"dev-eu-apply\\"}]}"]\n'
        'bindings=["dev-eu-apply"]\n'
        'cells=[{"stack": "stacks/app", "environment": "dev-eu"}]\n'
        "empty=false\n"
        "lock_in_entry=true\n"
        "one_cell=true\n"
        "head_sha=aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa\n"
        "base_sha=bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb\n"
    )
    assert detect_report() == {
        "review_not_required_envs": [],
        "waiting_cells": [],
        "held_cells": [],
        "env_order": ["dev-eu"],
        "complete": True,
    }


def test_main_notice_counts_every_stage(monkeypatch, tmp_path, capsys):
    """Mutation: print each lane's `keys` for `counts=` in `lane_counts` -- red."""
    _apply_env(monkeypatch, tmp_path)
    _stub_apply(
        monkeypatch,
        {"stacks/a": set(), "stacks/b": {"stacks/a"}},
        [_apply_check("stacks/a", cells=2), _apply_check("stacks/b", cells=2)],
    )
    ad.main()
    assert (
        f"::notice title=apply-detect::env=dev-eu head={'a' * 40} "
        "cells=2 completed=0 pending=2 waiting=0 locked=0 "
        "lanes=1 counts=[[1, 1]] empty=False" in capsys.readouterr().out.splitlines()
    )


def test_a_record_for_another_or_no_pull_request_refuses_naming_each():
    """`stacks/app` records PR 7 and `stacks/dns` records none; both are named with their plan
    run and what they record. Mutations: skip records without `pr` (`and pr and pr !=
    pr_number`) -- the `stacks/dns` entry drops, red; drop `plan run {run}, ` from the entry
    -- red."""
    lines = _lines(
        _apply_check("stacks/app", plan_run="41", pr="7", cells=2),
        _apply_check("stacks/dns", plan_run="42", pr=None, cells=2),
    )
    with pytest.raises(SystemExit) as exc_info:
        ad.with_plan_runs(_TWO_CELLS, lines, APP_ID, pr_number="8", base_ref="main")
    assert str(exc_info.value) == foreign_message(
        "shipmate / apply / dev-eu / stacks/app (plan run 41, pull request #7), "
        "shipmate / apply / dev-eu / stacks/dns (plan run 42, records no pull request)"
    )


def test_a_record_with_no_plan_run_refuses_before_its_pull_request_is_compared():
    """`stacks/app` records PR 7 and no plan run: the run refusal speaks first, as the digest
    one does. Mutation: raise the foreign-record refusal before the missing-run one -- red."""
    lines = _lines(_apply_check("stacks/app", plan_run=None, pr="7", cells=1))
    with pytest.raises(SystemExit) as exc_info:
        ad.with_plan_runs(_TWO_CELLS[:1], lines, APP_ID, pr_number="8", base_ref="main")
    assert str(exc_info.value) == (
        "::error::apply aborted: no plan run recorded for shipmate / apply / dev-eu / stacks/app: "
        "the apply check names no plan run to apply from (post-merge, the cell may have no apply "
        "check at all), so the apply is refused. Re-plan these stacks on their pull request, "
        "then apply again; if that pull request has already merged, a new pull request "
        "touching them plans and applies them afresh."
    )


def test_no_pull_request_number_never_compares_a_record():
    """Deploy's call: post-merge the head comes from the merge's pull request, so a record naming
    PR 7 applies. Mutation: drop `pr_number is not None and` -- red."""
    lines = _lines(_apply_check("stacks/app", pr="7", cells=1))
    assert ad.with_plan_runs(_TWO_CELLS[:1], lines, APP_ID, pr_number=None) == [
        {
            "stack": "stacks/app",
            "environment": "dev-eu",
            "plan_run_id": "123456",
            "plan_sha256": PLAN_SHA,
        }
    ]


@pytest.mark.parametrize(("base", "refusal"), BASE_REFUSALS)
def test_a_plan_made_against_another_base_branch_refuses(base, refusal):
    """`stacks/app` records the live base `main`'s digest, `stacks/dns` `base`. Mutation: drop the
    base compare in `with_plan_runs` -- both rows apply, red. Mutation: read a missing base as a
    match -- none, red."""
    lines = _lines(
        _apply_check("stacks/app", cells=2), _apply_check("stacks/dns", cells=2, base=base)
    )
    with pytest.raises(SystemExit) as exc_info:
        ad.with_plan_runs(_TWO_CELLS, lines, APP_ID, pr_number=PR_NUMBER, base_ref="main")
    assert str(exc_info.value) == f"::error::apply refused: stacks/dns / dev-eu: {refusal}"


def test_a_pull_request_with_no_base_ref_refuses():
    """A pre-merge caller that read no base branch refuses rather than skip the check. Mutation:
    drop the None refusal in `refuse_other_base` -- the digest of None raises an
    `AttributeError`, red."""
    lines = _lines(_apply_check("stacks/app", cells=1))
    with pytest.raises(SystemExit) as exc_info:
        ad.with_plan_runs(_TWO_CELLS[:1], lines, APP_ID, pr_number=PR_NUMBER)
    assert str(exc_info.value) == (
        "::error::apply refused: no base branch was read for the pull request, so no plan record "
        "can be checked against it"
    )


def test_deploy_never_reads_a_base():
    """Deploy passes no pull request and no base: a record with no base applies. Mutation: compare
    the base whatever `pr_number` is -- red."""
    lines = _lines(_apply_check("stacks/app", cells=1, base=None))
    assert ad.with_plan_runs(_TWO_CELLS[:1], lines, APP_ID, pr_number=None) == [
        {
            "stack": "stacks/app",
            "environment": "dev-eu",
            "plan_run_id": "123456",
            "plan_sha256": PLAN_SHA,
        }
    ]


@pytest.mark.parametrize(("recorded", "dispatched"), [("18", "8"), ("1", "18"), ("7", "8")])
def test_a_pull_request_number_is_compared_whole(recorded, dispatched):
    """One number a substring of the other still refuses. Mutations: `pr_number not in pr`
    (`("18", "8")` passes, red); `pr not in pr_number` (`("1", "18")` passes, red)."""
    with pytest.raises(SystemExit):
        ad.with_plan_runs(
            _TWO_CELLS[:1],
            _lines(_apply_check("stacks/app", pr=recorded, cells=1)),
            APP_ID,
            pr_number=dispatched,
            base_ref="main",
        )


_APP = "shipmate / apply / dev-eu / stacks/app"
_DNS = "shipmate / apply / dev-eu / stacks/dns"


def test_a_run_that_published_part_of_its_checks_refuses():
    """Run 42 planned two cells and published one check, so its summary job stopped
    mid-publish and a re-run is offered. Mutations: delete the `refuse_incomplete` call in
    `with_plan_runs` -- the cell applies, red; never offer the re-run (`if False:` for the
    `all(...)` test in `refuse_incomplete`) -- red."""
    lines = _lines(_apply_check("stacks/app", plan_run="42", cells=2))
    with pytest.raises(SystemExit) as exc_info:
        ad.with_plan_runs(_TWO_CELLS[:1], lines, APP_ID, pr_number=PR_NUMBER, base_ref="main")
    assert str(exc_info.value) == partial_message(
        f"plan run 42 published 1 apply check for 2 planned cells, holding back {_APP}",
        rerun=True,
    )


def test_a_run_whose_records_declare_no_count_refuses():
    """A record that declares no count; no re-run is offered. Mutations: count an
    empty declared tuple as complete in `apply-gate.incomplete_runs` (`counts[run] not in
    ({len(named)}, {None})`) -- the cell applies, red; always offer the re-run (`if True:` for
    the `all(...)` test in `refuse_incomplete`) -- red."""
    lines = _lines(_apply_check("stacks/app", plan_run="42", cells=None))
    with pytest.raises(SystemExit) as exc_info:
        ad.with_plan_runs(_TWO_CELLS[:1], lines, APP_ID, pr_number=PR_NUMBER, base_ref="main")
    assert str(exc_info.value) == partial_message(
        f"plan run 42 records no planned cell count on its apply checks, holding back {_APP}",
        rerun=False,
    )


def test_a_run_whose_records_disagree_on_the_count_refuses():
    """Both counts exceed the two published checks, yet no fact says a job failed, so no re-run
    is offered. Mutations: `if len(counts) > 2:` for `if len(counts) > 1:` in `_fact` -- the fact
    reads `published 2 apply checks for 3 planned cells`, red; drop `len(counts) == 1 and` from
    `_stopped_publishing` -- the re-run clause appears, red."""
    lines = _lines(
        _apply_check("stacks/app", plan_run="42", cells=3),
        _apply_check("stacks/dns", plan_run="42", cells=4, id=2),
    )
    with pytest.raises(SystemExit) as exc_info:
        ad.with_plan_runs(_TWO_CELLS, lines, APP_ID, pr_number=PR_NUMBER, base_ref="main")
    assert str(exc_info.value) == partial_message(
        "plan run 42 records disagreeing planned cell counts (3, 4) on its apply checks, "
        f"holding back {_APP}, {_DNS}",
        rerun=False,
    )


def test_a_run_with_one_uncounted_record_names_its_count_mismatch_too():
    """Run 42's two records: one declares 3 cells, one no count, and 2 checks are published, so
    both causes are named and no re-run is offered. Mutations: return after the first cause in
    `_fact` -- the mismatch drops, red; drop the uncounted branch from `_fact` -- red; drop
    `'some of '` -- red; drop `not uncounted and` from `_stopped_publishing` -- the re-run
    clause appears, red."""
    lines = _lines(
        _apply_check("stacks/app", plan_run="42", cells=3),
        _apply_check("stacks/dns", plan_run="42", cells=None, id=2),
    )
    with pytest.raises(SystemExit) as exc_info:
        ad.with_plan_runs(_TWO_CELLS, lines, APP_ID, pr_number=PR_NUMBER, base_ref="main")
    assert str(exc_info.value) == partial_message(
        "plan run 42 records no planned cell count on some of its apply checks and published "
        f"2 apply checks for 3 planned cells, holding back {_APP}, {_DNS}",
        rerun=False,
    )


def test_a_run_with_one_uncounted_record_names_its_disagreeing_counts_too():
    """Run 42's three records: 3 cells, 4 cells and no count. Mutation: return after the first
    cause in `_fact` -- the disagreement drops, red."""
    lines = _lines(
        _apply_check("stacks/app", plan_run="42", cells=3),
        _apply_check("stacks/dns", plan_run="42", cells=4, id=2),
        _apply_check("stacks/c", plan_run="42", cells=None, id=3),
    )
    with pytest.raises(SystemExit) as exc_info:
        ad.with_plan_runs(_TWO_CELLS, lines, APP_ID, pr_number=PR_NUMBER, base_ref="main")
    assert str(exc_info.value) == partial_message(
        "plan run 42 records no planned cell count on some of its apply checks and records "
        f"disagreeing planned cell counts (3, 4) on its apply checks, holding back {_APP}, {_DNS}",
        rerun=False,
    )


def test_a_run_with_one_uncounted_record_and_a_matching_count_names_only_the_uncounted():
    """Run 42 declares 2 cells on one record, none on the other, and published 2 checks: the
    count matches, so only the uncounted record is named. Mutation: drop `counts[0] !=
    published` from `_fact` (`elif counts:`) -- `published 2 apply checks for 2 planned cells`
    joins, red."""
    lines = _lines(
        _apply_check("stacks/app", plan_run="42", cells=2),
        _apply_check("stacks/dns", plan_run="42", cells=None, id=2),
    )
    with pytest.raises(SystemExit) as exc_info:
        ad.with_plan_runs(_TWO_CELLS, lines, APP_ID, pr_number=PR_NUMBER, base_ref="main")
    assert str(exc_info.value) == partial_message(
        "plan run 42 records no planned cell count on some of its apply checks, "
        f"holding back {_APP}, {_DNS}",
        rerun=False,
    )


def test_two_incomplete_runs_are_named_in_the_plural():
    """Run 41 published one check of two cells; run 42 published two of one, so no re-run is
    offered. Mutations: always render `it` and `run` in `refuse_incomplete` -- red; drop the
    singular from `_n` -- `1 planned cells`, red; `any` for `all` in `refuse_incomplete` --
    red; `!=` for `<` in `_stopped_publishing` -- red."""
    lines = _lines(
        _apply_check("stacks/app", plan_run="41", cells=2, id=1),
        _apply_check("stacks/dns", plan_run="42", cells=1, id=2),
        _apply_check("stacks/c", plan_run="42", cells=1, id=3),
    )
    with pytest.raises(SystemExit) as exc_info:
        ad.with_plan_runs(_TWO_CELLS, lines, APP_ID, pr_number=PR_NUMBER, base_ref="main")
    assert str(exc_info.value) == partial_message(
        f"plan run 41 published 1 apply check for 2 planned cells, holding back {_APP}; "
        f"plan run 42 published 2 apply checks for 1 planned cell, holding back {_DNS}",
        rerun=False,
        several=True,
    )


def test_another_pull_requests_record_refuses_before_an_incomplete_run():
    """`stacks/app` records pull request #7 and is the one check of a two-cell run. Mutation:
    move the `refuse_incomplete` call in `with_plan_runs` above the pull-request refusal --
    the partial-run message speaks first, red."""
    lines = _lines(_apply_check("stacks/app", plan_run="42", pr="7", cells=2))
    with pytest.raises(SystemExit) as exc_info:
        ad.with_plan_runs(_TWO_CELLS[:1], lines, APP_ID, pr_number=PR_NUMBER, base_ref="main")
    assert str(exc_info.value) == foreign_message(f"{_APP} (plan run 42, pull request #7)")


def test_a_same_head_re_plan_that_drops_a_cell_does_not_deadlock():
    """Run 41 published three checks; run 42, on the same head, planned two of those cells
    again. The third cell's newest check is still run 41's, and run 41 counts all three of its
    checks across every check run, so nothing refuses. Mutation: read only the newest check
    run per name in `apply-gate.incomplete_runs` (`latest_by_name(app_runs(...)).values()`)
    -- run 41 shows one name of three and refuses, red."""
    lines = _lines(
        _apply_check("stacks/app", plan_run="41", cells=3, id=1),
        _apply_check("stacks/dns", plan_run="41", cells=3, id=2),
        _apply_check("stacks/c", plan_run="41", cells=3, id=3),
        _apply_check("stacks/app", plan_run="42", cells=2, id=4),
        _apply_check("stacks/dns", plan_run="42", cells=2, id=5),
    )
    cells = [*_TWO_CELLS, {"stack": "stacks/c", "environment": "dev-eu"}]
    assert ad.with_plan_runs(cells, lines, APP_ID, pr_number=PR_NUMBER, base_ref="main") == [
        {
            "stack": "stacks/app",
            "environment": "dev-eu",
            "plan_run_id": "42",
            "plan_sha256": PLAN_SHA,
        },
        {
            "stack": "stacks/dns",
            "environment": "dev-eu",
            "plan_run_id": "42",
            "plan_sha256": PLAN_SHA,
        },
        {
            "stack": "stacks/c",
            "environment": "dev-eu",
            "plan_run_id": "41",
            "plan_sha256": PLAN_SHA,
        },
    ]


def test_a_missing_plan_run_refuses_before_an_incomplete_one():
    """`stacks/app` has no check and `stacks/dns` is the one check of a two-cell run. Mutation:
    move the `refuse_incomplete` call above the missing-run refusal -- the partial-run message
    speaks first, red."""
    lines = _lines(_apply_check("stacks/dns", plan_run="42", cells=2))
    with pytest.raises(SystemExit) as exc_info:
        ad.with_plan_runs(_TWO_CELLS, lines, APP_ID, pr_number=PR_NUMBER, base_ref="main")
    assert str(exc_info.value) == (
        f"::error::apply aborted: no plan run recorded for {_APP}: the apply check names no "
        "plan run to apply from (post-merge, the cell may have no apply check at all), so the "
        "apply is refused. Re-plan these stacks on their pull request, then apply again; if "
        "that pull request has already merged, a new pull request touching them plans and "
        "applies them afresh."
    )


def test_a_newer_incomplete_run_refuses_a_cell_of_an_older_complete_one():
    """Run 9 published `stacks/app` and `stacks/dns` (complete); run 10 re-planned `stacks/app`
    as a no-change cell and published nothing else of its two cells. `stacks/dns` records run
    9, yet run 10 is the head's newest run and is incomplete, so the apply refuses and holds
    `stacks/dns` back. Mutations: drop the newest-run clause from `refuse_incomplete` -- the
    cell applies, red; compare runs as strings (`max(..., key=str)`), so `"9"` beats `"10"` --
    the cell applies, red."""
    lines = _lines(
        _apply_check("stacks/app", plan_run="9", cells=2, id=1),
        _apply_check("stacks/dns", plan_run="9", cells=2, id=2),
        _check(
            name=_APP,
            status="completed",
            conclusion="neutral",
            id=3,
            external_id=_record("10", cells=2),
        ),
    )
    with pytest.raises(SystemExit) as exc_info:
        ad.with_plan_runs(_TWO_CELLS[1:], lines, APP_ID, pr_number=PR_NUMBER, base_ref="main")
    assert str(exc_info.value) == partial_message(
        f"plan run 10 published 1 apply check for 2 planned cells, holding back {_DNS}",
        rerun=True,
    )


def test_no_cell_to_apply_never_reads_the_counts():
    """A fully applied pull request whose records hold no count: nothing to apply, so
    nothing refuses. Mutation: call `refuse_incomplete` with no cell to apply (drop
    `if cells:`) -- run 42 is the newest run and has no count, red."""
    lines = _lines(_check(name=_APP, external_id=_record("42", cells=None)))
    assert ad.with_plan_runs([], lines, APP_ID, pr_number=PR_NUMBER, base_ref="main") == []


def test_records_for_this_pull_request_pass():
    """Mutation: refuse unconditionally -- red."""
    lines = _lines(_apply_check("stacks/app", cells=2), _apply_check("stacks/dns", cells=2))
    assert [
        c["stack"]
        for c in ad.with_plan_runs(_TWO_CELLS, lines, APP_ID, pr_number=PR_NUMBER, base_ref="main")
    ] == ["stacks/app", "stacks/dns"]


def test_main_refuses_a_pending_cell_recorded_for_another_pull_request(monkeypatch, tmp_path):
    """Mutation: pass `pr_number=None` to `with_plan_runs` in `main` -- red."""
    _apply_env(monkeypatch, tmp_path)
    _stub_apply(monkeypatch, {"stacks/app": set()}, [_apply_check("stacks/app", pr="7", cells=1)])
    with pytest.raises(SystemExit) as exc_info:
        ad.main()
    assert str(exc_info.value) == foreign_message(
        "shipmate / apply / dev-eu / stacks/app (plan run 123456, pull request #7)"
    )


@pytest.mark.parametrize(("base", "refusal"), BASE_REFUSALS)
def test_main_refuses_a_pending_cell_planned_against_another_base_branch(
    monkeypatch, tmp_path, base, refusal
):
    """The pull request's base is `main` (`base_answers`). Mutation: drop `base_ref` from `main`'s
    `with_plan_runs` call -- the missing-base refusal, both rows red. Mutation: return
    `("", tip)` from `refuse_behind` -- other names no branch, red."""
    _apply_env(monkeypatch, tmp_path)
    _stub_apply(
        monkeypatch, {"stacks/app": set()}, [_apply_check("stacks/app", cells=1, base=base)]
    )
    with pytest.raises(SystemExit) as exc_info:
        ad.main()
    assert str(exc_info.value) == f"::error::apply refused: stacks/app / dev-eu: {refusal}"


def test_main_never_consults_an_applied_cells_record(monkeypatch, tmp_path):
    """`stacks/dns` is applied, and its completed check records PR 7. Only cells still to be
    applied are bound to this pull request. Mutation: run `with_plan_runs` on `cells` in
    `main`, before `filter_pending` -- red."""
    out = _apply_env(monkeypatch, tmp_path)
    _stub_apply(
        monkeypatch,
        {"stacks/app": set(), "stacks/dns": set()},
        [
            _apply_check("stacks/app", cells=1),
            _check(
                name="shipmate / apply / dev-eu / stacks/dns",
                external_id=_record("42", pr="7", cells=1),
            ),
        ],
    )
    ad.main()
    assert [c["stack"] for c in first_stage(github_outputs(out))] == ["stacks/app"]


def test_main_refuses_an_unusable_pull_request_number(monkeypatch, tmp_path):
    """Mutation: read `SHIPMATE_PR_NUMBER` unvalidated in `main` -- the foreign-record refusal
    names `#12a` instead, red."""
    _apply_env(monkeypatch, tmp_path, SHIPMATE_PR_NUMBER="12a")
    _stub_apply(monkeypatch, {"stacks/app": set()}, [_apply_check("stacks/app", cells=1)])
    with pytest.raises(SystemExit) as exc_info:
        ad.main()
    assert str(exc_info.value) == (
        "::error::SHIPMATE_PR_NUMBER must be a pull request number (got: '12a')"
    )


#: `platform` (dev-eu) runs after `dns`, tagged in dev-us only.
_ZIGZAG_DEPS = {"stacks/dns": set(), "stacks/platform": {"stacks/dns"}}
_ZIGZAG_TAGS = {"stacks/dns": ["env/dev-us"], "stacks/platform": ["env/dev-eu"]}
_PLATFORM_WAITS = [
    {
        "stack": "stacks/platform",
        "environment": "dev-eu",
        "after_stack": "stacks/dns",
        "after_environment": "dev-us",
    }
]


def _zigzag(monkeypatch, tmp_path, checks, table=None):
    """The targeted `dev-eu` apply over the zigzag: (stacks in its waves, `waiting_cells`)."""
    out = _apply_env(monkeypatch, tmp_path, table=table)
    _stub_apply(monkeypatch, _ZIGZAG_DEPS, checks)
    monkeypatch.setattr(ad.bm, "all_tags", lambda: _ZIGZAG_TAGS)
    ad.main()
    parsed = github_outputs(out)
    return [c["stack"] for c in wave_cells(parsed)], detect_report()["waiting_cells"]


def test_a_cell_waits_on_a_pending_upstream_in_another_environment(monkeypatch, tmp_path):
    """Mutation: build `all_pending` from `env`'s cells only -- `dns/dev-us` is no blocker and
    `platform` applies."""
    checks = [
        _apply_check("stacks/platform", cells=2),
        _apply_check("stacks/dns", "dev-us", cells=2),
    ]
    assert _zigzag(monkeypatch, tmp_path, checks) == ([], _PLATFORM_WAITS)


def test_a_completed_upstream_in_another_environment_does_not_hold_a_cell(monkeypatch, tmp_path):
    """Mutation: drop the `not in completed_names` filter from `pending_tuples`, so every
    check name counts -- the completed `dns/dev-us` holds `platform`."""
    checks = [
        _apply_check("stacks/platform", cells=1),
        _check(name="shipmate / apply / dev-us / stacks/dns"),
    ]
    assert _zigzag(monkeypatch, tmp_path, checks) == (["stacks/platform"], [])


def test_a_needs_order_added_after_the_plan_still_makes_the_cell_wait(monkeypatch, tmp_path):
    """`dev-us` gained `needs: [dev-eu]` after the plan, so `dns/dev-us` sits on a later
    env-level than `platform/dev-eu` and only the dead-end walk reaches it. No refusal on the
    targeted form.

    Mutation: return `below` alone from `waves._reach` (no instances at a dead end) --
    `platform` applies."""
    checks = [
        _apply_check("stacks/platform", cells=2),
        _apply_check("stacks/dns", "dev-us", cells=2),
    ]
    table = {"layout": "folder", "environments": {"dev-us": {"needs": ["dev-eu"]}}}
    assert _zigzag(monkeypatch, tmp_path, checks, table=table) == ([], _PLATFORM_WAITS)


def test_a_waiting_cell_whose_check_records_no_plan_run_does_not_refuse(monkeypatch, tmp_path):
    """The waiting cell stays pending for a later apply, which refuses on its own.

    Mutation: call `with_plan_runs` before dropping the waiting cells -- the missing-plan-run
    refusal fires."""
    checks = [
        _check(
            name="shipmate / apply / dev-eu / stacks/platform", status="queued", conclusion=None
        ),
        _apply_check("stacks/dns", "dev-us", cells=1),
    ]
    assert _zigzag(monkeypatch, tmp_path, checks) == ([], _PLATFORM_WAITS)


def test_main_notice_counts_a_waiting_cell_as_pending(monkeypatch, tmp_path, capsys):
    """`pending=` counts before the waiting drop, as on the bare form; `waiting=` counts the
    drop. Mutation: print `len(runnable)` for `pending=` -- `pending=0`."""
    checks = [
        _apply_check("stacks/platform", cells=2),
        _apply_check("stacks/dns", "dev-us", cells=2),
    ]
    _zigzag(monkeypatch, tmp_path, checks)
    assert (
        f"::notice title=apply-detect::env=dev-eu head={'a' * 40} "
        "cells=1 completed=0 pending=1 waiting=1 locked=0 lanes=0 counts=[] empty=True"
        in capsys.readouterr().out.splitlines()
    )


#: `platform` runs after `dns`, `workers` stands alone; all three in dev-eu.
_LOCK_DEPS = {"stacks/dns": set(), "stacks/platform": {"stacks/dns"}, "stacks/workers": set()}
_LOCK_CHECKS = [_apply_check(s, cells=3) for s in _LOCK_DEPS]


def _locked_run(monkeypatch, tmp_path, locks, lock_reads=None, checks=_LOCK_CHECKS, tags=None):
    out = _apply_env(monkeypatch, tmp_path)
    _stub_apply(monkeypatch, _LOCK_DEPS, checks, locks=locks, lock_reads=lock_reads)
    if tags is not None:
        monkeypatch.setattr(ad.bm, "all_tags", lambda: tags)
    ad.main()
    parsed = github_outputs(out)
    return parsed, [c["stack"] for c in wave_cells(parsed)]


def test_a_cell_another_pull_request_holds_stays_pending_and_its_dependent_waits(
    monkeypatch, tmp_path, capsys
):
    """PR 7 holds `dns`, so it applies nowhere, `platform` waits on it, `workers` applies.

    Mutation: pass `pending` instead of the lock-filtered cells to `waves.waiting_cells` and
    `drop_waiting` in `main` -- `dns` applies. Mutation: write `held_cells=[]` -- red.
    Mutation: print `0` for the notice's `locked=` -- `locked=1` is absent."""
    parsed, applied = _locked_run(monkeypatch, tmp_path, held(ad.cl, "stacks/dns", "dev-eu", 7))
    assert applied == ["stacks/workers"]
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
    assert (
        f"::notice title=apply-detect::env=dev-eu head={'a' * 40} cells=3 completed=0 "
        "pending=3 waiting=1 locked=1 lanes=1 counts=[[1]] empty=False"
        in capsys.readouterr().out.splitlines()
    )


def test_a_cell_the_applying_pull_request_holds_applies(monkeypatch, tmp_path):
    """Mutation: pass `pr_number` to `cell_lock.foreign` unconverted -- the string never equals
    the lock's int, so `dns` reads as foreign and stays pending."""
    lock = held(ad.cl, "stacks/dns", "dev-eu", int(PR_NUMBER))
    parsed, applied = _locked_run(monkeypatch, tmp_path, lock)
    assert applied == ["stacks/dns", "stacks/workers", "stacks/platform"]
    assert detect_report()["held_cells"] == []


def test_a_failed_lock_read_refuses_the_targeted_apply(monkeypatch, tmp_path):
    """Mutation: catch `SystemExit` around `read_locks` in `locked_cells` and read no locks --
    the run applies."""
    with pytest.raises(SystemExit) as exc_info:
        _locked_run(monkeypatch, tmp_path, SystemExit("::error::lock read failed"))
    assert str(exc_info.value) == "::error::lock read failed"


def test_a_targeted_apply_reads_the_locks_of_its_pending_cells_environment(monkeypatch, tmp_path):
    """`box` is tagged dev-us and its check is pending too, outside this apply.

    Mutation: read the environments of `all_pending` -- dev-us is read. Mutation: pass
    `cell_lock.foreign` an empty lock map -- `dns` applies."""
    reads = []
    checks = [*_LOCK_CHECKS, _apply_check("stacks/box", "dev-us", plan_run="99", cells=1)]
    lock = held(ad.cl, "stacks/dns", "dev-eu", 7)
    tags = {s: ["env/dev-eu"] for s in _LOCK_DEPS} | {"stacks/box": ["env/dev-us"]}
    _, applied = _locked_run(monkeypatch, tmp_path, lock, reads, checks, tags)
    assert reads == [("acme/iac", {"dev-eu"})]
    assert applied == ["stacks/workers"]


@pytest.mark.parametrize("env", ["", "dev-eu"], ids=["bare", "targeted"])
def test_a_refused_detect_leaves_the_empty_report_its_job_wrote(monkeypatch, tmp_path, env):
    """The job writes `{}` before checkout; a refusal never marks it complete, so the result
    comment reads it only beside the refusal.

    Mutation: call `write_report({})` at the top of `main` -- the refused report reads complete,
    red."""
    _apply_env(monkeypatch, tmp_path, SHIPMATE_ENV=env, SHIPMATE_HEAD_SHA="not-a-sha")
    path = pathlib.Path(os.environ["SHIPMATE_REPORT_PATH"])
    path.write_text("{}", encoding="utf-8")
    with pytest.raises(SystemExit):
        ad.main()
    assert path.read_text(encoding="utf-8") == "{}"


# --- behind the base ---------------------------------------------------------------------------


def test_a_targeted_apply_refuses_a_behind_record_over_an_older_digest(monkeypatch, tmp_path):
    """An older run's queued check with a digest sits under a newer behind check of the same
    name: the run refuses with the behind text, never the digest refusal, and writes no wave.

    Mutation: move the behind refusal after `with_plan_runs` -- the digest refusal, red."""
    out = _apply_env(monkeypatch, tmp_path)
    _stub_apply(
        monkeypatch,
        {"stacks/app": set()},
        [
            _apply_check("stacks/app", plan_run="41", cells=1, id=1),
            behind_check("stacks/app", plan_run="42", cells=1, id=2),
        ],
    )
    with pytest.raises(SystemExit) as e:
        ad.main()
    assert e.value.code == behind_message(["stacks/app / dev-eu"])
    assert not out.exists()


@pytest.mark.parametrize(
    ("changed", "checks", "refused"),
    [
        pytest.param(
            {"stacks/app"},
            [_apply_check("stacks/app", cells=1)],
            ["stacks/app / dev-eu"],
            id="overlap",
        ),
        pytest.param(
            (),
            [behind_check("stacks/app", cells=1)],
            ["stacks/app / dev-eu"],
            id="record",
        ),
        pytest.param(
            (),
            [
                _apply_check("stacks/app", cells=2),
                behind_check("stacks/app", "dev-us", plan_run="123456", cells=2),
            ],
            None,
            id="record-in-another-env",
        ),
    ],
)
def test_a_targeted_apply_refuses_a_behind_cell_of_its_environment(
    monkeypatch, tmp_path, changed, checks, refused
):
    """A fresh overlap or a behind record of a `dev-eu` cell refuses a `shipmate apply dev-eu`;
    a behind record of another environment's cell does not.

    Mutation: check every environment's pending cells -- the third case refuses, red.
    Mutation: answer the overlap as empty -- the first case applies, red.
    Mutation: pass the pending cells' stacks as `refuse_behind`'s `stacks` -- `stacks/idle` is
    missing, red."""
    out = _apply_env(monkeypatch, tmp_path)
    base_calls = []
    _stub_apply(monkeypatch, {"stacks/app": set()}, checks, changed=changed, base_calls=base_calls)
    tags = {"stacks/app": ["env/dev-eu", "env/dev-us", "workload/app"], "stacks/idle": []}
    monkeypatch.setattr(ad.bm, "all_tags", lambda: tags)
    if refused:
        with pytest.raises(SystemExit) as e:
            ad.main()
        assert e.value.code == behind_message(refused)
    else:
        ad.main()
        parsed = github_outputs(out)
        assert len(first_stage(parsed)) == 1
        assert parsed["base_sha"] == BASE_TIP
    assert base_calls == [(BASE_TIP, ["stacks/app"], ["stacks/app", "stacks/idle"])]


def test_a_behind_refusal_writes_the_refusal_output_whole(monkeypatch, tmp_path):
    """Mutation: raise a plain `SystemExit` in `refuse_behind` -- no `refused_by_rule` line."""
    out = _apply_env(monkeypatch, tmp_path)
    _stub_apply(monkeypatch, {"stacks/app": set()}, [behind_check("stacks/app", cells=1)])
    with pytest.raises(SystemExit) as exc_info:
        run_annotated(ad.main, refusal_output=True)
    assert exc_info.value.code == 1
    assert out.read_text(encoding="utf-8") == (
        "refusal=apply refused: 1 cell(s) behind main (stacks/app / dev-eu); update the branch "
        "from main and push.\nrefused_by_rule=true\n"
    )


def test_a_targeted_apply_with_nothing_pending_reads_no_pull_request(monkeypatch, tmp_path):
    """Mutation: read the pull request with an empty selection -- two more reads, red."""
    out = _apply_env(monkeypatch, tmp_path)
    done = _check(name="shipmate / apply / dev-eu / stacks/app", external_id=_record("1", cells=1))
    urls = _stub_apply(monkeypatch, {"stacks/app": set()}, [done])
    ad.main()
    assert urls == [
        *_LISTINGS,
        f"repos/acme/iac/commits/{'a' * 40}/check-runs?filter=all&per_page=100",
    ]
    assert github_outputs(out)["base_sha"] == ""


_NOT_FOUND = SystemExit("::error::command failed (1): gh api\ngh: Not Found (HTTP 404)")
_TREE_REF = json.dumps({"ref": "refs/heads/main", "object": {"sha": BASE_TIP, "type": "tree"}})


@pytest.mark.parametrize(
    ("pull", "ref", "why"),
    [
        pytest.param(
            _NOT_FOUND,
            None,
            "command failed (1): gh api | gh: Not Found (HTTP 404)",
            id="pull-read",
        ),
        pytest.param(
            json.dumps({"base": {"ref": "main"}}),
            _TREE_REF,
            "refs/heads/main is not the commit ref of branch 'main'",
            id="tip-read",
        ),
    ],
)
def test_a_failed_base_read_refuses_a_targeted_apply(monkeypatch, tmp_path, pull, ref, why):
    """Mutation: read a failed base read as no overlap -- the cell applies, red."""
    _apply_env(monkeypatch, tmp_path)
    answers = {"repos/acme/iac/pulls/8": pull, "repos/acme/iac/git/ref/heads/main": ref}
    _stub_apply(
        monkeypatch, {"stacks/app": set()}, [_apply_check("stacks/app", cells=1)], answers=answers
    )
    with pytest.raises(SystemExit) as e:
        ad.main()
    assert e.value.code == (
        f"::error::apply refused: could not read the base tip of pull request #8 ({why}); "
        "comment `shipmate apply` again."
    )


def _git(*args, cwd=None):
    return subprocess.run(
        ["git", *args], check=True, capture_output=True, text=True, cwd=cwd
    ).stdout


@pytest.fixture
def blobless(tmp_path, monkeypatch):
    """A `--filter=blob:none` clone of a source repository, as apply-run.yml's detect checks it
    out, as the cwd, with this machine's git config out of the way. Returns `src`, the source
    repository, and `commit(files, message)`, which commits to its checked-out branch."""
    (tmp_path / "gitconfig").write_bytes(b"")
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(tmp_path / "gitconfig"))
    for k in ("GIT_AUTHOR_NAME", "GIT_COMMITTER_NAME"):
        monkeypatch.setenv(k, "shipmate tests")
    for k in ("GIT_AUTHOR_EMAIL", "GIT_COMMITTER_EMAIL"):
        monkeypatch.setenv(k, "tests@example.invalid")
    src = tmp_path / "src"
    src.mkdir()
    _git("init", "-q", "-b", "main", cwd=src)
    _git("config", "uploadpack.allowFilter", "true", cwd=src)

    def commit(files, message):
        for path, text in files.items():
            target = src / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(text.encode())
        _git("add", "-A", cwd=src)
        _git("commit", "-q", "-m", message, cwd=src)
        return _git("rev-parse", "HEAD", cwd=src).strip()

    return types.SimpleNamespace(commit=commit, src=src)


def _clone(tmp_path, monkeypatch, src, branch):
    url = src.resolve().as_uri()
    _git("clone", "-q", "--filter=blob:none", "--no-checkout", url, str(tmp_path / "clone"))
    clone = tmp_path / "clone"
    _git("checkout", "-q", f"origin/{branch}", cwd=clone)
    assert _git("config", "remote.origin.promisor", cwd=clone).strip() == "true"
    monkeypatch.chdir(clone)


def _list_merge(monkeypatch):
    """Answer Terramate's `list --changed` in the merge worktree with the stack directories
    (`stacks/<name>`) the merge commit changed against its parent, which git reads from trees
    alone."""
    real = ad.bm._run

    def _run(args):
        if args[0] != "terramate":
            return real(args)
        names = _git("diff", "--name-only", "HEAD^", "HEAD", cwd=args[2]).split()
        return "".join(f"{s}\n" for s in sorted({"/".join(n.split("/")[:2]) for n in names}))

    monkeypatch.setattr(ad.bm, "_run", _run)


def test_a_stack_the_base_did_not_change_stays_applyable_from_a_blobless_clone(
    blobless, tmp_path, monkeypatch
):
    """The branch changes `stacks/a` and the first line of `stacks/b/main.tf`, the base its last
    line, so `git merge-tree` merges that file's content. The clone lacks the base's blob of it,
    which the merge fetches under the merge environment, and only `stacks/b` is behind.

    Mutation: hold every candidate when the base changed any stack (`changed or` for
    `c["stack"] in changed or`) -- `stacks/a` is behind, red."""
    lines = [f"line {n}\n" for n in range(10)]
    blobless.commit({"stacks/a/main.tf": "a\n", "stacks/b/main.tf": "".join(lines)}, "common")
    _git("checkout", "-q", "-b", "pr", cwd=blobless.src)
    blobless.commit(
        {"stacks/a/main.tf": "a edit\n", "stacks/b/main.tf": "".join(["x\n", *lines[1:]])}, "pr"
    )
    _git("checkout", "-q", "main", cwd=blobless.src)
    tip = blobless.commit({"stacks/b/main.tf": "".join([*lines[:-1], "y\n"])}, "base")
    blob = _git("rev-parse", f"{tip}:stacks/b/main.tf", cwd=blobless.src).strip()
    _clone(tmp_path, monkeypatch, blobless.src, "pr")
    missing = _git("rev-list", "--objects", "--missing=print", tip).split()
    assert f"?{blob}" in missing  # Not vacuous: the merge needs a blob the clone lacks.
    _list_merge(monkeypatch)
    cells = [{"stack": s, "environment": "dev-eu"} for s in ("stacks/a", "stacks/b")]
    assert ad.behind_cells(tip, cells, [], APP_ID, {"stacks/a", "stacks/b"}) == [cells[1]]


def test_a_conflict_elsewhere_refuses_a_targeted_apply_of_a_clean_stack(
    blobless, tmp_path, monkeypatch
):
    """The branch deletes `stacks/a/main.tf` and edits `stacks/b`; the base edits both. The
    merge conflicts on `stacks/a`, so an apply of `stacks/b` alone refuses with the conflict.

    Mutation: catch `MergeConflict` in `behind_cells` and hold nothing -- no refusal, red."""
    blobless.commit(
        {"stacks/a/main.tf": "a\n", "stacks/b/main.tf": "b\n", "stacks/b/x.tf": "x\n"}, "c"
    )
    _git("checkout", "-q", "-b", "pr", cwd=blobless.src)
    (blobless.src / "stacks/a/main.tf").unlink()
    head = blobless.commit({"stacks/b/x.tf": "x edit\n"}, "pr")
    _git("checkout", "-q", "main", cwd=blobless.src)
    tip = blobless.commit({"stacks/a/main.tf": "a edit\n", "stacks/b/main.tf": "b edit\n"}, "base")
    _clone(tmp_path, monkeypatch, blobless.src, "pr")
    _list_merge(monkeypatch)
    monkeypatch.setattr(ad, "_read_base", lambda repo, pr: ("main", tip))
    cell = {"stack": "stacks/b", "environment": "dev-eu"}
    with pytest.raises(SystemExit) as e:
        ad.refuse_behind("acme/iac", PR_NUMBER, [cell], [], APP_ID, {"stacks/a", "stacks/b"})
    assert e.value.code == (
        "::error::change detection on the merge of the base into the branch failed: "
        f"CONFLICT (modify/delete): stacks/a/main.tf deleted in {head} and modified in {tip}.  "
        f"Version {tip} of stacks/a/main.tf left in tree. Update the branch from the base and "
        "push."
    )


@pytest.mark.parametrize(
    ("link", "run", "jobs", "refusal"), HELD_CASES.values(), ids=HELD_CASES.keys()
)
def test_a_targeted_apply_refuses_a_cell_another_run_holds_unless_it_never_applied(
    monkeypatch, tmp_path, link, run, jobs, refusal
):
    """Run 77 holds `stacks/app / dev-eu`'s apply check `in_progress`: a live run, an ended
    run that applied it unsaved or saved, an unreadable run or jobs listing and a link naming no
    run refuse the whole apply; an ended run that never applied it leaves it to apply.

    Mutation: drop the `refuse_held` call in `main` (the held check reads as pending, as before)
    -- every refusing case applies, red. Mutation: `counted=False` in `_holding_run` -- short
    listing, red. Mutation: `if jobs is None` for `if newest is None` in `_holding_run` --
    empty listing, red. Mutation: drop `not mine or` in `holder_state` -- a listing with no
    row of the cell's job grammar (`<stage> / <env> / <stack>` with no part, or
    `L0 / <env> / <stack> / <part>`, whose stage is not `STAGE`) applies, red. Mutation:
    `cell_part` accepts `L[0-9]+` as the stage -- the `L0` listing applies, red. Mutation: read a
    cell job as live while its `status` is not `completed` -- `ended cancelled waiting` and
    `ended cancelled queued`, jobs cancelled before a runner picked them up, refuse as still
    running, red. `ended cancelled in progress`, a runnerless job of an ended run whose conclusion
    `apply-gate.concluded` does not read, refuses as unsaved; `ended cancelled running`, the same
    job with a runner, refuses as still running. Mutations: read a cell job as live while
    `concluded` reads None -- in progress refuses as still running, red; read it as live only
    while it has no conclusion -- running refuses as unsaved, red; end a runnerless
    `in_progress` job in `concluded` -- in progress applies, red."""
    out = _apply_env(monkeypatch, tmp_path)
    answers = [*base_answers("acme/iac"), *holder_answers("acme/iac", run, jobs)]
    _stub_apply(
        monkeypatch, {"stacks/app": set()}, [held_check("acme/iac", link, cells=1)], answers=answers
    )
    if refusal is None:
        ad.main()
        assert first_stage(github_outputs(out))[0]["stack"] == ("stacks/app")
        return
    with pytest.raises(SystemExit) as exc:
        ad.main()
    assert str(exc.value) == refusal


def test_a_held_cell_refusal_is_a_failure_and_not_a_rule(monkeypatch, tmp_path):
    """A cell another run may have applied unsaved is no rule the user satisfies: the result
    comment heads the run `failed`.

    Mutation: raise `Refused` in `refuse_held` -- a `refused_by_rule=true` line, red."""
    out = _apply_env(monkeypatch, tmp_path)
    _, run, jobs, _ = HELD_CASES["ended unsaved"]
    answers = [*base_answers("acme/iac"), *holder_answers("acme/iac", run, jobs)]
    _stub_apply(
        monkeypatch, {"stacks/app": set()}, [held_check("acme/iac", cells=1)], answers=answers
    )
    with pytest.raises(SystemExit) as exc_info:
        run_annotated(ad.main, refusal_output=True)
    assert exc_info.value.code == 1
    assert out.read_text(encoding="utf-8") == (
        "refusal=apply refused: stacks/app / dev-eu may have been applied by run 77 without "
        "saving their state; follow docs/troubleshooting.md section The apply step ran and its "
        "state was not saved, then return or complete each check as in docs/troubleshooting.md "
        "section Return an in-progress apply check by hand.\n"
    )


def test_the_held_check_apply_complete_writes_refuses_the_next_apply(monkeypatch, tmp_path):
    """Run 77's `complete` job holds the cell from one jobs listing (apply `success`, save
    `failure`) and writes the held check whole; a later apply of the head reads that check and
    the same listing and refuses with the state-loss text.

    Mutation: `apply-complete` links the `save` job (`<run page>/job/<id>`) -- the refusal
    names apply check 1 and no run, red."""
    ac, pc = load_script("apply-complete"), load_script("patch-checks")
    out = _apply_env(monkeypatch, tmp_path, GITHUB_RUN_ID=HOLDER)
    listing = [
        {**cell_job("apply", steps=()), "name": "apply / run / waves / L0-W0 / complete", "id": 5},
        {**cell_job("apply"), "id": 6},
        {**cell_job("save", steps=(), conclusion="failure"), "id": 7},
    ]
    rows, _ = ac.classify(
        {"L0-W0": {"shipmate / apply / dev-eu / stacks/app": [1]}},
        {"L0-W0": "success"},
        listing,
        ac.ag.level_of(listing, "5"),
        ac._own(listing, "5").get("run_attempt"),
    )
    [entry] = ac.writes(rows[0], "acme/iac")
    base = _apply_check("stacks/app", cells=1, id=entry["id"])
    check = {**base, **pc.with_output(entry, base)}
    monkeypatch.setenv("GITHUB_RUN_ID", RUN_ENV["GITHUB_RUN_ID"])
    answers = [
        *base_answers("acme/iac"),
        *holder_answers("acme/iac", {"status": "completed", "run_attempt": 1}, listing),
    ]
    _stub_apply(monkeypatch, {"stacks/app": set()}, [check], answers=answers)
    with pytest.raises(SystemExit) as exc:
        ad.main()
    assert str(exc.value) == HELD_CASES["ended unsaved"][3]
    assert not out.exists()


_LISTING = "repos/acme/iac/actions/workflows/shipmate.yml/runs?event=workflow_dispatch&status="
_LISTINGS = [
    f"{_LISTING}requested&per_page=100&page=1",
    f"{_LISTING}pending&per_page=100&page=1",
    f"{_LISTING}queued&per_page=100&page=1",
    f"{_LISTING}waiting&per_page=100&page=1",
    f"{_LISTING}in_progress&per_page=100&page=1",
]
_LIVE_9 = dispatched_plan(9, PR_NUMBER)
_LIVE_10 = dispatched_plan(10, PR_NUMBER, status="queued")
_TIMEOUT_9 = (
    "apply aborted: shipmate plan run 9 of this pull request is still in progress after 8 "
    "minutes; wait for it to finish, review its plan, then comment the same `shipmate apply` "
    "command"
)
_UNLISTED = (
    "apply aborted: the live shipmate plan runs of pull request #8 could not all be listed for 8 "
    "minutes, so a plan in flight may change what this apply applies; comment the same "
    "`shipmate apply` command again"
)
_UNREAD_9 = (
    "apply aborted: shipmate plan run 9 of this pull request could not be read for 8 minutes, so "
    "it may still change what this apply applies; comment the same `shipmate apply` command "
    "again"
)


def _replanned(run_id):
    return (
        f"apply aborted: shipmate plan run {run_id} of this pull request planned stacks/app / "
        "dev-eu while this apply waited for it; review its plan, then comment the same "
        "`shipmate apply` command"
    )


def _waiting(
    monkeypatch, tmp_path, polls, reads=None, cost=0, plan_run="123456", checks=None, **env
):
    """A targeted apply of one `stacks/app` cell recording `plan_run` (or of `checks`), over
    `plan_polls` on a fake clock. Returns `(GITHUB_OUTPUT path, clock, requested paths)`; the
    paths hold each sleep in order as `sleep <seconds>`."""
    out = _apply_env(monkeypatch, tmp_path, **env)
    clock = fake_clock(monkeypatch, ad)
    answers = dict(base_answers("acme/iac")) | plan_polls(clock, "acme/iac", polls, reads, cost)
    if checks is None:
        checks = [_apply_check("stacks/app", plan_run=plan_run, cells=1)]
    urls = _stub_apply(
        monkeypatch,
        {"stacks/app": set(), "stacks/dns": set()},
        checks,
        answers=answers,
    )
    clock.log = urls
    return out, clock, urls


def _applied_cells(out):
    return [c["stack"] for c in first_stage(github_outputs(out))]


def _refused(out):
    with pytest.raises(SystemExit) as exc_info:
        run_annotated(ad.main, refusal_output=True)
    assert exc_info.value.code == 1
    return out.read_text(encoding="utf-8")


def test_the_listing_is_hand_written():
    """The fixture's listing paths match the hand-written ones, so a status dropped from the
    fixture cannot drop it from every guard below."""
    assert plan_listing_urls("acme/iac") == _LISTINGS


def test_a_targeted_apply_waits_for_a_live_plan_run_before_reading_the_checks(
    monkeypatch, tmp_path, capsys
):
    """Run 9 is live on two listings, then gone and `completed` by id: two `PLAN_POLL` sleeps,
    one notice, a `PLAN_SETTLE` sleep, then the checks are read and the cell applies.
    Mutations: move the `wait_for_plans` call below `_check_run_lines` in `main` (the check-runs
    read comes first); return after the first listing (no sleep); notice on every poll (two
    notices); never sleep `PLAN_SETTLE` (no `sleep 5`)."""
    out, clock, urls = _waiting(
        monkeypatch,
        tmp_path,
        [([_LIVE_9], True), ([_LIVE_9], True), ([], True)],
        {9: ["completed"]},
    )
    ad.main()
    assert _applied_cells(out) == ["stacks/app"]
    assert clock.sleeps == [30, 30, 5]
    notices = [line for line in capsys.readouterr().out.splitlines() if "waiting for" in line]
    assert notices == [
        (
            "::notice::waiting for shipmate plan run 9 of this pull request (in progress) before "
            "reading the apply checks"
        )
    ]
    assert urls == [
        *_LISTINGS,
        "sleep 30",
        *_LISTINGS,
        "sleep 30",
        *_LISTINGS,
        "repos/acme/iac/actions/runs/9",
        "sleep 5",
        f"repos/acme/iac/commits/{'a' * 40}/check-runs?filter=all&per_page=100",
        "repos/acme/iac/pulls/8",
        "repos/acme/iac/git/ref/heads/main",
    ]


def test_a_wait_on_no_run_reads_the_checks_at_once(monkeypatch, tmp_path):
    """No plan run is live: no sleep at all. Mutation: sleep `PLAN_SETTLE` whatever was waited
    (a `sleep 5`)."""
    out, clock, urls = _waiting(monkeypatch, tmp_path, [([], True)])
    ad.main()
    assert _applied_cells(out) == ["stacks/app"]
    assert clock.sleeps == []
    assert urls[: len(_LISTINGS) + 1] == [
        *_LISTINGS,
        f"repos/acme/iac/commits/{'a' * 40}/check-runs?filter=all&per_page=100",
    ]


def test_an_unreviewed_targeted_apply_refuses_without_listing_plan_runs(monkeypatch, tmp_path):
    """Mutation: move the `wait_for_plans` call above `refuse_unreviewed` in `main` (the
    listing is requested, and the live run times the wait out instead)."""
    out, clock, urls = _waiting(
        monkeypatch, tmp_path, [([_LIVE_9], True)], SHIPMATE_REVIEW_DECISION="CHANGES_REQUESTED"
    )
    assert _refused(out) == (
        "refusal=not authorized: changes were requested on this PR; resolve them and get a "
        "fresh approval (or dismiss the review), then re-run `shipmate apply`.\n"
        "refused_by_rule=true\n"
    )
    assert urls == []
    assert clock.sleeps == []


def test_the_wait_polls_until_a_waited_run_reads_completed_by_id(monkeypatch, tmp_path):
    """Run 9 drops off the listing while its by-id read is still `in_progress`: one more poll.
    Mutation: skip the by-id read (one sleep)."""
    out, clock, _ = _waiting(
        monkeypatch,
        tmp_path,
        [([_LIVE_9], True), ([], True)],
        {9: ["in_progress", "completed"]},
    )
    ad.main()
    assert _applied_cells(out) == ["stacks/app"]
    assert clock.sleeps == [30, 30, 5]


@pytest.mark.parametrize(("cost", "sleeps"), [(0, 16), (200, 2)])
def test_a_run_live_until_the_deadline_refuses_by_rule(monkeypatch, tmp_path, cost, sleeps):
    """Run 9 is live on every listing; each listing costs `cost` seconds of the 480. The refusal
    names it and writes no wave output. Mutations: count sleeps instead of elapsed time (cost 200
    sleeps 16 times); return instead of raise at the deadline (the cell applies); raise
    `SystemExit` instead of `Refused` (no `refused_by_rule`)."""
    out, clock, _ = _waiting(monkeypatch, tmp_path, [([_LIVE_9], True)], cost=cost)
    assert _refused(out) == f"refusal={_TIMEOUT_9}\nrefused_by_rule=true\n"
    assert clock.sleeps == [30] * sleeps


def test_the_deadline_refusal_names_the_lowest_live_run(monkeypatch, tmp_path):
    """Runs 9 and 10 are live on every listing; as strings `10` sorts first. Mutation: drop
    `key=int` from the `min` in `_wait_refusal` (names run 10)."""
    out, _, _ = _waiting(monkeypatch, tmp_path, [([_LIVE_9, _LIVE_10], True)])
    assert _refused(out) == f"refusal={_TIMEOUT_9}\nrefused_by_rule=true\n"


def test_an_incomplete_listing_polls_again(monkeypatch, tmp_path):
    """Mutations: sleep `PLAN_POLL` after every unsettled poll (`[30]`); settle on an
    incomplete, empty listing (no sleep)."""
    out, clock, _ = _waiting(monkeypatch, tmp_path, [([], "failed"), ([], True)])
    ad.main()
    assert _applied_cells(out) == ["stacks/app"]
    assert clock.sleeps == [3]


def _wait(monkeypatch, tmp_path, polls, reads=None):
    """`wait_for_plans` called directly over `plan_polls`: `(waited set, clock)`."""
    _, clock, _ = _waiting(monkeypatch, tmp_path, polls, reads)
    return ad.wait_for_plans("acme/iac", PR_NUMBER), clock


def test_an_incomplete_empty_listing_relists_soon(monkeypatch, tmp_path):
    """Mutation: sleep `PLAN_POLL` after every unsettled poll (`[30]`)."""
    waited, clock = _wait(monkeypatch, tmp_path, [([], "short"), ([], True)])
    assert waited == set()
    assert clock.sleeps == [3]


def test_the_short_relists_are_bounded(monkeypatch, tmp_path):
    """Seven incomplete, empty listings. Mutations: drop the `relists < PLAN_RELISTS` bound
    (seven 3s); bound 6 (six 3s)."""
    waited, clock = _wait(monkeypatch, tmp_path, [([], "short")] * 7 + [([], True)])
    assert waited == set()
    assert clock.sleeps == [3, 3, 3, 3, 3, 30, 30]


def test_an_incomplete_listing_with_a_live_run_polls_at_the_long_interval(monkeypatch, tmp_path):
    """Run 9 is listed on an incomplete listing, then reads `completed` by id under an
    incomplete, empty one. Mutation: drop `not live` from the short-sleep test (`[3, 3, 5]`)."""
    waited, clock = _wait(
        monkeypatch,
        tmp_path,
        [([_LIVE_9], "short"), ([], "short"), ([], True)],
        {9: ["completed"]},
    )
    assert waited == {"9"}
    assert clock.sleeps == [30, 3, 5]


def test_an_incomplete_listing_with_an_unread_run_polls_at_the_long_interval(monkeypatch, tmp_path):
    """Run 9 drops off an incomplete listing and its by-id read fails once. Mutation: drop
    `not unread` from the short-sleep test (`[30, 3, 5]`)."""
    waited, clock = _wait(
        monkeypatch,
        tmp_path,
        [([_LIVE_9], True), ([], "short"), ([], True)],
        {9: [GH_FAILED, "completed"]},
    )
    assert waited == {"9"}
    assert clock.sleeps == [30, 30, 5]


def test_only_incomplete_empty_listings_spend_the_short_relists(monkeypatch, tmp_path):
    """Polls: incomplete-empty, run 9 live, incomplete-empty x4, 9 unread, incomplete-empty x2,
    complete. Mutations: count every unsettled poll against the bound (`[3, 30, 3, 3, 3, 30,
    ...]`); reset the count after a live poll (a 3 after the unread poll). The final 5 is
    `PLAN_SETTLE`: run 9 was waited for."""
    polls = [([], "short"), ([_LIVE_9], "short")] + [([], "short")] * 7 + [([], True)]
    reads = {9: ["completed"] * 4 + [GH_FAILED, "completed"]}
    waited, clock = _wait(monkeypatch, tmp_path, polls, reads)
    assert waited == {"9"}
    assert clock.sleeps == [3, 30, 3, 3, 3, 3, 30, 30, 30, 5]


def test_each_wait_gets_its_own_short_relists(monkeypatch, tmp_path):
    """Two waits in one process, each over five incomplete, empty listings. Mutation: keep the
    count in a module global (the second wait sleeps 30s)."""
    polls = ([([], "short")] * 5 + [([], True)]) * 2
    first, clock = _wait(monkeypatch, tmp_path, polls)
    second = ad.wait_for_plans("acme/iac", PR_NUMBER)
    assert (first, second) == (set(), set())
    assert clock.sleeps == [3] * 10


@pytest.mark.parametrize("complete", ["failed", "short"])
def test_a_listing_incomplete_until_the_deadline_fails(monkeypatch, tmp_path, complete):
    """A failed read, or a page whose `total_count` exceeds its runs, on every poll: five
    `PLAN_RELIST` sleeps, then `PLAN_POLL` ones cut to the deadline, 480 seconds in all.
    Mutations: treat `complete` false as an empty listing (the cell applies); pass
    `counted=False` (short applies); settle on an incomplete, empty listing (the cell applies);
    drop the deadline cap on the sleep (sixteen 30s, 495 seconds)."""
    out, clock, _ = _waiting(monkeypatch, tmp_path, [([], complete)])
    assert _refused(out) == f"refusal={_UNLISTED}\n"
    assert clock.sleeps == [3] * 5 + [30] * 15 + [15]


def test_a_listing_incomplete_after_a_live_one_fails_at_the_deadline(monkeypatch, tmp_path):
    """A complete listing shows run 9, then every listing is incomplete while 9 reads
    `in_progress` by id: the last listing decides, so the incomplete-listing failure, not the
    timeout refusal. Mutation: test `live` before `complete` in `_wait_refusal` (the timeout
    refusal, `refused_by_rule`)."""
    out, _, _ = _waiting(
        monkeypatch, tmp_path, [([_LIVE_9], True), ([], "failed")], {9: ["in_progress"]}
    )
    assert _refused(out) == f"refusal={_UNLISTED}\n"


def test_a_cell_a_waited_run_replanned_refuses(monkeypatch, tmp_path):
    """Run 9 is listed with an int id and the record names it as a str. Mutations: delete the
    `refuse_replanned` call in `main` (the cell applies); compare an int id with the str
    `plan_run_id` (the cell applies)."""
    out, _, _ = _waiting(
        monkeypatch, tmp_path, [([_LIVE_9], True), ([], True)], {9: ["completed"]}, plan_run="9"
    )
    assert _refused(out) == f"refusal={_replanned(9)}\nrefused_by_rule=true\n"


def test_the_replanned_refusal_names_the_lowest_run(monkeypatch, tmp_path):
    """Runs 9 and 10 each rewrote a cell's record; as strings `10` sorts first. Mutation: drop
    `key=int` from the `sorted` in `refuse_replanned` (names run 10 and stacks/dns)."""
    checks = [
        _apply_check("stacks/app", plan_run="9", cells=1),
        _apply_check("stacks/dns", plan_run="10", cells=1),
    ]
    out, _, _ = _waiting(
        monkeypatch,
        tmp_path,
        [([_LIVE_9, _LIVE_10], True), ([], True)],
        {9: ["completed"], 10: ["completed"]},
        checks=checks,
    )
    assert _refused(out) == f"refusal={_replanned(9)}\nrefused_by_rule=true\n"


def test_a_cell_a_waited_run_left_alone_applies(monkeypatch, tmp_path):
    """Mutation: refuse whenever `waited` is non-empty."""
    out, _, _ = _waiting(
        monkeypatch, tmp_path, [([_LIVE_9], True), ([], True)], {9: ["completed"]}, plan_run="7"
    )
    ad.main()
    assert _applied_cells(out) == ["stacks/app"]


def test_a_run_joining_during_the_wait_is_waited_for_and_refuses(monkeypatch, tmp_path):
    """Run 10 queues on the second listing as run 9 ends, and its record lands. Mutation: keep
    only the first listing's ids (the cell applies)."""
    out, clock, _ = _waiting(
        monkeypatch,
        tmp_path,
        [([_LIVE_9], True), ([_LIVE_10], True), ([], True)],
        {9: ["completed"], 10: ["completed"]},
        plan_run="10",
    )
    assert _refused(out) == f"refusal={_replanned(10)}\nrefused_by_rule=true\n"
    assert clock.sleeps == [30, 30, 5]


def test_a_run_an_incomplete_listing_showed_is_waited_for(monkeypatch, tmp_path):
    """Run 9 is listed once on an incomplete poll, then reads `in_progress` by id under complete
    empty listings. Mutation: keep ids only from complete listings (the cell applies)."""
    out, _, _ = _waiting(
        monkeypatch, tmp_path, [([_LIVE_9], "failed"), ([], True)], {9: ["in_progress"]}
    )
    assert _refused(out) == f"refusal={_TIMEOUT_9}\nrefused_by_rule=true\n"


def test_a_waited_run_unreadable_until_the_deadline_fails(monkeypatch, tmp_path):
    """Run 9 drops off complete listings and every by-id read fails. Mutation: treat a failed
    by-id read as `completed` (the cell applies)."""
    out, _, _ = _waiting(monkeypatch, tmp_path, [([_LIVE_9], True), ([], True)], {9: [GH_FAILED]})
    assert _refused(out) == f"refusal={_UNREAD_9}\n"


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
def test_a_targeted_apply_retries_a_cell_an_earlier_apply_run_attempted(
    monkeypatch, tmp_path, check
):
    """Only the auto form holds an attempted cell; `shipmate apply dev-eu` retries it.

    Mutation: add `attempted_cells(repo, pending, lines, app_id)` to `main`'s `locked` --
    both cases hold, red."""
    out = _apply_env(monkeypatch, tmp_path)
    _stub_apply(monkeypatch, {"stacks/app": set()}, [check])
    ad.main()
    assert first_stage(github_outputs(out))[0]["stack"] == "stacks/app"
    assert detect_report()["held_cells"] == []


def test_main_partitions_lanes_by_the_env_order_reach(monkeypatch, tmp_path):
    """`r` runs after `b`, `b` after `a`; `b` is in qa and prod, prod needs qa. `r`'s walk
    crosses `b` in qa alone, prod being ordered after it, so it never reaches `a/dev-eu`: two
    lanes. Mutation: pass `{}` for `levels` to `stage_outputs` in `main` -- `b/prod` reaches
    `a/dev-eu`, one lane: red."""
    table = {"layout": "folder", "environments": {"prod": {"needs": ["qa"]}}}
    out = _apply_env(monkeypatch, tmp_path, table=table)
    deps = {"stacks/a": set(), "stacks/b": {"stacks/a"}, "stacks/r": {"stacks/b"}}
    _stub_apply(monkeypatch, deps, [_apply_check(s, cells=2) for s in ("stacks/r", "stacks/a")])
    tags = {
        "stacks/r": ["env/dev-eu"],
        "stacks/b": ["env/qa", "env/prod"],
        "stacks/a": ["env/qa", "env/dev-eu"],
    }
    monkeypatch.setattr(ad.bm, "all_tags", lambda: tags)
    ad.main()
    lanes = json.loads(github_outputs(out)["lanes"])
    assert [lane["keys"] for lane in lanes] == [["L0-W0"], ["L0-W2"]]
