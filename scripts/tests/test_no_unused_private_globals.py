"""Every underscore-prefixed module-level name under `scripts/` is read in its own file.

Ruff has no rule for an unused module global; CodeQL's `py/unused-global-variable` does.
This guard keeps the finding local. Public names are skipped: other modules import them.

Mutation: restore `_APPLY_COMMENT = load_script("apply-comment")` in
`test_apply_summary_action.py` -- red. Unpack it as `_APPLY_COMMENT, _X = 1, 2` -- red."""

import ast
import subprocess

from _loader import ENGINE


def _private_globals(tree):
    for node in tree.body:
        targets = node.targets if isinstance(node, ast.Assign) else [getattr(node, "target", None)]
        for target in filter(None, targets):
            for name in ast.walk(target):
                if isinstance(name, ast.Name) and name.id.startswith("_"):
                    yield name.id


def test_no_unused_private_module_globals():
    unused = []
    tracked = subprocess.run(
        ["git", "ls-files", "--cached", "--others", "--exclude-standard", "scripts"],
        cwd=ENGINE,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.splitlines()
    for path in (ENGINE / name for name in tracked):
        if "fixtures" in path.parts:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        read = {
            n.id for n in ast.walk(tree) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load)
        }
        unused += [
            f"{path.relative_to(ENGINE).as_posix()}: {name}"
            for name in _private_globals(tree)
            if name not in read
        ]
    assert unused == []
