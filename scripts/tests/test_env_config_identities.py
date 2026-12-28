"""`env-config` refuses a malformed identity, or an environment naming one wrongly.

Credentials live in `identities.<name>`; an environment names one with `identity` and admits
workloads with `workloads`. Every refusal here is compared whole against a hand-written literal
over a minimal table, never by substring and never against a constant read from the script: an
operator reading a refusal in a run log has no other source.
"""

import pytest
from _loader import load_script

ec = load_script("env-config")

_ARN = "arn:aws:iam::111111111111:role/apply"
_ACCOUNT = "111111111111"
_REGION = "eu-west-1"


def _refusal(table):
    with pytest.raises(SystemExit) as exc:
        ec.validate_structure(table)
    return str(exc.value)


def _identity(aws, **environments):
    """A folder-layout table holding one identity `dev`, in eu-west-1, and the given entries."""
    aws = {"region": _REGION, **aws}
    return {"layout": "folder", "identities": {"dev": {"aws": aws}}, "environments": environments}


def _named(aws, **entry):
    """`_identity` with one entry `dev-eu` naming `dev`."""
    return _identity(aws, **{"dev-eu": {"identity": "dev", **entry}})


# --- an environment entry holds no credentials --------------------------------------------


def test_an_environment_aws_key_is_an_unknown_key():
    """Mutation: drop the unknown-key refusal from the entry key loop -- the table validates."""
    table = {
        "layout": "folder",
        "environments": {"dev-eu": {"aws": {"apply": _ARN}}},
    }
    assert _refusal(table) == (
        "::error::environment dev-eu: aws is not a key this engine implements. An environment "
        "holds vars, identity, workloads, split, needs, apply_mode, review."
    )


# --- an identity's own shape: M2 to M14 ------------------------------------------------------

_NOT_MAPPINGS = [
    ("dev", "::error::identities must be a mapping, got str."),
    ({"dev": "x"}, "::error::identities.dev must be a mapping, got str."),
    ({"dev": {"aws": "x"}}, "::error::identities.dev.aws must be a mapping, got str."),
]


@pytest.mark.parametrize(("identities", "message"), _NOT_MAPPINGS, ids=range(len(_NOT_MAPPINGS)))
def test_a_non_mapping_identity_level_is_one_message(identities, message):
    """The entry naming the identity gets no further message: a refused identity skips the
    role checks, and a non-mapping `identities` skips every entry's identity checks.

    Mutation: drop the `_mapping` guard on `identities` -- case 0 raises a raw `TypeError`
    instead of one `SystemExit`.
    """
    table = {
        "layout": "folder",
        "identities": identities,
        "environments": {"dev-eu": {"identity": "dev"}},
    }
    assert _refusal(table) == message


def test_an_identity_key_other_than_a_cloud_refuses():
    """Mutation: drop the identity key loop -- the table validates."""
    table = {
        "layout": "folder",
        "identities": {"dev": {"aws": {"region": _REGION, "apply": _ARN}, "region": "eu-west-1"}},
    }
    assert _refusal(table) == (
        "::error::identities.dev.region is not a key this engine implements. An identity holds one "
        "block, aws, gcp or azure."
    )


@pytest.mark.parametrize("key", ["role", "client_id"])
def test_an_aws_field_the_identity_does_not_hold_refuses(key):
    """Mutation: drop the unknown-field refusal -- every case validates."""
    assert _refusal(_identity({"apply": _ARN, key: "x"})) == (
        f"::error::identities.dev.aws.{key} is not a field this engine implements. An "
        "identity holds aws.region, aws.account, aws.plan and aws.apply."
    )


@pytest.mark.parametrize("aws", [{"account": _ACCOUNT}, {}], ids=["account-only", "empty"])
def test_an_identity_granting_no_credential_refuses(aws):
    """Mutation: drop the neither-plan-nor-apply check -- both cases validate."""
    assert _refusal(_identity(aws)) == (
        "::error::identities.dev sets neither aws.plan nor aws.apply, so it grants no "
        "credential. Set one, or remove the identity."
    )


@pytest.mark.parametrize("field", ["plan", "apply", "account"])
def test_a_field_that_is_neither_string_nor_map_refuses(field):
    """Mutation: drop the type refusal in the field check -- every case validates."""
    assert _refusal(_identity({"apply": _ARN, field: ["a"]})) == (
        f"::error::identities.dev.aws.{field} must be a string or a map keyed by workload, "
        "got list."
    )


@pytest.mark.parametrize(
    "aws",
    [{"apply": {}}, {"apply": _ARN, "plan": {}}, {"apply": _ARN, "account": {}}],
    ids=["apply", "plan", "account"],
)
def test_an_empty_map_at_a_field_refuses(aws):
    """An identity whose only role field is an empty map gets this line alone, not the
    grants-no-credential one beside it.

    Mutation: accept the empty map -- all three cases validate.
    """
    field = next(f for f, v in aws.items() if v == {})
    assert _refusal(_identity(aws)) == (
        f"::error::identities.dev.aws.{field} is empty. Give it a value, or remove the key."
    )


@pytest.mark.parametrize(
    ("value", "kind"),
    [
        ({"core": ["a"]}, "core must be a string, got list"),
        ({"workloads": {"net": _ARN}}, "workloads must be a string, got dict"),
    ],
)
def test_a_map_value_that_is_not_a_string_refuses(value, kind):
    """Mutation: drop the map-value type check -- the value raises raw."""
    assert _refusal(_identity({"apply": value})) == f"::error::identities.dev.aws.apply.{kind}."


@pytest.mark.parametrize("name", ["role", "region"])
def test_role_and_region_are_ordinary_workload_names(name):
    """Mutations, each run alone: put `role` back in the reserved names -- the `role` case
    refuses; put `region` back -- the `region` case refuses."""
    table = ec.validate_structure(_named({"apply": {name: _ARN}}, workloads=[name]))
    assert ec.resolve(table, "dev-eu", "apply", name)["cred"]["role"] == _ARN


_WORKLOAD_RULE = (
    "is not a workload name: lowercase letters, digits, '-' and '_', starting with a letter or "
    "digit, and not vars."
)
_NOT_WORKLOADS = ["vars", "Core", "a b", "-x"]


@pytest.mark.parametrize("name", _NOT_WORKLOADS)
def test_a_map_key_that_is_not_a_workload_name_refuses(name):
    """`vars` survives reference resolution only beside a second key.

    Mutation: drop the charset check on map keys -- every case validates.
    """
    table = _identity({"apply": {name: _ARN, "core": _ARN}})
    assert _refusal(table) == f"::error::identities.dev.aws.apply.{name} {_WORKLOAD_RULE}"


@pytest.mark.parametrize("name", _NOT_WORKLOADS)
def test_a_list_element_that_is_not_a_workload_name_refuses(name):
    """Mutation: drop the charset check on `workloads` elements -- every case validates."""
    table = _named({"apply": _ARN}, workloads=[name])
    assert _refusal(table) == (
        f"::error::environments.dev-eu.workloads entry {name!r} {_WORKLOAD_RULE}"
    )


def test_vars_as_a_list_element_refuses():
    """The literal case beside the parametrization, which a mistake in its own list could
    empty.

    Mutation: drop `vars` from the reserved names -- this validates.
    """
    table = _named({"apply": _ARN}, workloads=["core", "vars"])
    assert _refusal(table) == (
        "::error::environments.dev-eu.workloads entry 'vars' is not a workload name: lowercase "
        "letters, digits, '-' and '_', starting with a letter or digit, and not vars."
    )


@pytest.mark.parametrize(
    ("aws", "where"),
    [({"plan": ""}, "aws.plan"), ({"apply": {"core": ""}}, "aws.apply.core")],
    ids=["field", "map-value"],
)
def test_an_empty_string_refuses(aws, where):
    """Mutation: drop the empty check -- both cases validate."""
    assert _refusal(_identity(aws)) == (
        f"::error::identities.dev.{where} is empty. Give it a value, or remove the key."
    )


@pytest.mark.parametrize(
    ("account", "where"),
    [
        ("1234", "aws.account"),
        ("11111111111a", "aws.account"),
        ({"core": "12"}, "aws.account.core"),
    ],
    ids=["short", "letter", "map-value"],
)
def test_an_account_that_is_not_twelve_digits_refuses(account, where):
    """Mutation: drop the account check -- every case validates."""
    assert _refusal(_identity({"apply": _ARN, "account": account})) == (
        f"::error::identities.dev.{where} is not a 12-digit AWS account id."
    )


_LEADING_ZERO = """\
layout: folder
identities:
  dev:
    aws:
      region: eu-west-1
      account: 012345670123
      apply: shipmate-apply
environments:
  dev-eu:
    identity: dev
"""


def test_an_account_written_bare_keeps_its_leading_zero():
    """Every digit is octal, so a YAML 1.1 loader reads it as the integer 1402433619. Mutation:
    base the config loader on `SafeLoader` -- the account refuses as not 12 digits."""
    table = ec.validate_structure(ec.parse_table(_LEADING_ZERO, {}))
    assert ec.resolve(table, "dev-eu", "apply", "")["cred"]["role"] == (
        "arn:aws:iam::012345670123:role/shipmate-apply"
    )


@pytest.mark.parametrize(
    ("aws", "where"),
    [
        ({"plan": "shipmate-{env}"}, "aws.plan"),
        ({"apply": {"core": "role}"}}, "aws.apply.core"),
        ({"apply": "{workload}-{workload"}, "aws.apply"),
    ],
    ids=["placeholder", "closing", "unclosed"],
)
def test_a_brace_outside_the_placeholder_refuses(aws, where):
    """Mutation: drop the brace check -- every case validates."""
    assert _refusal(_identity(aws)) == (
        f"::error::identities.dev.{where} holds a brace outside {{workload}}, the only placeholder."
    )


# --- how an environment names an identity: M15 to M20 -------------------------------------


@pytest.mark.parametrize(
    ("identities", "identity", "names"),
    [
        ({"dev": {"aws": {"region": _REGION, "apply": _ARN}}}, "prod", "dev"),
        ({}, "dev", "none"),
        (
            {
                "b": {"aws": {"region": _REGION, "apply": _ARN}},
                "a": {"aws": {"region": _REGION, "apply": _ARN}},
            },
            7,
            "a, b",
        ),
    ],
    ids=["unknown", "none-declared", "not-a-string"],
)
def test_an_identity_that_names_nothing_refuses(identities, identity, names):
    """Mutation: drop the unknown-identity check -- all three cases validate."""
    table = {
        "layout": "folder",
        "identities": identities,
        "environments": {"dev-eu": {"identity": identity}},
    }
    assert _refusal(table) == (
        "::error::environment dev-eu: identity names no entry under identities; the file "
        f"declares {names}."
    )


# --- the credentials region, aws.region ----------------------------------------------------


def test_an_identity_without_a_region_refuses():
    """Mutation: drop the absent-key refusal from `_check_region` -- the table validates."""
    table = {"layout": "folder", "identities": {"dev": {"aws": {"apply": _ARN}}}}
    assert _refusal(table) == (
        "::error::identities.dev sets no aws.region, and the credentials step requires one. Set "
        "aws.region to the region the identity's roles authenticate in."
    )


@pytest.mark.parametrize(
    ("region", "kind"), [({"core": "eu-west-1"}, "dict"), (["eu-west-1"], "list")]
)
def test_a_region_that_is_not_a_string_refuses(region, kind):
    """Mutation: check `aws.region` through `_check_field` -- the map case validates as a
    region for workload `core`."""
    assert _refusal(_identity({"apply": _ARN, "region": region})) == (
        f"::error::identities.dev.aws.region must be a string, got {kind}."
    )


def test_an_empty_region_refuses():
    """Mutation: drop the empty check from `_check_region` -- the table validates."""
    assert _refusal(_identity({"apply": _ARN, "region": ""})) == (
        "::error::identities.dev.aws.region is empty. Set it to the region the identity's roles "
        "authenticate in."
    )


def test_a_region_holding_a_brace_refuses():
    """Mutation: drop the brace check from `_check_region` -- the table validates."""
    assert _refusal(_identity({"apply": _ARN, "region": "{workload}"})) == (
        "::error::identities.dev.aws.region holds a brace; a region takes no placeholder."
    )


_REFERENCED_REGION = """\
layout: folder
identities:
  dev:
    aws:
      region: {vars: DEV_REGION}
      apply: arn:aws:iam::111111111111:role/apply
environments:
  dev-eu:
    identity: dev
"""


def test_a_region_reference_resolves_to_the_credentials_region():
    """Mutation: take `cred.region` from the entry -- `KeyError`."""
    table = ec.validate_structure(ec.parse_table(_REFERENCED_REGION, {"DEV_REGION": "us-east-2"}))
    assert ec.resolve(table, "dev-eu", "apply", "")["cred"]["region"] == "us-east-2"


@pytest.mark.parametrize(
    ("variables", "tail"),
    [({}, "which is not set. A reference reads"), ({"DEV_REGION": ""}, "")],
    ids=["unset", "empty"],
)
def test_a_region_reference_to_no_value_refuses(variables, tail):
    """`_lookup` refuses both before `_check_region` reads the value.

    Mutation: let `_lookup` return an empty value -- the `empty` case parses.
    """
    with pytest.raises(SystemExit) as exc:
        ec.parse_table(_REFERENCED_REGION, variables)
    where = (
        "::error::.github/shipmate-config.yml identities.dev.aws.region references GitHub "
        "variable DEV_REGION, "
    )
    assert str(exc.value) == where + (
        "which is not set. A reference reads repository and organization variables; the "
        "variables of a cell's <env>-plan, <env>-apply or shared <env> Environment are never "
        "read."
        if tail
        else "which is set to an empty value."
    )


def test_an_entry_naming_an_identity_needs_no_region_of_its_own():
    """Mutation: restore the entry-region requirement in `_check_identity_use` -- refuses."""
    table = _named({"apply": _ARN})
    assert ec.validate_structure(table) is table


def test_workloads_without_an_identity_refuses():
    """Mutation: drop the check -- the list validates and admits nothing."""
    table = {"layout": "folder", "environments": {"dev-eu": {"workloads": ["core"]}}}
    assert _refusal(table) == (
        "::error::environment dev-eu: workloads admits workloads to an identity, and the "
        "environment names none. Name an identity, or remove workloads; without one a workload "
        "tag is inert."
    )


@pytest.mark.parametrize(
    "workloads", [[], "core", [1], ["core", "core"]], ids=["empty", "string", "int", "duplicate"]
)
def test_a_workloads_value_that_is_not_a_list_of_distinct_names_refuses(workloads):
    """Mutations: accept an empty list -- the `empty` case validates; drop the duplicate test
    -- the `duplicate` case validates."""
    assert _refusal(_named({"apply": _ARN}, workloads=workloads)) == (
        "::error::environments.dev-eu.workloads must be a non-empty list of distinct "
        "workload-name strings."
    )


@pytest.mark.parametrize(
    "aws",
    [
        {"apply": "shipmate-{workload}", "account": _ACCOUNT},
        {"apply": {"core": _ARN}},
        {"apply": "shipmate-apply", "account": {"core": _ACCOUNT}},
    ],
    ids=["placeholder", "role-map", "account-map"],
)
def test_a_varying_identity_needs_a_workloads_list(aws):
    """Mutations: drop the check -- every case validates; test only for `{workload}` when
    deciding whether an identity varies -- the two map cases refuse naming workload `None`
    instead: `role-map` as missing from `aws.apply`, `account-map` as missing from
    `aws.account`."""
    assert _refusal(_named(aws)) == (
        "::error::environment dev-eu names identity dev, whose roles vary by workload, and "
        "lists no workloads. List the workloads it admits: workloads: […]."
    )


def test_a_shared_environment_naming_an_identity_with_a_plan_role_refuses():
    """Every plan cell would otherwise assume the apply role while the file reads as a
    read-only plan role.

    Mutations: drop the check; test `entry.get("split") is True` in `_check_named_identity`
    -- no refusal.
    """
    assert _refusal(_named({"plan": _ARN, "apply": _ARN}, split=False)) == (
        "::error::environment dev-eu is shared between the plan and apply paths, so identity "
        "dev's aws.plan cannot apply to it: a shared environment uses aws.apply on both paths. "
        "Name an identity without aws.plan, or remove split: false."
    )


def test_a_shared_environment_naming_an_apply_only_identity_validates():
    """Mutation: refuse every identity in a shared environment."""
    table = _named({"apply": _ARN}, split=False)
    assert ec.validate_structure(table) is table


# --- the role checks: M21 to M24 ----------------------------------------------------------


def test_a_listed_workload_missing_from_a_role_map_refuses():
    """Mutation: drop the map-key check -- the lookup of `net` raises a raw `KeyError`."""
    table = _named({"apply": {"core": _ARN}}, workloads=["core", "net"])
    assert _refusal(table) == (
        "::error::environment dev-eu lists workload net, and identities.dev.aws.apply has no net "
        "entry. Add it, or remove net from workloads."
    )


def test_a_listed_workload_missing_from_the_account_map_refuses():
    """Mutation: require no account for a role name -- this validates."""
    aws = {"plan": "shipmate-plan", "apply": "shipmate-apply", "account": {"core": _ACCOUNT}}
    assert _refusal(_named(aws, workloads=["core", "net"])) == (
        "::error::environment dev-eu lists workload net, and identities.dev.aws.account has no "
        "net entry. Add it, or remove net from workloads."
    )


@pytest.mark.parametrize(
    ("aws", "workloads", "cell"),
    [
        ({"plan": "shipmate-plan", "apply": _ARN, "account": _ACCOUNT}, None, "every cell"),
        ({"plan": {"core": "p"}, "apply": {"core": _ARN}}, ["core"], "workload core"),
    ],
    ids=["every-cell", "listed"],
)
def test_a_role_name_on_one_path_and_an_arn_on_the_other_refuses(aws, workloads, cell):
    """Mutation: drop the mixed-kind check -- both cases validate; in the every-cell case
    `resolve` then hands the plan path a name-derived ARN beside the apply path's full ARN."""
    entry = {} if workloads is None else {"workloads": workloads}
    assert _refusal(_named(aws, **entry)) == (
        f"::error::environment dev-eu: identities.dev gives {cell} a role name on one path and "
        "a full ARN on the other. Write both as ARNs."
    )


@pytest.mark.parametrize(
    ("aws", "workloads", "cell"),
    [
        ({"plan": "shipmate-plan"}, None, "every cell"),
        ({"plan": "shipmate-plan-{workload}"}, ["core"], "workload core"),
    ],
    ids=["every-cell", "listed"],
)
def test_a_role_name_without_an_account_refuses(aws, workloads, cell):
    """Mutation: drop the no-account check -- both cases validate and resolve no role."""
    entry = {} if workloads is None else {"workloads": workloads}
    assert _refusal(_named(aws, **entry)) == (
        f"::error::environment dev-eu: identities.dev.aws.plan is a role name for {cell}, and "
        "no account is set for it. Set identities.dev.aws.account, or write the role as a full "
        "ARN."
    )


@pytest.mark.parametrize(
    ("aws", "workloads", "cell", "gives"),
    [
        ({"apply": _ARN, "account": _ACCOUNT}, None, "every cell", "every cell"),
        (
            {"apply": {"core": _ARN}, "account": {"core": _ACCOUNT}},
            ["core"],
            "workload core",
            "core",
        ),
    ],
    ids=["every-cell", "listed"],
)
def test_an_arn_beside_an_account_refuses(aws, workloads, cell, gives):
    """Mutation: drop the ARN-and-account check -- both cases validate."""
    entry = {} if workloads is None else {"workloads": workloads}
    assert _refusal(_named(aws, **entry)) == (
        f"::error::environment dev-eu: identities.dev.aws.apply is a full ARN for {cell}, and "
        f"identities.dev.aws.account also gives {gives} an account. An ARN carries its own; "
        "remove the account, or write the role as a name."
    )


def test_each_workload_stops_at_its_first_refusal_and_the_rest_go_on():
    """`core` is a name with no account; `net` is missing from the map, which is checked
    first, so its no-account line never appears. The second environment is checked too.

    Mutation: gather once per environment instead of once per workload -- the `net` line
    disappears.
    """
    table = _identity(
        {"plan": {"core": "shipmate-plan"}},
        **{
            "dev-eu": {"identity": "dev", "workloads": ["core", "net"]},
            "dev-us": {"identity": "dev", "workloads": ["core"]},
        },
    )
    no_account = (
        "identities.dev.aws.plan is a role name for workload core, and no account is set for "
        "it. Set identities.dev.aws.account, or write the role as a full ARN."
    )
    assert _refusal(table) == (
        f"::error::environment dev-eu: {no_account}\n"
        "::error::environment dev-eu lists workload net, and identities.dev.aws.plan has no net "
        "entry. Add it, or remove net from workloads.\n"
        f"::error::environment dev-us: {no_account}"
    )


# --- one refusal names every error ---------------------------------------------------------


def test_errors_across_identities_and_environments_refuse_as_one():
    """Two errors in one identity, one in another, and one in each of two environments, in
    check order: identities by name, then entries by name.

    Mutations: stop the identity checks at the first error -- the account and `b` lines
    disappear; check the entries before the identities -- the environment lines move first.
    """
    table = {
        "layout": "folder",
        "identities": {
            "b": {"aws": {"region": _REGION, "apply": "x-{env}"}},
            "a": {"aws": {"region": _REGION, "apply": _ARN, "account": "12"}, "region": _REGION},
        },
        "environments": {
            "prod": {"workloads": ["core"]},
            "dev": {"identity": "c"},
        },
    }
    assert _refusal(table) == (
        "::error::identities.a.region is not a key this engine implements. An identity holds one "
        "block, aws, gcp or azure.\n"
        "::error::identities.a.aws.account is not a 12-digit AWS account id.\n"
        "::error::identities.b.aws.apply holds a brace outside {workload}, the only "
        "placeholder.\n"
        "::error::environment dev: identity names no entry under identities; the file "
        "declares a, b.\n"
        "::error::environment prod: workloads admits workloads to an identity, and the "
        "environment names none. Name an identity, or remove workloads; without one a workload "
        "tag is inert."
    )


def test_an_environment_naming_a_refused_identity_skips_its_role_checks():
    """The identity's own line is the only one: its name-without-account would otherwise
    appear a second time from the environment.

    Mutation: run the role checks for every named identity, refused or not.
    """
    table = _named({"plan": "shipmate-plan", "role": "x"})
    assert _refusal(table) == (
        "::error::identities.dev.aws.role is not a field this engine implements. An "
        "identity holds aws.region, aws.account, aws.plan and aws.apply."
    )


# --- references resolve before the checks -------------------------------------------------

_REFERENCED_ROLE = """\
layout: folder

identities:
  dev:
    aws:
      region: eu-west-1
      apply: {vars: DEV_APPLY_ROLE}

environments:
  dev-eu:
    identity: dev
"""


def test_a_variable_holding_a_full_arn_needs_no_account():
    """Mutation: validate the raw `load_config` result -- `{vars: ...}` then refuses as a map
    keyed `vars`."""
    table = ec.parse_table(_REFERENCED_ROLE, {"DEV_APPLY_ROLE": _ARN})
    assert ec.validate_structure(table) is table


def test_a_variable_holding_a_role_name_needs_an_account():
    """Mutation: as above -- the line names the `vars` key instead."""
    table = ec.parse_table(_REFERENCED_ROLE, {"DEV_APPLY_ROLE": "shipmate-apply"})
    assert _refusal(table) == (
        "::error::environment dev-eu: identities.dev.aws.apply is a role name for every cell, "
        "and no account is set for it. Set identities.dev.aws.account, or write the role as a "
        "full ARN."
    )


def test_a_variable_holding_the_placeholder_fills_it():
    """The variable's value decides that the identity varies, so the entry lists workloads.

    Mutation: as above.
    """
    text = (
        _REFERENCED_ROLE.replace("    aws:\n", f"    aws:\n      account: {_ACCOUNT}\n")
        + "    workloads: [core]\n"
    )
    table = ec.validate_structure(ec.parse_table(text, {"DEV_APPLY_ROLE": "x-{workload}"}))
    assert ec.resolve(table, "dev-eu", "apply", "core")["cred"]["role"] == (
        "arn:aws:iam::111111111111:role/x-core"
    )


# --- tables that validate --------------------------------------------------------------------

#: One identity, two environments, the account map holding every workload of either.
_STAGE = """\
layout: tf_vars

identities:
  dev:
    aws:
      region: eu-central-1
      account:
        core: 111111111111
        network: 222222222222
        product: 333333333333
      plan: a18n-tofu-plan
      apply: a18n-tofu-deploy

environments:
  dev-eu:
    identity: dev
    workloads: [core, network, product]
  dev-us:
    identity: dev
    workloads: [network, product]
    needs: [dev-eu]
"""


@pytest.mark.parametrize(
    ("path", "workload", "role"),
    [
        ("plan", "network", "arn:aws:iam::222222222222:role/a18n-tofu-plan"),
        ("apply", "product", "arn:aws:iam::333333333333:role/a18n-tofu-deploy"),
        ("apply", "core", ""),
    ],
)
def test_one_identity_serves_two_environments_each_with_its_own_list(path, workload, role):
    """`dev-us` does not list `core`, which the map still holds for `dev-eu`.

    Mutations: look the account up by environment instead of workload in the account check --
    the table refuses; take the account from the wrong workload in `_role` -- the roles swap.
    """
    table = ec.validate_structure(ec.parse_table(_STAGE, {}))
    assert ec.resolve(table, "dev-us", path, workload)["cred"].get("role", "") == role


def test_a_non_varying_identity_with_a_list_credentials_an_untagged_cell():
    """Mutation: treat an empty tag as off the list in `resolve` -- the role empties."""
    table = ec.validate_structure(_named({"apply": _ARN}, workloads=["net"]))
    assert ec.resolve(table, "dev-eu", "apply", "")["cred"]["role"] == _ARN


def test_an_account_map_need_not_cover_an_arn_workload():
    """`network` names its role by ARN, so it has no account entry and needs none.

    Mutation: require an account entry for every listed workload -- this refuses.
    """
    aws = {
        "account": {"core": _ACCOUNT},
        "apply": {"core": "shipmate-apply", "network": "arn:aws:iam::222222222222:role/net"},
    }
    table = _named(aws, workloads=["core", "network"])
    assert ec.validate_structure(table) is table


# --- one cloud per identity, and the gcp and azure blocks ---------------------------------------

_POOL = "projects/123456789/locations/global/workloadIdentityPools/"
_PROVIDER = _POOL + "github-pool/providers/github-oidc"
_PLAN_SA = "shipmate-plan@acme-infra.iam.gserviceaccount.com"
_APPLY_SA = "shipmate-apply@acme-infra.iam.gserviceaccount.com"


def _google(gcp, **entry):
    """A table holding one Google identity `dev`, with `_PROVIDER`, and `dev-eu` naming it."""
    return {
        "layout": "folder",
        "identities": {"dev": {"gcp": {"provider": _PROVIDER, **gcp}}},
        "environments": {"dev-eu": {"identity": "dev", **entry}},
    }


_TENANT = "11111111-1111-1111-1111-111111111111"
_SUBSCRIPTION = "22222222-2222-2222-2222-222222222222"
_PLAN_CLIENT = "33333333-3333-3333-3333-333333333333"
_APPLY_CLIENT = "44444444-4444-4444-4444-444444444444"


def _azure(azure, **entry):
    """A table holding one Azure identity `dev`, with `_TENANT` and `_SUBSCRIPTION`, and `dev-eu`
    naming it."""
    block = {"tenant": _TENANT, "subscription": _SUBSCRIPTION, **azure}
    return {
        "layout": "folder",
        "identities": {"dev": {"azure": block}},
        "environments": {"dev-eu": {"identity": "dev", **entry}},
    }


def _azure_cred(client, subscription=_SUBSCRIPTION):
    return {"client_id": client, "subscription_id": subscription, "tenant_id": _TENANT}


def test_a_google_only_table_resolves_each_path_to_its_service_account():
    """Mutations: resolve the AWS shape for a Google identity; run the account rule on it."""
    table = _google({"plan": _PLAN_SA, "apply": _APPLY_SA})
    assert ec.validate_structure(table) is table
    assert [ec.resolve(table, "dev-eu", path, "")["cred"] for path in ("plan", "apply")] == [
        {"provider": _PROVIDER, "service_account": _PLAN_SA},
        {"provider": _PROVIDER, "service_account": _APPLY_SA},
    ]


_BLOCKS = {
    "aws": {"region": _REGION, "apply": _ARN},
    "gcp": {"provider": _PROVIDER, "apply": _APPLY_SA},
    "azure": {"tenant": _TENANT, "subscription": _SUBSCRIPTION, "apply": _APPLY_CLIENT},
}


@pytest.mark.parametrize(
    ("clouds", "held"),
    [
        (("gcp", "aws"), "aws and gcp"),
        (("azure", "aws"), "aws and azure"),
        (("azure", "gcp"), "gcp and azure"),
        (("azure", "gcp", "aws"), "aws, gcp and azure"),
    ],
    ids=["aws-gcp", "aws-azure", "gcp-azure", "all"],
)
def test_an_identity_holding_more_than_one_cloud_refuses(clouds, held):
    """Mutation: check the first block instead of refusing two -- every case validates."""
    table = {"layout": "folder", "identities": {"dev": {c: _BLOCKS[c] for c in clouds}}}
    assert _refusal(table) == (
        f"::error::identities.dev holds {held}, and an identity holds exactly one. Write an "
        "identity for each; an environment names one of them."
    )


def test_an_identity_holding_no_cloud_refuses():
    """Mutation: drop the no-block refusal -- the table validates and `resolve` raises raw."""
    table = {**_google({}), "identities": {"dev": {}}}
    assert _refusal(table) == (
        "::error::identities.dev holds no aws, gcp or azure block, so it grants no credential. "
        "Add one, or remove the identity."
    )


@pytest.mark.parametrize("key", ["account", "region", "project"])
def test_a_gcp_field_the_identity_does_not_hold_refuses(key):
    """`account` and `region` are fields of `aws` alone. Mutation: read `_BLOCK_FIELDS["aws"]` for
    either block."""
    assert _refusal(_google({"apply": _APPLY_SA, key: "x"})) == (
        f"::error::identities.dev.gcp.{key} is not a field this engine implements. An identity "
        "holds gcp.provider, gcp.plan and gcp.apply."
    )


def test_a_gcp_identity_granting_no_credential_refuses():
    """Mutation: drop the neither-plan-nor-apply check."""
    assert _refusal(_google({})) == (
        "::error::identities.dev sets neither gcp.plan nor gcp.apply, so it grants no credential. "
        "Set one, or remove the identity."
    )


def test_a_gcp_block_that_is_not_a_mapping_refuses():
    """Mutation: drop the `_mapping` guard in `_check_block`."""
    table = {**_google({}), "identities": {"dev": {"gcp": "x"}}}
    assert _refusal(table) == "::error::identities.dev.gcp must be a mapping, got str."


def test_a_gcp_identity_without_a_provider_refuses():
    """Mutation: drop the absent-key refusal from `_check_provider`."""
    table = _google({"apply": _APPLY_SA})
    del table["identities"]["dev"]["gcp"]["provider"]
    assert _refusal(table) == (
        "::error::identities.dev sets no gcp.provider, and the credentials step requires one. Set "
        "gcp.provider to the full name of the workload identity pool provider."
    )


def test_a_provider_that_is_not_a_string_refuses():
    """Mutation: check `gcp.provider` through `_check_field`, which takes a workload map."""
    assert _refusal(_google({"apply": _APPLY_SA, "provider": {"core": _PROVIDER}})) == (
        "::error::identities.dev.gcp.provider must be a string, got dict."
    )


@pytest.mark.parametrize(
    "provider",
    [
        "",
        f"//iam.googleapis.com/{_PROVIDER}",
        f"{_PROVIDER}/x",
        f"{_PROVIDER}\n",
        _POOL + "gcp-test/providers/github-oidc",
        _POOL + "github-pool/providers/gcp-test",
        _POOL + "abc/providers/github-oidc",
        _POOL + "github-pool/providers/" + "a" * 33,
        _POOL + "Github-pool/providers/github-oidc",
        _POOL + "{workload}/providers/github-oidc",
        _PROVIDER.replace("123456789", "acme-infra"),
        _PROVIDER.replace("global", "europe-north1"),
        _POOL + "github-pool",
    ],
)
def test_a_provider_that_is_not_a_full_provider_name_refuses(provider):
    """The refusal quotes no value: a variable may hold it.

    Mutations: match with `search` or `match` instead of `fullmatch`; drop either `(?!gcp-)`; quote
    the value."""
    assert _refusal(_google({"apply": _APPLY_SA, "provider": provider})) == (
        "::error::identities.dev.gcp.provider is not the full name of a workload identity pool "
        "provider. Write projects/<project number>/locations/global/workloadIdentityPools/<pool>/"
        "providers/<provider>, each id 4 to 32 lowercase letters, digits or '-' and not starting "
        "with gcp-."
    )


@pytest.mark.parametrize(
    ("gcp", "tail"),
    [
        ({"plan": ["a"]}, "gcp.plan must be a string or a map keyed by workload, got list."),
        ({"plan": ""}, "gcp.plan is empty. Give it a value, or remove the key."),
        ({"plan": {}}, "gcp.plan is empty. Give it a value, or remove the key."),
        ({"plan": {"a": ""}}, "gcp.plan.a is empty. Give it a value, or remove the key."),
        ({"plan": {"a": ["b"]}}, "gcp.plan.a must be a string, got list."),
        ({"plan": {"A": _PLAN_SA}}, f"gcp.plan.A {_WORKLOAD_RULE}"),
        (
            {"plan": "{env}@acme-infra.iam.gserviceaccount.com"},
            "gcp.plan holds a brace outside {workload}, the only placeholder.",
        ),
    ],
    ids=["list", "empty", "empty-map", "empty-value", "map-value", "map-key", "brace"],
)
def test_a_malformed_gcp_field_names_the_gcp_block(gcp, tail):
    """Mutation: write `aws` in one of the field messages `_check_block`'s callees raise."""
    assert _refusal(_google(gcp)) == f"::error::identities.dev.{tail}"


def _not_an_address(path, cell):
    return (
        f"::error::environment dev-eu: identities.dev.gcp.{path} gives {cell} no valid service "
        "account address. Write <id>@<project>.iam.gserviceaccount.com, with an id of 6 to 30 "
        "lowercase letters, digits or '-' that starts with a letter and does not end with '-'."
    )


@pytest.mark.parametrize(
    "address",
    [
        "sa_x@acme-infra.iam.gserviceaccount.com",
        "short@acme-infra.iam.gserviceaccount.com",
        "a" * 31 + "@acme-infra.iam.gserviceaccount.com",
        "9shipmate@acme-infra.iam.gserviceaccount.com",
        "shipmate-@acme-infra.iam.gserviceaccount.com",
        "shipmate@short.iam.gserviceaccount.com",
        "shipmate@acme-infra." + "a" * 64 + ".iam.gserviceaccount.com",
        "shipmate@acme-infra.-example.com.iam.gserviceaccount.com",
        "shipmate@acme-infra.example-.com.iam.gserviceaccount.com",
        "shipmate@acme-infra..iam.gserviceaccount.com",
        "123-compute@developer.gserviceaccount.com",
        "kp@example.com",
        f"serviceAccount:{_APPLY_SA}",
        f"{_APPLY_SA}\n",
        f"{_APPLY_SA}.example.com",
        _ARN,
    ],
)
def test_an_address_that_is_not_a_service_accounts_refuses(address):
    """The refusal quotes no value: a variable may hold it.

    Mutations: match with `search` or `match` instead of `fullmatch`; quote the value."""
    assert _refusal(_google({"apply": address})) == _not_an_address("apply", "every cell")


def test_a_plan_address_is_checked_beside_a_valid_apply_address():
    """Mutation: check only the last path's address."""
    table = _google({"plan": "short@acme-infra.iam.gserviceaccount.com", "apply": _APPLY_SA})
    assert _refusal(table) == _not_an_address("plan", "every cell")


@pytest.mark.parametrize(
    "address",
    [
        "abcdef@acme-infra.iam.gserviceaccount.com",
        "a" * 30 + "@acme-infra.iam.gserviceaccount.com",
        "shipmate@acme-infra.example.com.iam.gserviceaccount.com",
        "shipmate@acme-infra." + "a" * 63 + ".com.iam.gserviceaccount.com",
    ],
)
def test_every_length_and_a_domain_scoped_project_validate(address):
    """Mutation: drop the domain labels from `_SERVICE_ACCOUNT`."""
    table = _google({"apply": address})
    assert ec.validate_structure(table) is table


@pytest.mark.parametrize(
    ("workloads", "refused"),
    [
        (["net-edge", "net_edge"], ["net_edge"]),
        (["net_edge", "core", "x" * 30], ["net_edge", "x" * 30]),
    ],
)
def test_an_address_is_checked_with_each_listed_workload_filled_in(workloads, refused):
    """The template alone never matches, so it is no evidence either way.

    Mutations: check the address before filling `{workload}`; check the first listed workload
    only."""
    template = "ship-{workload}@acme-infra.iam.gserviceaccount.com"
    table = _google({"plan": _PLAN_SA, "apply": template}, workloads=workloads)
    assert _refusal(table) == "\n".join(
        _not_an_address("apply", f"workload {workload}") for workload in refused
    )


def test_a_varying_google_identity_resolves_each_listed_workload_alone():
    """An untagged cell gets no credential.

    Mutation: fill `{workload}` from a tag the entry does not list."""
    table = _google(
        {
            "plan": "ship-{workload}@acme-infra.iam.gserviceaccount.com",
            "apply": {"core": _APPLY_SA},
        },
        workloads=["core"],
    )
    ec.validate_structure(table)
    assert [
        ec.resolve(table, "dev-eu", path, workload)["cred"]
        for path, workload in (("plan", "core"), ("apply", "core"), ("plan", ""))
    ] == [
        {
            "provider": _PROVIDER,
            "service_account": "ship-core@acme-infra.iam.gserviceaccount.com",
        },
        {"provider": _PROVIDER, "service_account": _APPLY_SA},
        {},
    ]


def test_a_varying_google_identity_needs_a_workloads_list():
    """Mutation: say `roles` for every cloud."""
    assert _refusal(_google({"apply": {"core": _APPLY_SA}})) == (
        "::error::environment dev-eu names identity dev, whose service accounts vary by workload, "
        "and lists no workloads. List the workloads it admits: workloads: […]."
    )


def test_a_listed_workload_missing_from_a_service_account_map_refuses():
    """Mutation: name `aws.<field>` in `_missing_entry` for every cloud."""
    table = _google({"apply": {"core": _APPLY_SA}}, workloads=["core", "net"])
    assert _refusal(table) == (
        "::error::environment dev-eu lists workload net, and identities.dev.gcp.apply has no net "
        "entry. Add it, or remove net from workloads."
    )


def test_a_shared_environment_naming_a_gcp_plan_account_refuses():
    """Mutation: refuse a shared environment's `plan` for `aws` alone."""
    assert _refusal(_google({"plan": _PLAN_SA, "apply": _APPLY_SA}, split=False)) == (
        "::error::environment dev-eu is shared between the plan and apply paths, so identity "
        "dev's gcp.plan cannot apply to it: a shared environment uses gcp.apply on both paths. "
        "Name an identity without gcp.plan, or remove split: false."
    )


def test_an_apply_only_google_identity_serves_both_paths_of_a_shared_environment_alone():
    """Mutation: resolve the requested instead of the consulted path for a shared environment --
    its plan cell gets no credential."""
    shared = ec.validate_structure(_google({"apply": _APPLY_SA}, split=False))
    split = ec.validate_structure(_google({"apply": _APPLY_SA}))
    account = {"provider": _PROVIDER, "service_account": _APPLY_SA}
    assert [
        ec.resolve(table, "dev-eu", path, "")["cred"]
        for table in (shared, split)
        for path in ("plan", "apply")
    ] == [account, account, {}, account]


_REFERENCED_GOOGLE = """\
layout: folder
identities:
  dev:
    gcp:
      provider: {vars: GCP_PROVIDER}
      apply: {vars: GCP_APPLY}
environments:
  dev-eu:
    identity: dev
"""


def test_a_provider_and_an_address_may_come_from_variables():
    """The checks read the resolved values, and quote neither.

    Mutation: validate the raw `load_config` result."""
    variables = {"GCP_PROVIDER": _PROVIDER, "GCP_APPLY": _APPLY_SA}
    table = ec.validate_structure(ec.parse_table(_REFERENCED_GOOGLE, variables))
    assert ec.resolve(table, "dev-eu", "apply", "")["cred"] == {
        "provider": _PROVIDER,
        "service_account": _APPLY_SA,
    }
    bad = ec.parse_table(_REFERENCED_GOOGLE, {**variables, "GCP_APPLY": "s3cr3t"})
    assert _refusal(bad) == _not_an_address("apply", "every cell")


def test_resolved_roles_returns_the_service_account_in_the_roles_place():
    """Mutation: read the account of an AWS role for a Google identity in `_role` -- both empty."""
    table = ec.validate_structure(_google({"plan": _PLAN_SA, "apply": _APPLY_SA}))
    assert ec.resolved_roles(table) == [
        ("dev-eu", "plan", "", _PLAN_SA),
        ("dev-eu", "apply", "", _APPLY_SA),
    ]


def test_an_azure_identity_resolves_each_path_to_its_client():
    """Mutation: resolve Google's shape for an Azure identity."""
    table = _azure({"plan": _PLAN_CLIENT, "apply": _APPLY_CLIENT})
    assert ec.validate_structure(table) is table
    assert [ec.resolve(table, "dev-eu", path, "")["cred"] for path in ("plan", "apply")] == [
        _azure_cred(_PLAN_CLIENT),
        _azure_cred(_APPLY_CLIENT),
    ]


@pytest.mark.parametrize("letters", ["ABC", "def"], ids=["uppercase", "lowercase"])
def test_azure_ids_in_either_case_are_passed_on_as_written(letters):
    """Mutations: admit the letters of one case alone; change the id's case in `resolve`."""
    tenant, subscription, client = (f"{c * 8}-1111-1111-1111-{c * 12}" for c in letters)
    table = _azure({"tenant": tenant, "subscription": subscription, "apply": client})
    ec.validate_structure(table)
    assert ec.resolve(table, "dev-eu", "apply", "")["cred"] == {
        "client_id": client,
        "subscription_id": subscription,
        "tenant_id": tenant,
    }


def test_an_azure_field_the_identity_does_not_hold_refuses():
    """Mutation: drop `azure.tenant` from the fields the refusal lists."""
    assert _refusal(_azure({"apply": _APPLY_CLIENT, "client": _APPLY_CLIENT})) == (
        "::error::identities.dev.azure.client is not a field this engine implements. An identity "
        "holds azure.tenant, azure.subscription, azure.plan and azure.apply."
    )


def test_an_azure_identity_granting_no_credential_refuses():
    """Mutation: drop the neither-plan-nor-apply check."""
    assert _refusal(_azure({})) == (
        "::error::identities.dev sets neither azure.plan nor azure.apply, so it grants no "
        "credential. Set one, or remove the identity."
    )


@pytest.mark.parametrize("field", ["tenant", "subscription"])
def test_an_azure_identity_without_a_required_id_refuses(field):
    """Mutation: check only one of the two -- the other case validates."""
    table = _azure({"apply": _APPLY_CLIENT})
    del table["identities"]["dev"]["azure"][field]
    assert _refusal(table) == (
        f"::error::identities.dev sets no azure.{field}, and the credentials step requires one. "
        f"Set azure.{field} to the {field}'s id."
    )


@pytest.mark.parametrize(
    ("value", "tail"),
    [
        ({}, "is empty. Give it a value."),
        (["x"], "must be a string or a map keyed by workload, got list."),
    ],
    ids=["empty-map", "list"],
)
def test_a_subscription_that_is_no_string_or_filled_map_refuses(value, tail):
    """Mutations: offer to remove the key, which is required; accept a list."""
    assert _refusal(_azure({"apply": _APPLY_CLIENT, "subscription": value})) == (
        f"::error::identities.dev.azure.subscription {tail}"
    )


def test_a_tenant_that_is_not_a_string_refuses():
    """Mutation: check `azure.tenant` through `_check_field`, which takes a workload map."""
    assert _refusal(_azure({"apply": _APPLY_CLIENT, "tenant": {"core": _TENANT}})) == (
        "::error::identities.dev.azure.tenant must be a string, got dict."
    )


@pytest.mark.parametrize(
    "value",
    [
        "",
        "contoso",
        f"{_TENANT}\n",
        f"{_TENANT}0",
        f"{{{_TENANT}}}",
        "{workload}",
        "1" * 32,
        "g1111111-1111-1111-1111-111111111111",
    ],
    ids=["empty", "name", "newline", "longer", "braces", "placeholder", "no-hyphens", "not-hex"],
)
@pytest.mark.parametrize("field", ["tenant", "subscription", "plan", "apply"])
def test_an_azure_id_that_is_not_a_uuid_refuses(field, value):
    """The refusal quotes no value: a variable may hold it.

    Mutations: match with `search` or `match` instead of `fullmatch`; admit `[0-9a-zA-Z]`; quote
    the value."""
    assert _refusal(_azure({"apply": _APPLY_CLIENT, field: value})) == (
        f"::error::identities.dev.azure.{field} is not a UUID, the form of every Azure id."
    )


@pytest.mark.parametrize("field", ["subscription", "plan", "apply"])
def test_an_azure_id_in_a_workload_map_that_is_not_a_uuid_names_the_workload(field):
    """Mutations: skip a map's values; quote the value."""
    ids = {"core": _APPLY_CLIENT, "net": "s3cr3t"}
    assert _refusal(_azure({"apply": _APPLY_CLIENT, field: ids}, workloads=["core"])) == (
        f"::error::identities.dev.azure.{field}.net is not a UUID, the form of every Azure id."
    )


def test_a_shared_environment_naming_an_azure_plan_client_refuses():
    """Mutation: skip the `split: false` check for `azure`."""
    table = _azure({"plan": _PLAN_CLIENT, "apply": _APPLY_CLIENT}, split=False)
    assert _refusal(table) == (
        "::error::environment dev-eu is shared between the plan and apply paths, so identity "
        "dev's azure.plan cannot apply to it: a shared environment uses azure.apply on both "
        "paths. Name an identity without azure.plan, or remove split: false."
    )


def test_an_apply_only_azure_identity_serves_both_paths_of_a_shared_environment_alone():
    """Mutation: resolve the requested instead of the consulted path for a shared environment --
    its plan cell gets no credential."""
    shared = ec.validate_structure(_azure({"apply": _APPLY_CLIENT}, split=False))
    split = ec.validate_structure(_azure({"apply": _APPLY_CLIENT}))
    cred = _azure_cred(_APPLY_CLIENT)
    assert [
        ec.resolve(table, "dev-eu", path, "")["cred"]
        for table in (shared, split)
        for path in ("plan", "apply")
    ] == [cred, cred, {}, cred]


@pytest.mark.parametrize(
    "azure",
    [
        {"apply": {"core": _APPLY_CLIENT}},
        {"apply": _APPLY_CLIENT, "subscription": {"core": _SUBSCRIPTION}},
    ],
    ids=["client-map", "subscription-map"],
)
def test_a_varying_azure_identity_needs_a_workloads_list(azure):
    """Mutation: say `service accounts` for every cloud but `aws`."""
    assert _refusal(_azure(azure)) == (
        "::error::environment dev-eu names identity dev, whose ids vary by workload, and lists no "
        "workloads. List the workloads it admits: workloads: […]."
    )


def test_a_workloads_own_subscription_reaches_its_row_beside_a_shared_client():
    """An unlisted and an untagged cell get no credential, although the client is one for all.

    Mutations: read the map's first entry for every workload; resolve the client alone for a
    workload the entry does not list."""
    other = "55555555-5555-5555-5555-555555555555"
    subscriptions = {"core": _SUBSCRIPTION, "net": other, "app": _SUBSCRIPTION}
    table = _azure(
        {"apply": _APPLY_CLIENT, "subscription": subscriptions}, workloads=["core", "net"]
    )
    ec.validate_structure(table)
    assert [
        ec.resolve(table, "dev-eu", "apply", workload)["cred"]
        for workload in ("core", "net", "app", "")
    ] == [_azure_cred(_APPLY_CLIENT), _azure_cred(_APPLY_CLIENT, other), {}, {}]


@pytest.mark.parametrize(
    ("azure", "field"),
    [
        ({"apply": {"core": _APPLY_CLIENT}}, "apply"),
        ({"apply": _APPLY_CLIENT, "subscription": {"core": _SUBSCRIPTION}}, "subscription"),
        ({"apply": {"core": _APPLY_CLIENT}, "subscription": {"core": _SUBSCRIPTION}}, "apply"),
    ],
    ids=["client", "subscription", "both"],
)
def test_a_listed_workload_missing_from_an_azure_map_refuses(azure, field):
    """One line per workload, the client's first.

    Mutations: read no `subscription` map -- `subscription` validates; read it before the client's
    -- `both` names it."""
    assert _refusal(_azure(azure, workloads=["core", "net"])) == (
        f"::error::environment dev-eu lists workload net, and identities.dev.azure.{field} has no "
        "net entry. Add it, or remove net from workloads."
    )


def test_resolved_roles_returns_the_client_in_the_roles_place():
    """Mutation: read the account of an AWS role for an Azure identity in `_role` -- both empty."""
    table = ec.validate_structure(_azure({"plan": _PLAN_CLIENT, "apply": _APPLY_CLIENT}))
    assert ec.resolved_roles(table) == [
        ("dev-eu", "plan", "", _PLAN_CLIENT),
        ("dev-eu", "apply", "", _APPLY_CLIENT),
    ]


# --- the resolved-role matrix ----------------------------------------------------------------


def test_resolved_roles_lists_every_environment_path_and_workload():
    """One row per listed workload for a varying identity, in the list's written order; one
    row with an empty workload for a non-varying one; the apply role on both paths of a shared
    environment; no row for an environment naming no identity.

    Mutations: sort each list -- `network` moves before `core`; stop switching a shared
    environment to `aws.apply` -- its plan row empties.
    """
    table = {
        "layout": "folder",
        "identities": {
            "stage": {
                "aws": {"region": _REGION, "account": _ACCOUNT, "apply": "deploy-{workload}"}
            },
            "sbx": {"aws": {"region": _REGION, "apply": _ARN}},
        },
        "environments": {
            "dev": {"identity": "stage", "workloads": ["network", "core"]},
            "sbx": {"identity": "sbx", "split": False},
            "free": {},
        },
    }
    assert ec.resolved_roles(ec.validate_structure(table)) == [
        ("dev", "plan", "network", ""),
        ("dev", "plan", "core", ""),
        ("dev", "apply", "network", "arn:aws:iam::111111111111:role/deploy-network"),
        ("dev", "apply", "core", "arn:aws:iam::111111111111:role/deploy-core"),
        ("sbx", "plan", "", _ARN),
        ("sbx", "apply", "", _ARN),
    ]
