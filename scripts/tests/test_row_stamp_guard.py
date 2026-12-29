"""Every matrix row every detect emits carries the three resolved fields, `cred`, `tf_vars`
and `env_binding`, and its `slug`. Of the three, only `tf_vars` reaches a cell action, as its
`tf-vars` input; `cred` is read by the job's credentials step, and `env_binding` names the
GitHub Environment the job binds.

`scripts/env-inject` refuses anything but a JSON object of strings and there is no default
anywhere on the route, so a row that reaches a cell without `tf_vars` fails that cell -- and one
call site left unstamped fails one workflow while the others stay green. The stamp is applied
at each call site rather than inside `full_tree`, which stays pure, so the sites are an
enumeration and each one needs its own assertion.

Each assertion runs the detect's own `main()` through the stub scaffolding its module already
owns, and compares the whole first row against a hand-written constant: the stamp wraps whatever
the builder returned, so the constant is that module's fixture shape plus the new keys.

The tier is the second property here. One call site serves both the plan and the drift workflow,
so nothing may infer `plan` or `apply` from the code that runs; each caller states it, and a
caller that states the wrong one hands a plan cell the apply role.
"""

import json

import pytest
import test_apply_all_detect as taad
import test_apply_detect as tad
import test_apply_detect_auto as tada
import test_build_matrix as tbm
import test_unlock_detect as tud
from _detect_fixtures import PLAN_SHA, _apply_check, first_stage
from _loader import SCRIPTS, github_outputs

#: The scripts that can emit matrix rows. Hand-written, and derived from the tree by
#: `test_the_table_names_every_script_that_can_emit_rows` -- a new detect script reddens that test
#: rather than going unstamped and unnoticed.
_PRODUCERS = {"build-matrix", "post-merge-detect", "apply-detect", "unlock-detect"}

_PLAN_ENV = {
    "GITHUB_EVENT_NAME": "pull_request",
    "GITHUB_REPOSITORY": "acme/iac",
    "SHIPMATE_HEAD_REPO": "acme/iac",
}
_DRIFT_ENV = {
    "SHIPMATE_SWEEP": "true",
    "GITHUB_EVENT_NAME": "schedule",
    "GITHUB_REPOSITORY": "acme/iac",
}

_PLAN_ROLE = "arn:aws:iam::1:role/plan"
_APPLY_ROLE = "arn:aws:iam::1:role/apply"
_PROVIDER = "projects/1/locations/global/workloadIdentityPools/github-pool/providers/github-oidc"
_PLAN_ACCOUNT = "shipmate-plan@acme-infra.iam.gserviceaccount.com"
_APPLY_ACCOUNT = "shipmate-apply@acme-infra.iam.gserviceaccount.com"

_TENANT = "11111111-1111-1111-1111-111111111111"
_SUBSCRIPTION = "22222222-2222-2222-2222-222222222222"
_PLAN_CLIENT = "33333333-3333-3333-3333-333333333333"
_APPLY_CLIENT = "44444444-4444-4444-4444-444444444444"

#: Each cloud's `cred` on each path, hand-written.
_CREDS = {
    "aws": {
        "plan": {"role": _PLAN_ROLE, "region": "eu-west-1"},
        "apply": {"role": _APPLY_ROLE, "region": "eu-west-1"},
    },
    "gcp": {
        "plan": {"provider": _PROVIDER, "service_account": _PLAN_ACCOUNT},
        "apply": {"provider": _PROVIDER, "service_account": _APPLY_ACCOUNT},
    },
    "azure": {
        "plan": {
            "client_id": _PLAN_CLIENT,
            "subscription_id": _SUBSCRIPTION,
            "tenant_id": _TENANT,
        },
        "apply": {
            "client_id": _APPLY_CLIENT,
            "subscription_id": _SUBSCRIPTION,
            "tenant_id": _TENANT,
        },
    },
    "none": {"plan": {}, "apply": {}},
}

_ENTRIES = {
    "aws": {"identity": "dev"},
    "gcp": {"identity": "google"},
    "azure": {"identity": "entra"},
    "none": {},
}


def _mixed(cloud, **entry):
    """A table with an environment per cloud and one with none, `dev-eu` on `cloud` with
    `entry` added. An identity's two paths hold distinct accounts, so a detect resolving the wrong
    path is a different value rather than the same one. An entry with no `vars` resolves no
    `tf_vars`, so an empty `tf_vars` on a stamped row is legitimate and is not evidence of a
    missing stamp.
    """
    return {
        "layout": "folder",
        "identities": {
            "dev": {"aws": {"region": "eu-west-1", "plan": _PLAN_ROLE, "apply": _APPLY_ROLE}},
            "google": {
                "gcp": {"provider": _PROVIDER, "plan": _PLAN_ACCOUNT, "apply": _APPLY_ACCOUNT}
            },
            "entra": {
                "azure": {
                    "tenant": _TENANT,
                    "subscription": _SUBSCRIPTION,
                    "plan": _PLAN_CLIENT,
                    "apply": _APPLY_CLIENT,
                }
            },
        },
        "environments": {
            "dev-eu": {**_ENTRIES[cloud], **entry},
            **{f"on-{name}": dict(value) for name, value in _ENTRIES.items()},
        },
    }


def _table(tier, cloud):
    """The three fields `_mixed(cloud)` resolves for a dev-eu cell on `tier`. Every site's
    assertion compares whole rows against this, so dropping `cred` or `env_binding` from
    `resolve` reddens every site.
    """
    return {
        "cred": _CREDS[cloud][tier],
        "tf_vars": {},
        "env_binding": "dev-eu-plan" if tier == "plan" else "dev-eu-apply",
    }


every_cloud = pytest.mark.parametrize("cloud", ["aws", "gcp", "azure", "none"])


@pytest.mark.parametrize("tier", ["plan", "apply"])
def test_each_row_of_a_mixed_table_carries_its_own_shape(tier):
    """Mutations: resolve the AWS shape for a Google identity in `env-config`; Google's for an
    Azure one."""
    envs = {"on-aws": "aws", "on-gcp": "gcp", "on-azure": "azure", "on-none": "none"}
    cells = [{"stack": "stacks/app", "environment": env, "workload": ""} for env in envs]
    rows = tbm.bm.stamp_rows(cells, tbm.bm.ec.validate_structure(_mixed("none")), tier)
    assert [row["cred"] for row in rows] == [_CREDS[cloud][tier] for cloud in envs.values()]


def test_the_table_names_every_script_that_can_emit_rows():
    """Both sides derived: the glob against the table above. Every other test here names its
    call site by hand, and a hand-written list does not notice a new detect script.

    Mutation: add a `scripts/x-detect` file and watch this red with no edit to the guard.
    """
    found = {p.name for p in SCRIPTS.glob("*-detect")} | {"build-matrix"}
    assert found == _PRODUCERS


@every_cloud
def test_the_plan_matrix_resolves_the_plan_tier(monkeypatch, tmp_path, cloud):
    """Call site 1: `build-matrix` main(). The plan workflow reads the plan credential, and a
    cell that resolved `aws.apply` here would hand a pull request's plan the role that
    mutates infrastructure.

    Mutations: pass `"apply"` at `build-matrix`'s call site; drop the `stamp_rows` wrapper
    from it, which refuses every plan cell of every pull request.
    """
    outputs, _ = tbm._run_main(
        monkeypatch, tmp_path, _PLAN_ENV, head_sha="cafe1234", table=_mixed(cloud)
    )
    assert json.loads(outputs["matrix"])["include"] == [
        {
            "stack": "stacks/app",
            "environment": "dev-eu",
            "workload": "",
            **_table("plan", cloud),
            "slug": "stacks-app",
        }
    ]


@every_cloud
def test_the_drift_matrix_resolves_the_plan_tier(monkeypatch, tmp_path, cloud):
    """Call site 2: the same `build-matrix` line, reached with `sweep: true`. Drift plans
    and never applies, and a drift sweep is the run nobody watches.

    Mutations: as above -- one argument and one wrapper, so both cases red together.
    """
    outputs, _ = tbm._run_main(monkeypatch, tmp_path, _DRIFT_ENV, table=_mixed(cloud))
    assert json.loads(outputs["matrix"])["include"] == [
        {
            "stack": "stacks/app",
            "environment": "dev-eu",
            "workload": "",
            **_table("plan", cloud),
            "slug": "stacks-app",
        }
    ]


@every_cloud
def test_the_unlock_rows_resolve_the_apply_tier(monkeypatch, tmp_path, cloud):
    """Call site 5: `unlock-detect` main(). Unlock releases a state lock, which the plan
    credential cannot do.

    Mutations: pass `"plan"` at that call site; drop its `stamp_rows` wrapper.
    """
    out = tud._unlock_env(monkeypatch, tmp_path, table=_mixed(cloud))
    tud._stub_unlock_tree(monkeypatch, tud._DEV_EU_CELLS)
    tud.ud.main()
    assert json.loads(github_outputs(out)["cells"])[0] == {
        "stack": "stacks/app",
        "environment": "dev-eu",
        "workload": "app",
        **_table("apply", cloud),
        "slug": "stacks-app",
    }


@every_cloud
def test_the_targeted_apply_rows_resolve_the_apply_tier(monkeypatch, tmp_path, cloud):
    """Call site 3: `apply-detect` main(), the targeted `shipmate apply <env>` path.

    Mutations: pass `"plan"` at that call site; drop its `stamp_rows` wrapper.
    """
    out = tad._apply_env(monkeypatch, tmp_path, table=_mixed(cloud))
    tad._stub_apply(
        monkeypatch, {"stacks/app": set()}, [_apply_check("stacks/app", plan_run="42", cells=1)]
    )
    tad.ad.main()
    assert first_stage(github_outputs(out)) == [
        {
            "stack": "stacks/app",
            "environment": "dev-eu",
            "workload": "app",
            **_table("apply", cloud),
            "slug": "stacks-app",
            "plan_run_id": "42",
            "plan_sha256": PLAN_SHA,
        }
    ]


@every_cloud
def test_the_bare_apply_all_rows_resolve_the_apply_tier(monkeypatch, tmp_path, cloud):
    """Call site 4: `apply-detect` bare_main(), which reaches `cells_for_env` through
    `cells_from_checks`.

    Mutations: pass `"plan"` at that call site; drop its `stamp_rows` wrapper.
    """
    parsed = taad._run_main(
        tmp_path, monkeypatch, envs=["dev-eu"], decision="APPROVED", table=_mixed(cloud)
    )
    assert first_stage(parsed) == [
        {
            "stack": "stacks/app",
            "environment": "dev-eu",
            "workload": "",
            **_table("apply", cloud),
            "slug": "stacks-app",
            "plan_run_id": "123456",
            "plan_sha256": PLAN_SHA,
        }
    ]


@every_cloud
def test_the_auto_apply_rows_resolve_the_apply_tier(monkeypatch, tmp_path, cloud):
    """Call site 4 again, reached with `SHIPMATE_AUTO=true`, the form no comment starts.

    Mutations: as for the bare form."""
    table = _mixed(cloud, apply_mode="auto", review=False)
    monkeypatch.setattr(tada, "_table", lambda auto, other: table)
    assert first_stage(tada._run_auto(tmp_path, monkeypatch)) == [
        {
            "stack": "stacks/app",
            "environment": "dev-eu",
            "workload": "",
            **_table("apply", cloud),
            "slug": "stacks-app",
            "plan_run_id": tada.RUN,
            "plan_sha256": PLAN_SHA,
        }
    ]


def test_a_shared_environment_resolves_the_apply_tier_on_the_plan_path(monkeypatch, tmp_path):
    """The plan detect passes `plan`, and an entry holding `split: false` still resolves
    `aws.apply` and binds the bare environment: one GitHub Environment on both paths means one
    credential on both paths.

    Mutation: take the requested path's role for a shared entry in `resolve`, or bind
    `f"{env}-{path}"` unconditionally.
    """
    shared = {
        "layout": "folder",
        "identities": {"dev": {"aws": {"region": "eu-west-1", "apply": _APPLY_ROLE}}},
        "environments": {"dev-eu": {"split": False, "identity": "dev"}},
    }
    outputs, _ = tbm._run_main(monkeypatch, tmp_path, _PLAN_ENV, head_sha="cafe1234", table=shared)
    assert json.loads(outputs["matrix"])["include"] == [
        {
            "stack": "stacks/app",
            "environment": "dev-eu",
            "workload": "",
            **_table("apply", "aws"),
            "slug": "stacks-app",
            "env_binding": "dev-eu",
        }
    ]
