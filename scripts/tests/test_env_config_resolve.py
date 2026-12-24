"""`env-config` resolves one cell's identity, credential and credentials region from the table.

Resolution turns a validated table plus a cell's coordinates -- environment, path,
workload -- into the five values the row carries. Three things here are load-bearing and
each has its own test: the role rule over an identity, the layout derivation, and that a
shared environment resolves `aws.apply` on both paths.

Every assertion compares the whole resolved object against a hand-written literal. A
membership check on one key cannot see a role taken from the wrong path or workload, which
is where the fail-open hides: a plan cell silently holding the write role.
"""

import pytest
from _loader import load_script

env_config = load_script("env-config")

_ACCOUNT = "111111111111"

#: One identity per role shape, and one environment naming each.
_ROLES = {
    "layout": "folder",
    "identities": {
        "named": {
            "aws": {
                "region": "eu-west-1",
                "account": _ACCOUNT,
                "plan": "shipmate-plan",
                "apply": "shipmate-apply",
            }
        },
        "templ": {
            "aws": {
                "region": "eu-west-1",
                "account": _ACCOUNT,
                "apply": "shipmate-apply-{workload}",
            }
        },
        "mapped": {
            "aws": {
                "region": "eu-west-1",
                "account": {"core": _ACCOUNT, "net": "222222222222"},
                "apply": "shipmate-apply",
            }
        },
        "full": {"aws": {"region": "eu-west-1", "apply": "arn:aws:iam::333333333333:role/full"}},
        "pathed": {"aws": {"region": "eu-west-1", "account": _ACCOUNT, "plan": "ci/shipmate-plan"}},
        "shared": {
            "aws": {"region": "eu-west-1", "apply": "arn:aws:iam::444444444444:role/shared"}
        },
    },
    "environments": {
        "bare": {},
        "named": {"identity": "named"},
        "listed": {"identity": "named", "workloads": ["net", "core"]},
        "templ": {"identity": "templ", "workloads": ["core"]},
        "mapped": {"identity": "mapped", "workloads": ["core", "net"]},
        "full": {"identity": "full"},
        "pathed": {"identity": "pathed"},
        "sbx": {"identity": "shared", "split": False},
    },
}


def _cell(cred, config_path, env_binding):
    return {
        "cred": cred,
        "tf_vars": {},
        "config_path": config_path,
        "env_binding": env_binding,
    }


_RESOLVED = [
    ("prod-us", "apply", "", _cell({}, "apply", "prod-us-apply")),
    ("bare", "apply", "net", _cell({}, "apply", "bare-apply")),
    (
        "named",
        "apply",
        "",
        _cell(
            {"role": "arn:aws:iam::111111111111:role/shipmate-apply", "region": "eu-west-1"},
            "apply",
            "named-apply",
        ),
    ),
    (
        "named",
        "plan",
        "net",
        _cell(
            {"role": "arn:aws:iam::111111111111:role/shipmate-plan", "region": "eu-west-1"},
            "plan",
            "named-plan",
        ),
    ),
    (
        "listed",
        "apply",
        "core",
        _cell(
            {"role": "arn:aws:iam::111111111111:role/shipmate-apply", "region": "eu-west-1"},
            "apply",
            "listed-apply",
        ),
    ),
    ("listed", "apply", "app", _cell({}, "apply", "listed-apply")),
    (
        "templ",
        "apply",
        "core",
        _cell(
            {"role": "arn:aws:iam::111111111111:role/shipmate-apply-core", "region": "eu-west-1"},
            "apply",
            "templ-apply",
        ),
    ),
    ("templ", "apply", "app", _cell({}, "apply", "templ-apply")),
    ("templ", "apply", "", _cell({}, "apply", "templ-apply")),
    (
        "mapped",
        "apply",
        "net",
        _cell(
            {"role": "arn:aws:iam::222222222222:role/shipmate-apply", "region": "eu-west-1"},
            "apply",
            "mapped-apply",
        ),
    ),
    (
        "full",
        "apply",
        "app",
        _cell(
            {"role": "arn:aws:iam::333333333333:role/full", "region": "eu-west-1"},
            "apply",
            "full-apply",
        ),
    ),
    (
        "pathed",
        "plan",
        "",
        _cell(
            {"role": "arn:aws:iam::111111111111:role/ci/shipmate-plan", "region": "eu-west-1"},
            "plan",
            "pathed-plan",
        ),
    ),
    (
        "sbx",
        "plan",
        "",
        _cell(
            {"role": "arn:aws:iam::444444444444:role/shared", "region": "eu-west-1"}, "apply", "sbx"
        ),
    ),
    ("full", "plan", "", _cell({}, "plan", "full-plan")),
]

_IDS = [
    "no-entry",
    "no-identity",
    "name-untagged",
    "name-inert-tag",
    "listed-tag",
    "unlisted-tag",
    "placeholder-listed",
    "placeholder-unlisted",
    "placeholder-untagged",
    "account-map",
    "full-arn",
    "iam-path",
    "shared-plan",
    "no-plan-role",
]


@pytest.mark.parametrize(("env", "path", "workload", "expected"), _RESOLVED, ids=_IDS)
def test_each_role_shape_resolves_one_cell(env, path, workload, expected):
    """Mutations: fill `{workload}` for an unlisted tag -- `placeholder-unlisted` reds; take
    the account from the wrong workload -- `account-map` reds; drop the shared switch --
    `shared-plan` reds; treat an unlisted tag as inert under a written list -- `unlisted-tag`
    reds.
    """
    table = env_config.validate_structure(_ROLES)
    assert env_config.resolve(table, env, path, workload) == expected


@pytest.mark.parametrize(
    ("env", "workload"),
    [("listed", ""), ("bare", "net"), ("named", "net"), ("listed", "core")],
    ids=["untagged", "no-identity", "no-list", "listed"],
)
def test_a_tag_is_outside_nothing_unless_a_written_list_omits_it(env, workload):
    """Mutations: drop the empty-tag test -- `untagged` returns the list; drop the membership
    test -- `listed` returns the list."""
    assert env_config.outside_workloads(_ROLES, env, workload) is None


def test_a_tag_off_a_written_list_returns_the_list_sorted():
    """`listed`'s identity does not vary, and its list still decides.

    Mutation: return None whenever the identity does not vary -- this returns None.
    """
    assert env_config.outside_workloads(_ROLES, "listed", "app") == ["core", "net"]


# --- the role map is keyed by the raw workload ------------------------------------------

#: Two workloads whose tag values differ only in '-' against '_'. A resolution that
#: normalized the key before the lookup could not tell them apart, and one of them would
#: apply under a role that is not its own.
_COLLIDING = {
    "layout": "folder",
    "identities": {
        "dev": {
            "aws": {
                "region": "eu-west-1",
                "apply": {
                    "net-edge": "arn:aws:iam::9817:role/hyphen",
                    "net_edge": "arn:aws:iam::9817:role/underscore",
                },
            }
        }
    },
    "environments": {"dev-eu": {"identity": "dev", "workloads": ["net-edge", "net_edge"]}},
}


def test_two_workloads_differing_only_in_separator_resolve_separately():
    """Mutation: normalize the key -- `workload.replace('-', '_')` -- and both cells take the
    underscore role."""
    assert env_config.resolve(_COLLIDING, "dev-eu", "apply", "net-edge") == {
        "cred": {"role": "arn:aws:iam::9817:role/hyphen", "region": "eu-west-1"},
        "tf_vars": {},
        "config_path": "apply",
        "env_binding": "dev-eu-apply",
    }
    assert env_config.resolve(_COLLIDING, "dev-eu", "apply", "net_edge") == {
        "cred": {"role": "arn:aws:iam::9817:role/underscore", "region": "eu-west-1"},
        "tf_vars": {},
        "config_path": "apply",
        "env_binding": "dev-eu-apply",
    }


# --- derivation by layout -------------------------------------------------------------


def _layout(layout, entry=None):
    entry = {} if entry is None else entry
    table = {"layout": layout, "environments": {"dev-eu": entry}}
    return env_config.resolve(table, "dev-eu", "plan", "")


def test_tf_vars_derives_nothing():
    """Mutation: restore the `tf_vars` branch deriving `TF_VAR_env` and `TF_VAR_region` --
    the row carries both."""
    assert _layout("tf_vars") == {
        "cred": {},
        "tf_vars": {},
        "config_path": "plan",
        "env_binding": "dev-eu-plan",
    }


def test_tf_vars_carries_exactly_the_entry_vars():
    """Mutation: restore the `tf_vars` derivation -- `TF_VAR_region` joins the row."""
    entry = {"vars": {"TF_VAR_env": "dev", "TF_VAR_x": ""}}
    assert _layout("tf_vars", entry)["tf_vars"] == {"TF_VAR_env": "dev", "TF_VAR_x": ""}


def test_an_environment_absent_from_a_tf_vars_table_resolves_nothing():
    """`resolve` never raises for a cell the table no longer lists.

    Mutation: index the entry with `environments[env]` -- `KeyError`.
    """
    table = {"layout": "tf_vars", "environments": {}}
    assert env_config.resolve(table, "prod-us", "apply", "app") == {
        "cred": {},
        "tf_vars": {},
        "config_path": "apply",
        "env_binding": "prod-us-apply",
    }


def test_workspace_derives_the_workspace_name():
    """Mutation: emit `TF_VAR_env` here too -- the workspace flavor injects neither."""
    assert _layout("workspace") == {
        "cred": {},
        "tf_vars": {"TF_WORKSPACE": "dev-eu"},
        "config_path": "plan",
        "env_binding": "dev-eu-plan",
    }


def test_folder_derives_nothing():
    """Mutation: fall through to the workspace derivation -- folders inject nothing at plan
    and apply alike."""
    assert _layout("folder") == {
        "cred": {},
        "tf_vars": {},
        "config_path": "plan",
        "env_binding": "dev-eu-plan",
    }


# --- split: false, the binding, and the path the credential came from -----------------

_SHARED = {
    "layout": "folder",
    "identities": {
        "dev": {"aws": {"region": "eu-west-1", "apply": "arn:aws:iam::9817:role/apply"}}
    },
    "environments": {"dev-eu": {"split": False, "identity": "dev"}},
}

#: (the entry's `split` value, or None for absent; the requested path) -> (env_binding,
#: config_path). Hand-written: a shared environment binds the bare name on both paths and
#: resolves `aws.apply` on both; every other entry binds `<env>-<path>` and keeps the path.
_BINDINGS = {
    (None, "plan"): ("dev-eu-plan", "plan"),
    (None, "apply"): ("dev-eu-apply", "apply"),
    (True, "plan"): ("dev-eu-plan", "plan"),
    (True, "apply"): ("dev-eu-apply", "apply"),
    (False, "plan"): ("dev-eu", "apply"),
    (False, "apply"): ("dev-eu", "apply"),
}


def _binding(split, path):
    entry = {} if split is None else {"split": split}
    resolved = env_config.resolve(
        {"layout": "folder", "environments": {"dev-eu": entry}}, "dev-eu", path, ""
    )
    return resolved["env_binding"], resolved["config_path"]


def test_the_binding_and_tier_follow_the_split_key():
    """Mutations: return `f"{env}-{path}"` as `env_binding` unconditionally -- both shared rows
    red; resolve `config_path` from `path` for a shared entry -- the shared plan row reds.
    """
    assert {key: _binding(*key) for key in _BINDINGS} == _BINDINGS


def test_a_shared_environment_resolves_apply_on_the_plan_path():
    """One environment on both paths means one role.

    Mutation: resolve `aws.plan` for a shared environment -- the plan cell then resolves an
    empty `cred` and silently assumes no role.
    """
    assert env_config.resolve(_SHARED, "dev-eu", "plan", "") == {
        "cred": {"role": "arn:aws:iam::9817:role/apply", "region": "eu-west-1"},
        "tf_vars": {},
        "config_path": "apply",
        "env_binding": "dev-eu",
    }


def test_an_unshared_environment_keeps_the_requested_path(monkeypatch):
    """The same table without the key: the identity sets no `aws.plan`, so the apply role must
    not reach the plan path. The retired `SHIPMATE_SHARED_ENVS` names `dev-eu` both bare and
    in `SHIPMATE_GITHUB_VARS`, so a fallback beside the table reds this.

    Mutations: treat every environment as shared; at the `resolve` call site, `shared = env in
    shared_envs(table) or env in os.environ.get("SHIPMATE_SHARED_ENVS", "")`.
    """
    monkeypatch.setenv("SHIPMATE_GITHUB_VARS", '{"SHIPMATE_SHARED_ENVS": "dev-eu"}')
    monkeypatch.setenv("SHIPMATE_SHARED_ENVS", "dev-eu")
    unshared = {
        **_SHARED,
        "environments": {"dev-eu": {"identity": "dev"}},
    }
    assert env_config.resolve(unshared, "dev-eu", "plan", "") == {
        "cred": {},
        "tf_vars": {},
        "config_path": "plan",
        "env_binding": "dev-eu-plan",
    }


def test_shared_envs_names_the_entries_holding_split_false(monkeypatch):
    """The retired `SHIPMATE_SHARED_ENVS` is set both bare and in `SHIPMATE_GITHUB_VARS`, so a
    fallback beside the table changes the set. Mutations: `is False` -> `is True` in
    `shared_envs` -- `stg` replaces `dev`; test the key for falsiness or absence -- `prd`
    joins; union `SHIPMATE_SHARED_ENVS` from the parsed `SHIPMATE_GITHUB_VARS`, or from the
    process environment, into `shared_envs`' result -- `stg` joins."""
    monkeypatch.setenv("SHIPMATE_GITHUB_VARS", '{"SHIPMATE_SHARED_ENVS": "stg"}')
    monkeypatch.setenv("SHIPMATE_SHARED_ENVS", "stg")
    table = {
        "layout": "folder",
        "environments": {"dev": {"split": False}, "stg": {"split": True}, "prd": {}},
    }
    assert env_config.shared_envs(table) == {"dev"}


def test_exempt_envs_names_the_entries_holding_review_false():
    """Mutations: `is False` -> `is True` in `exempt_envs` -- `stg` replaces `dev`; read an
    absent `review` as exempt -- `prd` joins."""
    table = {
        "layout": "folder",
        "environments": {"dev": {"review": False}, "stg": {"review": True}, "prd": {}},
    }
    assert env_config.exempt_envs(table) == frozenset({"dev"})


def test_targeted_envs_names_the_entries_holding_apply_mode_targeted():
    """Mutation: `== "targeted"` -> `!= "bare"` in `mode_envs` -- the absent `prd` joins."""
    table = {
        "layout": "folder",
        "environments": {
            "dev": {"apply_mode": "targeted"},
            "stg": {"apply_mode": "bare"},
            "prd": {},
        },
    }
    assert env_config.mode_envs(table, "targeted") == ["dev"]


_FLAGGED = {
    "layout": "folder",
    "environments": {
        "held": {"apply_mode": "targeted", "review": True},
        "open": {"apply_mode": "bare", "review": False},
        "plain": {},
        "mixed": {"apply_mode": "targeted", "review": False},
    },
}


def test_the_flag_accessors_read_each_entry_against_its_default(capsys):
    """`apply_mode` defaults to `bare` and `review` to true, so `plain` is in neither set, and
    a table with no entries exempts and holds back nothing. Neither accessor prints.

    Mutations: read `review` as "absent means exempt" -- `plain` joins the exempt set;
    invert `exempt_envs` to `review is True` -- `held` replaces `open` and `mixed`; test
    `apply_mode` for presence rather than `targeted` -- `open` joins.
    """
    assert env_config.validate_structure(_FLAGGED) is _FLAGGED
    assert env_config.mode_envs(_FLAGGED, "targeted") == ["held", "mixed"]
    assert env_config.exempt_envs(_FLAGGED) == frozenset({"open", "mixed"})
    assert env_config.mode_envs({"layout": "folder"}, "targeted") == []
    assert env_config.exempt_envs({"layout": "folder"}) == frozenset()
    assert capsys.readouterr().out == ""


def test_the_flag_accessors_read_only_a_boolean_as_set():
    """On a table nothing validated, a quoted or cased value sets nothing: `"false"` leaves an
    entry split and under review, the protected direction, and `"Targeted"` leaves it on a
    bare apply exactly as `validate_structure` would otherwise have refused it.

    Mutations: `shared_envs` or `exempt_envs` tests its key for falsiness -- `zero` joins;
    either compares the lowercased string to `"false"` -- `quoted` joins; `mode_envs`
    compares casefolded -- `cased` joins.
    """
    table = {
        "environments": {
            "quoted": {"split": "false", "review": "false"},
            "zero": {"split": 0, "review": 0},
            "cased": {"apply_mode": "Targeted"},
        }
    }
    assert env_config.shared_envs(table) == set()
    assert env_config.exempt_envs(table) == frozenset()
    assert env_config.mode_envs(table, "targeted") == []


# --- no fallback to vars.* ------------------------------------------------------------


def test_an_environment_absent_from_the_table_resolves_no_credential(monkeypatch):
    """Once `layout` is set there is no fallback: the cell assumes no role.

    `workspace`, not `tf_vars` -- a matrix environment absent from a `tf_vars` table is refused
    by validation instead.

    Mutation: fall back to `AWS_ROLE_ARN`, a repository variable, which is branch-editable
    and is the whole reason the table is read from the default branch.
    """
    monkeypatch.setenv("AWS_ROLE_ARN", "arn:aws:iam::9817:role/loose")
    monkeypatch.setenv("AWS_REGION", "us-east-1")
    table = {"layout": "workspace", "environments": {"dev-eu": {}}}
    assert env_config.resolve(table, "prod-us", "plan", "") == {
        "cred": {},
        "tf_vars": {"TF_WORKSPACE": "prod-us"},
        "config_path": "plan",
        "env_binding": "prod-us-plan",
    }


# --- the environment's vars merge over the derivation ------------------------------


def _with_vars(variables):
    table = {
        "layout": "workspace",
        "environments": {"dev-eu": {"vars": variables}},
    }
    return env_config.resolve(table, "dev-eu", "plan", "")["tf_vars"]


def test_vars_overrides_the_derived_value():
    """Mutation: ignore `vars`, or merge it under the derivation instead of over it."""
    assert _with_vars({"TF_WORKSPACE": "shared-tenant"}) == {"TF_WORKSPACE": "shared-tenant"}


def test_vars_extends_the_derived_set():
    """Mutation: ignore `vars`. A merge-order mutation leaves this green and reds the
    override case, which is why the two are written separately."""
    assert _with_vars({"TF_VAR_team": "core"}) == {
        "TF_WORKSPACE": "dev-eu",
        "TF_VAR_team": "core",
    }


def test_vars_may_set_a_value_to_an_explicit_empty_string():
    """`plan-classify` excludes an empty `TF_VAR_*` from the fingerprint on both sides,
    so an explicit empty value stays consistent -- but only if it is emitted.

    Mutation: drop empty values while merging.
    """
    assert _with_vars({"TF_VAR_region": ""}) == {
        "TF_WORKSPACE": "dev-eu",
        "TF_VAR_region": "",
    }


# --- the two paths inject the same variables ------------------------------------------


def test_plan_and_apply_resolve_identical_tf_vars():
    """`plan-classify` hashes the process environment, so a variable that differs
    between the two paths fails every apply as "saved plan is stale".

    Mutation: merge the entry's `vars` on the plan path only -- the apply row empties.
    """
    table = {
        "layout": "tf_vars",
        "identities": {
            "dev": {
                "aws": {
                    "region": "eu-west-1",
                    "plan": "arn:aws:iam::9817:role/plan",
                    "apply": "arn:aws:iam::9817:role/apply",
                }
            }
        },
        "environments": {
            "dev-eu": {"identity": "dev", "vars": {"TF_VAR_env": "dev-eu", "TF_VAR_x": "y"}}
        },
    }
    expected = {"TF_VAR_env": "dev-eu", "TF_VAR_x": "y"}
    assert env_config.resolve(table, "dev-eu", "plan", "")["tf_vars"] == expected
    assert env_config.resolve(table, "dev-eu", "apply", "")["tf_vars"] == expected


# --- validation and resolution read one role ------------------------------------------

#: One identity per role shape, each named by one environment.
_SHAPES = {
    "layout": "folder",
    "identities": {
        "named": {
            "aws": {
                "region": "eu-west-1",
                "account": "111111111111",
                "plan": "ci-plan",
                "apply": "ci-apply",
            }
        },
        "keyed": {
            "aws": {
                "region": "eu-west-1",
                "account": {"core": "222222222222", "net": "333333333333"},
                "plan": "{workload}-plan",
                "apply": {"core": "core-apply", "net": "net-apply"},
            }
        },
        "full": {
            "aws": {
                "region": "eu-west-1",
                "plan": "arn:aws:iam::444444444444:role/full-plan",
                "apply": "arn:aws:iam::444444444444:role/full-apply",
            }
        },
        "shared": {
            "aws": {"region": "eu-west-1", "apply": "arn:aws:iam::555555555555:role/shared"}
        },
    },
    "environments": {
        "named": {"identity": "named"},
        "keyed": {"identity": "keyed", "workloads": ["net", "core"]},
        "full": {"identity": "full"},
        "sbx": {"identity": "shared", "split": False},
    },
}

#: (env, path, workload) -> (the role validation checks, the ARN the cell assumes),
#: hand-written. `None` is validation's every-cell workload, resolved here as untagged.
_SHAPE_ROLES = {
    ("named", "plan", None): ("ci-plan", "arn:aws:iam::111111111111:role/ci-plan"),
    ("named", "apply", None): ("ci-apply", "arn:aws:iam::111111111111:role/ci-apply"),
    ("keyed", "plan", "net"): ("net-plan", "arn:aws:iam::333333333333:role/net-plan"),
    ("keyed", "apply", "net"): ("net-apply", "arn:aws:iam::333333333333:role/net-apply"),
    ("keyed", "plan", "core"): ("core-plan", "arn:aws:iam::222222222222:role/core-plan"),
    ("keyed", "apply", "core"): ("core-apply", "arn:aws:iam::222222222222:role/core-apply"),
    ("full", "plan", None): (
        "arn:aws:iam::444444444444:role/full-plan",
        "arn:aws:iam::444444444444:role/full-plan",
    ),
    ("full", "apply", None): (
        "arn:aws:iam::444444444444:role/full-apply",
        "arn:aws:iam::444444444444:role/full-apply",
    ),
    ("sbx", "plan", None): (
        "arn:aws:iam::555555555555:role/shared",
        "arn:aws:iam::555555555555:role/shared",
    ),
    ("sbx", "apply", None): (
        "arn:aws:iam::555555555555:role/shared",
        "arn:aws:iam::555555555555:role/shared",
    ),
}


@pytest.mark.parametrize(("cell", "roles"), _SHAPE_ROLES.items(), ids=str)
def test_validation_and_resolution_read_the_same_role(cell, roles):
    """The role rule is written twice: `_listed_roles` is what validation judges, `resolve`
    what a cell assumes. Both read one validated table here, so a change to either side's
    reading of a path, a workload map or `{workload}` reds.

    Mutations: stop `_listed_roles` filling `{workload}`; have `_pick` read the map's first
    entry instead of the workload's; have `_role` drop the account and return the bare name.
    """
    env, path, workload = cell
    table = env_config.validate_structure(_SHAPES)
    entry = table["environments"][env]
    name = entry["identity"]
    consulted = "apply" if entry.get("split") is False else path
    identity = table["identities"][name]
    listed = env_config._listed_roles(env, name, identity, (consulted,), workload)
    resolved = env_config.resolve(table, env, path, workload or "")["cred"]["role"]
    assert (listed, resolved) == ({consulted: roles[0]}, roles[1])
