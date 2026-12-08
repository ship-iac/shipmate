"""`scripts/lock-handoff`: whether an apply stage's `entry` acquires the cell locks, and which.

Threat model: an accidental edit that lets a first stage of an apply run release cells with no
lock held (an empty or malformed handoff passing), that locks a set other than the run's cells, or
that drops the review-decision match the `lock` job made. A hostile `lock` value is out of scope:
the engine's own `detect` and `review` jobs write it.
"""

import json
import os
import subprocess
import sys

import pytest
from _loader import ENGINE, github_outputs

SCRIPT = ENGINE / "scripts" / "lock-handoff"
CELLS = [
    {"stack": "stacks/dns", "environment": "dev-eu"},
    {"stack": "stacks/app", "environment": "dev-eu"},
    {"stack": "stacks/dns", "environment": "prod"},
]
#: A missing or garbled handoff is engine wiring, so a retry repeats it.
_DEFECT = (
    "; this is an engine defect, so this stage does not run. "
    "Report it with the log of this run's failed `entry`."
)
NO_HANDOFF = "no lock handoff reached this apply's first stage" + _DEFECT
NOT_THE_OBJECT = "the lock handoff is not the object this stage reads" + _DEFECT
WRONG_CELLS = (
    "the lock handoff does not list as many distinct cells as this run's stages hold" + _DEFECT
)
MISWIRED = (
    "a lock handoff reached stage 1 of its lane, which only the first stage takes; "
    "the apply workflow is miswired" + _DEFECT
)


def _match(review, detect):
    return (
        f"the review decision changed while this run started (review read '{review}', detect "
        f"read '{detect}'); comment `shipmate apply` on the pull request again"
    )


def _lock(cells=CELLS, review="APPROVED", detect="APPROVED", **extra):
    return json.dumps({"cells": cells, "review": review, "detect": detect, **extra})


def _run(tmp_path, lock, *, deploy="false", n="0", counts="[2, 1]"):
    out = tmp_path / "github_output"
    out.write_text("", encoding="utf-8")
    env = {
        **os.environ,
        "SHIPMATE_LOCK": lock,
        "SHIPMATE_DEPLOY": deploy,
        "SHIPMATE_STAGE_N": n,
        "SHIPMATE_STAGE_COUNTS": counts,
        "GITHUB_OUTPUT": str(out),
    }
    r = subprocess.run(
        [sys.executable, str(SCRIPT)], env=env, capture_output=True, text=True, check=False
    )
    return r, github_outputs(out)


def _assert_refuses(tmp_path, lock, message, **kw):
    r, outputs = _run(tmp_path, lock, **kw)
    assert (r.returncode, r.stdout, r.stderr, outputs) == (
        1,
        "",
        f"::error::{message}\n",
        {"refusal": message},
    )


def _assert_passes(tmp_path, lock, expected_outputs, **kw):
    r, outputs = _run(tmp_path, lock, **kw)
    assert (r.returncode, r.stdout, r.stderr, outputs) == (0, "", "", expected_outputs)


@pytest.mark.parametrize("lock", ["", "lock-job", _lock()])
def test_a_deploy_run_passes_whatever_the_handoff(tmp_path, lock):
    """A deploy run has no `lock` input and acquires nowhere here. Mutation: drop the deploy
    rule (the empty case refuses)."""
    _assert_passes(tmp_path, lock, {}, deploy="true")


def test_a_later_stage_with_no_handoff_passes(tmp_path):
    """Mutation: drop the `n > 0` rule (the empty handoff refuses at stage 1)."""
    _assert_passes(tmp_path, "", {}, n="1")


@pytest.mark.parametrize("lock", ["lock-job", _lock()])
def test_a_later_stage_with_a_handoff_refuses_as_miswired(tmp_path, lock):
    """The lane passes `lock` only to its first stage. Mutations: pass every `n > 0` stage;
    drop the defect remedy from the refusal."""
    _assert_refuses(tmp_path, lock, MISWIRED, n="1")


def test_a_first_stage_with_no_handoff_refuses(tmp_path):
    """Fail closed: a handoff that did not arrive never releases a cell. Mutation: treat an
    empty `lock` as a pass."""
    _assert_refuses(tmp_path, "", NO_HANDOFF)


def test_a_lock_job_handoff_passes_without_cells(tmp_path):
    """The `lock` job already holds the locks. Mutation: write `cells` for `lock-job`."""
    _assert_passes(tmp_path, "lock-job", {})


def test_a_valid_handoff_names_the_cells_to_acquire(tmp_path):
    """Mutations: write `cells` with `json.dumps` default separators; drop the last cell."""
    r, outputs = _run(tmp_path, _lock())
    assert (r.returncode, r.stdout, r.stderr, outputs.keys()) == (0, "", "", {"cells"})
    assert json.loads(outputs["cells"]) == CELLS
    assert outputs["cells"] == json.dumps(CELLS, separators=(",", ":"))


@pytest.mark.parametrize(
    ("review", "detect"),
    [("APPROVED", "approved"), ("", ""), ("APPROVED", ""), ("", "APPROVED")],
)
def test_decisions_that_differ_or_are_empty_refuse_with_the_match_text(tmp_path, review, detect):
    """The text of the `lock` job's `match` step. Mutations: compare case-insensitively (the
    first case passes); drop the empty check (the second passes)."""
    _assert_refuses(tmp_path, _lock(review=review, detect=detect), _match(review, detect))


@pytest.mark.parametrize(
    "cells",
    [
        [CELLS[0], CELLS[1], CELLS[0]],
        CELLS[:2],
        [*CELLS, {"stack": "stacks/auth", "environment": "dev-eu"}],
        [],
        [*CELLS[:2], {"stack": "stacks/dns"}],
        [*CELLS[:2], {"stack": "stacks/dns", "environment": "prod", "x": "y"}],
        [*CELLS[:2], {"stack": "stacks/dns", "environment": 1}],
        [*CELLS[:2], ["stacks/dns", "prod"]],
        "stacks/dns",
    ],
    ids=[
        "repeat",
        "short",
        "overlong",
        "empty",
        "no-env",
        "extra-key",
        "non-string",
        "not-object",
        "not-list",
    ],
)
def test_a_handoff_without_the_run_cell_count_refuses(tmp_path, cells):
    """Mutations: drop the distinct-pair check (`repeat` red); compare the count with `>=`
    (`overlong` red)."""
    counts = "[0]" if cells == [] else "[2, 1]"
    _assert_refuses(tmp_path, _lock(cells=cells), WRONG_CELLS, counts=counts)


@pytest.mark.parametrize(
    "lock",
    [
        f'{{"cells": {json.dumps(CELLS)}, "review": "A", "review": "B", "detect": "B"}}',
        _lock(extra="x"),
        json.dumps({"cells": CELLS, "review": "APPROVED"}),
        "not json",
        json.dumps([CELLS]),
        '"lock-job"',
    ],
    ids=["duplicate-key", "extra-key", "missing-key", "non-json", "non-object", "json-string"],
)
def test_a_malformed_handoff_refuses(tmp_path, lock):
    """Mutation: parse with last-key-wins (`duplicate-key` passes: its cells are valid)."""
    _assert_refuses(tmp_path, lock, NOT_THE_OBJECT)


@pytest.mark.parametrize(
    ("n", "counts", "message"),
    [
        ("x", "[2, 1]", "the stage position 'x' is not a decimal number, so no cell is locked"),
        ("-1", "[2, 1]", "the stage position '-1' is not a decimal number, so no cell is locked"),
        (
            "0",
            "nope",
            "the stage cell counts 'nope' are not a JSON list of counts, so no cell is locked",
        ),
        (
            "0",
            "[2, true]",
            "the stage cell counts '[2, true]' are not a JSON list of counts, so no cell is locked",
        ),
    ],
)
def test_an_unreadable_stage_position_or_count_refuses(tmp_path, n, counts, message):
    """Mutations: read a non-decimal `n` as 0 or skip the count's type check; drop the defect
    remedy from either refusal."""
    _assert_refuses(tmp_path, _lock(), message + _DEFECT, n=n, counts=counts)
