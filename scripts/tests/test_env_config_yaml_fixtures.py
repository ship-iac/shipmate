"""A whole configuration file, parsed and validated as written.

It is YAML text rather than a mapping: a mapping skips the parser, and with it the spelling a
consumer actually writes -- block and flow mappings, flow lists, comments beside values.

The resolution assertions here are this feature's only functional-equivalence evidence: a
whole resolved cell, compared against a hand-written constant, for a file that went through
the real parser.
"""

import pytest
from _loader import load_script

ec = load_script("env-config")

#: Every top-level key, and every entry key but `split`.
CANONICAL = """\
layout: tf_vars                    # tf_vars | workspace | folder, required

identities:
  dev:
    aws:
      region: eu-west-1            # the region the credentials step authenticates in
      account: 981781037707
      plan: shipmate-plan          # a role name, under aws.account
      apply: shipmate-apply
  prod:
    aws:
      region: eu-west-1
      plan: arn:aws:iam::981781037707:role/prod-plan
      apply:                       # a map gives each workload its own role
        app: arn:aws:iam::981781037707:role/prod-apply
        net-edge: arn:aws:iam::981781037707:role/net-edge

environments:
  dev-eu:
    vars: {TF_VAR_env: dev-eu, TF_VAR_region: eu-west-1}
    review: false                  # optional: a targeted apply needs no approving review
    identity: dev
  dev-us:
    vars: {TF_VAR_env: dev-us, TF_VAR_region: us-east-1}
    needs: [dev-eu]                # optional: envs that must fully apply first
  prod:
    apply_mode: targeted           # optional: a bare `shipmate apply` skips it
    identity: prod
    workloads: [app, net-edge]     # the workload tags prod admits
    vars:                          # under tf_vars, the variables that tell prod apart
      TF_VAR_env: prod
      TF_VAR_region: eu-central-1  # the workload's region, apart from the credentials one
      TF_VAR_tier: core
"""


def test_the_canonical_file_validates():
    """Every top-level key, a string and a map role field, a workload list, an
    ordering and both entry flags.

    Mutation: remove any of the three names from the allowed top-level set, or `"identity"`,
    `"workloads"`, `"needs"`, `"apply_mode"` or `"review"` from the allowed entry keys.
    """
    table = ec.parse_table(CANONICAL)
    assert ec.validate(table, ("dev-eu", "prod")) is table
    assert ec.validate_structure(table) is table


_CELLS = [
    (
        "prod",
        "apply",
        "net-edge",
        {
            "role_arn": "arn:aws:iam::981781037707:role/net-edge",
            "cred_region": "eu-west-1",
            "tf_vars": {
                "TF_VAR_env": "prod",
                "TF_VAR_region": "eu-central-1",
                "TF_VAR_tier": "core",
            },
            "config_path": "apply",
            "env_binding": "prod-apply",
        },
    ),
    (
        "prod",
        "apply",
        "app",
        {
            "role_arn": "arn:aws:iam::981781037707:role/prod-apply",
            "cred_region": "eu-west-1",
            "tf_vars": {
                "TF_VAR_env": "prod",
                "TF_VAR_region": "eu-central-1",
                "TF_VAR_tier": "core",
            },
            "config_path": "apply",
            "env_binding": "prod-apply",
        },
    ),
    (
        "prod",
        "plan",
        "net-edge",
        {
            "role_arn": "arn:aws:iam::981781037707:role/prod-plan",
            "cred_region": "eu-west-1",
            "tf_vars": {
                "TF_VAR_env": "prod",
                "TF_VAR_region": "eu-central-1",
                "TF_VAR_tier": "core",
            },
            "config_path": "plan",
            "env_binding": "prod-plan",
        },
    ),
    (
        "dev-eu",
        "apply",
        "app",
        {
            "role_arn": "arn:aws:iam::981781037707:role/shipmate-apply",
            "cred_region": "eu-west-1",
            "tf_vars": {"TF_VAR_env": "dev-eu", "TF_VAR_region": "eu-west-1"},
            "config_path": "apply",
            "env_binding": "dev-eu-apply",
        },
    ),
    (
        "dev-eu",
        "plan",
        "app",
        {
            "role_arn": "arn:aws:iam::981781037707:role/shipmate-plan",
            "cred_region": "eu-west-1",
            "tf_vars": {"TF_VAR_env": "dev-eu", "TF_VAR_region": "eu-west-1"},
            "config_path": "plan",
            "env_binding": "dev-eu-plan",
        },
    ),
]


@pytest.mark.parametrize(("env", "path", "workload", "expected"), _CELLS)
def test_the_canonical_file_resolves_each_cell(env, path, workload, expected):
    """A file the real parser read, through the real validator, into whole cells compared
    against hand-written constants -- never against values derived from the file.

    Mutations and the rows each reddens: look the role map up by a fixed key (row 0 or row 1,
    whichever the key misses); resolve the plan field for an apply cell, or the reverse
    (rows 1 and 2 swap roles); drop the environment's own `vars` from the merge (every `tf_vars`
    empties); take `cred_region` from the entry instead of the identity's `aws.region` (every
    `cred_region` empties); take `cred_region` from the entry's `vars.TF_VAR_region` when set
    (rows 0-2 read `eu-central-1`).
    """
    table = ec.validate(ec.parse_table(CANONICAL), ("dev-eu", "prod"))
    assert ec.resolve(table, env, path, workload) == expected
