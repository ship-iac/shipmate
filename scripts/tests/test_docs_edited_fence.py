"""Every doc sentence that names the `edited` event type is one this test lists.

Threat model: accidental regression -- a doc edit that brings back text describing or remedying
a fence whose `pull_request_target` types lack `edited`. `shipmate doctor`'s missing-type finding
in `docs/troubleshooting.md` is the one place that describes such a fence.

Selector: for `CONTRACT.md` and every `docs/**/*.md`, each markdown table row (a line starting
with `|`) is one unit; the remaining lines are cut into paragraphs at blank lines and headings,
each paragraph's whitespace collapsed to single spaces and split into sentences at
`(?<=[.!?])\\s+`. Every unit holding the literal `` `edited` `` (backticks included) is kept.
"""

import re

from _loader import ENGINE

PINNED = {
    (
        "CONTRACT.md",
        (
            "A run of any other event is titled `shipmate · plan`, `shipmate · release`, "
            "`shipmate · comment` or `shipmate · deploy`, except a `pull_request_target` `edited` "
            "run that changes no base branch (a title or body edit), titled `shipmate · edit`: "
            "every `entry.yml` route skips it."
        ),
    ),
    (
        "CONTRACT.md",
        (
            "| `pull_request_target` other than `closed`, and `edited` only with a base change, or "
            "`workflow_dispatch` with `verb: plan` | `plan` | `plan.yml` |"
        ),
    ),
    (
        "CONTRACT.md",
        (
            "- A base-branch change (`pull_request_target` `edited` with a base change) of a pull "
            "request that is not a draft holds the gate (`retarget`, below) and plans the head "
            "against the new base as a push does."
        ),
    ),
    (
        "CONTRACT.md",
        (
            "Any other `edited` run, a title or body edit, is titled `shipmate · edit` and runs no "
            "job."
        ),
    ),
    (
        "CONTRACT.md",
        "The base change's own `edited` run replaces that hold when it re-plans the pull request.",
    ),
    (
        "CONTRACT.md",
        (
            "When a base change arrives with no `edited` run, the hold stays until a push or "
            '`shipmate plan` re-plans the pull request; a failed read warns ("could not read the '
            'head of pull request #<n> (<why>); this run goes on for <sha>") and the run goes on.'
        ),
    ),
    (
        "docs/getting-started.md",
        (
            "| `pull_request_target` other than `closed`, and `edited` only with a base change, or "
            "`verb: plan` | `plan` | `plan.yml` |"
        ),
    ),
    (
        "docs/getting-started.md",
        (
            "An `edited` pull request plans only when its base branch changed: that run holds the "
            "gate, then plans the head against the new base."
        ),
    ),
    (
        "docs/troubleshooting.md",
        (
            "- Whether its `pull_request_target` types are exactly the fence's `opened`, "
            "`synchronize`, `reopened`, `edited`, `ready_for_review` and `closed`."
        ),
    ),
    (
        "docs/troubleshooting.md",
        (
            "A missing type starts no run for its event, and nothing else shows it: without "
            "`closed`, no cell lock of a pull request closed without merging is released; without "
            "`edited`, a retargeted pull request is not re-planned, its gate keeps the result "
            "planned against the old base, and a plan run in flight when the base changed writes "
            "nothing and leaves any publish hold it wrote."
        ),
    ),
    (
        "docs/troubleshooting.md",
        (
            "When the base change's own `edited` run re-plans the pull request, it plans the new "
            "base; if no new plan appears, comment `shipmate plan` (`CONTRACT.md` §Post-plan "
            "topology)."
        ),
    ),
}


def _units(text):
    units, para = [], []

    def flush():
        if para:
            units.extend(re.split(r"(?<=[.!?])\s+", " ".join(" ".join(para).split())))
            para.clear()

    for line in text.splitlines():
        if line.startswith("|"):
            units.append(line)
        elif not line.strip() or line.startswith("#"):
            flush()
        else:
            para.append(line)
    flush()
    return units


def test_every_doc_sentence_naming_edited_is_pinned():
    """Mutations, each red: restore the `docs/troubleshooting.md` clause "under a fence without
    `edited`, comment `shipmate plan`"; restore its sentence "Under a fence whose
    `pull_request_target` types do not list `edited`, no run re-plans a retargeted pull request
    until you push"; restore the `CONTRACT.md` clause "A run reaches `retargeted` when its fence
    does not list `edited` ..."; restore the `docs/getting-started.md` sentence "Without
    `edited` in the types, a retargeted pull request keeps its plan ..."; add "A fence missing
    `edited` needs a manual re-plan after a base change." to `docs/troubleshooting.md`."""
    paths = [ENGINE / "CONTRACT.md", *sorted((ENGINE / "docs").rglob("*.md"))]
    found = {
        (path.relative_to(ENGINE).as_posix(), unit)
        for path in paths
        for unit in _units(path.read_text(encoding="utf-8"))
        if "`edited`" in unit
    }
    assert found == PINNED
