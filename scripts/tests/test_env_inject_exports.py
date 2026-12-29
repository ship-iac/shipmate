"""`scripts/env-inject`'s export policy for consumer variables and secrets.

Reddens on: accepting a key `$GITHUB_ENV` cannot hold, dropping a name, a prefix or the
per-cell table comparison from the reserved set, dropping or widening its OpenTofu
exceptions, letting an exception win over the cell's table, dropping an enumerated state
setting instead of refusing it, not logging a dropped name, refusing a table name on a
cell whose table does not hold it, skipping an enumerated `TF_VAR_region` on a cell whose
`vars` do not name it, refusing an absent envelope, accepting `null` in an envelope,
refusing `null` or `''` from the enumeration, exporting a name two channels supply,
lowercasing an envelope key, not lowercasing an enumerated `TF_VAR_*` suffix, refusing an
enumerated reserved name instead of skipping it, skipping an enumerated engine secret
instead of refusing it, an engine workflow declaring a secret `_NEVER_VARIABLES` does not
refuse, and quoting the envelope's value in any refusal.

Composition reddens on: writing `$GITHUB_ENV` before a secret value's mask command, masking
a multi-line value whole instead of per line, filtering the identity table, dropping the
enumeration channel, and skipping `SHIPMATE_VARS` as a reserved name instead of lifting it
out of the enumeration and parsing it as an envelope.
"""

import json
import subprocess

import pytest
from _loader import WORKFLOWS, load_script, workflow_yaml

env_inject = load_script("env-inject")

SECRETS = "SHIPMATE_SECRETS"
VARS = "SHIPMATE_VARS"
ENUM = "SHIPMATE_GITHUB_VARS"

#: Hand-written whole messages; the script builds the same text from the source name.
ENVELOPE_REFUSAL = (
    "::error::{source} must be a JSON object of strings, and its value {rule}. "
    "No part of the value is shown, because it may be a secret. An unset or "
    "empty envelope exports nothing; null is not the same thing."
)
NOT_JSON = ENVELOPE_REFUSAL.format(source=SECRETS, rule="is not JSON")
NOT_AN_OBJECT_OF_STRINGS = ENVELOPE_REFUSAL.format(
    source=SECRETS, rule="is not a JSON object of strings"
)
RESERVED = (
    "::error::{source} key '{name}' is reserved: shipmate owns this cell's "
    "identity variables, its credentials, and the settings of the tools it runs. "
    "See CONTRACT.md §Export policy."
)

#: A `tf_vars` cell whose `vars` set both names; a `folder` cell with no `vars` holds none.
DRY_TABLE = {"TF_VAR_env": "dev-eu", "TF_VAR_region": "eu-west-1"}

#: The static half of the reserved set and its exceptions, hand-written.
RESERVED_NAMES = {
    "PATH",
    "HOME",
    "BASH_ENV",
    "SHELLOPTS",
    "SSH_ASKPASS",
    "TAR_OPTIONS",
    "TERRAFORM_CONFIG",
    "STORAGE_EMULATOR_HOST",
    "AZURESUBSCRIPTION_SERVICE_CONNECTION_ID",
}
RESERVED_PREFIXES = (
    "TF_",
    "TOFU_",
    "TM_",
    "AWS_",
    "SHIPMATE_",
    "GITHUB_",
    "RUNNER_",
    "LD_",
    "PYTHON",
    "GIT_",
    "OPENSSL_",
    "NODE_",
    "XDG_",
    "GOOGLE_",
    "GCLOUD_",
    "CLOUDSDK_",
    "ARM_",
    "AZURE_",
)
CONSUMER_TF_PREFIXES = ("TF_VAR_", "TF_TOKEN_")
CONSUMER_TF_NAMES = {
    "TF_HTTP_USERNAME",
    "TF_HTTP_PASSWORD",
    "TF_HTTP_CLIENT_CERTIFICATE_PEM",
    "TF_HTTP_CLIENT_PRIVATE_KEY_PEM",
}

#: Literal names, not derived from the set above: a rule that keeps its entry and stops
#: matching these is what the whole-set comparison cannot see.
STEERING_NAMES = [
    "PATH",
    "HOME",
    "XDG_CONFIG_HOME",
    "XDG_DATA_HOME",
    "XDG_DATA_DIRS",
    "BASH_ENV",
    "SHELLOPTS",
    "LD_PRELOAD",
    "LD_LIBRARY_PATH",
    "LD_AUDIT",
    "PYTHONPATH",
    "PYTHONWARNINGS",
    "GIT_SSH_COMMAND",
    "GIT_CONFIG_COUNT",
    "GIT_CONFIG_KEY_0",
    "GIT_CONFIG_VALUE_0",
    "SSH_ASKPASS",
    "TF_WORKSPACE",
    "TF_CLI_ARGS",
    "TF_CLI_ARGS_plan",
    "TF_LOG",
    "TF_DATA_DIR",
    "TF_PLUGIN_CACHE_DIR",
    "TF_CLI_CONFIG_FILE",
    "TF_REATTACH_PROVIDERS",
    "TOFU_CPU_PROFILE",
    "TERRAFORM_CONFIG",
    "TM_DISABLE_SAFEGUARDS",
    "TM_DISABLE_CHECK_GEN_CODE",
    "TAR_OPTIONS",
    "OPENSSL_CONF",
    "NODE_DEBUG",
    "NODE_TLS_REJECT_UNAUTHORIZED",
    "NODE_V8_COVERAGE",
    "GOOGLE_APPLICATION_CREDENTIALS",
    "GOOGLE_PROJECT",
    "GCLOUD_PROJECT",
    "CLOUDSDK_CORE_PROJECT",
    "ARM_CLIENT_SECRET",
    "AZURE_CLIENT_ID",
    "AZURESUBSCRIPTION_SERVICE_CONNECTION_ID",
]

#: Names whose silent absence changes where or how a cell stores state.
STATE_NAMES = [
    "TF_ENCRYPTION",
    "TF_HTTP_ADDRESS",
    "TF_HTTP_LOCK_ADDRESS",
    "TF_HTTP_UNLOCK_ADDRESS",
    "GOOGLE_ENCRYPTION_KEY",
    "GOOGLE_KMS_ENCRYPTION_KEY",
    "GOOGLE_BACKEND_STORAGE_CUSTOM_ENDPOINT",
    "GOOGLE_STORAGE_CUSTOM_ENDPOINT",
    "GOOGLE_BACKEND_UNIVERSE_DOMAIN",
    "STORAGE_EMULATOR_HOST",
    "ARM_ENVIRONMENT",
    "ARM_METADATA_HOST",
    "ARM_CUSTOMER_PROVIDED_KEY",
    "ARM_ENCYRPTION_SCOPE",
    "ARM_SNAPSHOT",
]


def test_the_reserved_set_is_the_whole_hand_written_set():
    """Whole-value, because the set is one fully known value and a per-rule guard for
    each entry would still leave the next addition unpinned.

    Mutations: remove `"PATH"` from `_RESERVED_NAMES`; remove `"RUNNER_"` from
    `_RESERVED_PREFIXES`; remove `"TF_TOKEN_"` from `_CONSUMER_TF_PREFIXES`; add
    `"TF_HTTP_ADDRESS"` to `_CONSUMER_TF_NAMES`.
    """
    assert set(env_inject._RESERVED_NAMES) == RESERVED_NAMES
    assert env_inject._RESERVED_PREFIXES == RESERVED_PREFIXES
    assert set(env_inject._CONSUMER_TF_NAMES) == CONSUMER_TF_NAMES
    assert env_inject._CONSUMER_TF_PREFIXES == CONSUMER_TF_PREFIXES


def _compose(channel, name):
    """`compose` on a cell with an empty table and `name` set to `v` on one channel."""
    pair = json.dumps({name: "v"})
    return env_inject.compose(
        {
            "SHIPMATE_TF_VARS": "{}",
            **{
                ENUM: {ENUM: pair},
                VARS: {ENUM: json.dumps({VARS: pair})},
                SECRETS: {SECRETS: pair},
            }[channel],
        }
    )


@pytest.mark.parametrize("name", STEERING_NAMES)
def test_a_steering_variable_is_dropped_from_the_enumeration(name):
    """Setting a variable needs no review, and each of these makes a program an engine step
    starts run code, load configuration, or act on another state or path.

    Mutations: remove `"BASH_ENV"` from `_RESERVED_NAMES`; remove `"PYTHON"` from
    `_RESERVED_PREFIXES`; `"XDG_"` -> `"XDG_CONFIG_"`; `"NODE_"` -> `"NODE_DEBUG"`; remove
    `"GOOGLE_"`, `"GCLOUD_"`, `"CLOUDSDK_"`, `"ARM_"` or `"AZURE_"`.
    """
    assert _compose(ENUM, name) == ({}, {}, {})


@pytest.mark.parametrize("name", STATE_NAMES)
def test_a_variable_that_configures_state_storage_is_refused(name):
    """Dropped, the cell would write state unencrypted, without the lock of an `http` backend, or
    under another key or endpoint of a `gcs` or `azurerm` backend, or without the snapshot
    `azurerm` takes first, and stay green.

    Mutations: delete the refusal in `filter_enumeration`; remove one name from `_STATE_NAMES`;
    add `"TF_HTTP_"` to `_CONSUMER_TF_PREFIXES`; make the remedy "Delete the variable and set it in
    terramate.config.run.env", which puts a passphrase in Git and lets a cell run without the
    setting until the merge.
    """
    with pytest.raises(SystemExit) as excinfo:
        _compose(ENUM, name)
    assert str(excinfo.value) == (
        f"::error::your GitHub variable {name} configures how OpenTofu stores state, and "
        "shipmate does not export it to a cell. Without it this cell could write state "
        "unencrypted, unlocked, without a snapshot or to another place. Copy the value to another "
        "name, into SHIPMATE_SECRETS if it holds a secret, merge a terramate.config.run.env that "
        f"sets {name} from env.<that name>, update every open pull request, and only then delete "
        f"{name}. "
        "See CONTRACT.md §Export policy."
    )


def test_the_log_names_the_dropped_variables(capsys):
    """A stack that loses a tool setting has no other trace of it. The engine's, the runner's
    and the credentials' names stay out, as does a name the cell's table supplies: every
    correctly configured cell drops those.

    Mutations: print `name=value` pairs; drop the `sorted`; remove `"SHIPMATE_"`,
    `"GITHUB_"`, `"RUNNER_"` or `"AWS_"` from `_UNREPORTED_PREFIXES`; drop its
    `name in table` condition.
    """
    enumerated = {
        "PYTHONPATH": "s3cr3t",
        "BASH_ENV": "s3cr3t",
        "SHIPMATE_APP_ID": "4326562",
        "GITHUB_REF": "refs/heads/main",
        "RUNNER_DEBUG": "1",
        "AWS_REGION": "eu-west-1",
        "AZURE_CLIENT_ID": "s3cr3t",
        "TF_VAR_ENV": "prod",
        "TF_VAR_SIZE": "small",
    }
    env_inject.compose({"SHIPMATE_TF_VARS": json.dumps(DRY_TABLE), ENUM: json.dumps(enumerated)})
    assert capsys.readouterr().out == (
        "Not exported to this cell, reserved: AZURE_CLIENT_ID, BASH_ENV, PYTHONPATH "
        "(CONTRACT.md §Export policy)\n"
    )


def test_the_log_is_silent_when_nothing_was_dropped(capsys):
    """Mutation: print the line without the `if dropped` condition."""
    env_inject.compose({"SHIPMATE_TF_VARS": "{}", ENUM: '{"TF_VAR_SIZE": "small"}'})
    assert capsys.readouterr().out == ""


@pytest.mark.parametrize("source", [VARS, SECRETS])
@pytest.mark.parametrize("name", STEERING_NAMES + STATE_NAMES)
def test_a_steering_variable_in_an_envelope_is_refused(name, source):
    """Mutations: the four of the enumeration's test above; and skip `envelope_exports`'s
    `_is_reserved` check when `source` is `SHIPMATE_SECRETS`.
    """
    with pytest.raises(SystemExit) as excinfo:
        _compose(source, name)
    assert str(excinfo.value) == RESERVED.format(source=source, name=name)


@pytest.mark.parametrize(
    ("stored", "exported"),
    [
        ("TF_VAR_HOME", "TF_VAR_home"),
        ("TF_TOKEN_APP_EXAMPLE_COM", "TF_TOKEN_APP_EXAMPLE_COM"),
        ("TF_HTTP_USERNAME", "TF_HTTP_USERNAME"),
        ("TF_HTTP_PASSWORD", "TF_HTTP_PASSWORD"),
        ("TF_HTTP_CLIENT_CERTIFICATE_PEM", "TF_HTTP_CLIENT_CERTIFICATE_PEM"),
        ("TF_HTTP_CLIENT_PRIVATE_KEY_PEM", "TF_HTTP_CLIENT_PRIVATE_KEY_PEM"),
        ("MY_GIT_TOKEN", "MY_GIT_TOKEN"),
        ("MY_BASH_ENV", "MY_BASH_ENV"),
        ("GITLAB_TOKEN", "GITLAB_TOKEN"),
        ("HOMEPAGE", "HOMEPAGE"),
        ("HTTPS_PROXY", "HTTPS_PROXY"),
    ],
)
def test_a_variable_that_only_resembles_a_reserved_name_is_exported(stored, exported):
    """Dropped, a stack would run without its credential or value.

    Mutations: remove `"TF_TOKEN_"` from `_CONSUMER_TF_PREFIXES`; empty
    `_CONSUMER_TF_NAMES`; refuse every `TF_HTTP_` name as a state setting before the reserved
    check; match a reserved prefix anywhere in the name; match a reserved
    name as a prefix.
    """
    assert _compose(ENUM, stored) == ({exported: "v"}, {}, {})


@pytest.mark.parametrize("source", [VARS, SECRETS])
@pytest.mark.parametrize(
    "name",
    [
        "TF_VAR_home",
        "TF_TOKEN_app_example_com",
        "TF_HTTP_USERNAME",
        "TF_HTTP_PASSWORD",
        "TF_HTTP_CLIENT_CERTIFICATE_PEM",
        "TF_HTTP_CLIENT_PRIVATE_KEY_PEM",
        "MY_GIT_TOKEN",
        "MY_BASH_ENV",
        "GITLAB_TOKEN",
        "HOMEPAGE",
        "HTTPS_PROXY",
    ],
)
def test_an_envelope_key_that_only_resembles_a_reserved_name_is_exported(name, source):
    """Mutations: remove `"TF_TOKEN_"` from `_CONSUMER_TF_PREFIXES`; empty
    `_CONSUMER_TF_NAMES`; match a reserved prefix anywhere in the name; match a reserved
    name as a prefix.
    """
    secrets = {name: "v"} if source == SECRETS else {}
    assert _compose(source, name) == ({name: "v"}, secrets, {})


def _refusal(raw, source=VARS, table=None):
    with pytest.raises(SystemExit) as excinfo:
        env_inject.envelope_exports(raw, source, DRY_TABLE if table is None else table)
    return str(excinfo.value)


def test_a_key_containing_a_newline_is_refused():
    """`write_env` emits `{name}<<{delim}` unchecked, so a two-line key writes further
    assignments into `$GITHUB_ENV`.

    Mutation: `_NAME.fullmatch(name)` -> `_NAME.match(name)`, which the first line
    satisfies.
    """
    assert _refusal('{"FOO\\nX=Y": "v"}') == (
        f"::error::{VARS} key 'FOO\\nX=Y' is not an environment variable name; "
        "keys must match [A-Za-z_][A-Za-z0-9_]*."
    )


def test_tf_workspace_from_an_envelope_is_refused():
    """`TF_WORKSPACE` is workspace identity and a fingerprint input: setting it
    authenticates a cell and runs it against another environment's state.

    Mutation: remove `"TF_"` from `_RESERVED_PREFIXES`.
    """
    assert _refusal('{"TF_WORKSPACE": "prod"}', table={}) == RESERVED.format(
        source=VARS, name="TF_WORKSPACE"
    )


def test_a_folder_cell_accepts_a_name_its_table_does_not_hold():
    """The protected identity set is per-cell: a cell with no `vars` holds nothing, so
    `TF_VAR_env` is an ordinary consumer variable there when the environment's `vars`
    does not name it.

    Mutations: `name in table` -> `name in {"TF_VAR_env", "TF_VAR_region"}`, which refuses
    it on the folder cell; test the `TF_VAR_` exception before the table, which accepts it on
    the cell whose table holds it.
    """
    assert env_inject.envelope_exports('{"TF_VAR_env": "mine"}', VARS, {}) == {"TF_VAR_env": "mine"}
    assert _refusal('{"TF_VAR_env": "mine"}') == RESERVED.format(source=VARS, name="TF_VAR_env")


def test_an_enumerated_tf_var_region_reaches_a_cell_whose_vars_do_not_name_it():
    """`TF_VAR_region` is reserved on a cell only when its `vars` name it.

    Mutation: `name in table` -> `name in table or name == "TF_VAR_region"`, which
    skips it on the cell whose `vars` hold only `TF_VAR_env`.
    """
    enumerated = {"TF_VAR_REGION": "us-east-1"}
    assert env_inject.filter_enumeration(enumerated, {"TF_VAR_env": "dev-eu"}) == {
        "TF_VAR_region": "us-east-1"
    }
    assert env_inject.filter_enumeration(enumerated, DRY_TABLE) == {}


def test_aws_names_from_an_envelope_are_refused():
    """`AWS_*` is filled by the OIDC role assumption the engine established.

    Mutation: remove `"AWS_"` from `_RESERVED_PREFIXES`.
    """
    assert _refusal('{"AWS_ROLE_ARN": "arn:aws:iam::1:role/x"}') == RESERVED.format(
        source=VARS, name="AWS_ROLE_ARN"
    )


def test_tf_cli_args_names_from_an_envelope_are_refused():
    """The engine's plan and apply invocation is a contract the consumer does not
    rewrite.

    Mutation: remove `"TF_"` from `_RESERVED_PREFIXES`.
    """
    assert _refusal('{"TF_CLI_ARGS_plan": "-refresh=false"}') == RESERVED.format(
        source=VARS, name="TF_CLI_ARGS_plan"
    )


@pytest.mark.parametrize("raw", ["", None], ids=["empty", "absent"])
def test_an_absent_envelope_exports_nothing(raw):
    """A consumer with no extras sets neither envelope, which is the normal case and not
    an omitted input. `resolve()`'s empty-value refusal is the pattern not copied here.

    Mutation: make the `if not raw: return {}` case raise instead.
    """
    assert env_inject.envelope_exports(raw, SECRETS, DRY_TABLE) == {}


def test_null_in_an_envelope_is_refused():
    """An envelope is consumer-written, so a `null` there is a mistake with no reading.

    Mutation: pass `null_is_empty=True` on `envelope_exports`'s `_parse_object` call.
    """
    assert _refusal("null", source=SECRETS) == NOT_AN_OBJECT_OF_STRINGS


@pytest.mark.parametrize("raw", ["null", "", None], ids=["null", "empty", "absent"])
def test_the_enumeration_treats_null_and_empty_as_no_variables(raw):
    """`toJSON(vars)` is engine-built, so an empty rendering is a platform fact: a
    repository reaching no variable is a real consumer.

    Mutation: pass `null_is_empty=False` in `parse_enumeration` (the `null` case); make
    `_parse_object`'s `if not raw` case raise (the other two, shared with the envelope
    no-op guard above).
    """
    assert env_inject.parse_enumeration(raw) == {}


def test_malformed_enumeration_json_refuses_and_may_quote_the_value():
    """Malformed JSON on an engine-built input is an engine bug, and the enumeration
    carries no secret.

    Mutation: return `{}` instead of raising on `ValueError`.
    """
    with pytest.raises(SystemExit) as excinfo:
        env_inject.parse_enumeration("{oops}")
    assert str(excinfo.value) == (
        f"::error::{ENUM} must be the object toJSON(vars) renders, and '{{oops}}' is not JSON."
    )


def test_a_name_two_channels_supply_is_refused():
    """Precedence between a plain variable and an envelope entry is undefined, and the
    losing value is what the consumer then debugs.

    Mutation: delete the `raise` in `merge_exports`, so the last channel wins silently.
    """
    with pytest.raises(SystemExit) as excinfo:
        env_inject.merge_exports([(ENUM, {"TF_VAR_size": "1"}), (VARS, {"TF_VAR_size": "2"})])
    assert str(excinfo.value) == (
        f"::error::TF_VAR_size is supplied by both {ENUM} and {VARS}. "
        "Remove it from one of them; shipmate will not choose."
    )


def test_an_enumerated_tf_var_suffix_is_lowercased():
    """GitHub uppercases variable names on storage and OpenTofu matches `TF_VAR_<name>`
    case-sensitively, so the enumerated name reaches no conventional variable unchanged.

    Mutation: drop the `_lowercase_tf_var` call in `filter_enumeration`.
    """
    assert env_inject.filter_enumeration({"TF_VAR_MY_THING": "v", "OTHER": "w"}, DRY_TABLE) == {
        "TF_VAR_my_thing": "v",
        "OTHER": "w",
    }


def test_an_envelope_key_is_exported_verbatim():
    """Case preservation is the whole point of the envelope: it is the only route to
    `variable "myThing"` or `variable "ENDPOINT"`.

    Mutation: apply `_lowercase_tf_var` to envelope keys too, which makes this
    `TF_VAR_mything`.
    """
    assert env_inject.envelope_exports('{"TF_VAR_myThing": "v"}', VARS, DRY_TABLE) == {
        "TF_VAR_myThing": "v"
    }


def test_the_two_channels_collide_after_lowercasing():
    """An enumerated `TF_VAR_ENDPOINT` and an envelope `TF_VAR_endpoint` are one
    OpenTofu variable, so comparing the raw names exports both and one wins silently.

    Mutation: drop the `_lowercase_tf_var` call in `filter_enumeration`, so the two
    names differ and both export (shared with the lowercasing guard above).
    """
    enumerated = env_inject.filter_enumeration({"TF_VAR_ENDPOINT": "a"}, DRY_TABLE)
    envelope = env_inject.envelope_exports('{"TF_VAR_endpoint": "b"}', VARS, DRY_TABLE)
    with pytest.raises(SystemExit) as excinfo:
        env_inject.merge_exports([(ENUM, enumerated), (VARS, envelope)])
    assert str(excinfo.value) == (
        f"::error::TF_VAR_endpoint is supplied by both {ENUM} and {VARS}. "
        "Remove it from one of them; shipmate will not choose."
    )


def test_a_reserved_name_from_the_enumeration_is_skipped_not_refused():
    """`toJSON(vars)` sweeps up the consumer's own engine configuration, which they never
    aimed at a cell; refusing it fails every run on correct configuration.

    Mutation: raise instead of dropping the name in `filter_enumeration`, which makes a
    cell on a repository holding `GITHUB_REF`, `SHIPMATE_APP_ID` or `TF_VAR_ENV` refuse.
    """
    enumerated = {
        "GITHUB_REF": "refs/heads/main",
        "SHIPMATE_APP_ID": "4326562",
        "TF_VAR_ENV": "prod",
        "TF_VAR_SIZE": "small",
    }
    assert env_inject.filter_enumeration(enumerated, DRY_TABLE) == {"TF_VAR_size": "small"}


@pytest.mark.parametrize(
    ("raw", "message"),
    [
        ("{s3cr3t", NOT_JSON),
        ('["s3cr3t"]', NOT_AN_OBJECT_OF_STRINGS),
        ('{"KEY": ["s3cr3t"]}', NOT_AN_OBJECT_OF_STRINGS),
        ('"s3cr3t"', NOT_AN_OBJECT_OF_STRINGS),
    ],
    ids=["malformed", "list", "non-string value", "string"],
)
def test_no_envelope_refusal_carries_a_byte_of_the_value(raw, message):
    """GitHub masks the envelope's whole value, not a fragment of it, so a refusal
    echoing the raw value publishes the secret it was handed.

    Mutation: append `{raw!r}` to either `message(...)` branch in `envelope_exports`.
    """
    refusal = _refusal(raw, source=SECRETS)
    assert refusal == message
    assert "s3cr3t" not in refusal


def test_a_table_pair_is_never_filtered():
    """The table is the engine's own identity, so the reserved set -- which exists to keep a
    consumer from writing those very names -- must not be applied to it. A `workspace` cell
    holds `TF_WORKSPACE`, which is reserved.

    Mutation: pass the table through `filter_enumeration` in `compose`, which drops the cell's
    own workspace and runs it against the default one.
    """
    assert env_inject.compose({"SHIPMATE_TF_VARS": '{"TF_WORKSPACE": "dev-eu"}'}) == (
        {"TF_WORKSPACE": "dev-eu"},
        {},
        {"TF_WORKSPACE": "dev-eu"},
    )


def test_shipmate_vars_is_lifted_out_of_the_enumeration():
    """`SHIPMATE_VARS` is itself a GitHub variable, so it arrives inside `toJSON(vars)`. Left
    there it matches the `SHIPMATE_` prefix and is skipped, and its keys never export.

    Mutation: drop the `enumerated.pop(_VARS, None)` lift, passing `None` to
    `envelope_exports` instead.
    """
    enumeration = {"SHIPMATE_VARS": '{"TF_VAR_myThing": "v"}', "TF_VAR_SIZE": "small"}
    assert env_inject.compose({"SHIPMATE_TF_VARS": "{}", ENUM: json.dumps(enumeration)}) == (
        {"TF_VAR_myThing": "v", "TF_VAR_size": "small"},
        {},
        {},
    )


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        (
            "SHIPMATE_SECRETS",
            (
                "::error::SHIPMATE_SECRETS is set as a GitHub variable, and it must be a secret. "
                "Nothing in it reaches the cell, and its value is readable by anyone who can "
                "see the repository. Delete the variable, rotate every credential it held, "
                "and set a secret of that name instead."
            ),
        ),
        (
            "SHIPMATE_APP_PRIVATE_KEY",
            (
                "::error::SHIPMATE_APP_PRIVATE_KEY is set as a GitHub variable, and it must be a "
                "secret on the shipmate-engine environment. Its value is readable by anyone who "
                "can see the repository. Delete the variable, rotate the key, and run gh "
                "secret set SHIPMATE_APP_PRIVATE_KEY --env shipmate-engine."
            ),
        ),
        (
            "SHIPMATE_ENCRYPTION_KEY",
            (
                "::error::SHIPMATE_ENCRYPTION_KEY is set as a GitHub variable, and it must be a "
                "secret, not a variable. Its value is readable by anyone who can see the "
                "repository. "
                "Delete the variable, choose a new encryption key, and set it as a secret, for "
                "example with gh secret set SHIPMATE_ENCRYPTION_KEY."
            ),
        ),
        (
            "SHIPMATE_PLAN_PASSPHRASE",
            (
                "::error::SHIPMATE_PLAN_PASSPHRASE is set as a GitHub variable. Its value is "
                "readable by anyone who can see the repository. Delete the variable, and if "
                "SHIPMATE_ENCRYPTION_KEY holds that value, choose a new encryption key and set "
                "it with gh secret set SHIPMATE_ENCRYPTION_KEY."
            ),
        ),
    ],
    ids=["secrets", "app-key", "encryption-key", "plan-passphrase"],
)
def test_a_secret_set_as_a_variable_is_refused(name, expected):
    """`SHIPMATE_SECRETS` is a secret and `SHIPMATE_VARS` a variable, same shape and adjacent
    names, so setting the secret one on the variable surface is the likely mistake. Each
    arrives in the enumeration, matches the `SHIPMATE_` prefix and is skipped, so the cell
    exports nothing while the value sits world-readable in the repository UI.

    Mutation: drop a name from `_NEVER_VARIABLES` in `env-inject`, and `compose` returns
    `({}, {}, {})` for that case instead of refusing.
    """
    enumeration = {name: '{"API_KEY": "leaked-value"}'}
    with pytest.raises(SystemExit) as exc:
        env_inject.compose({"SHIPMATE_TF_VARS": "{}", ENUM: json.dumps(enumeration)})
    assert str(exc.value) == expected


def _declared_engine_secrets(workflows=WORKFLOWS):
    names = set()
    for path in sorted(workflows.glob("*.yml")):
        spec = workflow_yaml(path)
        on = spec.get("on")
        call = on.get("workflow_call") if isinstance(on, dict) else None
        names |= set(((call or {}).get("secrets") or {}).keys())
    return names


def test_every_declared_engine_secret_is_refused_as_a_variable():
    """A secret an engine workflow declares is one a consumer can set as a variable instead,
    where the `SHIPMATE_` prefix skips it silently. The declared set is compared whole, so a
    derivation that finds no workflow reds rather than passing as an empty subset.

    Mutations: drop `SHIPMATE_ENCRYPTION_KEY` from `_NEVER_VARIABLES`; point the derivation
    at an empty directory; re-add `SHIPMATE_SLACK_WEBHOOK: { required: false }` to `post-merge.yml`.
    """
    engine_secrets = {
        "SHIPMATE_APP_PRIVATE_KEY",
        "SHIPMATE_ENCRYPTION_KEY",
        "SHIPMATE_SECRETS",
    }
    assert _declared_engine_secrets() == engine_secrets
    assert engine_secrets <= set(env_inject._NEVER_VARIABLES)


def _no_run_env_check(table, pairs, environ, run=subprocess.run):
    """`main`'s `run.env` check, stubbed out; `test_env_inject_run_env.py` pins it."""


def test_a_plain_variable_supplies_a_tofu_variable_end_to_end(tmp_path, monkeypatch):
    """The setup promise: a consumer sets the repository variable `TF_VAR_ENDPOINT` and
    `variable "endpoint"` is populated, with no envelope and no per-cell wiring.

    Mutation: drop the `_ENUM` channel from `compose`'s `merge_exports` list, which leaves the
    transport wired and exports nothing through it.
    """
    path = tmp_path / "github_env"
    monkeypatch.setattr(env_inject, "check_run_env", _no_run_env_check)
    monkeypatch.setenv("GITHUB_ENV", str(path))
    monkeypatch.setenv("SHIPMATE_TF_VARS", '{"TF_VAR_env": "dev-eu"}')
    monkeypatch.setenv(ENUM, '{"TF_VAR_ENDPOINT": "https://api.example.com"}')
    monkeypatch.delenv(VARS, raising=False)
    monkeypatch.delenv(SECRETS, raising=False)
    env_inject.main()
    assert path.read_text(encoding="utf-8") == (
        "TF_VAR_endpoint<<SHIPMATE_EOF\n"
        "https://api.example.com\n"
        "SHIPMATE_EOF\n"
        "TF_VAR_env<<SHIPMATE_EOF\n"
        "dev-eu\n"
        "SHIPMATE_EOF\n"
    )


def test_every_secret_is_masked_before_anything_is_written(tmp_path, monkeypatch, capsys):
    """A `$GITHUB_ENV` written first survives a process that dies before the mask commands, and
    the next step then runs with unmasked secret values. The finished file cannot tell the two
    orders apart, so the assertion is made inside `write_env` itself.

    Mutation: in `main`, move the `mask(...)` call below `write_env(...)`.
    """
    calls = []

    def fake_write_env(pairs, path):
        calls.append((capsys.readouterr().out, pairs, path))

    monkeypatch.setattr(env_inject, "write_env", fake_write_env)
    monkeypatch.setattr(env_inject, "check_run_env", _no_run_env_check)
    monkeypatch.setenv("GITHUB_ENV", str(tmp_path / "github_env"))
    monkeypatch.setenv("SHIPMATE_TF_VARS", '{"TF_VAR_env": "dev-eu"}')
    monkeypatch.setenv(SECRETS, '{"TF_VAR_token": "s3cr3t"}')
    monkeypatch.delenv(ENUM, raising=False)
    monkeypatch.delenv(VARS, raising=False)
    env_inject.main()
    assert calls == [
        (
            "::add-mask::s3cr3t\n",
            {"TF_VAR_env": "dev-eu", "TF_VAR_token": "s3cr3t"},
            str(tmp_path / "github_env"),
        )
    ]


def test_a_multi_line_secret_is_masked_line_by_line(capsys):
    """`::add-mask::` matches an exact string, so a whole-value mask leaves every log line
    carrying one line of a PEM or an embedded JSON blob unmasked. The trailing newline's empty
    line is skipped: GitHub cannot mask the empty string and warns on each attempt.

    Mutation: replace the per-line loop in `mask` with one `print` of the whole value.
    """
    env_inject.mask(["-----BEGIN KEY-----\nMIIBOgIB\n"])
    assert capsys.readouterr().out == "::add-mask::-----BEGIN KEY-----\n::add-mask::MIIBOgIB\n"


def test_a_percent_in_a_secret_is_escaped_for_the_runner(capsys):
    r"""The runner unescapes a workflow command's data, so an unescaped `%` registers a mask
    for a string the value never contains and the value itself stays in the log. `a%25b` is
    the case that matters: unescaped it registers a mask for `a%b`, and `a%25b` is never
    masked. `\r` and `\n` need no escape: `splitlines` removed them.

    Mutation: drop the `.replace('%', '%25')` in `mask`.
    """
    env_inject.mask(["a%25b", "100%"])
    assert capsys.readouterr().out == "::add-mask::a%2525b\n::add-mask::100%25\n"


def test_a_collision_refusal_names_what_the_consumer_can_act_on():
    """The refusal a consumer actually sees comes from `compose`, not from `merge_exports`
    called directly, and it must name the thing they set. `SHIPMATE_GITHUB_VARS` is the
    engine's own input name: it appears in no consumer file and in no GitHub settings page,
    so a consumer reading it has nothing to look up.

    Mutation: pass `_ENUM` instead of `_ENUM_LABEL` at `compose`'s `merge_exports` call.
    """
    with pytest.raises(SystemExit) as excinfo:
        env_inject.compose(
            {
                "SHIPMATE_TF_VARS": "{}",
                # `SHIPMATE_VARS` is a GitHub variable, so it arrives inside the enumeration
                # and `compose` lifts it out; it is never read from the process environment.
                "SHIPMATE_GITHUB_VARS": json.dumps(
                    {
                        "TF_VAR_ENDPOINT": "a",
                        "SHIPMATE_VARS": json.dumps({"TF_VAR_endpoint": "b"}),
                    }
                ),
            }
        )
    assert str(excinfo.value) == (
        "::error::TF_VAR_endpoint is supplied by both your GitHub variables and "
        "SHIPMATE_VARS. Remove it from one of them; shipmate will not choose."
    )
