"""`docs/troubleshooting.md` §The Google Cloud login is refused and §The Azure login is refused
together quote each refusal of `scripts/cloud-credentials` as the script words it.

Threat model: accidental regression -- a refusal reworded, added or removed in the script while a
table keeps the old text, or a quote mistyped, cut short or with its placeholders swapped. What a
message says after the quoted part is not compared.
"""

import ast
import re

import pytest
from _loader import ENGINE

#: The first cell of a table row, one code span of one or two backticks.
_ROW = re.compile(r"^\| (`{1,2})(.+?)\1 \|", re.M)

#: The whole quote of each row, in the table's order.
_GOOGLE = [
    (
        "this runner's environment sets <names>. The Google Cloud provider or the gcs backend "
        "would use that in place of the credential the environment table resolves."
    ),
    "this job cannot request a GitHub identity token, so it cannot log in to Google Cloud.",
    "GitHub issued no identity token for the Google Cloud login: <cause>",
    (
        "Google Cloud did not exchange this job's GitHub token at the provider <provider>, subject "
        "<subject>: <cause>"
    ),
    "Google Cloud issued no access token for the service account <service account>: <cause>",
    "the Google Cloud credential file could not be written and exported: <reason>",
    (
        "this cell's `cred` is neither {} nor a JSON object of exactly a non-empty role and "
        "region, a non-empty provider and service_account, or a non-empty client_id, "
        "subscription_id and tenant_id"
    ),
]
_AZURE = [
    (
        "this runner's environment sets <names>. Azure settings on the runner can replace the "
        "identity the environment table resolves or change the backend's configuration."
    ),
    "this job cannot request a GitHub identity token, so it cannot log in to Azure.",
    "GitHub issued no identity token for the Azure login: <cause>",
    "Azure issued no access token for the client <client id>, subject <subject>: <cause>",
    "the Azure settings could not be exported: <reason>",
]

#: The page's placeholder for each expression the script puts in a message.
_PLACEHOLDERS = {
    "', '.join(competing)": "<names>",
    "github.cause": "<cause>",
    "provider": "<provider>",
    "subject": "<subject>",
    "federated.cause": "<cause>",
    "service_account": "<service account>",
    "access.cause": "<cause>",
    "client": "<client id>",
    "cloud": "<cloud>",
    "exc.strerror": "<reason>",
}


def _messages():
    """Each `SystemExit` text of the script without its `::error::`, the page's placeholder for
    each value. The one of `_token_request` counts once per call, with that call's cloud."""
    tree = ast.parse((ENGINE / "scripts" / "cloud-credentials").read_text(encoding="utf-8"))
    calls = [node for node in ast.walk(tree) if isinstance(node, ast.Call)]
    clouds = [
        ast.literal_eval(node.args[0])
        for node in calls
        if getattr(node.func, "id", "") == "_token_request"
    ]
    texts = []
    for node in calls:
        if getattr(node.func, "id", "") == "SystemExit":
            (arg,) = node.args
            parts = arg.values if isinstance(arg, ast.JoinedStr) else [arg]
            text = "".join(
                p.value
                if isinstance(p, ast.Constant)
                else _PLACEHOLDERS.get(ast.unparse(p.value), "<unquoted>")
                for p in parts
            )
            text = text.removeprefix("::error::")
            texts += [text.replace("<cloud>", c) for c in clouds] if "<cloud>" in text else [text]
    return texts


@pytest.mark.parametrize(
    ("heading", "quotes"),
    [
        ("### The Google Cloud login is refused\n", _GOOGLE),
        ("### The Azure login is refused\n", _AZURE),
    ],
    ids=["google", "azure"],
)
def test_the_table_quotes_each_login_refusal_whole(heading, quotes):
    """Mutations, each red: cut a quote to its first words; swap `<provider>` and `<subject>`;
    delete a row of either table."""
    page = (ENGINE / "docs" / "troubleshooting.md").read_text(encoding="utf-8")
    section = page.split(heading)[1].split("\n### ")[0]
    assert [quote.strip() for _, quote in _ROW.findall(section)] == quotes


def test_each_quote_begins_one_message_of_the_script():
    """Mutations, each red: reword a message in the script; swap its `provider` and `subject`; add
    a `SystemExit` to it; name another cloud in a `_token_request` call; drop that call."""
    messages, quotes = _messages(), _GOOGLE + _AZURE
    assert len(messages) == len(quotes)
    assert [q for q in quotes if sum(m.startswith(q) for m in messages) != 1] == []
