"""`docs/troubleshooting.md` §The Google Cloud login is refused quotes each refusal of
`scripts/cloud-credentials` as the script words it.

Threat model: accidental regression -- a refusal reworded, added or removed in the script while the
table keeps the old text, or a quote mistyped. A quote is a whole beginning of its message; what a
message says after the quoted part is not compared.
"""

import ast
import re

from _loader import ENGINE

_HEADING = "### The Google Cloud login is refused\n"
#: The first cell of a table row, one code span of one or two backticks.
_ROW = re.compile(r"^\| (`{1,2})(.+?)\1 \|", re.M)


def _messages():
    """Each `SystemExit` text of the script without its `::error::`, `<>` for each value."""
    tree = ast.parse((ENGINE / "scripts" / "cloud-credentials").read_text(encoding="utf-8"))
    texts = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "SystemExit":
            (arg,) = node.args
            parts = arg.values if isinstance(arg, ast.JoinedStr) else [arg]
            text = "".join(p.value if isinstance(p, ast.Constant) else "<>" for p in parts)
            texts.append(text.removeprefix("::error::"))
    return texts


def _quotes():
    """The quoted text of each row in the section's table, `<>` for each placeholder."""
    page = (ENGINE / "docs" / "troubleshooting.md").read_text(encoding="utf-8")
    section = page.split(_HEADING)[1].split("\n### ")[0]
    return [re.sub(r"<[^>]+>", "<>", quote.strip()) for _, quote in _ROW.findall(section)]


def test_each_login_refusal_is_quoted_once_as_the_script_words_it():
    """Mutations, each red: change a word of a quote; delete a row; reword a message in the script;
    add a `SystemExit` to it."""
    messages, quotes = _messages(), _quotes()
    assert len(messages) == 7
    assert [m for m in messages if sum(m.startswith(q) for q in quotes) != 1] == []
    assert [q for q in quotes if sum(m.startswith(q) for m in messages) != 1] == []
