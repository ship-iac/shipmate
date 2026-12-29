"""Guards every config fence in CONTRACT.md, README.md and docs/*.md: a ```yaml fence whose first
line is `# .github/shipmate-config.yml`. Each must parse with `env-config.load_config` and pass
`validate_structure`, and a `tf_vars` fence also `validate` over all of its environments, so a
documented example is one a consumer can copy into the file, merge and plan every entry of.

Threat model: the realistic failure is an example that is wrong in a way a reviewer reading
prose does not reliably see -- a duplicate key, a mis-indented entry, a flag written `True` --
and that refuses at `detect` for the consumer who copies it. One such example shipped in
`docs/hardening.md` through a full docs sweep and a green suite: a Yes/No pair in one fence
declaring the same environment twice.

The marker line is the selector, so losing it would drop a fence silently. Two guards stand
behind it: a hand-written per-page count of config fences, and a check that every unmarked
```yaml fence on these pages parses, to anything but a mapping with a top-level config key.

Every fence must be a complete file, not a fragment. `validate_structure` judges a whole
table -- it requires `layout` -- so a fragment would refuse for a reason that says nothing about
the example. A snippet worth publishing for this file is a snippet worth being able to merge.

A fence holding `{vars: NAME}` references is validated with every referenced variable set to a
placeholder its position accepts, so the example is judged on its shape rather than on this
runner's variables: `_ROLE_PLACEHOLDER` at an `aws.plan` or `aws.apply` position, because a role
name there needs an `aws.account` and a fence must not add one for the placeholder's sake;
`_PROVIDER_PLACEHOLDER` at `gcp.provider`, `_ADDRESS_PLACEHOLDER` at `gcp.plan` or `gcp.apply` and
`_UUID_PLACEHOLDER` anywhere in an `azure` block, which accept no other shape; the
lowercased variable name at an `environments.<env>.vars` position, so two entries referencing
different variables do not read as the same `vars`; and `_PLACEHOLDER` everywhere else.

Sibling of `test_docs_yaml_parses.py`, which skips config fences; both discover fences through
`_loader.doc_fences` with `onboard._FENCE`.
"""

import re
from collections import Counter

import pytest
import yaml
from _loader import CONFIG_FENCE_MARKER, ENGINE, doc_fences, is_config_fence, load_script
from _shipmate import load_workflow_text, yaml_error_text

DOCS = ENGINE / "docs"
ec = load_script("env-config")

# CONTRACT.md as well as the pages `test_docs_yaml_parses.py` walks: it holds the schema of
# record, and its example is the one a consumer is likeliest to copy.
_PAGES = [ENGINE / "CONTRACT.md", ENGINE / "README.md", *sorted(DOCS.glob("*.md"))]

_FENCE = load_script("onboard")._FENCE

#: An environment name and a non-empty region at once.
_PLACEHOLDER = "dev"

#: A role a consumer's variable would hold: a full ARN, which needs no `aws.account`.
_ROLE_PLACEHOLDER = "arn:aws:iam::111111111111:role/dev"
_ROLE_POSITION = re.compile(r"\.aws\.(plan|apply)(\.|$)")

#: A workload identity pool provider and a service account a consumer's variable would hold.
_PROVIDER_PLACEHOLDER = (
    "projects/123456789012/locations/global/workloadIdentityPools/github/providers/github"
)
_ADDRESS_PLACEHOLDER = "shipmate@acme-infra.iam.gserviceaccount.com"
_PROVIDER_POSITION = re.compile(r"\.gcp\.provider$")
_ADDRESS_POSITION = re.compile(r"\.gcp\.(plan|apply)(\.|$)")

#: An id a consumer's variable would hold.
_UUID_PLACEHOLDER = "11111111-1111-1111-1111-111111111111"
_UUID_POSITION = re.compile(r"^identities\..+\.azure\.")

_VARS_POSITION = re.compile(r"^environments\.[^.]+\.vars\.")


def _placeholder(path, name):
    if _ROLE_POSITION.search(path):
        return _ROLE_PLACEHOLDER
    if _PROVIDER_POSITION.search(path):
        return _PROVIDER_PLACEHOLDER
    if _ADDRESS_POSITION.search(path):
        return _ADDRESS_PLACEHOLDER
    if _UUID_POSITION.search(path):
        return _UUID_PLACEHOLDER
    return name.lower() if _VARS_POSITION.search(path) else _PLACEHOLDER


def _placeholders(body):
    """`{NAME: value}` for every reference in `body`, by the position it sits at."""
    return {name: _placeholder(path, name) for path, name in ec.references(ec.load_config(body))}


def _validate(table):
    """What a run checks: the structure, and under `tf_vars` coverage of every entry planned."""
    ec.validate_structure(table)
    if table["layout"] == "tf_vars":
        ec.validate(table, set(table.get("environments", {})))


def _where(page, line):
    return f"{page.relative_to(ENGINE).as_posix()}:{line}"


_ALL = list(doc_fences(_PAGES, _FENCE))
_FENCES = [fence for fence in _ALL if is_config_fence(fence[2])]


def test_each_page_holds_its_config_fences():
    """A fence whose marker line is lost drops out of every check here, so the count per page
    is written by hand. Mutation: delete one fence's marker line -- its page's count drops."""
    found = Counter(page.relative_to(ENGINE).as_posix() for page, _, _ in _FENCES)
    assert found == {
        "CONTRACT.md": 3,
        "README.md": 1,
        "docs/aws.md": 2,
        "docs/azure.md": 2,
        "docs/gcp.md": 2,
        "docs/getting-started.md": 1,
        "docs/hardening.md": 2,
        "docs/setup-reference.md": 2,
    }


def test_no_unmarked_fence_is_a_config_file():
    """A config example without its marker would be published unchecked, and one that also
    does not parse shows no config key to recognise it by, so every unmarked fence must parse.
    `test_docs_yaml_parses.py` does not read CONTRACT.md, so for its fences this is the only
    parse check.

    Mutations, each with the count above edited to match: delete one fence's marker line --
    listed as unmarked; delete a CONTRACT.md fence's marker line and give it a second `prod:`
    under `environments` -- listed as not parsing."""
    unmarked, broken = [], []
    for page, line, body in _ALL:
        if is_config_fence(body):
            continue
        try:
            doc = load_workflow_text(body)
        except yaml.YAMLError as exc:
            broken.append(f"{_where(page, line)}: {yaml_error_text(exc)}")
            continue
        if isinstance(doc, dict) and {"layout", "identities", "environments"} & set(doc):
            unmarked.append(_where(page, line))
    assert (unmarked, broken) == ([], []), (
        f"config fences without the `{CONFIG_FENCE_MARKER}` line: {unmarked}; "
        f"```yaml fences that do not parse: {broken}"
    )


@pytest.mark.parametrize(
    ("page", "line", "body"),
    _FENCES,
    ids=[f"{page.name}:{line}" for page, line, _ in _FENCES],
)
def test_config_fence_is_a_configuration_a_consumer_could_merge(page, line, body):
    """Parse and validate, in the order the engine does.

    Mutations: give one fence a second `prod:` under `environments`, the Yes/No shape that
    shipped -- the loader refuses the duplicate key; give the role positions `_PLACEHOLDER`
    again -- the variable-reference fence in CONTRACT.md, whose `aws.apply` is a reference
    beside no account, refuses as a role name with no account; drop `vars` from CONTRACT.md's
    review-exemption fence -- `validate_structure` passes it and `validate` refuses it.
    """
    try:
        table = ec.parse_table(body, _placeholders(body))
    except SystemExit as exc:
        pytest.fail(
            f"{_where(page, line)} config fence does not parse: "
            f"{str(exc).removeprefix('::error::')}"
        )
    try:
        _validate(table)
    except SystemExit as exc:
        pytest.fail(
            f"{_where(page, line)} config fence parses but the engine refuses it: "
            f"{str(exc).removeprefix('::error::')} Publish complete files only -- a fragment "
            "is not something a consumer can merge."
        )


def test_a_vars_reference_resolves_to_its_own_lowercased_name():
    """Two entries referencing different variables in `vars` must not resolve to equal `vars`,
    which `validate_structure` refuses under `tf_vars`.

    Mutation: give `environments.<env>.vars` positions `_PLACEHOLDER` -- both read `dev`.
    """
    body = (
        "layout: tf_vars\nenvironments:\n"
        "  a:\n    vars: {TF_VAR_env: {vars: ENV_A}}\n"
        "  b:\n    vars: {TF_VAR_env: {vars: ENV_B}}\n"
    )
    assert _placeholders(body) == {"ENV_A": "env_a", "ENV_B": "env_b"}


def test_a_gcp_reference_resolves_to_a_value_its_position_accepts():
    """An example that references a variable in a `gcp` block is judged on its shape.

    Mutations, each red: `_PLACEHOLDER` at `gcp.provider`; at `gcp.plan`; at a `gcp.apply` map
    value.
    """
    body = (
        "layout: tf_vars\nidentities:\n  a:\n    gcp:\n"
        "      provider: {vars: PROVIDER}\n      plan: {vars: PLAN}\n"
        "      apply:\n        core: {vars: CORE_APPLY}\n"
        "environments:\n"
        "  a:\n    vars: {TF_VAR_env: a}\n    identity: a\n    workloads: [core]\n"
    )
    values = _placeholders(body)
    assert values == {
        "PROVIDER": "projects/123456789012/locations/global/workloadIdentityPools/github/"
        "providers/github",
        "PLAN": "shipmate@acme-infra.iam.gserviceaccount.com",
        "CORE_APPLY": "shipmate@acme-infra.iam.gserviceaccount.com",
    }
    _validate(ec.parse_table(body, values))


def test_an_azure_reference_resolves_to_a_value_its_position_accepts():
    """An example that references a variable in an `azure` block is judged on its shape.

    Mutations, each red: `_PLACEHOLDER` at every `azure` position; `_UUID_POSITION` narrowed to
    `tenant`; anchored at its end, so that a map value misses it; not anchored at its start, so
    that the `vars` of an environment named `azure` get an id; `[^.]+` for the identity name,
    which can hold a dot.
    """
    body = (
        "layout: tf_vars\nidentities:\n  a.b:\n    azure:\n"
        "      tenant: {vars: TENANT}\n      subscription: {vars: SUBSCRIPTION}\n"
        "      plan: {vars: PLAN}\n      apply:\n        core: {vars: CORE_APPLY}\n"
        "environments:\n"
        "  azure:\n    vars: {TF_VAR_env: {vars: ENV_NAME}}\n"
        "    identity: a.b\n    workloads: [core]\n"
    )
    values = _placeholders(body)
    ids = dict.fromkeys(
        ("TENANT", "SUBSCRIPTION", "PLAN", "CORE_APPLY"), "11111111-1111-1111-1111-111111111111"
    )
    assert values == ids | {"ENV_NAME": "env_name"}
    _validate(ec.parse_table(body, values))


@pytest.mark.parametrize("layout", ("tf_vars", "workspace", "folder"))
def test_the_getting_started_table_holds_under_each_layout(layout):
    """The getting-started fence offers every layout on its `layout:` line, so it must hold
    under each. Mutations, each red: `folder` replaced by `stacks` in the tuple -- not a layout;
    `vars` dropped from the fence's `dev-eu` -- refused under `tf_vars` alone."""
    (body,) = [body for page, _, body in _FENCES if page.name == "getting-started.md"]
    body = re.sub(r"(?m)^layout:.*$", f"layout: {layout}", body)
    _validate(ec.parse_table(body, {}))
