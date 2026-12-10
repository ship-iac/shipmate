"""Engine code reads no REST field that GitHub API version 2026-03-10 removed.

Threat model: a reader of `merge_commit_sha`, the one field 2026-03-10 removed that the engine
read, coming back into engine code by a revert or a copied reader. Any mention fails, a comment
included, so the check is a whole-text search rather than a parse. Other removed fields are out
of scope here: the engine never read them.
"""

from _loader import ENGINE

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
