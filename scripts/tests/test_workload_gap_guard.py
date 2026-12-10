"""The workload-list refusal (`build-matrix`'s `refuse_workload_gaps`) sees only the cells a
path will run: a completed, excluded or held cell is not refused, because a table-only change can
make an applied cell look misconfigured and refusing over it strands the pull request that
planned it.

The refusal is called at each site rather than inside `stamp_rows`, so the sites are an
enumeration and each needs its own assertion. Each site test runs that detect's own `main()`
with a recording double in place of the refusal on that script's own `build-matrix` instance
(`_load` returns a fresh module per caller) and compares every recorded call whole against a
hand-written constant. Each fixture holds a cell the path does not run, so passing the
unfiltered set records a different value.

The behavioural tests run the real refusal on each apply path: a pending cell tagged outside its
environment's list refuses, and the same cell completed or excluded does not.
"""

import json

import pytest
import test_apply_all_detect as taad
import test_apply_detect as tad
import test_build_matrix as tbm
import test_deploy_detect as tdd
import test_row_stamp_guard as trs
import test_unlock_detect as tud
from _detect_fixtures import PLAN_SHA, _apply_check, check_run, first_stage
from _loader import github_outputs

_ROLE = "arn:aws:iam::1:role/net"

#: `dev-eu` admits only `net`, so a `workload/app` cell is outside its list.
_GAP = {
    "layout": "folder",
    "identities": {"dev": {"aws": {"apply": _ROLE}}},
    "environments": {"dev-eu": {"region": "eu-west-1", "identity": "dev", "workloads": ["net"]}},
}

_GAP_ERROR = (
    "::error::1 cell(s) carry a workload tag their environment's workloads list does not name: "
    "stacks/app in dev-eu (workload/app; dev-eu lists net). A listed workload is the only one "
    "the default branch grants a role to. Retag the stack, or add the workload to "
    "environments.<env>.workloads in .github/shipmate-config.yml on the default branch, which is "
    "where this table is read from: merge it there on its own pull request first."
)

#: The apply-path fields `trs._TABLE` resolves for a dev-eu cell.
_APPLY = {
    "role_arn": "arn:aws:iam::1:role/apply",
    "cred_region": "eu-west-1",
    "tf_vars": {},
    "config_path": "apply",
    "env_binding": "dev-eu-apply",
}
_PLAN = {
    "role_arn": "arn:aws:iam::1:role/plan",
    "cred_region": "eu-west-1",
    "tf_vars": {},
    "config_path": "plan",
    "env_binding": "dev-eu-plan",
}


def _spy(monkeypatch, bm):
    """A double with the real two-argument signature, recording each call's arguments."""
    calls = []
    monkeypatch.setattr(bm, "refuse_workload_gaps", lambda rows, table: calls.append((rows, table)))
    return calls


def _done(stack, env="dev-eu", **kw):
    return check_run(name=f"shipmate / apply / {env} / {stack}", **kw)


def test_the_plan_matrix_refuses_over_the_stamped_cells(monkeypatch, tmp_path):
    """Call site 1: `build-matrix` main(). Every stamped cell is planned.

    Mutations: drop the call -- nothing is recorded; move the call above `stamp_rows` --
    the recorded row loses its resolved fields."""
    calls = _spy(monkeypatch, tbm.bm)
    tbm._run_main(monkeypatch, tmp_path, trs._PLAN_ENV, head_sha="cafe1234", table=trs._TABLE)
    assert calls == [
        (
            [
                {
                    "stack": "stacks/app",
                    "environment": "dev-eu",
                    "workload": "",
                    **_PLAN,
                    "slug": "stacks-app",
                }
            ],
            trs._TABLE,
        )
    ]


def test_the_drift_matrix_refuses_over_the_stamped_cells(monkeypatch, tmp_path):
    """Call site 2: the same line, reached with `sweep: true`.

    Mutations: as above."""
    calls = _spy(monkeypatch, tbm.bm)
    tbm._run_main(monkeypatch, tmp_path, trs._DRIFT_ENV, table=trs._TABLE)
    assert calls == [
        (
            [
                {
                    "stack": "stacks/app",
                    "environment": "dev-eu",
                    "workload": "",
                    **_PLAN,
                    "slug": "stacks-app",
                }
            ],
            trs._TABLE,
        )
    ]


def test_the_deploy_refuses_over_the_pending_cells_only(monkeypatch, tmp_path):
    """Call site 3: `deploy-detect` main(). stacks/dns was applied pre-merge.

    Mutation: pass `cells` instead of `pending` -- stacks/dns is recorded too."""
    calls = _spy(monkeypatch, tdd.dd.bm)
    tdd._run_main(
        tmp_path,
        monkeypatch,
        cells=[tdd._cell("stacks/app"), tdd._cell("stacks/dns")],
        checks=[_apply_check("stacks/app", cells=1), _done("stacks/dns", id=2)],
        table=trs._TABLE,
    )
    assert calls == [
        (
            [
                {
                    "stack": "stacks/app",
                    "environment": "dev-eu",
                    "workload": "",
                    **_APPLY,
                    "slug": "stacks-app",
                    "plan_run_id": "123456",
                    "plan_sha256": PLAN_SHA,
                }
            ],
            trs._TABLE,
        )
    ]


def test_the_targeted_apply_refuses_over_the_pending_cells_only(monkeypatch, tmp_path):
    """Call site 4: `apply-detect` main(). stacks/dns's apply check already completed.

    Mutation: pass `cells` instead of `pending` -- stacks/dns is recorded too."""
    calls = _spy(monkeypatch, tad.ad.bm)
    tad._apply_env(monkeypatch, tmp_path, table=trs._TABLE)
    tad._stub_apply(
        monkeypatch,
        {"stacks/app": set(), "stacks/dns": set()},
        [_apply_check("stacks/app", plan_run="42", cells=1), _done("stacks/dns")],
    )
    tad.ad.main()
    assert calls == [
        (
            [
                {
                    "stack": "stacks/app",
                    "environment": "dev-eu",
                    "workload": "app",
                    **_APPLY,
                    "slug": "stacks-app",
                    "plan_run_id": "42",
                    "plan_sha256": PLAN_SHA,
                }
            ],
            trs._TABLE,
        )
    ]


def test_the_unlock_refuses_over_the_queue_only(monkeypatch, tmp_path):
    """Call site 5: `unlock-detect` main(). Only stacks/app has a pending check; stacks/dns and
    stacks/db are in dev-eu and outside the queue.

    Mutation: build the cells from the whole of `stacks_by_env` -- stacks/db and stacks/dns are
    recorded too."""
    calls = _spy(monkeypatch, tud.ud.bm)
    tud._unlock_env(monkeypatch, tmp_path, table=trs._TABLE)
    tud._stub_unlock_tree(
        monkeypatch,
        tud._DEV_EU_CELLS,
        [
            check_run(
                name="shipmate / apply / dev-eu / stacks/app", status="in_progress", conclusion=None
            )
        ],
    )
    tud.ud.main()
    assert calls == [
        (
            [
                {
                    "stack": "stacks/app",
                    "environment": "dev-eu",
                    "workload": "app",
                    **_APPLY,
                    "slug": "stacks-app",
                }
            ],
            trs._TABLE,
        )
    ]


def test_the_bare_apply_refuses_over_the_runnable_cells_only(monkeypatch, tmp_path):
    """Call site 6: `apply-detect` bare_main(). prod-eu is targeted, so its cell stays pending
    for a targeted apply and does not run here.

    Mutation: pass `pending` instead of `runnable` -- the prod-eu cell is recorded too."""
    calls = _spy(monkeypatch, taad.aad.bm)
    taad._run_main(
        tmp_path,
        monkeypatch,
        envs=["dev-eu", "prod-eu"],
        cells=2,
        targeted=["prod-eu"],
        decision="APPROVED",
        table=trs._TABLE,
    )
    assert calls == [
        (
            [
                {
                    "stack": "stacks/app",
                    "environment": "dev-eu",
                    "workload": "",
                    **_APPLY,
                    "slug": "stacks-app",
                    "plan_run_id": "123456",
                    "plan_sha256": PLAN_SHA,
                }
            ],
            # `_run_main` folds `targeted` into the table it stubs.
            {
                "layout": "folder",
                "identities": {
                    "dev": {
                        "aws": {
                            "plan": "arn:aws:iam::1:role/plan",
                            "apply": "arn:aws:iam::1:role/apply",
                        }
                    }
                },
                "environments": {
                    "dev-eu": {"region": "eu-west-1", "identity": "dev"},
                    "prod-eu": {"apply_mode": "targeted"},
                },
            },
        )
    ]


@pytest.mark.parametrize("pending", [True, False], ids=["pending", "completed"])
def test_the_deploy_refuses_an_outside_tag_only_on_a_pending_cell(monkeypatch, tmp_path, pending):
    """Mutation: pass `cells` instead of `pending` -- the completed case refuses."""
    check = _apply_check("stacks/app", cells=1) if pending else _done("stacks/app")

    def run():
        return tdd._run_main(
            tmp_path,
            monkeypatch,
            cells=[{"stack": "stacks/app", "environment": "dev-eu", "workload": "app"}],
            checks=[check],
            table=_GAP,
        )

    if pending:
        with pytest.raises(SystemExit) as exc:
            run()
        assert exc.value.code == _GAP_ERROR
    else:
        assert first_stage(run()) == []


@pytest.mark.parametrize("pending", [True, False], ids=["pending", "completed"])
def test_the_targeted_apply_refuses_an_outside_tag_only_on_a_pending_cell(
    monkeypatch, tmp_path, pending
):
    """Mutation: pass `cells` instead of `pending` -- the completed case refuses."""
    out = tad._apply_env(monkeypatch, tmp_path, table=_GAP)
    check = _apply_check("stacks/app", plan_run="42", cells=1) if pending else _done("stacks/app")
    tad._stub_apply(monkeypatch, {"stacks/app": set()}, [check])
    if pending:
        with pytest.raises(SystemExit) as exc:
            tad.ad.main()
        assert exc.value.code == _GAP_ERROR
    else:
        tad.ad.main()
        assert first_stage(github_outputs(out)) == []


@pytest.mark.parametrize("pending", [True, False], ids=["pending", "completed"])
def test_the_unlock_refuses_an_outside_tag_only_on_a_queued_cell(monkeypatch, tmp_path, pending):
    """Mutation: build the cells from the whole of `stacks_by_env` -- the completed case
    refuses."""
    out = tud._unlock_env(monkeypatch, tmp_path, table=_GAP)
    status = {"status": "in_progress", "conclusion": None} if pending else {}
    tud._stub_unlock_tree(
        monkeypatch,
        [{"stack": "stacks/app", "environment": "dev-eu", "workload": "app"}],
        [check_run(name="shipmate / apply / dev-eu / stacks/app", **status)],
    )
    if pending:
        with pytest.raises(SystemExit) as exc:
            tud.ud.main()
        assert exc.value.code == _GAP_ERROR
    else:
        tud.ud.main()
        assert json.loads(github_outputs(out)["cells"]) == []


@pytest.mark.parametrize("targeted", [False, True], ids=["runnable", "excluded"])
def test_the_bare_apply_refuses_an_outside_tag_only_on_a_runnable_cell(
    monkeypatch, tmp_path, targeted
):
    """dev-eu carries the gap; dev-us applies either way.

    Mutation: pass `pending` instead of `runnable` -- the excluded case refuses."""

    def run():
        return taad._run_main(
            tmp_path,
            monkeypatch,
            envs=["dev-eu", "dev-us"],
            cells=2,
            targeted=["dev-eu"] if targeted else [],
            decision="APPROVED",
            tags={"stacks/app": ["env/dev-eu", "env/dev-us", "workload/app"]},
            table=_GAP,
        )

    if targeted:
        assert taad._wave_envs(run()) == ["dev-us"]
    else:
        with pytest.raises(SystemExit) as exc:
            run()
        assert exc.value.code == _GAP_ERROR
