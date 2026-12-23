"""`drift-record`: the drift pull request's branch name, commit record and identity check."""

import json

import pytest
from _loader import load_script

dr = load_script("drift-record")


def _cell(stack, add=0, change=1, destroy=0):
    return {"stack": stack, "add": add, "change": change, "destroy": destroy}


#: Sorted, as `message` writes them.
_HOSTILE = [
    _cell("stacks/a b"),
    _cell("stacks/a`b`", add=2),
    _cell("stacks/a|b", destroy=3),
    _cell("stacks/new\nline"),
    _cell("stacks/sep\u2028\u0085"),
    _cell("stacks/æøå"),
    _cell("stacks/最"),
    _cell("team/@name"),
]


def test_a_record_round_trips_any_stack_path():
    """Mutation: format the line with `%s` in place of `json.dumps` -- red."""
    assert dr.read(dr.message("dev-eu", _HOSTILE)) == {"environment": "dev-eu", "cells": _HOSTILE}


def test_the_message_is_a_subject_and_one_sorted_compact_json_line():
    """`cell.json` rows carry more keys than the record. Mutations: drop the sort; keep every key
    of a cell; default separators -- each red."""
    rows = [{**_cell(s), "plan_ok": True} for s in ("b", "a")]
    assert dr.message("dev", rows) == (
        "drift: re-apply dev\n\n"
        '{"environment":"dev","cells":['
        '{"stack":"a","add":0,"change":1,"destroy":0},'
        '{"stack":"b","add":0,"change":1,"destroy":0}]}\n'
    )


def test_an_empty_cell_list_is_a_record():
    """Mutation: refuse a falsy `cells` -- red."""
    assert dr.read(dr.message("dev", [])) == {"environment": "dev", "cells": []}


def test_read_takes_the_last_non_empty_line():
    """Mutations: read the first line starting with `{` -- `old` is returned, red; read the last
    line, blank or not -- None, red; drop the no-lines check -- the empty message raises, red."""
    old, new = dr.message("old", []), dr.message("new", [])
    assert dr.read(f"{old}\n{new}\n  \n") == {"environment": "new", "cells": []}
    assert dr.read(f"{new}\nSigned-off-by: someone\n") is None
    assert dr.read("") is None


def _line(**changes):
    return {"environment": "dev", "cells": [_cell("a")], **changes}


_MALFORMED = {
    "not json": "drift: re-apply dev",
    "too deep": "[" * 200_000,
    "a list": "[]",
    "null": "null",
    "missing key": json.dumps({"environment": "dev"}),
    "extra key": json.dumps(_line(other=1)),
    "environment outside the charset": json.dumps(_line(environment="Dev/eu")),
    "environment not a string": json.dumps(_line(environment=7)),
    "cells not a list": json.dumps(_line(cells={})),
    "cell not an object": json.dumps(_line(cells=["a"])),
    "cell missing key": json.dumps(_line(cells=[{"stack": "a", "add": 0, "change": 0}])),
    "cell extra key": json.dumps(_line(cells=[{**_cell("a"), "drifted": True}])),
    "stack not a string": json.dumps(_line(cells=[_cell(7)])),
    "empty stack": json.dumps(_line(cells=[_cell("")])),
    "stack not UTF-8": json.dumps(_line(cells=[_cell("a\ud800")])),
    "stack listed twice": json.dumps(_line(cells=[_cell("a"), _cell("a", add=1)])),
    "negative count": json.dumps(_line(cells=[_cell("a", add=-1)])),
    "bool count": json.dumps(_line(cells=[_cell("a", change=True)])),
    "float count": json.dumps(_line(cells=[_cell("a", destroy=1.0)])),
    "string count": json.dumps(_line(cells=[_cell("a", add="1")])),
}


@pytest.mark.parametrize("case", list(_MALFORMED))
def test_a_malformed_record_reads_as_none(case):
    """Each case breaks one rule of a line that is otherwise a record. Mutation: drop the check
    the case names -- that case returns a record or raises, red."""
    assert dr.read(f"drift: re-apply dev\n\n{_MALFORMED[case]}") is None


def test_the_malformed_cases_start_from_a_record():
    """Otherwise every case above could read as None for another reason. Mutation: break one field
    of `_line` -- red."""
    assert dr.read(json.dumps(_line())) == _line()


def test_branch_env_reads_back_the_environment_of_branch_name():
    """Mutation: return the whole match -- red."""
    ref = dr.branch_name("dev-eu_1", "123", "2")
    assert ref == "shipmate/drift/dev-eu_1/123-2"
    assert dr.branch_env(ref) == "dev-eu_1"


@pytest.mark.parametrize(
    "ref",
    [
        "",
        "main",
        "shipmate/drift/dev",
        "shipmate/drift/dev/1",
        "shipmate/drift/a/b/1-1",
        "shipmate/drift/Dev/1-1",
        "x/shipmate/drift/dev/1-1",
        "shipmate/drift/dev/1-1/extra",
        "shipmate/drift/dev/1-1\n",
    ],
)
def test_branch_env_refuses_any_other_branch(ref):
    """Mutations: `match` for `fullmatch` -- the `extra` and newline cases, red; `search` for
    `fullmatch` -- the `x/` case too."""
    assert dr.branch_env(ref) is None


def _pull(**changes):
    return {
        "head": {"ref": "shipmate/drift/dev/1-1", "repo": {"full_name": "Acme/IaC"}},
        "base": {"ref": "main"},
        "changed_files": 0,
        "user": {"login": "shipmate-app[bot]"},
        **changes,
    }


def test_a_pull_request_meeting_every_condition_is_a_drift_pull():
    """Mutation: compare the repository case-sensitively -- red."""
    assert dr.is_drift_pull(_pull(), "acme/iac", "main") is True


_REPO = {"full_name": "acme/iac"}


@pytest.mark.parametrize(
    "changes",
    [
        {"head": {"ref": "shipmate/drift/dev/1-1", "repo": {"full_name": "evil/iac"}}},
        {"head": {"ref": "shipmate/drift/dev/1-1", "repo": None}},
        {"base": {"ref": "release"}},
        {"head": {"ref": "feature", "repo": _REPO}},
        {"head": {"repo": _REPO}},
        {"changed_files": 1},
        {"changed_files": None},
        {"changed_files": False},
    ],
    ids=[
        "another repository",
        "no head repository",
        "another base",
        "another branch",
        "no branch",
        "a changed file",
        "null changed_files",
        "false changed_files",
    ],
)
def test_a_pull_request_failing_one_condition_is_no_drift_pull(changes):
    """Mutations: drop each of the four conditions in turn; compare `changed_files` by truth or
    without its type -- the named case, red."""
    assert dr.is_drift_pull(_pull(**changes), "acme/iac", "main") is False


@pytest.mark.parametrize("key", ["head", "base", "changed_files"])
def test_a_pull_request_missing_a_key_is_no_drift_pull(key):
    """Mutation: drop `LookupError` from the handled errors -- red."""
    pull = _pull()
    del pull[key]
    assert dr.is_drift_pull(pull, "acme/iac", "main") is False


def test_is_ours_needs_the_apps_bot_login():
    """Mutations: compare the slug without `[bot]`; drop the empty-slug check -- `[bot]` is ours,
    red."""
    assert dr.is_ours(_pull(), "shipmate-app") is True
    assert dr.is_ours(_pull(user={"login": "shipmate-app"}), "shipmate-app") is False
    assert dr.is_ours(_pull(user=None), "shipmate-app") is False
    assert dr.is_ours(_pull(user={"login": "[bot]"}), "") is False
