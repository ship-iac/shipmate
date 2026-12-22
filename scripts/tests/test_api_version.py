"""Engine code reads no REST field that GitHub API version 2026-03-10 removed, and every
`gh api` REST command in a composite action or engine workflow step sends that version.

Threat model, removed field: a reader of `merge_commit_sha`, the one field 2026-03-10 removed that
the engine read, coming back into engine code by a revert or a copied reader. Any mention fails, a
comment included, so the check is a whole-text search rather than a parse. Other removed fields
are out of scope here: the engine never read them.

Threat model, step header: an accidental regression, a new `gh api` command in a step without the
header or the header dropped from an existing one. A hostile edit is out of scope.
"""

import re
import shlex

from _loader import ENGINE, engine_steps

#: The engine's shipped code: scripts (tests excluded), composite actions and workflows.
ROOTS = ("scripts", "actions", ".github/workflows")


def test_no_engine_file_names_merge_commit_sha():
    """Mutation: re-add `pull.get("merge_commit_sha")` in `cell-lock` -- it is named."""
    tests = ENGINE / "scripts" / "tests"
    named = sorted(
        path.relative_to(ENGINE).as_posix()
        for root in ROOTS
        for path in (ENGINE / root).rglob("*")
        if path.is_file()
        and tests not in path.parents
        and "__pycache__" not in path.parts
        and b"merge_commit_sha" in path.read_bytes()
    )
    assert named == []


HEADER = ["-H", "X-GitHub-Api-Version: 2026-03-10"]

#: Read by hand from `grep -rn 'gh api' actions/ .github/workflows/`, never from the finder.
SITES = {"rest": 12, "graphql": 2}

_OPERATOR = re.compile(r"[();<>|&]+")


def _commands(line):
    """The words of each command on one shell line, redirections dropped."""
    lex = shlex.shlex(line, posix=True, punctuation_chars=True)
    lex.whitespace_split = True
    words, command, skip = list(lex), [], False
    for word in words:
        if skip:
            skip = False
        elif _OPERATOR.fullmatch(word) and ("<" in word or ">" in word):
            if command and command[-1].isdigit():
                command.pop()
            skip = True
        elif _OPERATOR.fullmatch(word):
            yield command
            command = []
        else:
            command.append(word)
    yield command


def _invocations():
    """(kind, label, words) of every `gh api` invocation in a step's `run:`."""
    for label, step in engine_steps():
        for line in re.sub(r"\\\n", "", step.get("run") or "").splitlines():
            if "gh api" not in line:
                continue
            for command in _commands(line):
                for i in range(len(command) - 1):
                    if command[i : i + 2] == ["gh", "api"]:
                        words = command[i:]
                        graphql = len(words) > 2 and words[2] == "graphql"
                        yield ("graphql" if graphql else "rest"), label, words
                        break


def test_every_rest_gh_api_step_command_sends_the_api_version():
    """Mutations: drop the header from `apply-summary`'s jobs listing, from the continued
    `comment-ops` eyes reaction or from `drift.yml`'s default-branch read; add a `gh api` line
    without it; add it to `apply-pr-read`'s GraphQL read; make the finder return nothing."""
    found = list(_invocations())
    missing = [
        (label, words) for kind, label, words in found if kind == "rest" and words[-2:] != HEADER
    ]
    graphql = [
        (label, words)
        for kind, label, words in found
        if kind == "graphql" and any("X-GitHub-Api-Version" in w for w in words)
    ]
    assert missing == []
    assert graphql == []
    counts = {kind: sum(1 for k, _, _ in found if k == kind) for kind in SITES}
    assert counts == SITES
